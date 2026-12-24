#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
IMAGE="${THNL_IMAGE:-thnl:1.5-p0}"
INPUT_FILE="${1:-input_example.md}"
WORKSPACE="${2:-$ROOT/workspace/manual_$(date +%Y%m%d_%H%M%S)}"
ENV_FILE="$ROOT/config/.env"
CONFIG_FILE="$ROOT/config/config.yaml"
EXAMPLES_DIR="$ROOT/examples"

for p in "$ENV_FILE" "$CONFIG_FILE" "$EXAMPLES_DIR/$INPUT_FILE"; do
  [[ -e "$p" ]] || { echo "Missing required path: $p" >&2; exit 2; }
done
mkdir -p "$WORKSPACE"

docker run --rm \
  --env-file "$ENV_FILE" \
  -v "$ENV_FILE:/app/subsystems/thnl/.env:ro" \
  -v "$CONFIG_FILE:/app/subsystems/thnl/config.yaml:ro" \
  -v "$EXAMPLES_DIR:/input:ro" \
  -v "$WORKSPACE:/app/subsystems/thnl/workspace" \
  "$IMAGE" \
  --input-file "/input/$INPUT_FILE" \
  --workspace /app/subsystems/thnl/workspace
