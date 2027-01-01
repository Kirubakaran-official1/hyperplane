#!/usr/bin/env bash
# The first move of Lens to the server (2026-12-11): the laptop's whole Lens (deploy/export-all.ps1) into this one.
#   cd ~/hyperplane && bash lens/deploy/import-all.sh ~/lens-2026-12-11
# Needs lens/.env with the SAME LENS_SECRET as the laptop (the broker accounts and the Fyers / Dhan keys are sealed with it).
# 1 checks the upload · 2 stops Lens (Hyperplane keeps running) · 3 restores the database · 4 makes it safe for the server: every deployment
# STOPPED (nothing trades until you deploy here), the laptop's broker sessions dropped, data jobs cancelled · 5 replaces data/market, empties
# data/blocks · 6 starts Lens and queues the backtest day files (indices first, then commodities, then stocks).
set -euo pipefail
SRC=$(cd "${1:?Give the uploaded folder, e.g. ~/lens-2026-12-11}" && pwd)
cd "$(dirname "$0")/.."
grep -q '^LENS_SECRET=' .env || { echo "lens/.env has no LENS_SECRET — copy the laptop's line into it first"; exit 1; }
echo "1/6 Checking the upload..."
for f in lens.dump market.tar; do
  [ -f "$SRC/$f" ] && [ -f "$SRC/$f.sha256" ] || { echo "   $f (or its .sha256) is missing"; exit 1; }
  [ "$(cut -d' ' -f1 < "$SRC/$f.sha256")" = "$(sha256sum "$SRC/$f" | cut -d' ' -f1)" ] || { echo "   $f is damaged — upload it again"; exit 1; }
done
echo "   OK"
read -r -p "   This REPLACES this server's Lens data with the laptop's. Type yes to go on: " ok
[ "$ok" = "yes" ] || { echo "Stopped — nothing changed."; exit 1; }
echo "2/6 Stopping Lens (not its database; Hyperplane is not touched)..."
docker compose up -d lens-db >/dev/null
docker compose stop lens-api lens-web lens-worker lens-engine lens-live lens-delta lens-backup >/dev/null || true
echo "3/6 Restoring the database..."
docker compose cp "$SRC/lens.dump" lens-db:/tmp/lens.dump
docker compose exec -T lens-db pg_restore -U lens -d lens --clean --if-exists --no-owner /tmp/lens.dump || echo "   (pg_restore printed warnings — usually objects that did not exist yet; the checks below tell)"
echo "4/6 Making it safe for the server..."
docker compose exec -T lens-db psql -U lens -d lens -v ON_ERROR_STOP=1 -q -c "
  UPDATE live_deployments SET status = 'stopped', stopped_at = now(), note = 'moved from the laptop — deploy again here' WHERE status <> 'stopped';
  UPDATE live_accounts SET sealed = sealed - 'session', status = 'saved', public = public - 'base' - 'note';
  UPDATE fyers_jobs SET status = 'cancelled', message = 'moved from the laptop' WHERE status IN ('queued', 'running', 'waiting', 'paused');
  UPDATE bt_runs SET status = 'cancelled', message = 'moved from the laptop' WHERE status IN ('queued', 'running');
  DELETE FROM lens_sso;"
echo "5/6 Unpacking the market files..."
docker run --rm -v "$PWD/data:/d" -v "$SRC:/i:ro" alpine sh -c 'mkdir -p /d/market /d/blocks /d/live && find /d/market /d/blocks -mindepth 1 -delete && tar -xf /i/market.tar -C /d'
echo "6/6 Starting Lens and queueing the backtest day files..."
docker compose up -d >/dev/null
sleep 10
docker compose exec -T lens-db psql -U lens -d lens -q -v ON_ERROR_STOP=1 -c "INSERT INTO bt_runs (kind, name, strategy, by_admin) SELECT 'blocks', 'Build data blocks', \
  jsonb_build_object('width', 25, 'indices', jsonb_agg(idx ORDER BY CASE WHEN idx IN ('NIFTY', 'BANKNIFTY', 'SENSEX') THEN 0 WHEN idx IN (SELECT symbol FROM lens_scripts \
  WHERE grp = 'commodity') THEN 1 ELSE 2 END, idx)), 'after the move' FROM (SELECT DISTINCT idx FROM fyers_manifest WHERE status = 'done') s"
docker compose exec -T lens-db psql -U lens -d lens -c "SELECT (SELECT count(*) FROM lens_users) AS people, (SELECT count(*) FROM lens_quants) AS quants, \
  (SELECT count(*) FROM bt_runs) AS runs, (SELECT count(*) FROM live_accounts) AS broker_accounts, (SELECT count(*) FROM fyers_manifest WHERE status = 'done') AS data_pieces"
docker compose ps
echo "Done. Next: Hyperplane ⚙ Admin → Lens admin → Open Lens; Fyers: Connect once; Brokers → Connect + Test order."
