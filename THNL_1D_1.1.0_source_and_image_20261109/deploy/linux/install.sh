#!/usr/bin/env bash
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
# shellcheck source=common.sh
source "$SCRIPT_DIR/common.sh"
load_config
[[ "${EUID:-$(id -u)}" -eq 0 ]] || fail "run install.sh with sudo"
"$SCRIPT_DIR/check.sh" "$CONFIG_FILE"

apt-get update
DEBIAN_FRONTEND=noninteractive apt-get install -y python3 python3-venv python3-pip nginx socat curl ca-certificates openssh-client
if ! command -v docker >/dev/null 2>&1; then
  DEBIAN_FRONTEND=noninteractive apt-get install -y docker.io
fi
systemctl enable --now docker

if ! id "$THNL_SERVICE_USER" >/dev/null 2>&1; then
  useradd --system --create-home --shell /usr/sbin/nologin "$THNL_SERVICE_USER"
fi
usermod -aG docker "$THNL_SERVICE_USER"

mkdir -p "$INSTALL_ROOT"
if [[ "$PACKAGE_ROOT" != "$INSTALL_ROOT" ]]; then cp -a "$PACKAGE_ROOT/." "$INSTALL_ROOT/"; fi
mkdir -p "$INSTALL_ROOT/deploy/config"
cp "$CONFIG_FILE" "$INSTALL_ROOT/deploy/config/deployment.env"
chmod 600 "$INSTALL_ROOT/deploy/config/deployment.env"

python3 -m venv "$INSTALL_ROOT/Linux_Task_API/.venv"
"$INSTALL_ROOT/Linux_Task_API/.venv/bin/python" -m pip install --upgrade pip
"$INSTALL_ROOT/Linux_Task_API/.venv/bin/python" -m pip install -r "$INSTALL_ROOT/Linux_Task_API/requirements.txt"

docker load -i "$INSTALL_ROOT/THNL/image/thnl_bo_1.5_contract_fixed_p0.tar"
docker image inspect "$THNL_IMAGE" >/dev/null

"$INSTALL_ROOT/deploy/linux/configure.sh" "$INSTALL_ROOT/deploy/config/deployment.env"
mkdir -p "$INSTALL_ROOT/Linux_Task_API/data"
chown -R "$THNL_SERVICE_USER:$THNL_SERVICE_USER" "$INSTALL_ROOT/Linux_Task_API/data"
chown "$THNL_SERVICE_USER:$THNL_SERVICE_USER" "$INSTALL_ROOT/Linux_Task_API/.env" "$INSTALL_ROOT/THNL/config/.env"
systemctl enable thnl-api thnl-evaluator-forward nginx
echo "Linux installation complete. Start the Windows Evaluator tunnel, then run deploy/linux/start.sh."
