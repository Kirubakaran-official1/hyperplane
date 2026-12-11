#!/usr/bin/env bash
# Put the market data packed on the local computer (deploy/export-market.ps1) into this Lens. On the server (PuTTY):
#   cd ~/hyperplane/lens && bash deploy/import-market.sh ~/market-2026-11-23
# 1 checks the upload arrived whole · 2 pauses the downloader and the engine · 3 loads the list of what is stored, in one transaction
# (Lens users, quants, results and the Fyers keys are never touched — if it cannot load, nothing has changed) · 4 replaces data/market
# with the copy and empties data/blocks (owner 2026-11-29: only the Fyers data moves — the server builds its own backtest blocks) ·
# 5 starts them again and queues one build of every script: the indices first, then the commodities, then the stocks.
# The server then has exactly the local data and downloads none of it again; the nightly update carries on from there.
set -euo pipefail
SRC=$(cd "${1:?Give the folder you uploaded, e.g. ~/market-2026-11-23}" && pwd)
LENS=$(cd "$(dirname "$0")/.." && pwd)
cd "$LENS"
hostp() { if command -v cygpath >/dev/null 2>&1; then cygpath -w "$1"; else echo "$1"; fi; }    # a trial run in Git Bash on Windows

echo "1/5 Checking the upload arrived whole..."
for f in market.tar catalogue.sql; do
  [ -f "$SRC/$f" ] && [ -f "$SRC/$f.sha256" ] || { echo "   $f (or its .sha256) is missing in $SRC"; exit 1; }
  want=$(cut -d' ' -f1 < "$SRC/$f.sha256"); got=$(sha256sum "$SRC/$f" | cut -d' ' -f1)
  [ "$want" = "$got" ] || { echo "   $f is damaged or incomplete - upload it again"; exit 1; }
done
echo "   OK"
have=$(docker compose exec -T lens-db psql -U lens -d lens -tAc "SELECT count(*) FROM fyers_manifest WHERE status = 'done'" 2>/dev/null || echo 0)
echo "   This Lens has $(echo "$have" | tr -d '[:space:]') downloaded pieces now - they are replaced by the copy."
if [ "${2:-}" != "--yes" ]; then
  read -r -p "   Type yes to go on: " ok
  [ "$ok" = "yes" ] || { echo "Stopped - nothing changed."; exit 1; }
fi

echo "2/5 Pausing the downloader and the engine..."
docker compose stop lens-worker lens-engine >/dev/null
trap 'docker compose start lens-worker lens-engine >/dev/null' EXIT

echo "3/5 Loading the list of what is stored..."
docker compose exec -T lens-db psql -U lens -d lens -q -1 -v ON_ERROR_STOP=1 < "$SRC/catalogue.sql" >/dev/null \
  || { echo "   The list did not load (is this server's Lens up to date? run deploy/deploy.sh first) - nothing has changed."; exit 1; }

echo "4/5 Unpacking the Fyers data (replaces data/market; the backtest blocks are built here afterwards)..."
MSYS_NO_PATHCONV=1 docker run --rm -v "$(hostp "$LENS/data"):/d" -v "$(hostp "$SRC"):/i:ro" alpine sh -c \
  'mkdir -p /d/market /d/blocks && find /d/market /d/blocks -mindepth 1 -delete && tar -xf /i/market.tar -C /d'

echo "5/5 Starting the downloader and the engine..."
trap - EXIT
docker compose exec -T lens-db psql -U lens -d lens -q -v ON_ERROR_STOP=1 -c "DELETE FROM bt_runs WHERE kind = 'blocks' AND status IN ('queued', 'running'); \
  INSERT INTO bt_runs (kind, name, strategy, by_admin) SELECT 'blocks', 'Build data blocks', jsonb_build_object('width', 25, 'indices', \
  jsonb_agg(idx ORDER BY CASE WHEN idx IN ('NIFTY', 'BANKNIFTY', 'SENSEX') THEN 0 WHEN idx IN (SELECT symbol FROM lens_scripts WHERE grp = 'commodity') \
  THEN 1 ELSE 2 END, idx)), 'after the import' FROM (SELECT DISTINCT idx FROM fyers_manifest WHERE status = 'done') s"
docker compose start lens-worker lens-engine >/dev/null
echo "   The backtest blocks are being built here (indices first) - each script can be backtested once its own build is done."
docker compose exec -T lens-db psql -U lens -d lens -c "SELECT idx AS index, kind AS what, count(*) AS pieces, sum(rows) AS candles, \
  min(range_from) AS first, max(range_to) AS last FROM fyers_manifest WHERE status = 'done' GROUP BY 1, 2 ORDER BY 1, 2"
echo "Done. See it in Hyperplane: Admin -> Lens admin -> Fyers Data Lab -> Market data."
