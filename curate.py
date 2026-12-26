"""Pick the day's most important cyber stories with a local model on the ROG.

Runs at night on the ROG (see rog/README.md): Qwen3.8 27B through the ROG's
own Ollama, so nothing here costs money. Two passes, because a week of
headlines (~800) is more than the model reads well at once:
  1. score the headlines in batches of 50, keep the ones worth a look;
  2. rank the best ~50 into the final top 10, one entry per story.
"""
import datetime
import json
import os
import time
import urllib.request

from main import clean_title
from strict import trusted, NOT_NEWS, unexploited, EDITOR, EDIT_SCHEMA   # same rules as the live Cyber board

OLLAMA = os.environ.get("CYBER_OLLAMA", "http://127.0.0.1:11437")  # door that starts the both-cards Ollama
MODEL = os.environ.get("CYBER_MODEL", "qwen3.8-fast:27b")
MAX_STORIES = 10    # stories in the site and the morning email
BATCH = 50          # headlines per pass-1 call
FINALISTS = 100     # headlines that go on to the final ranking

READER = """\
You are the editor of a daily cybersecurity briefing read by the enterprise \
risk management (ERM) team of a large US insurance company."""

WHAT_MATTERS = """\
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
4. Attributed nation-state or criminal campaigns against named targets or sectors.
5. Concrete law-enforcement or regulatory action over a specific attack: \
arrests, indictments, sanctions, takedowns, fines, major lawsuits.

Worthless (score 0): predictions, trends, opinion, interviews, listicles, \
tips, surveys and general statistics, product launches, funding, \
acquisitions, awards, events, webinars, stock-price or earnings stories, \
policy talk not tied to a specific incident, nominations and hearings, \
research curiosities with no real-world victims, items where "cyber" means \
something else (Cyber Monday, Cybertruck), vague teasers that don't say what \
happened, and vendor marketing posts."""

QUALITY = """\
Quality over quantity (the readers stop trusting a cluttered briefing): small, \
little-known or local victims (a regional retailer, a council, a school), \
incidents under ~100,000 people unless the victim is a major brand, feature or \
analysis pieces about trends or past campaigns, research findings, and \
vulnerabilities with no sign of exploitation are NOT top stories."""

PASS1 = READER + """ Score each headline below from 0 to 10 for how much it \
belongs in tomorrow's briefing.

""" + WHAT_MATTERS + """

""" + QUALITY + """

Recent matters: today is {today}; something from the last 48 hours scores \
higher than the same kind of story from earlier in the week.

Headlines (one JSON object per line):
{listing}

Return a score for every id."""

PASS2 = READER + """ Below are the best candidate headlines of the past week \
(one JSON object per line) and the vulnerabilities CISA added to its Known \
Exploited Vulnerabilities catalog this week. Today is {today}.

Pick UP TO {n} different stories, ranked from most to least important, and \
only stories that clear a high bar: a short list of genuinely significant \
stories beats a full one. Returning fewer than {n} is expected; never add filler.

Give a balanced briefing: the readers need both the week's most dangerous \
exploited vulnerabilities AND its most significant attacks and breaches at \
named organizations. Never fill more than half the list with \
vulnerabilities, and cover each vulnerability only once.

""" + WHAT_MATTERS + """

""" + QUALITY + """

Prefer stories from the last 48 hours. An older story stays only if it is \
still among the most important of the week or has a new development.

One entry per story: when several headlines cover the same incident or the \
same vulnerability, pick only the single most informative headline from the \
most credible source (established newsrooms and specialist security press \
over vendor blogs and aggregators). Never pick two headlines about the same \
thing.

<headlines>
{listing}
</headlines>

<cisa_known_exploited_added_this_week>
{kev}
</cisa_known_exploited_added_this_week>"""

PASS1_SCHEMA = {
    "type": "object",
    "properties": {"scores": {"type": "array", "items": {
        "type": "object",
        "properties": {"id": {"type": "integer"}, "score": {"type": "integer"}},
        "required": ["id", "score"]}}},
    "required": ["scores"],
}

PASS2_SCHEMA = {
    "type": "object",
    "properties": {"picks": {"type": "array", "items": {
        "type": "object",
        "properties": {"id": {"type": "integer"}, "reason": {"type": "string"}},
        "required": ["id", "reason"]}}},
    "required": ["picks"],
}

UA = {"User-Agent": "Mozilla/5.0 (compatible; ThisWeekInCyber/1.0)"}


def _http(url, data=None, headers=None, timeout=15) -> str:
    req = urllib.request.Request(url, data=data, headers={**UA, **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode()


def _source(entry) -> str:
    if isinstance(entry.get("source"), dict):
        return entry["source"].get("title", "")
    return ""


def _ask(prompt, schema, think, keep_alive="10m"):
    """One call to the local model; returns the parsed JSON answer."""
    body = {
        "model": MODEL, "stream": False, "think": think, "keep_alive": keep_alive,
        "format": schema,
        "options": {"temperature": 0.2, "num_ctx": 32768, "num_predict": 12000},
        "messages": [{"role": "user", "content": prompt}],
    }
    start = time.time()
    for attempt in range(1, 4):   # 12-23: one HTTP 500 from the model server killed the whole night run
        try:
            text = _http(f"{OLLAMA}/api/chat", json.dumps(body).encode(),
                         {"Content-Type": "application/json"}, timeout=1200)
            break
        except Exception as e:
            if attempt == 3: raise
            print(f"    model call failed ({type(e).__name__}: {e}); retrying in {60 * attempt} s")
            time.sleep(60 * attempt)
    reply = json.loads(text)
    print(f"    {time.time() - start:.0f} s, {reply.get('prompt_eval_count')} in / "
          f"{reply.get('eval_count')} out tokens")
    return json.loads(reply["message"]["content"])


def _listing(entries, ids):
    return "\n".join(
        json.dumps({"id": i, "headline": clean_title(entries[i]), "source": _source(entries[i]),
                    "published": entries[i].get("published", "")[:22]})
        for i in ids)


def exploited_this_week(days=7):
    """Lines describing CVEs CISA added to its Known Exploited Vulnerabilities
    catalog in the past `days` days, or [] if the catalog can't be read."""
    try:
        kev = json.loads(_http("https://www.cisa.gov/sites/default/files/feeds/"
                               "known_exploited_vulnerabilities.json", timeout=30))
        since = (datetime.date.today() - datetime.timedelta(days=days)).isoformat()
        return [f"{v['dateAdded']} {v['cveID']} {v['vendorProject']} {v['product']}: "
                f"{v['vulnerabilityName']}"
                for v in kev["vulnerabilities"] if v["dateAdded"] >= since]
    except Exception as e:
        print(f"CISA KEV catalog not read ({type(e).__name__}: {e})")
        return []


def select_top(entries, limit=MAX_STORIES):
    """The day's top `limit` stories, most important first. Raises if the
    local model can't be reached, so the nightly job fails loudly."""
    today = datetime.date.today().strftime("%a, %d %b %Y")

    # Same gate as the live board: reputable outlets only, no roundups / podcasts / listicles
    before = len(entries)
    entries = [e for e in entries if trusted(_source(e)) and not NOT_NEWS.search(clean_title(e))]
    print(f"  {len(entries)} of {before} headlines from reputable outlets and not roundups/podcasts/listicles")

    # Pass 1: score everything in batches
    scores = {}
    for start in range(0, len(entries), BATCH):
        ids = range(start, min(start + BATCH, len(entries)))
        print(f"  Pass 1: headlines {ids.start}-{ids.stop - 1}")
        answer = _ask(PASS1.format(today=today, listing=_listing(entries, ids)),
                      PASS1_SCHEMA, think=False)
        for s in answer["scores"]:
            if s["id"] in ids:
                scores[s["id"]] = s["score"]
    finalists = sorted((i for i in scores if scores[i] > 0),
                       key=lambda i: (-scores[i], i))[:FINALISTS]
    print(f"  Pass 1 kept {len(finalists)} finalists "
          f"({sum(1 for v in scores.values() if v > 0)} scored above 0):")
    for i in finalists:
        print(f"    {scores[i]:2} [{_source(entries[i])}] {clean_title(entries[i])[:90]}")

    # Pass 2: rank the finalists, one per story
    kev = "\n".join(exploited_this_week()) or "(catalog unavailable)"
    picked, used = [], set()
    for round_ in range(1, 2):   # one round: asking again for "the rest" only pushed filler in (12-26)
        missing = limit - len(picked)
        if missing <= 0:
            break
        prompt = PASS2.format(today=today, n=missing, kev=kev,
                              listing=_listing(entries, sorted(finalists)))
        if picked:
            prompt += ("\n\nThese stories are already in the briefing. Pick the next "
                       f"{missing} most important stories, all different from these and "
                       "from each other (no other headline about the same incident or "
                       "vulnerability):\n" + _listing(entries, [entries.index(e) for e in picked]))
        print(f"  Pass 2, round {round_}: picking {missing}")
        answer = _ask(prompt, PASS2_SCHEMA, think=True)
        print(f"  Model returned {len(answer['picks'])} picks.")
        before = len(picked)
        for p in answer["picks"]:
            i = p["id"]
            if i in finalists and i not in used and len(picked) < limit:
                used.add(i)
                picked.append(entries[i])
                print(f"  {len(picked):2}. [{_source(entries[i])}] {clean_title(entries[i])[:90]}"
                      f" -- {p['reason'][:150]}")
        if len(picked) == before:
            break
    # Code rule: a flaw / patch with no sign of attacks is never a top story (the model invents "exploited")
    for e in list(picked):
        if unexploited({"title": clean_title(e), "blurb": ""}):
            print(f"  dropped (flaw/patch, no exploitation): {clean_title(e)[:90]}")
            picked.remove(e)
    # Final editor: the same question the live board asks, about the week
    if picked:
        lines = "\n".join(json.dumps({"id": f"S{i}", "headline": clean_title(e), "source": _source(e)}, ensure_ascii=False)
                          for i, e in enumerate(picked))
        prompt = EDITOR.format(stories=lines, when="this week",
                               where="It sends a weekly-window briefing by email that must list only the week's genuinely significant stories, never filler.")
        print("  Editor check")
        verdict = {a["id"]: a for a in _ask(prompt, EDIT_SCHEMA, think=True, keep_alive=0)["answers"]}
        kept = []
        for i, e in enumerate(picked):
            v = verdict.get(f"S{i}", {"keep": True, "reason": "no answer: kept"})
            print(f"  editor {'KEEP' if v['keep'] else 'drop'}: {clean_title(e)[:90]} -- {v['reason'][:140]}")
            if v["keep"]: kept.append(e)
        picked = kept
    _unload()
    if not picked:
        print("  Nothing cleared the bar this week: the list is empty (not an error).")
    return picked


def _unload():
    """Free the graphics cards as soon as the ranking is done."""
    try:
        _http(f"{OLLAMA}/api/generate", json.dumps({"model": MODEL, "keep_alive": 0}).encode(),
              {"Content-Type": "application/json"}, timeout=60)
    except Exception as e:
        print(f"Model not unloaded ({type(e).__name__}: {e})")


def summary_parts(entry):
    """(summary text, from_headline_only) for display, or (None, False).
    No summaries are written at the moment; kept so old saved lists still render."""
    summary = entry.get("ai_summary")
    if not summary:
        return None, False
    if summary.startswith("[headline only]"):
        return summary[len("[headline only]"):].strip(), True
    return summary, False
