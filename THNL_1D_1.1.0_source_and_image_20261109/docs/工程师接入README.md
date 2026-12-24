# THNL 平台独立部署与工程接入手册

本文用于在部署者自己的全新 Linux 服务器和 Windows 计算机上独立安装 THNL，不依赖交付方的服务器、账户、IP、目录或开发环境。

## 1. 支持边界

第一版正式支持：

- Linux：Ubuntu Server 22.04/24.04 LTS，x86_64，systemd；
- Windows：Windows 10/11 或 Windows Server，x86_64；
- 部署方式：联网安装 Python 和 Ubuntu 软件依赖；
- Linux 能访问模型 API；
- Windows 能主动 SSH 连接 Linux；
- 浏览器能访问 Linux 的 Web 端口；
- Docker Engine 使用默认 bridge 网络，或可通过 `docker network inspect bridge` 获取网关。

未经验证：其他 Linux 发行版、ARM、完全离线安装、Kubernetes、多节点 API、多 worker。若目标环境无互联网，需要另行制作 Python wheelhouse 和 Ubuntu 离线软件源。

## 2. 架构与端口

```text
浏览器 ──HTTP/HTTPS──> Linux Nginx/WebUI
                         └─> Linux_Task_API
                               └─> THNL Docker
                                     └─> Docker网关转发端口
                                           └─> Linux回环SSH隧道
                                                 └─> Windows Evaluator
                                                       └─> 1D_Design.exe
```

默认端口可在 `deploy/config/deployment.env` 修改：

| 服务 | 默认端口 | 监听范围 |
| --- | ---: | --- |
| Linux SSH | 22 | 由目标服务器决定 |
| WebUI/Nginx | 80 | 对授权用户网络开放 |
| Task API | 8090 | 仅 Linux 回环，由 Nginx 代理 |
| Windows Evaluator | 8080 | 仅 Windows 回环 |
| Linux SSH 反向隧道 | 18080 | 仅 Linux 回环 |
| Docker 转发入口 | 18081 | 仅 Docker 网桥网关 |

Windows 与 Linux 不必在同一局域网，但 Windows 必须能连接 Linux SSH。Evaluator 没有通用鉴权，禁止直接暴露到公网。

## 3. 交付包内容

```text
THNL_Platform_<VERSION>/
├── README.md
├── DELIVERY.md
├── VERSION.md
├── PACKAGE_CHECKSUMS_SHA256.txt
├── deploy/
│   ├── config/deployment.example.env
│   ├── linux/
│   └── windows/
├── docs/
├── Linux_Task_API/
├── THNL/
│   └── image/thnl_bo_1.5_contract_fixed.tar
├── WebUI/
│   └── dist/
├── Windows_Evaluator/
│   ├── release/1D_Design.exe
│   └── service/
└── Phase2/                     # 本地扩展，自 2026-12-21 起纳入交付清单
    ├── service/                # FastAPI 二阶段分析服务（Windows :8081）
    └── tools/                  # OneDesign/BladeShape/ChainIO/S2/S1/STAN5/CoolingThermal/PlotResults/MAP
```

包中不含真实模型密钥、任务数据、日志、虚拟环境或 `node_modules`。WebUI 已预构建，生产部署不需要 Node.js。Phase2 的依赖安装与 :8081 端口隧道未被 `deploy/` 脚本覆盖，需按部署手册 Phase2 章节手动启动；MAP 支路另需独立交付的 v1/v2 叶型库。

## 4. 准备统一部署参数

在 Linux 解压目录执行：

```bash
cp deploy/config/deployment.example.env deploy/config/deployment.env
chmod 600 deploy/config/deployment.env
```

填写部署者自己的参数：

```env
INSTALL_ROOT=/opt/thnl/1D_THNL_API
THNL_SERVICE_USER=thnl

LINUX_HOST=<Linux可被Windows访问的IP或域名>
LINUX_SSH_PORT=22
LINUX_SSH_USER=<已有的Linux SSH账户>

PUBLIC_SCHEME=http
PUBLIC_HOST=<浏览器访问Linux时使用的IP或域名>
PUBLIC_PORT=80

WINDOWS_EVALUATOR_PORT=8080
LINUX_TUNNEL_PORT=18080
DOCKER_FORWARD_PORT=18081
DOCKER_GATEWAY=auto

THNL_API_PORT=8090
THNL_IMAGE=thnl:1.5-p0
THNL_EVALUATOR_CONTRACT_FORMAT=1d_design_input
THNL_EVALUATOR_CONTRACT_VERSION=1
THNL_EVALUATOR_CONTRACT_SHA256=560720d8034b3ea25bd2e4308e89d5e824bde6c8830cddfb3e796675644d4b79
THNL_MAX_CONCURRENT_TASKS=1

MODEL_BASE_URL=https://<兼容OpenAI的模型服务>/v1
MODEL_API_KEY=<真实模型密钥>
MODEL_NAME=<真实模型名称>
KNOWLEDGE_ADMIN_TOKEN=<随机高强度令牌>
```

`DOCKER_GATEWAY=auto` 会自动读取 Docker 默认 bridge 网关。只有目标环境明确使用自定义网关时才填写具体地址。

Windows 端也复制一份配置文件，但 Windows 脚本只读取 Linux SSH 和 Evaluator 端口字段，因此不需要把模型 API Key 复制到 Windows。

## 5. Linux 预检查和安装

把 ZIP 上传到部署者自己的 Ubuntu 服务器，校验外部 SHA-256 后解压。进入解压根目录：

```bash
chmod +x deploy/linux/*.sh
./deploy/linux/check.sh ./deploy/config/deployment.env
sudo ./deploy/linux/install.sh ./deploy/config/deployment.env
```

安装脚本会：

1. 检查 Ubuntu 版本、x86_64 和关键交付文件；
2. 安装 Python venv、Nginx、socat、curl，必要时安装 Docker；
3. 创建服务账户和安装目录；
4. 安装 Task API Python 依赖；
5. 加载固定版 Docker 镜像并统一为配置中的镜像标签；
6. 写入模型、THNL 和 Task API 配置；
7. 自动发现 Docker 网桥网关；
8. 生成 systemd 与 Nginx 配置；
9. 注册服务，但等待 Windows 隧道就绪后再启动。

镜像包已知信息：

```text
文件：THNL/image/thnl_bo_1.5_contract_fixed.tar
包内标签：thnl:1.5-p0
SHA-256：0C2037EA52FDC07155C645DE4097357ED5277E049F52CDC9F8F3A9054FE75201
```

安装脚本会验证包内 `thnl:1.5-p0` 与 `THNL_IMAGE` 配置值一致。

## 6. Windows 预检查、安装和隧道

把同一个 ZIP 解压到 Windows 任意无空格目录，例如：

```text
D:\THNL\THNL_Platform
```

复制配置：

```powershell
Copy-Item .\deploy\config\deployment.example.env .\deploy\config\deployment.env
```

填写以下字段即可，模型密钥可以保持占位符：

```env
LINUX_HOST=<目标Linux地址>
LINUX_SSH_PORT=<目标SSH端口>
LINUX_SSH_USER=<目标SSH账户>
WINDOWS_EVALUATOR_PORT=8080
LINUX_TUNNEL_PORT=18080
```

先准备 Windows 到 Linux 的 SSH 密钥：

```powershell
ssh-keygen -t ed25519
Get-Content $env:USERPROFILE\.ssh\id_ed25519.pub |
  ssh -p <LINUX_SSH_PORT> <LINUX_SSH_USER>@<LINUX_HOST> `
  "umask 077; mkdir -p ~/.ssh; cat >> ~/.ssh/authorized_keys"
ssh -o BatchMode=yes -p <LINUX_SSH_PORT> <LINUX_SSH_USER>@<LINUX_HOST> "echo ssh-ok"
```

再运行：

```powershell
Set-ExecutionPolicy -Scope Process Bypass
.\deploy\windows\check.ps1 -ConfigFile .\deploy\config\deployment.env
.\deploy\windows\install.ps1 -ConfigFile .\deploy\config\deployment.env
.\deploy\windows\start.ps1 -ConfigFile .\deploy\config\deployment.env
.\deploy\windows\verify.ps1 -ConfigFile .\deploy\config\deployment.env
```

Windows 安装脚本会创建项目私有 `.venv` 并安装依赖，不使用交付方的 Conda 环境。后台脚本会启动仅监听 `127.0.0.1` 的 Evaluator，并自动维持 SSH 反向隧道。

如 `verify.ps1` 报告 EXE 缺失或启动失败，检查：

```text
Windows_Evaluator/release/1D_Design.exe
Windows_Evaluator/service/config.json
Windows_Evaluator/service/default_input.json
```

交付包包含 Qt DLL 和插件，但仍应在目标 Windows 上完成真实计算验收；操作系统运行库、终端安全策略或许可证均可能影响 EXE。

## 7. 启动 Linux 服务并验收

Windows `verify.ps1` 通过后，在 Linux 执行：

```bash
sudo ./deploy/linux/start.sh ./deploy/config/deployment.env
./deploy/linux/verify.sh ./deploy/config/deployment.env
```

验证脚本依次检查：

- THNL 镜像；
- Linux 回环隧道；
- 临时 Docker 容器通过网桥转发访问 Evaluator；
- Task API 综合健康状态；
- Nginx/WebUI 同源 API。

浏览器打开配置中的公共地址，例如：

```text
http://<PUBLIC_HOST>:<PUBLIC_PORT>
```

在左下角“服务设置”中将任务 API 地址设置为同一个公共 Origin。生产跨网使用应配置组织现有 HTTPS 证书、认证、访问控制与限流。

## 8. 真实任务验收

健康检查通过后必须执行真实任务，才能认定独立部署成功：

```bash
ORIGIN="http://<PUBLIC_HOST>:<PUBLIC_PORT>"
curl -fsS -X POST "$ORIGIN/api/v1/tasks" \
  -H 'Content-Type: application/json' \
  -d '{
    "input_text": "指定的固定值：\n设计对象：高压涡轮\n涡轮级数：1级\n涡轮膨胀比：1.8\n进口总压：1080 kPa\n进口总温：1913.64 K\n进口流量：1080.28 kg/s\n\n待智能推荐的参数：\n反力度（0.30-0.55）\n\n判定条件：\n导叶、动叶高度H不低于10 mm"
  }'
```

保存返回的 `run_id`，每约 2 秒查询：

```bash
curl -fsS "$ORIGIN/api/v1/tasks/<RUN_ID>/progress"
```

最终必须满足：

- `status=completed`；
- `result_ready=true`；
- `/result` 返回真实评估结果；
- Windows Evaluator 产生计算任务；
- WebUI 能展示过程和最终结果。

验收报告应记录版本、系统版本、镜像 ID、健康检查、`run_id`、评估数和可行结果数，不记录模型密钥。

## 9. 服务操作

Linux：

```bash
sudo ./deploy/linux/start.sh ./deploy/config/deployment.env
sudo ./deploy/linux/stop.sh
sudo systemctl status thnl-api thnl-evaluator-forward nginx
sudo journalctl -u thnl-api -n 200 --no-pager
```

Windows：

```powershell
.\deploy\windows\start.ps1 -ConfigFile .\deploy\config\deployment.env
.\deploy\windows\stop.ps1
.\deploy\windows\verify.ps1 -ConfigFile .\deploy\config\deployment.env
```

## 10. 业务 API 接入

最小闭环：

```text
POST /api/v1/tasks
GET  /api/v1/tasks/{run_id}/progress
GET  /api/v1/tasks/{run_id}/result
```

根据 `/progress.resource_versions` 按需读取：

| 版本变化 | 资源接口 |
| --- | --- |
| `task` | `/task-spec` |
| `proposals` | `/proposals` |
| `evaluations` | `/candidate-points`、`/evaluations` |
| `belief` | `/belief` |
| `result` | `/result` |

完整契约：

```text
<PUBLIC_ORIGIN>/docs
<PUBLIC_ORIGIN>/openapi.json
```

评估字段：

- `message != calculated`：计算未正常完成；
- `message == calculated && passed == false`：计算完成但未通过约束；
- `passed == true`：可行结果。

## 11. 常见问题

### Linux 无法访问隧道

先在 Windows 执行 `verify.ps1`，再在 Linux 检查：

```bash
curl -v http://127.0.0.1:<LINUX_TUNNEL_PORT>/health
ss -lnt | grep <LINUX_TUNNEL_PORT>
```

### 容器无法访问 Evaluator

```bash
docker network inspect bridge
sudo systemctl status thnl-evaluator-forward
docker run --rm curlimages/curl:latest \
  -fsS http://<DOCKER_GATEWAY>:<DOCKER_FORWARD_PORT>/health
```

### 模型 401/403/404

- 401/403：检查密钥和账户权限；
- 404：检查 Base URL 的 `/v1` 前缀和模型名称；
- 修改 `deployment.env` 后重新运行 `sudo deploy/linux/configure.sh ...` 并重启 API。

### 浏览器 CORS 错误

确认 `PUBLIC_SCHEME`、`PUBLIC_HOST`、`PUBLIC_PORT` 与浏览器地址栏 Origin 完全一致，然后重新配置并重启。

### HTTP 409

通常已有任务运行且最大并发为 1。先读取 `GET /api/v1/tasks`，不要直接删除运行目录。

## 12. 正式交付验收标准

- [ ] 不访问交付方服务器、账户或目录；
- [ ] Linux 和 Windows 均为新环境；
- [ ] 只修改 `deployment.env`，不修改源代码；
- [ ] Windows EXE 健康检查和真实计算通过；
- [ ] SSH 反向隧道和 Docker 转发通过；
- [ ] 模型、Docker、Task API 和 WebUI 健康检查通过；
- [ ] 浏览器可创建任务并取得真实结果；
- [ ] 密钥未进入仓库、截图或验收报告；
- [ ] 已配置 HTTPS、认证、权限、备份、容量监控和清理策略。

