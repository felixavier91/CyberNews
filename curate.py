"""Ask Claude to drop clickbait, duplicate and low-quality headlines.

Needs ANTHROPIC_API_KEY. If the key is missing or the call fails for any
reason, the original list is returned unchanged so the email still goes out.
"""
import datetime
import json
import os
import re
import urllib.parse
import urllib.request

import anthropic

from main import clean_title

MODEL = "claude-opus-5-5"            # ranking: one call over the whole list, needs judgment
SUMMARY_MODEL = "claude-haiku-5-5"   # article checks: simple per-article job
MAX_STORIES = 10                     # stories in the site and the morning email
SHORTLIST = 16                       # ranked candidates, so article-check drops can be refilled

# List prices in $ per million tokens (Haiku 5.5's rate applies to prompts up to 100K)
PRICES = {
    "claude-opus-5-5": {"input": 4.00, "output": 20.00, "cache_read": 0.20, "cache_write": 5.00},
    "claude-haiku-5-5": {"input": 0.10, "output": 0.50, "cache_read": 0.01, "cache_write": 0.125},
}
WEB_SEARCH_PRICE = 0.01  # $10 per 1,000 searches


class CostTracker:
    """Adds up token use and estimated $ cost of the API calls in this run."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.dollars = 0.0
        self.calls = self.input = self.output = self.searches = 0

    def add(self, model, usage):
        p = PRICES[model]
        cache_read = getattr(usage, "cache_read_input_tokens", 0) or 0
        cache_write = getattr(usage, "cache_creation_input_tokens", 0) or 0
        server = getattr(usage, "server_tool_use", None)
        searches = (getattr(server, "web_search_requests", 0) or 0) if server else 0
        self.calls += 1
        self.input += usage.input_tokens + cache_read + cache_write
        self.output += usage.output_tokens
        self.searches += searches
        self.dollars += (usage.input_tokens * p["input"] + usage.output_tokens * p["output"]
                         + cache_read * p["cache_read"] + cache_write * p["cache_write"]) / 1e6
        self.dollars += searches * WEB_SEARCH_PRICE

    def report(self, label):
        print(f"COST {label}: ${self.dollars:.3f} ({self.calls} calls, {self.input} in / "
              f"{self.output} out tokens, {self.searches} web searches)")
        self.reset()


COSTS = CostTracker()

INSTRUCTIONS = """\
You are the editor of a daily cybersecurity briefing read by the enterprise \
risk management (ERM) team of a large US insurance company. Below are this \
week's headlines from Google News and security newsrooms (one JSON object \
per line: id, headline, source, published). Below them is the list of \
vulnerabilities CISA added to its Known Exploited Vulnerabilities catalog this \
week.

Pick the {shortlist} most important stories, ranked from most to least important.

What counts as important, roughly in this order:
1. Actively exploited vulnerabilities in widely used enterprise products \
(Microsoft, Cisco, Fortinet, Palo Alto, VMware, Citrix, Ivanti, F5 and the \
like), especially emergency patches and anything on the CISA list.
2. Major attacks, breaches, ransomware and extortion incidents at named \
organizations, above all in insurance, financial services, healthcare, \
critical infrastructure, government and large technology or cloud providers; \
bigger scale (people affected, outage, money) ranks higher.
3. Supply-chain compromises and incidents with knock-on effects across many \
companies.
4. Attributed nation-state or criminal campaigns against named targets or \
sectors.
5. Concrete law-enforcement or regulatory action over a specific attack: \
arrests, indictments, sanctions, takedowns, fines, major lawsuits.

Prefer stories from the last 48 hours. An older story stays only if it is \
still among the most important of the week or has a new development.

Never pick: predictions, trends, opinion, interviews, listicles, tips, \
surveys and general statistics, product launches, funding, acquisitions, \
awards, events, stock-price or earnings stories, policy talk not tied to a \
specific incident, nominations and hearings, research curiosities with no \
real-world victims, items where "cyber" means something else (Cyber Monday, \
Cybertruck), and vague teasers that don't say what happened.

One entry per story: when several headlines cover the same incident or the \
same vulnerability, pick the single most informative headline from the most \
credible source (established newsrooms and specialist security press over \
vendor marketing blogs and aggregators), and give the ids of the others as \
duplicates.

If fewer than {shortlist} stories qualify, return fewer. Give each pick a \
one-line reason."""

SCHEMA = {
    "type": "object",
    "properties": {
        "picks": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "integer"},
                    "reason": {"type": "string"},
                    "duplicates": {"type": "array", "items": {"type": "integer"}},
                },
                "required": ["id", "reason", "duplicates"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["picks"],
    "additionalProperties": False,
}


CHECK_INSTRUCTIONS = """\
You are checking one article for a corporate enterprise risk management \
team's daily cyber incident digest. Its headline already passed a filter.

Headline: {headline}
Source: {source}

Fetch and read the article at this URL: {url}

Decide whether the article itself reports a tangible incident: a specific \
cyber attack, breach, data leak, ransomware or extortion incident, outage \
caused by an attack, actively exploited vulnerability, arrest, sanction, fine, \
lawsuit or attributed campaign that happened to a named organization, sector, \
system or group of people.

Drop it if the body turns out to be clickbait or filler: a listicle, tips or \
how-to, opinion, trend or prediction piece, survey, promotion, or a vague \
teaser that never says what actually happened.

Reply with exactly KEEP or DROP, then a dash and a short reason. If you can't \
read the article (paywall, blocked, not found, video only), reply \
"UNREAD - " and the reason."""

HEADLINE_ONLY = "[headline only] "

UA = {"User-Agent": "Mozilla/5.0 (compatible; ThisWeekInCyber/1.0)"}


def _http(url, data=None, headers=None) -> str:
    req = urllib.request.Request(url, data=data, headers={**UA, **(headers or {})})
    with urllib.request.urlopen(req, timeout=15) as resp:
        return resp.read().decode()


def publisher_url(link):
    """The publisher's URL behind a Google News link, or None if it can't be decoded.

    Google News links redirect with JavaScript, so ask Google's own decoder endpoint.
    """
    try:
        article_id = urllib.parse.urlparse(link).path.split("/")[-1]
        page = _http(f"https://news.google.com/rss/articles/{article_id}")
        sig = re.search(r'data-n-a-sg="([^"]+)"', page).group(1)
        ts = re.search(r'data-n-a-ts="([^"]+)"', page).group(1)
        req = ('["garturlreq",[["X","X",["X","X"],null,null,1,1,"US:en",null,1,null,null,null,null,null,0,1],'
               f'"X","X",1,[1,1,1],1,1,null,0,0,null,0],"{article_id}",{ts},"{sig}"]')
        body = urllib.parse.urlencode({"f.req": json.dumps([[["Fbv4je", req, None, "generic"]]])}).encode()
        resp = _http("https://news.google.com/_/DotsSplashUi/data/batchexecute", body,
                     {"Content-Type": "application/x-www-form-urlencoded;charset=UTF-8"})
        url = json.loads(json.loads(resp.split("\n\n")[1])[0][2])[1]
        return url if url.startswith("http") else None
    except Exception:
        return None


def _check_one(client, entry, url) -> str:
    """Claude's verdict on one article: 'KEEP - ...', 'DROP - ...' or 'UNREAD - ...'."""
    prompt = CHECK_INSTRUCTIONS.format(headline=clean_title(entry), source=_source(entry), url=url)
    messages = [{"role": "user", "content": prompt}]
    # One capped fetch and no web search keeps each check to a fraction of a cent
    tools = [{"type": "web_fetch_20250910", "name": "web_fetch", "max_uses": 1,
              "max_content_tokens": 3000}]
    for _ in range(3):  # resume if the server-side tool loop pauses
        response = client.messages.create(
            model=SUMMARY_MODEL,
            max_tokens=2000,
            output_config={"effort": "low"},
            tools=tools,
            messages=messages,
        )
        COSTS.add(SUMMARY_MODEL, response.usage)
        if response.stop_reason != "pause_turn":
            break
        messages = [messages[0], {"role": "assistant", "content": response.content}]
    if response.stop_reason != "end_turn":
        raise RuntimeError(f"stopped with {response.stop_reason}")

    # The verdict is the text written after the last tool result
    text = []
    for block in response.content:
        if block.type == "text":
            text.append(block.text)
        elif block.type.endswith("tool_result"):
            text = []
    return " ".join("".join(text).split())


def check_articles(entries, limit=None):
    """Read each article and drop the ones whose body turns out to be clickbait,
    stopping once `limit` articles are kept.

    Articles Claude can't read stay in on the strength of their headline.
    """
    if not os.environ.get("ANTHROPIC_API_KEY"):
        print("ANTHROPIC_API_KEY not set; skipping article checks.")
        return entries[:limit]
    client = anthropic.Anthropic()
    kept = []
    for entry in entries:
        if limit and len(kept) >= limit:
            break
        try:
            link = entry.get("link", "")
            url = publisher_url(link) if "news.google.com" in link else link
            verdict = _check_one(client, entry, url) if url else "UNREAD - link not decoded"
        except Exception as e:  # a failed check never blocks the site or email
            verdict = f"UNREAD - {type(e).__name__}: {e}"
        print(f"  {verdict[:200]} [{_source(entry)}] {clean_title(entry)[:60]}")
        if not verdict.startswith("DROP"):
            kept.append(entry)
    COSTS.report("Article checks")
    return kept or entries[:limit]


def summary_parts(entry):
    """(summary text, from_headline_only) for display, or (None, False)."""
    summary = entry.get("ai_summary")
    if not summary:
        return None, False
    if summary.startswith(HEADLINE_ONLY.strip()):
        return summary[len(HEADLINE_ONLY.strip()):].strip(), True
    return summary, False


def _source(entry) -> str:
    if isinstance(entry.get("source"), dict):
        return entry["source"].get("title", "")
    return ""


def exploited_this_week(days=7):
    """Lines describing CVEs CISA added to its Known Exploited Vulnerabilities
    catalog in the past `days` days, or [] if the catalog can't be read."""
    try:
        kev = json.loads(_http("https://www.cisa.gov/sites/default/files/feeds/"
                               "known_exploited_vulnerabilities.json"))
        since = (datetime.date.today() - datetime.timedelta(days=days)).isoformat()
        return [f"{v['dateAdded']} {v['cveID']} {v['vendorProject']} {v['product']}: "
                f"{v['vulnerabilityName']}"
                for v in kev["vulnerabilities"] if v["dateAdded"] >= since]
    except Exception as e:
        print(f"CISA KEV catalog not read ({type(e).__name__}: {e})")
        return []


def rank(entries):
    """Claude's shortlist, most important first: [(entry, reason), ...].
    None if the call fails, so the caller can fall back."""
    if not os.environ.get("ANTHROPIC_API_KEY"):
        print("ANTHROPIC_API_KEY not set; skipping ranking.")
        return None

    listing = "\n".join(
        json.dumps({"id": i, "headline": clean_title(e), "source": _source(e),
                    "published": e.get("published", "")})
        for i, e in enumerate(entries)
    )
    kev = "\n".join(exploited_this_week()) or "(catalog unavailable)"
    prompt = (INSTRUCTIONS.format(shortlist=SHORTLIST)
              + f"\n\n<headlines>\n{listing}\n</headlines>"
              + f"\n\n<cisa_known_exploited_added_this_week>\n{kev}\n"
              + "</cisa_known_exploited_added_this_week>")

    try:
        client = anthropic.Anthropic()
        with client.beta.messages.stream(
            model=MODEL,
            max_tokens=32000,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            output_config={
                "effort": "medium",
                "format": {"type": "json_schema", "schema": SCHEMA},
            },
            messages=[{"role": "user", "content": prompt}],
        ) as stream:
            response = stream.get_final_message()
        COSTS.add(response.model if response.model in PRICES else MODEL, response.usage)
        COSTS.report("Ranking")
        if response.stop_reason != "end_turn":
            print(f"Ranking stopped early ({response.stop_reason}).")
            return None
        text = next(b.text for b in response.content if b.type == "text")
        picks = json.loads(text)["picks"]
    except Exception as e:  # never let ranking block the email
        print(f"Ranking failed ({type(e).__name__}: {e}).")
        return None

    shortlist, used = [], set()
    for p in picks:
        i = p["id"]
        if 0 <= i < len(entries) and i not in used:
            used.add(i)
            used.update(p.get("duplicates", []))
            shortlist.append((entries[i], p["reason"]))
    print(f"Ranking picked {len(shortlist)} of {len(entries)} headlines:")
    for n, (entry, reason) in enumerate(shortlist, 1):
        print(f"  {n:2}. [{_source(entry)}] {clean_title(entry)[:90]} -- {reason}")
    return shortlist


def select_top(entries, limit=MAX_STORIES):
    """The day's top `limit` stories, most important first."""
    shortlist = rank(entries)
    if not shortlist:
        print(f"Falling back to the {limit} newest headlines.")
        return entries[:limit]
    return check_articles([e for e, _ in shortlist], limit=limit)
