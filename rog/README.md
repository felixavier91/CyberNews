# Night run on the ROG

The list is picked on Felix's ROG with a local model, so it costs nothing.

- **Every night 23:00 US Eastern**: `cyber-news.timer` (user systemd unit) runs `rog/nightly.sh`:
  frees ComfyUI's models, fetches the week's headlines (`main.py`), ranks them with
  Qwen3.8 27B on both cards through Ollama at `127.0.0.1:11437` (`curate.py`, ~10 min),
  then commits and pushes `dist/index.html` and `curated_entries.json` to `main`.
  Netlify publishes the page. A failure pings Felix on Telegram (fail-ping).
- **4 AM US Eastern, every day**: cron-job.org triggers the GitHub workflow, which only
  emails `curated_entries.json`. It refuses a list more than 12 hours old (the ROG
  was off at 23:00) instead of resending yesterday's.

Run by hand: `systemctl --user start cyber-news` (or `rog/nightly.sh`).
Test email to one address: `gh workflow run update-feed.yml -f email_to=someone@example.com`.
