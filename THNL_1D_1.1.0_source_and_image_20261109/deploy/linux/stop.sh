#!/usr/bin/env bash
set -euo pipefail
[[ "${EUID:-$(id -u)}" -eq 0 ]] || { echo "run stop.sh with sudo" >&2; exit 1; }
systemctl stop thnl-api thnl-evaluator-forward
echo "THNL services stopped; Nginx was left running."
