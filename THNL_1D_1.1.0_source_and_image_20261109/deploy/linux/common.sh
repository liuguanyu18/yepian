#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PACKAGE_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
CONFIG_FILE="${1:-$PACKAGE_ROOT/deploy/config/deployment.env}"

fail() { echo "ERROR: $*" >&2; exit 1; }
require_command() { command -v "$1" >/dev/null 2>&1 || fail "missing command: $1"; }

load_config() {
  [[ -f "$CONFIG_FILE" ]] || fail "configuration not found: $CONFIG_FILE (copy deployment.example.env first)"
  set -a
  # shellcheck disable=SC1090
  source "$CONFIG_FILE"
  set +a
  local names=(INSTALL_ROOT THNL_SERVICE_USER LINUX_HOST LINUX_SSH_PORT LINUX_SSH_USER PUBLIC_SCHEME PUBLIC_HOST PUBLIC_PORT WINDOWS_EVALUATOR_PORT LINUX_TUNNEL_PORT DOCKER_FORWARD_PORT THNL_API_PORT THNL_IMAGE THNL_EVALUATOR_CONTRACT_FORMAT THNL_EVALUATOR_CONTRACT_VERSION THNL_EVALUATOR_CONTRACT_SHA256 MODEL_BASE_URL MODEL_API_KEY MODEL_NAME KNOWLEDGE_ADMIN_TOKEN)
  local name value
  for name in "${names[@]}"; do
    value="${!name:-}"
    [[ -n "$value" && "$value" != *'<'* && "$value" != *'>'* ]] || fail "set $name in $CONFIG_FILE"
  done
  [[ "$PUBLIC_SCHEME" == "http" ]] || fail "automatic Nginx setup supports PUBLIC_SCHEME=http; terminate HTTPS at an approved gateway or configure certificates manually"
}

public_origin() {
  if [[ ("$PUBLIC_SCHEME" == "http" && "$PUBLIC_PORT" == "80") || ("$PUBLIC_SCHEME" == "https" && "$PUBLIC_PORT" == "443") ]]; then
    printf '%s://%s' "$PUBLIC_SCHEME" "$PUBLIC_HOST"
  else
    printf '%s://%s:%s' "$PUBLIC_SCHEME" "$PUBLIC_HOST" "$PUBLIC_PORT"
  fi
}

docker_gateway() {
  if [[ "${DOCKER_GATEWAY:-auto}" != "auto" ]]; then printf '%s' "$DOCKER_GATEWAY"; return; fi
  docker network inspect bridge --format '{{(index .IPAM.Config 0).Gateway}}'
}
