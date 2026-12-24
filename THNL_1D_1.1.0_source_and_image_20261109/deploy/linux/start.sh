#!/usr/bin/env bash
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
source "$SCRIPT_DIR/common.sh"
load_config
[[ "${EUID:-$(id -u)}" -eq 0 ]] || fail "run start.sh with sudo"
systemctl restart thnl-evaluator-forward thnl-api nginx
systemctl --no-pager --full status thnl-evaluator-forward thnl-api nginx
