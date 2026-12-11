#!/usr/bin/env bash
# Night run on the ROG (cyber-news.timer, every night 23:00 US Eastern):
# rank the week's cyber headlines with Qwen3.8 27B on both cards, then push
# the new top-10 list and web page. GitHub emails that list at 4 AM.
# Any failure exits non-zero, so fail-ping sends a Telegram message.
set -euo pipefail
cd "$(dirname "$0")/.."

# Qwen needs nearly all of both cards: wait (up to 30 min) for ComfyUI jobs to finish,
# then unload ComfyUI's models. Nothing is stopped; ComfyUI reloads on its next job.
for i in $(seq 30); do
  busy=0
  for p in 8188 8189; do
    curl -s -m 5 "http://127.0.0.1:$p/queue" | grep -qE '"queue_(running|pending)": \[\{' && busy=1
  done
  [ $busy = 0 ] && break
  echo "ComfyUI is busy; waiting ($i/30)"; sleep 60
done
for p in 8188 8189; do
  curl -s -m 10 -X POST "http://127.0.0.1:$p/free" -H 'Content-Type: application/json' \
    -d '{"unload_models":true,"free_memory":true}' >/dev/null && echo "ComfyUI :$p unloaded" || true
done

git checkout -q main
git pull -q --rebase
.venv/bin/python -u main.py
git add dist/index.html curated_entries.json
if git diff --cached --quiet; then
  echo "No changes to publish."
else
  git commit -q -m "Update This Week in Cyber feed - $(date +'%Y-%m-%d %H:%M:%S')"
  git push -q
  echo "Pushed the new list."
fi
