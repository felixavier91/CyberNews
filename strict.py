"""Strictness rules shared by the "This Week in Cyber" email (curate.py) and the live Cyber board
(~/Work/news/cyber-board/poll.py). Felix 12-26: quality over quantity, no clutter, no clickbait.
  - TRUSTED / BLOCKED: only reputable newsrooms and the security press;
  - NOT_NEWS: roundups, podcasts, listicles, explainers never count;
  - unexploited(): a flaw / patch story with no sign of attacks is never top news (decided in code: the
    models invented "actively exploited" on 12-26);
  - EDITOR: the final question to Qwen3.8 27B, "would an insurer's CISO be annoyed not to have heard this?"
"""
import re


from main import SPECIALIST_FEEDS

TRUSTED = [n.lower() for n in SPECIALIST_FEEDS] + [
    "reuters", "associated press", "ap news", "bloomberg", "the wall street journal", "wsj",
    "the new york times", "the washington post", "financial times", "bbc", "cnbc", "cnn", "nbc news",
    "cbs news", "abc news", "npr", "the guardian", "axios", "politico", "the economist", "forbes",
    "wired", "ars technica", "techcrunch", "the verge", "404 media", "zdnet", "the record",
    "recorded future news", "cybersecurity dive", "cyberscoop", "infosecurity magazine", "sc media",
    "csoonline", "cso online", "bankinfosecurity", "databreachtoday", "data breach today",
    "govinfosecurity", "healthcareinfosecurity", "industrial cyber", "securityweek", "the register",
    "dark reading", "bleepingcomputer", "krebs on security", "help net security", "the hacker news",
    "insurance journal", "reinsurance news", "artemis", "american banker", "payments dive",
    "healthcare dive", "fierce healthcare", "becker's hospital review", "nextgov", "federal news network",
    "fedscoop", "defensescoop", "the hill", "cisa", "risky business", "techtarget", "computer weekly",
    "the stack", "it pro", "theregister", "siliconangle", "venturebeat", "fortune", "business insider",
    "time", "usa today", "los angeles times", "the times", "the telegraph", "le monde", "dw",
    "al jazeera", "nikkei asia", "south china morning post", "the japan times", "abc (australia)",
]
BLOCKED = ["times of india", "india today", "hindustan times", "economic times", "times now", "news18", "free press journal"]
NOT_NEWS = re.compile(r"\b(week in review|weekly recap|recap|roundup|round-up|newsletter|podcast|webinar|"
                      r"stormcast|this week in|week \d+|\d+ (things|ways|tips)|top \d+|explained|how to|"
                      r"what (you|to) (need to )?know|opinion|sponsored|deal|discount|best .* of 202\d)\b", re.I)


def trusted(name):
    n = name.lower().replace(".com", "").replace("www.", "").strip()
    if any(b in n for b in BLOCKED): return False
    return any(n == t or n.startswith(t + " ") for t in TRUSTED)


VULN = re.compile(r"\b(flaw|vulnerabilit|cve-|rce\b|patch|fixes|bug\b|advisory|security update)", re.I)
ATTACKED = re.compile(r"(exploited|exploitation|in the wild|zero.?day|0.?day|under attack|in attacks|attacks? (on|against|hit)|"
                      r"hacked|breach|backdoor|compromised|stole|theft|ransom|victims|emergency directive|kev\b|"
                      r"known exploited|exploit (after|led|hit)|\bexploit\b(?! (it|this|the|a|an) ))", re.I)


def unexploited(c):
    """A flaw / patch story whose text never says anyone is being attacked through it."""
    text = c["title"] + " " + c["blurb"]
    return bool(VULN.search(text)) and not ATTACKED.search(text)


READER = (   # same words as curate.READER (kept here so curate.py can import this file)
    "You are the editor of a daily cybersecurity briefing read by the enterprise "
    "risk management (ERM) team of a large US insurance company.")

# Felix 12-26: the BOARD is top quality only ("only the realest, truest, most impactful news");
# the EMAIL may be more relaxed and cast a wider net. Two editors, same answer format.
EDITOR = READER + """ You are its editor-in-chief. {where} Clutter makes the \
reader stop trusting it. For each story below answer one question strictly: would the \
CISO or chief risk officer of a large US insurance company be annoyed NOT to \
have heard about it {when}, because colleagues or leadership will be talking \
about it? Only the most impactful news qualifies. Typical yes: a breach at a \
household-name company or a big financial firm or insurer, a mass-exploited \
enterprise flaw, a crippling ransomware outage, a major supply-chain or \
nation-state attack, a landmark law-enforcement action. Typical no: small or \
little-known victims, regional stories without wider impact, features and \
analysis, research findings, follow-ups, single-platform bugs, vague claims, \
anything merely interesting. When unsure, answer no.

{stories}"""

EDITOR_EMAIL = READER + """ You are its editor. {where} For each story below \
answer: is it a real, confirmed development that the ERM team would \
reasonably want to know about {when}? Yes: breaches or ransomware at \
household-name companies, financial firms, insurers, healthcare systems or \
government agencies (e.g. the Postal Service); zero-days or flaws exploited in \
attacks in widely used products or platforms (Windows, Apple, Chrome, Android, \
enterprise software, cloud services); supply-chain and nation-state campaigns \
against named targets; notable arrests, indictments, takedowns, sanctions or \
fines. No: small or little-known victims, filler, features and trend pieces \
with no specific incident, research curiosities, vague teasers, opinion.

{stories}"""
EDIT_SCHEMA = {"type": "object", "required": ["answers"], "properties": {"answers": {"type": "array", "items": {
    "type": "object", "required": ["id", "keep", "reason"],
    "properties": {"id": {"type": "string"}, "keep": {"type": "boolean"}, "reason": {"type": "string"}}}}}}
