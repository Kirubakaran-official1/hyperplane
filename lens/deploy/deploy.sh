#!/usr/bin/env bash
# Update Hyperplane LENS on the server (2026-12-11: "if Hyperplane stops, Lens must not be affected … my live must not stop").
#   bash lens/deploy/deploy.sh          the Lens pages, API, worker, engine, database, backups — NOT the live service in market hours
#   bash lens/deploy/deploy.sh --live   also the live service (asks first in market hours; outside them it just restarts — a minute's gap)
# The live service (live trading, feeds, stops) is restarted only outside the sessions (NSE 09:00 – 15:35, MCX to 23:55 when MCX is
# traded) unless --live is given; after a restart it rebuilds everything from today's files and the broker's order book.
set -euo pipefail
cd "$(dirname "$0")/.."
[ -f .env ] || { echo "Lens is not set up here (bash lens/deploy/setup.sh)"; exit 1; }
LIVE=0; [ "${1:-}" = "--live" ] && LIVE=1
NOW=$(TZ=Asia/Kolkata date +%H%M); DOW=$(TZ=Asia/Kolkata date +%u)
INSESSION=0
if [ "$DOW" -le 5 ] && [ "$NOW" -ge 0900 ] && [ "$NOW" -lt 2359 ]; then INSESSION=1; fi
echo "▶ Building Lens…"
docker compose build lens-api lens-web
echo "▶ Restarting Lens except the live service…"
docker compose up -d --no-deps lens-db lens-api lens-web lens-worker lens-engine lens-backup
if [ "$INSESSION" = 1 ] && [ "$LIVE" = 0 ]; then
  echo "⏸ Market hours: the live service keeps running on its current version. Run 'bash lens/deploy/deploy.sh --live' after the close."
elif [ "$INSESSION" = 1 ]; then
  read -r -p "Restart the LIVE service now, in market hours? Type LIVE to confirm: " a
  [ "$a" = "LIVE" ] && docker compose up -d --no-deps lens-live || echo "Not restarted."
else
  docker compose up -d --no-deps lens-live
fi
# 2026-12-12 (the server's 96 GB filled up): old images and the build cache trimmed after every update — the cache is capped (the next
# build stays quick), old images (the replaced versions) go; no data, volume or running container is touched
docker image prune -f >/dev/null || true
docker builder prune -f --reserved-space "${LENS_BUILD_CACHE:-3gb}" >/dev/null 2>&1 || docker builder prune -f --keep-storage "${LENS_BUILD_CACHE:-3gb}" >/dev/null 2>&1 || true
echo "▶ Disk: $(df -h / | awk 'NR==2 {print $4 " free of " $2 " (" $5 " used)"}')"
docker compose ps
