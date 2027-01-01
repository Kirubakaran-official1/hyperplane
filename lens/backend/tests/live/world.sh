#!/bin/bash
# the whole live service in a made-up world (world.py) — from lens/: bash backend/tests/live/world.sh --n 2000
# its own Postgres in a throwaway container (kept in memory), removed at the end; Lens's own database is never touched
cd "$(dirname "$0")/../../.." || exit 1
export MSYS_NO_PATHCONV=1
PG="lens-world-db-$$"
ROOT="$(pwd -W 2>/dev/null || pwd)"
OUT="${OUT:-$ROOT/backend/tests/live/_out}"
mkdir -p "$OUT"
docker run -d --rm --name "$PG" --cpu-shares 64 --memory ${DBMEM:-600m} --network lens_default --tmpfs /var/lib/postgresql/data -e POSTGRES_USER=world -e POSTGRES_PASSWORD=world -e POSTGRES_DB=world \
  postgres:16-alpine -c fsync=off -c synchronous_commit=off -c full_page_writes=off -c max_connections=600 >/dev/null || exit 1
trap 'docker rm -f "$PG" >/dev/null 2>&1' EXIT
for _ in $(seq 60); do docker exec "$PG" psql -U world -d world -c "select 1" >/dev/null 2>&1 && break; sleep 0.5; done
sleep 1
docker run --rm --name "lens-world-$$" --network "container:$PG" --memory "${MEM:-900m}" --cpus "${CPUS:-4}" --cpu-shares 64 --oom-score-adj 900 \
  -v "$ROOT/backend/tests:/app/tests" -v "${LIVE:-$ROOT/backend/app}:/app/app" -v "$OUT:/out" -e PYTHONDONTWRITEBYTECODE=1 -e OMP_NUM_THREADS=1 -e OPENBLAS_NUM_THREADS=1 -e WORLD_VENDORS="${WORLD_VENDORS:-fyers,dhan}" \
  -e DATABASE_URL="postgresql://world:world@127.0.0.1:5432/world" -e LENS_SECRET=test-only-not-a-real-secret-0123456789abcdef "${IMG:-lens-api}" \
  python -m tests.live.world --par "${PAR:-4}" "$@"
