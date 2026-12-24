#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"
if [[ -f .env ]]; then
  set -a
  # shellcheck disable=SC1091
  source .env
  set +a
fi
exec python -m uvicorn app.main:app --host "${THNL_API_HOST:-0.0.0.0}" --port "${THNL_API_PORT:-8090}" --workers 1
