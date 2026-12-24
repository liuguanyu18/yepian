#!/usr/bin/env bash
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
# shellcheck source=common.sh
source "$SCRIPT_DIR/common.sh"
load_config
[[ "${EUID:-$(id -u)}" -eq 0 ]] || fail "run configure.sh with sudo"

GATEWAY="$(docker_gateway)"
ORIGIN="$(public_origin)"
VENV="$INSTALL_ROOT/Linux_Task_API/.venv"
[[ -x "$VENV/bin/python" ]] || fail "API virtual environment is missing; run install.sh"

umask 077
cat > "$INSTALL_ROOT/THNL/config/.env" <<EOF
OPENAI_BASE_URL=$MODEL_BASE_URL
OPENAI_API_KEY=$MODEL_API_KEY
EOF

GATEWAY="$GATEWAY" FORWARD_PORT="$DOCKER_FORWARD_PORT" MODEL_NAME="$MODEL_NAME" CONFIG_PATH="$INSTALL_ROOT/THNL/config/config.yaml" "$VENV/bin/python" - <<'PY'
import os
from pathlib import Path
import yaml
p = Path(os.environ["CONFIG_PATH"])
data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
data["windows_base_url"] = f'http://{os.environ["GATEWAY"]}:{os.environ["FORWARD_PORT"]}'
active = data.setdefault("model", {})
active["model"] = os.environ["MODEL_NAME"]
active["provider"] = "openai"
active["api"] = "openai-completions"
active["api_key_env"] = "OPENAI_API_KEY"
active["base_url_env"] = "OPENAI_BASE_URL"
active["vendor"] = "自定义"
default = dict(active)
default["api_key_env"] = "THNL_DEFAULT_MODEL_API_KEY"
default["base_url_env"] = "THNL_DEFAULT_MODEL_BASE_URL"
data["model_default"] = default
p.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")
PY

cat > "$INSTALL_ROOT/Linux_Task_API/.env" <<EOF
THNL_API_HOST=127.0.0.1
THNL_API_PORT=$THNL_API_PORT
THNL_DATA_ROOT=$INSTALL_ROOT/Linux_Task_API/data
THNL_ENV_FILE=$INSTALL_ROOT/THNL/config/.env
THNL_CONFIG_FILE=$INSTALL_ROOT/THNL/config/config.yaml
THNL_IMAGE=$THNL_IMAGE
THNL_EVALUATOR_HEALTH_URL=http://127.0.0.1:$LINUX_TUNNEL_PORT
THNL_EVALUATOR_CONTRACT_FORMAT=$THNL_EVALUATOR_CONTRACT_FORMAT
THNL_EVALUATOR_CONTRACT_VERSION=$THNL_EVALUATOR_CONTRACT_VERSION
THNL_EVALUATOR_CONTRACT_SHA256=$THNL_EVALUATOR_CONTRACT_SHA256
THNL_MAX_CONCURRENT_TASKS=${THNL_MAX_CONCURRENT_TASKS:-1}
THNL_CORS_ORIGINS=$ORIGIN
THNL_DOCKER_TIMEOUT_SECONDS=10
THNL_FILE_PREVIEW_MAX_BYTES=524288
THNL_CSV_PREVIEW_MAX_ROWS=500
THNL_KNOWLEDGE_API_URL=
THNL_KNOWLEDGE_API_KEY=
THNL_KNOWLEDGE_TIMEOUT_SECONDS=10
THNL_KNOWLEDGE_DATA_ROOT=$INSTALL_ROOT/Linux_Task_API/data/_knowledge
THNL_KNOWLEDGE_ADMIN_TOKEN=$KNOWLEDGE_ADMIN_TOKEN
EOF
chmod 600 "$INSTALL_ROOT/THNL/config/.env" "$INSTALL_ROOT/Linux_Task_API/.env"

sed -e "s|@INSTALL_ROOT@|$INSTALL_ROOT|g" -e "s|@SERVICE_USER@|$THNL_SERVICE_USER|g" -e "s|@API_PORT@|$THNL_API_PORT|g" "$INSTALL_ROOT/deploy/linux/templates/thnl-api.service.in" > /etc/systemd/system/thnl-api.service
sed -e "s|@DOCKER_GATEWAY@|$GATEWAY|g" -e "s|@FORWARD_PORT@|$DOCKER_FORWARD_PORT|g" -e "s|@TUNNEL_PORT@|$LINUX_TUNNEL_PORT|g" "$INSTALL_ROOT/deploy/linux/templates/thnl-evaluator-forward.service.in" > /etc/systemd/system/thnl-evaluator-forward.service
sed -e "s|@PUBLIC_HOST@|$PUBLIC_HOST|g" -e "s|@PUBLIC_PORT@|$PUBLIC_PORT|g" -e "s|@INSTALL_ROOT@|$INSTALL_ROOT|g" -e "s|@API_PORT@|$THNL_API_PORT|g" "$INSTALL_ROOT/deploy/linux/templates/nginx-thnl.conf.in" > /etc/nginx/conf.d/thnl.conf

systemctl daemon-reload
nginx -t
echo "Configuration generated. Docker gateway: $GATEWAY; public origin: $ORIGIN"
