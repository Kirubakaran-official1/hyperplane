#!/usr/bin/env bash
# Lens people in lens/.env — add / password / key / role / remove / list (see lens/deploy/lens_user.py). Run from anywhere.
set -euo pipefail
exec python3 "$(dirname "$0")/lens_user.py" "$@"
