#!/usr/bin/env bash
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
# shellcheck source=common.sh
source "$SCRIPT_DIR/common.sh"
load_config

[[ -f "$PACKAGE_ROOT/PACKAGE_CHECKSUMS_SHA256.txt" ]] || fail "checksum manifest is missing"
(cd "$PACKAGE_ROOT" && sha256sum -c PACKAGE_CHECKSUMS_SHA256.txt) || fail "package checksum verification failed"

[[ "$(uname -m)" == "x86_64" ]] || fail "only x86_64 is supported"
[[ -r /etc/os-release ]] || fail "cannot identify Linux distribution"
# shellcheck disable=SC1091
source /etc/os-release
[[ "$ID" == "ubuntu" ]] || fail "supported distribution: Ubuntu Server 22.04/24.04 LTS"
[[ "$VERSION_ID" == "22.04" || "$VERSION_ID" == "24.04" ]] || fail "unsupported Ubuntu version: $VERSION_ID"

for path in \
  "$PACKAGE_ROOT/THNL/image/thnl_bo_1.5_contract_fixed_p0.tar" \
  "$PACKAGE_ROOT/THNL/config/config.yaml" \
  "$PACKAGE_ROOT/Linux_Task_API/requirements.txt" \
  "$PACKAGE_ROOT/WebUI/dist/index.html"; do
  [[ -f "$path" ]] || fail "required package file missing: $path"
done

for command in python3 curl docker nginx socat; do
  command -v "$command" >/dev/null 2>&1 || echo "INFO: $command is not installed yet; install.sh will install it."
done
echo "Linux preflight passed: Ubuntu $VERSION_ID x86_64"
echo "Install root: $INSTALL_ROOT"
echo "Public origin: $(public_origin)"
