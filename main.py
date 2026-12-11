import feedparser
from datetime import datetime, timedelta
import pytz
from typing import List, Dict
import html
import json
import os
import re
import sys
import time
import urllib.parse

def convert_entry_published_gmt_to_est(entry_published):
    """Convert GMT timestamp to EST format."""
    gmt = pytz.timezone('GMT')
    eastern = pytz.timezone('US/Eastern')
    date = datetime.strptime(entry_published, '%a, %d %b %Y %H:%M:%S GMT')
    dategmt = gmt.localize(date)
    dateeastern = dategmt.astimezone(eastern)
    fmt = "%m-%d %H:%M EST"
    dateeastern_formatted = dateeastern.strftime(fmt)
    return dateeastern_formatted


def clean_title(entry) -> str:
    """Headline without the trailing ' - Source Name' Google News appends."""
    title = entry.title
    source = ""
    if isinstance(entry.get("source"), dict):
        source = entry["source"].get("title", "")
    if source and title.endswith(f" - {source}"):
        title = title[: -len(f" - {source}")]
        # e.g. "... By Investing.com - Investing.com" -> "..."
        if title.endswith(f" By {source}"):
            title = title[: -len(f" By {source}")]
    return title.strip()


def summary_html(entry) -> str:
    """The AI summary paragraph under a headline, or nothing if there isn't one."""
    from curate import summary_parts
    summary, headline_only = summary_parts(entry)
    if not summary:
        return ""
    note = ' <span class="summary-note">(summary from headline only)</span>' if headline_only else ""
    return f'<p class="event-summary">{html.escape(summary)}{note}</p>'


def generate_html_page(entries: List[Dict], output_dir: str = 'dist'):
    """
    Generate a complete HTML page with the cyber events list.
    Features a refined yellow-themed design with subtle gradients and professional styling.
    Uses doubled curly braces {{}} for CSS rules to avoid conflicts with Python's string formatting.
    """
    # Ensure output directory exists
    os.makedirs(output_dir, exist_ok=True)

    html_template = """
    <!DOCTYPE html>
    <html lang="en">
    <head>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <title>This Week in Cyber</title>
        <style>
            :root {{
                /* Refined color palette with more subtle yellows */
                --primary-yellow: #F5B041;
                --light-yellow: #FEF9E7;
                --dark-yellow: #9C640C;
                --accent-yellow: #FCF3CF;
                --background: #FFFFFF;
                --text-dark: #2C3E50;
                --text-light: #666666;
                --border-light: #E8E8E8;
            }}

            body {{
                font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Oxygen, Ubuntu, Cantarell, sans-serif;
                line-height: 1.6;
                max-width: 1800px;
                margin: 0 auto;
                padding: 20px;
                background: var(--background);
                color: var(--text-dark);
            }}

            .container {{
                background: white;
                padding: 30px;
                border-radius: 12px;
                box-shadow: 0 4px 15px rgba(0, 0, 0, 0.05);
            }}

            .header {{
                margin-bottom: 30px;
                padding: 25px 30px;
                position: relative;
                background: white;
                border-bottom: 3px solid var(--primary-yellow);
            }}

            .header::after {{
                content: '';
                position: absolute;
                bottom: -3px;
                left: 0;
                right: 0;
                height: 3px;
                background: linear-gradient(to right, var(--primary-yellow), var(--light-yellow));
            }}

            .header h1 {{
                display: flex;
                align-items: center;
                gap: 16px;
                color: var(--text-dark);
                margin: 0;
                font-size: 3.2em;
                font-weight: 900;
                letter-spacing: -1.5px;
                line-height: 1.1;
            }}

            .header h1 .logo {{
                flex: 0 0 auto;
                width: 1.1em;
                height: 1.1em;
                filter: drop-shadow(0 4px 6px rgba(156, 100, 12, 0.35));
            }}

            .header h1 .accent {{
                background: linear-gradient(90deg, var(--primary-yellow), var(--dark-yellow));
                -webkit-background-clip: text;
                background-clip: text;
                -webkit-text-fill-color: transparent;
                color: transparent;
            }}

            .event-list {{
                list-style: none;
                padding: 0;
            }}

            .event-item {{
                display: flex;
                align-items: center;
                gap: 24px;
                margin-bottom: 0;
                padding: 7px 20px;
                border-bottom: 1px solid var(--border-light);
                transition: all 0.2s ease;
                border-radius: 6px;
            }}

            .event-item:hover {{
                background-color: var(--light-yellow);
                transform: translateX(3px);
            }}

            .event-title {{
                color: var(--text-dark);
                text-decoration: none;
                font-weight: 400;
                display: block;
                flex: 1 1 auto;
                min-width: 0;
                white-space: nowrap;
                overflow: hidden;
                text-overflow: ellipsis;
                font-size: 1.1em;
            }}

            .event-title:hover {{
                color: var(--primary-yellow);
            }}

            .event-meta {{
                font-size: 0.9em;
                color: var(--text-light);
                flex: 0 0 auto;
                white-space: nowrap;
            }}

            .event-item {{
                flex-wrap: wrap;
                row-gap: 4px;
            }}

            .event-title {{
                white-space: normal;
            }}

            .event-summary {{
                flex: 1 1 100%;
                margin: 0 0 6px;
                font-size: 0.95em;
                line-height: 1.5;
                color: var(--text-light);
            }}

            .summary-note {{
                font-style: italic;
            }}

            .last-updated {{
                color: var(--text-light);
                font-size: 0.9em;
                margin-top: 15px;
                padding: 8px 12px;
                border-radius: 4px;
                display: inline-block;
                background: var(--light-yellow);
                border: 1px solid var(--primary-yellow);
            }}

            .related-link {{
                margin: 10px 0 0;
                font-size: 0.95em;
            }}

            .related-link a {{
                color: var(--dark-yellow);
                font-weight: 600;
                text-decoration: none;
            }}

            .related-link a:hover {{
                text-decoration: underline;
            }}

            .disclaimer {{
                color: var(--text-light);
                font-size: 0.85em;
                text-align: center;
                margin: 20px 0 0;
            }}

            @media (max-width: 768px) {{
                body {{
                    padding: 10px;
                }}
                .container {{
                    padding: 15px;
                }}
                .header {{
                    padding: 20px;
                }}
                .header h1 {{
                    font-size: 2.2em;
                }}
            }}
        </style>
    </head>
    <body>
        <div class="container">
            <div class="header">
                <h1>
                    <svg class="logo" viewBox="0 0 64 64" aria-hidden="true">
                        <defs>
                            <linearGradient id="radar" x1="0" y1="0" x2="1" y2="1">
                                <stop offset="0" stop-color="#F8C471"/>
                                <stop offset="1" stop-color="#D68910"/>
                            </linearGradient>
                        </defs>
                        <circle cx="32" cy="32" r="28" fill="#FEF9E7" stroke="url(#radar)" stroke-width="4"/>
                        <circle cx="32" cy="32" r="18" fill="none" stroke="url(#radar)" stroke-width="3" opacity="0.7"/>
                        <circle cx="32" cy="32" r="8" fill="none" stroke="url(#radar)" stroke-width="3" opacity="0.5"/>
                        <path d="M32 32 L32 4 A28 28 0 0 1 56.2 18 Z" fill="url(#radar)" opacity="0.45"/>
                        <line x1="32" y1="32" x2="56.2" y2="18" stroke="#D68910" stroke-width="3" stroke-linecap="round"/>
                        <circle cx="44" cy="22" r="4" fill="#C0392B"/>
                        <circle cx="32" cy="32" r="3" fill="#9C640C"/>
                    </svg>
                    <span>This Week in <span class="accent">Cyber</span></span>
                </h1>
                <p class="last-updated">Last updated: {update_time}</p>
                <p class="related-link"><a href="https://historicalcyber.netlify.app/" target="_blank">Significant Cyber Incidents, 2003-2026</a></p>
            </div>
            <ul class="event-list">
                {events_html}
            </ul>
            <p class="disclaimer">Prepared automatically by AI. The code is maintained by Felix Landa (Corporate ERM).</p>
        </div>
    </body>
    </html>
    """

    events_html = ""
    for entry in entries:
        published_time = convert_entry_published_gmt_to_est(entry.published)
        events_html += f"""
            <li class="event-item">
                <a href="{entry.link}" class="event-title" target="_blank">
                    {html.escape(clean_title(entry))}
                </a>
                <div class="event-meta">
                    {published_time}
                </div>
                {summary_html(entry)}
            </li>
        """

    complete_html = html_template.format(
        update_time=datetime.now().strftime("%m-%d %H:%M %Z"),
        events_html=events_html
    )

    # Write the generated HTML to index.html in the output directory
    with open(os.path.join(output_dir, 'index.html'), 'w', encoding='utf-8') as f:
        f.write(complete_html)


# Google News searches. "Cyber" alone misses stories whose headline never says
# "cyber" (e.g. "Microsoft rushes out emergency patch for exploited IIS flaw"),
# so search the incident words too.
GOOGLE_QUERIES = [
    "Cyber", "cyberattack", "ransomware", "data breach", "hackers",
    'zero-day OR "actively exploited"', "vulnerability exploited", "CVE",
]

# Security newsrooms, read directly (their feeds carry every story they publish)
SPECIALIST_FEEDS = {
    "BleepingComputer": "https://www.bleepingcomputer.com/feed/",
    "The Record": "https://therecord.media/feed",
    "SecurityWeek": "https://www.securityweek.com/feed/",
    "The Hacker News": "https://feeds.feedburner.com/TheHackersNews",
    "Help Net Security": "https://www.helpnetsecurity.com/feed/",
    "Krebs on Security": "https://krebsonsecurity.com/feed/",
    "Dark Reading": "https://www.darkreading.com/rss.xml",
    "The Register": "https://www.theregister.com/security/headlines.atom",
    "CyberScoop": "https://cyberscoop.com/feed/",
}

AGENT = "Mozilla/5.0 (compatible; ThisWeekInCyber/1.0)"
NUMBER_OF_DAYS = 7


def _parse(url, tries=3):
    """feedparser.parse with retries: Google News sometimes hands GitHub's
    servers an empty or blocked response."""
    for attempt in range(1, tries + 1):
        feed = feedparser.parse(url, agent=AGENT)
        if feed.entries:
            return feed.entries
        print(f"  {url[:80]}: attempt {attempt} no entries "
              f"(HTTP {feed.get('status')}, error: {feed.get('bozo_exception')})")
        if attempt < tries:
            time.sleep(attempt * 10)
    return []


def _normalise(entry, source_name=None):
    """Give every entry the shape the rest of the code expects:
    a source dict and a 'published' string in GMT."""
    if source_name and not isinstance(entry.get("source"), dict):
        entry["source"] = {"title": source_name}
    entry["published"] = time.strftime("%a, %d %b %Y %H:%M:%S GMT", entry.published_parsed)
    return entry


def _title_key(entry) -> str:
    return re.sub(r"[^a-z0-9]+", " ", clean_title(entry).lower()).strip()


def get_recent_entries() -> List[Dict]:
    """This week's security headlines from Google News and security newsrooms,
    exact duplicates removed, newest first. Choosing what matters is curate.py's job."""
    cutoff = datetime.utcnow() - timedelta(days=NUMBER_OF_DAYS)
    entries = []
    for q in GOOGLE_QUERIES:
        url = ("https://news.google.com/rss/search?q="
               f"{urllib.parse.quote(q + f' when:{NUMBER_OF_DAYS}d')}&hl=en-US&gl=US&ceid=US:en")
        found = _parse(url)
        print(f"Google News '{q}': {len(found)}")
        entries += found
        time.sleep(2)  # back-to-back searches get rate-limited (HTTP 429)
    for name, url in SPECIALIST_FEEDS.items():
        found = _parse(url, tries=2)
        print(f"{name}: {len(found)}")
        entries += [_normalise(e, name) for e in found if e.get("published_parsed")]

    seen, recent = set(), []
    for entry in entries:
        if not entry.get("published_parsed"):
            continue
        if datetime(*entry.published_parsed[:6]) < cutoff:
            continue
        _normalise(entry)
        key = _title_key(entry)
        if key in seen or entry.link in seen:
            continue
        seen.update((key, entry.link))
        recent.append(entry)

    recent.sort(key=lambda e: e.published_parsed, reverse=True)
    print(f"{len(recent)} distinct headlines from the past {NUMBER_OF_DAYS} days.")
    return recent


def main():
    entries = get_recent_entries()
    if not entries:
        # Keep the last good page rather than publishing an empty one
        sys.exit("No entries found; leaving the existing page unchanged.")

    from curate import select_top  # imported here: curate.py imports from this module
    entries = select_top(entries)
    generate_html_page(entries)
    save_entries(entries)


# The night run on the ROG commits this file; the 4 AM email job sends exactly what it holds.
CURATED_FILE = "curated_entries.json"


def save_entries(entries: List[Dict], path: str = CURATED_FILE):
    """Save the curated list so send_email.py emails exactly what the site shows."""
    fields = ("title", "link", "published", "published_parsed", "source", "ai_summary")
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"built": datetime.now(pytz.utc).isoformat(timespec="seconds"),
                   "entries": [{k: entry.get(k) for k in fields} for entry in entries]},
                  f, indent=1)


def load_entries(path: str = CURATED_FILE):
    """(entries, built) where built is the UTC time the list was made."""
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    built = datetime.fromisoformat(data["built"])
    return [feedparser.FeedParserDict(e) for e in data["entries"]], built


if __name__ == "__main__":
    main()
