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
# 2026-12-31: a broker's Live test / Complete test buys and sells for real inside lens-api — never cut one off half way (it ends within minutes)
for i in $(seq 1 60); do
  n=$(docker compose exec -T lens-db psql -U lens -d lens -tAc "SELECT count(*) FROM live_checks WHERE status = 'running' AND updated_at > now() - interval '3 minutes'" 2>/dev/null </dev/null || echo 0)
  [ "${n:-0}" = "0" ] && break
  [ "$i" = 1 ] && echo "⏳ A real broker test is running — the update goes on when it has ended (at most 10 minutes)…"
  sleep 10
done
echo "▶ Restarting Lens except the live service…"
docker compose up -d --no-deps lens-db lens-api lens-web lens-worker lens-engine lens-backup
# 2027-01-01: Delta Exchange's live service never has a close — it is restarted at once unless a real position is held there (then only with --live)
held=$(docker compose exec -T lens-db psql -U lens -d lens -tAc "SELECT count(*) FROM live_deployments d JOIN live_accounts a ON a.id = d.account_id WHERE a.broker = 'delta' AND d.mode = 'live' AND d.status IN ('running', 'paused', 'stopping') AND jsonb_array_length(coalesce(d.held->'legs', '[]'::jsonb)) > 0" 2>/dev/null </dev/null || echo 0)
if [ "${held:-0}" = "0" ] || [ "$LIVE" = 1 ]; then docker compose up -d --no-deps lens-delta; else echo "⏸ Delta Exchange holds a live position: its live service keeps running on its current version. Run 'bash lens/deploy/deploy.sh --live' to restart it."; fi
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
