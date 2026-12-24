#!/usr/bin/env bash
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
source "$SCRIPT_DIR/common.sh"
load_config
GATEWAY="$(docker_gateway)"
ORIGIN="$(public_origin)"

docker image inspect "$THNL_IMAGE" >/dev/null
curl -fsS "http://127.0.0.1:$LINUX_TUNNEL_PORT/health" >/dev/null
docker run --rm curlimages/curl:latest -fsS "http://$GATEWAY:$DOCKER_FORWARD_PORT/health" >/dev/null
health="$(curl -fsS "http://127.0.0.1:$THNL_API_PORT/api/v1/health")"
python3 -c 'import json,sys; x=json.load(sys.stdin); assert x["status"]=="ok", x' <<<"$health"
curl -fsS "$ORIGIN/api/v1/health" >/dev/null
echo "Deployment health verification passed: $ORIGIN"
echo "Run the real task in docs/工程师接入README.md to complete acceptance."
