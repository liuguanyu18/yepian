# THNL 1D 平台部署操作手册

> 适用交付包：`THNL_1D_1.1.0_source_and_image_20261109`
> 平台版本：`1.1.0-independent` ｜ Docker 镜像：`thnl:1.5-p1`（2026-12-24 切换） ｜ 输入契约：`1d_design_input v1`
> 契约 SHA-256：`560720d8034b3ea25bd2e4308e89d5e824bde6c8830cddfb3e796675644d4b79`
> 本手册面向部署/运维工程师，覆盖环境准备、配置修改、服务启动、验收测试与日常运维。所有命令均与交付包内 `deploy/` 脚本实际行为一致。

---

## 0. 部署前必读

### 0.1 系统组成与角色

| 组件 | 运行位置 | 作用 | 默认端口 |
|---|---|---|---|
| WebUI（Nginx 托管 `dist/`） | Linux | 浏览器入口，静态前端 + 反向代理 | 80 |
| Linux_Task_API | Linux | 任务编排、对话、知识库、工具网关（FastAPI） | 8090（仅回环） |
| THNL Docker 容器 | Linux Docker | LLM 任务解析 + 贝叶斯优化循环 | 无（出站调用） |
| Windows_Evaluator | Windows | FastAPI 包装 `1D_Design.exe` 一维求解 | 8080（仅回环） |
| Phase2 分析服务（本地扩展） | Windows | 二阶段气动/传热分析，编排九工具链 | 8081（仅回环） |
| SSH 反向隧道 | Windows→Linux | 把 Windows 8080 映射到 Linux 回环 18080 | 18080（仅回环） |
| socat 转发 | Linux | 把 Docker 网桥网关 18081 转发到回环 18080 | 18081（仅网桥网关） |

### 0.2 生产网络链路

```text
浏览器 ─HTTP→ Linux Nginx:80 (WebUI dist)
                 └─ /api/ 反代→ Task API:8090 (127.0.0.1)
                       └─ Docker SDK→ THNL 容器
                             └─ HTTP→ Docker网桥网关:18081
                                   └─ socat→ Linux回环:18080
                                         └─ SSH反向隧道→ Windows:8080
                                               └─ 1D_Design.exe
```

关键安全约束：
- Task API 与 Evaluator 都**只监听回环地址**，不直接暴露公网。
- Evaluator **无内置鉴权**，禁止直接暴露到公网；跨机一律走 SSH 反向隧道。
- Windows 与 Linux 不必同局域网，但 **Windows 必须能主动 SSH 连接 Linux**。
- 模型密钥只放在 Linux 的 `deployment.env` / `THNL/config/.env`，**不复制到 Windows**。

### 0.3 支持边界（务必确认）

- Linux：Ubuntu Server **22.04 / 24.04 LTS，x86_64，systemd**。
- Windows：Windows 10/11 或 Windows Server，**x86_64**。
- 部署方式：**联网**安装 Python 与 Ubuntu 软件依赖。
- Linux 能访问模型 API；浏览器能访问 Linux Web 端口。
- Docker 使用默认 bridge 网络（或可 `docker network inspect bridge` 取网关）。
- **未验证**：其他发行版、ARM、完全离线、Kubernetes、多节点 API、多 worker。离线需另制 wheelhouse 与离线源。

### 0.4 升级强约束

镜像、`Linux_Task_API/`、`Windows_Evaluator/service/`、`WebUI/dist/`、`deploy/` **五者必须整套升级**，禁止与 `thnl:1.0` / `thnl:1.4` 混用。替换文件后**必须重启全部服务**（旧进程不会自动加载新代码）。

---

## 1. 环境准备

### 1.1 交付包完整性校验（两端都做）

交付包根目录含 `PACKAGE_CHECKSUMS_SHA256.txt`，列出 6 个关键文件校验值。

Linux：
```bash
cd <解压根目录>
sha256sum -c PACKAGE_CHECKSUMS_SHA256.txt
```

Windows（PowerShell，`deploy/windows/check.ps1` 会自动逐行核对）：
```powershell
Get-FileHash .\THNL\image\thnl_bo_1.5_contract_fixed.tar -Algorithm SHA256
```
预期镜像 tar SHA-256：`5acb4b7d42a4d2b684e0f14f2cadd561ce53f346f89d5efcc8c087effc22d835`。

> 注意：`docs/工程师接入README.md` 中另给出一个镜像 SHA-256（`0C2037EA...`），那是历史文档值；**以包内 `PACKAGE_CHECKSUMS_SHA256.txt` 为准**。

### 1.2 Linux 服务器准备

1. 确认系统：
   ```bash
   cat /etc/os-release        # ID=ubuntu, VERSION_ID=22.04 或 24.04
   uname -m                   # x86_64
   ```
2. 准备一个**已有的 SSH 账户**（供 Windows 反向隧道登录），记为 `LINUX_SSH_USER`。
3. 确认服务器可访问模型 API（OpenAI 兼容端点）与互联网（安装依赖、拉取 `curlimages/curl` 验收镜像）。
4. 规划安装目录 `INSTALL_ROOT`（默认 `/opt/thnl/1D_THNL_API`）与服务账户 `THNL_SERVICE_USER`（默认 `thnl`）。
5. 上传并解压交付包到任意目录（脚本会把内容复制到 `INSTALL_ROOT`）。

> `install.sh` 会自动安装 `python3 python3-venv python3-pip nginx socat curl ca-certificates openssh-client`，缺失时安装 `docker.io` 并 `systemctl enable --now docker`。**无需手动预装**，但需保证 apt 源可用。

### 1.3 Windows 计算机准备

1. 确认 64 位 Windows，且 PATH 中有 `python.exe`（建议 3.10）与 `ssh.exe`（OpenSSH 客户端）。
2. 解压交付包到**无空格目录**，例如 `D:\THNL\THNL_Platform`。
3. 确认 `Windows_Evaluator\release\1D_Design.exe` 及 Qt 运行库齐全（交付包已自带）。
4. 准备到 Linux 的**免密 SSH**（见 3.2）。后台隧道进程无法交互输入密码。
5. 确认 Windows 能 TCP 连通 Linux 的 SSH 端口（`check.ps1` 会用 `Test-NetConnection` 验证）。

### 1.4 资源建议

- THNL 容器内含 LLM 上下文（`context_window: 131072`），内存不足会触发 OOM/退出码 137。建议 Docker 可用内存 ≥ 8 GB，并按需调低 `THNL_MAX_CONCURRENT_TASKS`。
- Evaluator 单点超时 `timeout_seconds=3`、全局并发 EXE `max_concurrent_executions=4`、单请求最多展开 `max_grid_points=1000` 点。

---

## 2. 配置修改

### 2.1 统一部署参数文件（唯一需要手改的文件）

在 **Linux 解压根目录**：
```bash
cp deploy/config/deployment.example.env deploy/config/deployment.env
chmod 600 deploy/config/deployment.env
```

在 **Windows 解压根目录**同样复制一份（Windows 脚本只读 SSH 与端口字段，模型密钥可留占位符）：
```powershell
Copy-Item .\deploy\config\deployment.example.env .\deploy\config\deployment.env
```

### 2.2 字段逐项说明

| 字段 | 示例/默认 | 说明 | 哪端必填 |
|---|---|---|---|
| `INSTALL_ROOT` | `/opt/thnl/1D_THNL_API` | Linux 安装目录 | Linux |
| `THNL_SERVICE_USER` | `thnl` | Linux 服务账户（自动创建并加入 docker 组） | Linux |
| `LINUX_HOST` | `<IP或域名>` | Windows 可访问的 Linux 地址 | 两端 |
| `LINUX_SSH_PORT` | `22` | Linux SSH 端口 | 两端 |
| `LINUX_SSH_USER` | `<账户>` | 反向隧道登录账户 | 两端 |
| `PUBLIC_SCHEME` | `http` | 自动 Nginx 仅支持 http；HTTPS 需在批准网关终止或手动配证书 | Linux |
| `PUBLIC_HOST` | `<IP或域名>` | 浏览器访问地址 | Linux |
| `PUBLIC_PORT` | `80` | 公共 Web 端口 | Linux |
| `WINDOWS_EVALUATOR_PORT` | `8080` | Windows Evaluator 本地端口 | 两端 |
| `LINUX_TUNNEL_PORT` | `18080` | Linux 回环隧道端口 | 两端 |
| `DOCKER_FORWARD_PORT` | `18081` | Docker 网桥转发入口 | Linux |
| `DOCKER_GATEWAY` | `auto` | auto 自动读 bridge 网关；自定义网关才填具体地址 | Linux |
| `THNL_API_PORT` | `8090` | Task API 端口（仅回环） | Linux |
| `THNL_IMAGE` | `thnl:1.5-p1` | 必须与镜像包内标签一致；回滚时改回 `thnl:1.5-p0` | Linux |
| `THNL_EVALUATOR_CONTRACT_FORMAT` | `1d_design_input` | 契约格式 | Linux |
| `THNL_EVALUATOR_CONTRACT_VERSION` | `1` | 契约版本 | Linux |
| `THNL_EVALUATOR_CONTRACT_SHA256` | `560720d8...4d4b79` | 契约指纹 | Linux |
| `THNL_MAX_CONCURRENT_TASKS` | `1` | 最大并发任务（超限返回 409） | Linux |
| `MODEL_BASE_URL` | `https://<兼容端点>/v1` | OpenAI 兼容 Base URL | Linux |
| `MODEL_API_KEY` | `<真实密钥>` | 模型密钥 | Linux |
| `MODEL_NAME` | `<模型名>` | 模型名称 | Linux |
| `KNOWLEDGE_ADMIN_TOKEN` | `<强随机令牌>` | 知识库管理令牌 | Linux |

> `common.sh load_config` 会校验上述 Linux 字段**非空且不含 `<` `>` 占位符**，否则报错 `set <NAME> in ...`。Windows `common.ps1` 只强制 `LINUX_HOST/LINUX_SSH_PORT/LINUX_SSH_USER/WINDOWS_EVALUATOR_PORT/LINUX_TUNNEL_PORT` 五项。

### 2.3 配置如何被脚本消费（理解即可，无需手改产物）

`configure.sh`（由 `install.sh` 自动调用，需 sudo）会生成以下文件，**不要手工编辑这些产物**，改配置请改 `deployment.env` 后重跑 `configure.sh`：

1. `THNL/config/.env`：写入 `OPENAI_BASE_URL` / `OPENAI_API_KEY`（来自 `MODEL_*`），`umask 077` + `chmod 600`。
2. `THNL/config/config.yaml`：用内嵌 Python 改写
   - `windows_base_url = http://<Docker网关>:<DOCKER_FORWARD_PORT>`
   - `model.model = MODEL_NAME`，`provider=openai`，`api=openai-completions`，`vendor=自定义`
   - 同步生成 `model_default`（使用 `THNL_DEFAULT_MODEL_*` 环境变量名）。
3. `Linux_Task_API/.env`：写入全部 `THNL_*`，其中
   - `THNL_API_HOST=127.0.0.1`
   - `THNL_EVALUATOR_HEALTH_URL=http://127.0.0.1:<LINUX_TUNNEL_PORT>`
   - `THNL_CORS_ORIGINS=<PUBLIC_ORIGIN>`（自动按 scheme/host/port 拼出）
   - `THNL_KNOWLEDGE_DATA_ROOT=<INSTALL_ROOT>/Linux_Task_API/data/_knowledge`
   - `THNL_KNOWLEDGE_ADMIN_TOKEN=<KNOWLEDGE_ADMIN_TOKEN>`
4. systemd 单元（由 `templates/*.in` 经 `sed` 替换占位符生成）：
   - `/etc/systemd/system/thnl-api.service`
   - `/etc/systemd/system/thnl-evaluator-forward.service`（socat 转发）
   - `/etc/nginx/conf.d/thnl.conf`
5. `systemctl daemon-reload` + `nginx -t` 校验。

> 两个关键 URL 的区别（排障高频点）：
> - `THNL_EVALUATOR_HEALTH_URL`：由 **Task API 所在宿主机**访问，生产填 `http://127.0.0.1:18080`（隧道）。
> - `config.yaml windows_base_url`：由 **THNL 容器内部**访问，生产填 `http://<Docker网关>:18081`（socat）。同机 Docker Desktop 开发场景才用 `host.docker.internal:8080`。

---

## 3. 服务启动

> 启动顺序原则：**先 Windows 隧道就绪，再启动 Linux 服务**。`install.sh` 只注册服务不启动，正是为了等隧道。

### 3.1 Linux 预检查与安装

```bash
cd <解压根目录>
chmod +x deploy/linux/*.sh
./deploy/linux/check.sh ./deploy/config/deployment.env
sudo ./deploy/linux/install.sh ./deploy/config/deployment.env
```

`check.sh` 做了什么：
- `sha256sum -c` 校验包完整性；
- 校验 `x86_64` + Ubuntu 22.04/24.04；
- 确认关键文件存在（镜像 tar、config.yaml、requirements.txt、WebUI/dist/index.html）；
- 提示尚未安装的命令（python3/curl/docker/nginx/socat），交由 install 安装。

`install.sh` 做了什么（需 sudo，内部会再跑一次 check）：
1. apt 安装依赖，必要时安装 docker 并启用；
2. 创建系统服务账户并加入 docker 组；
3. 复制交付包到 `INSTALL_ROOT`，复制 `deployment.env` 并 `chmod 600`；
4. 建 `.venv` 并安装 Task API 依赖；
5. `docker load` 镜像并 `docker image inspect` 校验标签；
6. 调 `configure.sh` 生成全部配置；
7. 建 `data/` 并 chown 给服务账户；
8. `systemctl enable thnl-api thnl-evaluator-forward nginx`（**不 start**）。

### 3.2 Windows 免密 SSH + 安装 + 隧道

先配置免密登录（后台进程无法输密码）：
```powershell
ssh-keygen -t ed25519
Get-Content $env:USERPROFILE\.ssh\id_ed25519.pub |
  ssh -p <LINUX_SSH_PORT> <LINUX_SSH_USER>@<LINUX_HOST> `
  "umask 077; mkdir -p ~/.ssh; cat >> ~/.ssh/authorized_keys"
ssh -o BatchMode=yes -p <LINUX_SSH_PORT> <LINUX_SSH_USER>@<LINUX_HOST> "echo ssh-ok"
```
最后一条必须输出 `ssh-ok` 才算就绪。

再依次执行：
```powershell
Set-ExecutionPolicy -Scope Process Bypass
.\deploy\windows\check.ps1   -ConfigFile .\deploy\config\deployment.env
.\deploy\windows\install.ps1 -ConfigFile .\deploy\config\deployment.env
.\deploy\windows\start.ps1   -ConfigFile .\deploy\config\deployment.env
.\deploy\windows\verify.ps1  -ConfigFile .\deploy\config\deployment.env
```

各脚本行为：
- `check.ps1`：逐行核对 SHA-256；校验 64 位、`python.exe`/`ssh.exe`、EXE/default_input/requirements 存在；`Test-NetConnection` 测 Linux SSH 端口连通。
- `install.ps1`：在 `service/` 建私有 `.venv` 并装依赖（**不用交付方 Conda**）；再次用 `BatchMode=yes` 验证免密 SSH，失败即抛错。
- `start.ps1`：把 `.venv\Scripts` 加入 PATH，调用 `service/scripts/start_background.ps1`，传入 SSH 与端口参数。后台脚本会启动**仅监听 127.0.0.1** 的 Evaluator，并自动维持 SSH 反向隧道（含 watchdog 自动重启）。
- `verify.ps1`：本地 `/health` 必须 `status=ok` 且 `exe_exists`、`default_input_exists` 为真；再 SSH 到 Linux 执行 `curl http://127.0.0.1:<LINUX_TUNNEL_PORT>/health` 验证隧道可达。

> 若 `verify.ps1` 报 EXE 缺失/启动失败，检查 `release/1D_Design.exe`、`service/config.json`、`service/default_input.json`。交付包虽含 Qt DLL，仍须在目标机做真实计算验收（运行库/安全策略/许可证都可能影响 EXE）。

### 3.3 启动 Linux 服务

Windows `verify.ps1` 通过后：
```bash
sudo ./deploy/linux/start.sh ./deploy/config/deployment.env
```
`start.sh` 实际执行 `systemctl restart thnl-evaluator-forward thnl-api nginx` 并打印三者状态。

### 3.4 开发/单机模式（可选，非生产）

同机快速联调可跳过 deploy 脚本，手动起三服务：

```powershell
# ① 加载镜像
docker load -i .\THNL\image\thnl_bo_1.5_contract_fixed.tar

# ② Windows Evaluator（conda 或 venv）
conda create -n thnl_evaluator python=3.10 -y; conda activate thnl_evaluator
cd Windows_Evaluator\service; pip install -r requirements.txt
python -m uvicorn app.main:app --host 0.0.0.0 --port 8080

# ③ Linux_Task_API（阶段2 起必须 Python ≥ 3.11：控制面用 enum.StrEnum）
conda create -n thnl_api311 python=3.11 -y; conda activate thnl_api311
cd Linux_Task_API; pip install -r requirements.txt
Copy-Item .env.example .env   # 按需改 THNL_EVALUATOR_HEALTH_URL 等
python -m uvicorn app.main:app --env-file .env --host 0.0.0.0 --port 8090 --workers 1
# Windows 本地生产：用 start_api_p1.ps1（THNL_IMAGE=thnl:1.5-p1、THNL_RSI_ENABLED=false），
# 通过 WMI 脱离进程拉起，日志写 logs\api.p1.log（详见 5.4 与 wiki 05）

# ④ WebUI（生产静态托管 dist：index.html、phase2.html、governance.html）
cd WebUI; npm install; npm run dev   # http://127.0.0.1:3000
```
同机 Docker Desktop 场景把 `config.yaml` 的 `windows_base_url` 设为 `http://host.docker.internal:8080`。
也可用 `Windows_Evaluator\start_evaluator.ps1 -CondaEnv evaluator -Port 8080`（跨机可加 `-OpenFirewall -AllowedRemoteAddress <LinuxIP>` 限定来源）。

### 3.5 Phase2 二阶段分析服务（本地扩展）

Phase2 提供二阶段气动/传热分析能力，编排九工具链（OneDesign、BladeShape、ChainIO、S2、S1、STAN5、CoolingThermal、PlotResults、MAP）。**所有工具均为 Windows 原生 EXE，Phase2 必须部署在 Windows Evaluator 主机上，不能放入 Linux 容器**。

#### 3.5.1 启动 Phase2

在 Windows Evaluator 主机：

```powershell
cd Phase2\service
# 复用 Windows_Evaluator 的 .venv，或单独建环境（依赖：fastapi、uvicorn）
python -m uvicorn app:app --host 127.0.0.1 --port 8081
```

健康检查：

```powershell
curl.exe -sS http://127.0.0.1:8081/health
# 期望：status=ok，九工具 tools.* 全 true，assets 全空
# map_library_configured=false 表示 MAP 叶型库未配置（MAP 支路专用，不影响 20 步主链）
```

#### 3.5.2 跨机部署的 :8081 隧道

`Linux_Task_API` 默认通过 `THNL_PHASE2_API_URL=http://127.0.0.1:8081` 调用 Phase2。跨机部署时该地址在 Linux 上不可达，需二选一：

- **方案 A（推荐）**：仿照 8080 反向隧道，在 Windows 上再加一条 `ssh -R 18081:127.0.0.1:8081` 之类的反向隧道，并在 Linux 的 `Linux_Task_API/.env` 设置 `THNL_PHASE2_API_URL=http://127.0.0.1:<隧道端口>`，重启 Task API。
- **方案 B**：把 Task API 与 Phase2 部署在同一台 Windows 主机上（仅适用于开发/单机模式）。

> 当前 `deploy/linux|windows` 脚本未覆盖 Phase2 的依赖安装与 :8081 隧道，属于已知待补项，需手动配置。

#### 3.5.3 MAP 三维支路（可选）

MAP 工具依赖独立交付的叶型库 `cr15_stator_local_v1_20261109` 或 `cr15_stator_wide_v2_20261109`（包外）。拿到库后：

```powershell
$env:PHASE2_MAP_DATA_ROOTS = "<叶型库上级目录>"   # 库根须含 library_manifest.json、samples、baseline
# 重启 Phase2 服务
```

未配置时 `POST /api/v1/map-analyses` 返回 400，20 步主链不受影响。

#### 3.5.4 报告 PDF 导出

前端「导出 PDF」调用 Task API `POST /api/v1/phase2/pdf-export`，由 Task API 所在主机用 headless Edge/Chrome 渲染。Linux 主机需自行安装 Edge 或 Chrome，或通过 `THNL_PDF_BROWSER` 指定浏览器路径；无浏览器时返回 501，前端自动回退打印预览弹窗。

---

## 4. 验收测试

### 4.1 部署健康验收（Linux）

```bash
./deploy/linux/verify.sh ./deploy/config/deployment.env
```
`verify.sh` 依次检查并任一失败即退出：
1. `docker image inspect thnl:1.5-p1`；
2. `curl http://127.0.0.1:18080/health`（Linux 回环隧道）；
3. `docker run --rm curlimages/curl:latest http://<网关>:18081/health`（容器经 socat 访问 Evaluator）；
4. `curl http://127.0.0.1:8090/api/v1/health` 且 JSON `status=="ok"`；
5. `curl <PUBLIC_ORIGIN>/api/v1/health`（Nginx 同源代理）。

> 第 3 步需能拉取 `curlimages/curl`，请保证 Linux 可访问镜像仓库。

### 4.2 真实任务验收（必须，才算部署成功）

健康检查通过不等于部署成功，**必须跑通一个真实优化任务**：

```bash
ORIGIN="http://<PUBLIC_HOST>:<PUBLIC_PORT>"
curl -fsS -X POST "$ORIGIN/api/v1/tasks" \
  -H 'Content-Type: application/json' \
  -d '{
    "input_text": "指定的固定值：\n设计对象：高压涡轮\n涡轮级数：1级\n涡轮膨胀比：1.8\n进口总压：1080 kPa\n进口总温：1913.64 K\n进口流量：1080.28 kg/s\n\n待智能推荐的参数：\n反力度（0.30-0.55）\n\n判定条件：\n导叶、动叶高度H不低于10 mm"
  }'
```
保存返回的 `run_id`，每约 2 秒轮询：
```bash
curl -fsS "$ORIGIN/api/v1/tasks/<RUN_ID>/progress"
```

最终必须同时满足：
- `status=completed`；
- `result_ready=true`；
- `GET /api/v1/tasks/<RUN_ID>/result` 返回真实评估结果；
- Windows Evaluator 侧产生了计算任务（`service/runtime/jobs/<job_id>/result.csv`）；
- WebUI 能展示过程与最终结果。

### 4.3 结果字段判定语义

| 条件 | 含义 |
|---|---|
| `message != calculated` | 计算未正常完成 |
| `message == calculated && passed == false` | 计算完成但未通过约束 |
| `passed == true` | 可行结果 |

### 4.4 浏览器验收

打开 `http://<PUBLIC_HOST>:<PUBLIC_PORT>`，在左下角「服务设置」把任务 API 地址设为**同一公共 Origin**，确认首页环境状态（Docker/模型/Evaluator）全绿，再发起任务并查看推荐批次、候选点、评估结果、Belief 与最终结果。

### 4.5 验收报告应记录

版本、系统版本、镜像 ID、健康检查结果、`run_id`、评估数、可行结果数。**不记录模型密钥**。

### 4.6 正式交付验收清单

- [ ] 不访问交付方服务器/账户/目录
- [ ] Linux 与 Windows 均为新环境
- [ ] 只改 `deployment.env`，不改源码
- [ ] Windows EXE 健康检查 + 真实计算通过
- [ ] SSH 反向隧道 + Docker 转发通过
- [ ] 模型/Docker/Task API/WebUI 健康检查通过
- [ ] 浏览器可创建任务并取得真实结果
- [ ] Phase2 服务（:8081）健康检查通过，九工具 `tools.*` 全 true；跨机场景 :8081 隧道可达
- [ ] 对话框输入「开启二阶段」可自动触发 20 步主链并出报告
- [ ] 密钥未进入仓库/截图/验收报告
- [ ] 已配置 HTTPS、认证、权限、备份、容量监控与清理策略

---

## 5. 日常运维

### 5.1 服务操作

Linux：
```bash
sudo ./deploy/linux/start.sh ./deploy/config/deployment.env   # 重启三服务
sudo ./deploy/linux/stop.sh
sudo systemctl status thnl-api thnl-evaluator-forward nginx
sudo journalctl -u thnl-api -n 200 --no-pager
```
Windows：
```powershell
.\deploy\windows\start.ps1 -ConfigFile .\deploy\config\deployment.env
.\deploy\windows\stop.ps1     # 调 service/scripts/stop_background.ps1
.\deploy\windows\verify.ps1 -ConfigFile .\deploy\config\deployment.env
```

### 5.2 修改配置后生效

改 `deployment.env` 后必须重跑配置并重启：
```bash
sudo ./deploy/linux/configure.sh ./deploy/config/deployment.env
sudo ./deploy/linux/start.sh ./deploy/config/deployment.env
```

### 5.3 任务级运维 API

| 操作 | 接口 |
|---|---|
| 查当前任务 | `GET /api/v1/tasks` |
| 停止任务 | `POST /api/v1/tasks/{run_id}/stop` |
| 恢复任务 | `POST /api/v1/tasks/{run_id}/resume` |
| 清理已结束容器（不删数据） | `DELETE /api/v1/tasks/{run_id}/container` |
| 删除任务（含工作区，不可恢复） | `DELETE /api/v1/tasks/{run_id}` |

> HTTP 409 通常是已有任务运行且并发上限为 1。先 `GET /api/v1/tasks` 查看，**不要直接删运行目录**。

### 5.4 harness 治理面（阶段2，默认关闭）

仅当需要启用 ScienceRSI 治理面时才配置；不配置时平台行为与出厂一致。

| 环境变量 | 默认值 | 说明 |
|---|---|---|
| `THNL_RSI_ENABLED` | `false` | 总开关；开启后 `/api/v1/governance` 追加 `harness` 块 |
| `THNL_RSI_ADMIN_TOKEN` | 空 | 写接口令牌；为空时写接口 503（fail-closed） |
| `THNL_HARNESS_ROOT` | `./data/_harness` | 运行时状态（`active/`、快照、审计链、账本、`reports/`） |
| `THNL_HARNESS_TEMPLATE_DIR` | `../THNL/harness` | 槽位模板，只读 |
| `THNL_HARNESS_POLICY` | `../THNL/harness/thnl_harness_permissions.yaml` | 动作/键白名单 + 槽位契约 |
| `THNL_HARNESS_PROPOSAL_DIR` | `../THNL/harness/proposals` | 规则模板提案库（`knowledge/`、`instructions/`） |
| `THNL_HARNESS_METRIC_TOLERANCE` | `0` | 指标回退容差；0 表示任何回退都拒绝 |
| `THNL_REPLAY_DIR` | `./sealed/replay_stage2_20261224` | 分层密封集（L1 指纹 / L2 契约 / L3 目标） |

运维要点：

1. Python 必须 ≥ 3.11（`vendor/sciencersi/domain/runs.py` 使用 `enum.StrEnum`）。
2. 写接口要求平台空闲：有任务运行时返回 409，等任务结束后重试。
3. 巡检：`GET /api/v1/governance` 的 `harness.baseline.discriminating`、`harness.audit.valid`、
   `harness.sealed.digest`、`harness.active_version`、`harness.reports.count`。
4. 回滚：`POST /api/v1/governance/harness/rollback`，体 `{"version_id": "H-..."}`，头 `X-THNL-RSI-Token`。
5. 密封集与权限文件属只读资产：不得为“让补丁通过”而修改；被改后 `harness.healthy=false` 并报
   `sealed replay file has been modified`。
6. 判定为“守卫全过 + 无任务/指标回退 + 至少一项任务从失败转为通过”。基线必须落在 `[1, N-1]`，
   全绿或全红时写接口 409（M2），先扩充失败样本或新增 `TARGET-*` 目标。
7. 提案：`POST /api/v1/governance/harness/proposals`，`{"submit": true}` 直接走事务；提案库缺内容时 400。
8. 报告：每个已暂存候选落 `data/_harness/reports/<transaction_id>.json`；
   `GET /api/v1/governance/harness/reports[/{transaction_id}]` 读取，含复现用请求体与 k=3 说明。
9. 镜像：生产已于 2026-12-24 切换为 `thnl:1.5-p1`（提示词/截断常数外置 + K4 修复），
   归档 `THNL/image/thnl_bo_1.5_p1_harness.tar`（235.83 MB，sha256 `4ED015…4612`）。
   本地 Task API 用 `thnl_api311` + `start_api_p1.ps1`（WMI 脱离进程，日志 `Linux_Task_API/logs/api.p1.log`）。
   如需外置提示词，再把 `THNL_HARNESS_ROOT\active`（含 `prompts/`）只读挂载到 `/app/harness` 并整套重启；
   本机 `docker_runner` 尚未实现该挂载，当前 p1 使用镜像内置默认提示词，渲染与 p0 一致。
   步骤与回滚见 [wiki 05-运维与排障](../THNL_1D_1.1.0_source_and_image_20261109/docs/wiki/05-运维与排障.md)
   的「2B 切换与回滚」。
10. 治理面可视化：WebUI 侧边栏“治理面”（位于“二阶段分析”下方）→ `http://127.0.0.1:3000/governance.html`；
    只读展示开关、阶段、基线可判别性、密封集、审计链、账本与候选报告；写操作需在页面填入管理员令牌
    （仅存页面内存）。开关关闭时显示“治理面未启用”，属预期。

---

## 6. 故障排查速查

| 现象 | 排查步骤 |
|---|---|
| Linux 无法访问隧道 | 先 Windows `verify.ps1`；再 `curl -v http://127.0.0.1:18080/health`、`ss -lnt \| grep 18080` |
| 容器无法访问 Evaluator | `docker network inspect bridge`；`systemctl status thnl-evaluator-forward`；`docker run --rm curlimages/curl:latest -fsS http://<网关>:18081/health` |
| 模型 401/403 | 检查密钥与账户权限 |
| 模型 404 | 检查 Base URL 的 `/v1` 前缀与模型名；改配置后重跑 `configure.sh` 并重启 |
| 浏览器 CORS 错误 | 确认 `PUBLIC_SCHEME/HOST/PORT` 与地址栏 Origin 完全一致，重配置并重启 |
| HTTP 409 | 并发上限 1，已有任务在跑；先查任务列表 |
| 容器退出码 137 | 区分 OOMKilled（增内存/降上下文/降并发）与一般 SIGKILL（查宿主内存与外部终止日志） |
| EXE 缺失/启动失败 | 检查 `release/1D_Design.exe`、`service/config.json`、`service/default_input.json`；做真实计算验收 |
| 契约不匹配 | 任务创建阶段即被拒；核对镜像/Evaluator 模板/API 期望的 format+version+sha256 三元组一致 |

---

## 7. 关键配置默认值参考

`Windows_Evaluator/service/config.json`：
```json
{
  "exe_path": "../release/1D_Design.exe",
  "fixed_arguments": ["--cli"],
  "input_argument": "--input_file",
  "output_argument": "--out_file",
  "default_input_path": "default_input.json",
  "work_root": "runtime/jobs",
  "timeout_seconds": 3,
  "max_grid_points": 1000,
  "max_concurrent_executions": 4,
  "launch_via_cmd": true,
  "keep_failed_point_artifacts": true
}
```

`THNL/config/config.yaml` 停止条件：`max_rounds=20`、`min_feasible_results=20`、`max_feasible_results=50`、`validation_max_retries=3`、`http_timeout_seconds=60`、`use_mock_evaluator=false`、`pi.no_tools=true`、`pi.idle_timeout_seconds=1800`。

Task API 限额：`THNL_DOCKER_TIMEOUT_SECONDS=10`、`THNL_FILE_PREVIEW_MAX_BYTES=524288`、`THNL_CSV_PREVIEW_MAX_ROWS=500`、`THNL_KNOWLEDGE_TIMEOUT_SECONDS=10`。

Nginx：`client_max_body_size 70m`、`proxy_read_timeout 1800s`、`/api/` 反代到 `127.0.0.1:8090`、`/docs` 与 `/openapi.json` 单独代理、其余 `try_files ... /index.html`。

---

## 8. 参考文档

- 包内 `README.md`：完整部署/算法阶段/工作区文件/接口细节（深入排障）
- 包内 `docs/工程师接入README.md`：从零部署手册（本手册的原始依据）
- 包内 `docs/用户使用说明.md`：面向设计人员
- 包内 `docs/CHANGELOG_1.1.0.md`：本版修复与验证结果
- 包内 `docs/wiki/03-二阶段分析流程.md`：Phase2 20 步编排、输入快照、产物与验收判据
- 包内 `docs/wiki/05-运维与排障.md`：含 Phase2 已知故障与处置
- 包内 `Linux_Task_API/KNOWLEDGE_API.md`：知识库服务契约
- 在线契约：`<PUBLIC_ORIGIN>/docs`、`<PUBLIC_ORIGIN>/openapi.json`

---

## 附录 A：主要函数调用关系

> 本附录依据交付包源码核对整理，用于理解各服务内部及跨服务的调用链。源码位置：
> `Linux_Task_API/app/`、`Windows_Evaluator/service/app/`、`WebUI/src/`、`THNL/image_fix_no_tools/app/`。

### A.1 任务生命周期调用链（焦点路径）

```mermaid
sequenceDiagram
    participant W as WebUI (api.ts)
    participant M as main.py 路由
    participant R as DockerRunner
    participant T as THNL 容器
    participant E as Evaluator (Windows)
    W->>M: POST /tasks → create_task()
    M->>R: runner.start()（经 ToolExecutor）
    R->>T: containers.run()
    T->>E: POST /evaluate（跨机焦点调用）
    E-->>T: job_id
    T->>E: GET /results/{job_id}
    E-->>T: result.csv
    T-->>R: exit 0 → _finalize_from_exit()
```

说明：`create_task` 实际先经 `tool_executor.start_turbine_optimization`，内部依次调用 `store.create` 与 `runner.start`，并 `chat_store.append_task` 绑定会话。

### A.2 main.py 路由 → 核心函数映射

| 路由 handler | 调用的核心函数 | 所属模块 |
|---|---|---|
| `create_task` | `knowledge_gateway.search` → `tool_executor.start_turbine_optimization` → `store.create` + `runner.start` + `chat_store.append_task` | tools / task_store / docker_runner |
| `task_progress` | `runner.refresh` + `store.progress`（读 project.json/index.json，算 resource_versions） | docker_runner / task_store |
| `task_spec` | `store.task_spec`（task.json + 输入分段 + 参数/约束校验） | task_store |
| `task_proposals` | `store.proposals`（history JSON 展平） | task_store |
| `task_candidate_points` | `store.candidate_points`（CSV input.* 列） | task_store |
| `task_evaluations` | `store.evaluations`（data/index.json → 逐轮读 CSV） | task_store |
| `task_belief` | `store.belief`（+ 约束校验） | task_store |
| `task_result` | `store.final_result`（result.json + 可行解排序 + 推荐方案） | task_store |
| `resume_task` / `stop_task` | `runner.refresh` + `runner.start(resume=True)` / `runner.stop` | docker_runner |
| `delete_task` / `cleanup_container` | `runner.stop` → `runner.cleanup_container` → `store.delete` | docker_runner / task_store |
| `assistant_respond` | `chat_store.get` → `assistant_gateway.respond`（`_request_model` 调 LLM）→ `chat_store.append_exchange` | assistant / chat_store |
| `run_tool` | `tool_executor.call` → 9 个工具方法分发 | tools |
| `list_skills` / `list_tools` | `SKILLS` / `public_tool_catalog` | skills / tools |
| `get/update_model_settings`、`restore_default_model` | `read_model_settings` / `write_model_settings` / `restore_default_model_settings` | model_settings |
| `knowledge_*` | `knowledge_gateway.*` → 本地 `LocalKnowledgeStore` 或外部 HTTP；上传走 `background_tasks.add_task(reindex_document)`；管理接口经 `_require_knowledge_admin` | knowledge / knowledge_store |
| `chats CRUD` / `ensure_task_chat` | `chat_store.*` / `store.update(chat_id)` | chat_store / task_store |
| `task_files` / `task_content` / `task_file` | `store.list_workspace_files` / `store.content` / `store.resolve_workspace_file` → FileResponse | task_store |
| `health` | `runner.health` + `runner.image_health` + `check_evaluator_contract` | docker_runner / contract_health |

### A.3 DockerRunner 内部调用

```text
start()
  ├─ store.get()                      # 取任务记录
  ├─ running_count()                  # 按 label 统计并发，超限抛 409
  ├─ _validate_server_files()         # 校验 config/.env/镜像等
  ├─ require_compatible_evaluator_contract(check_evaluator_contract(...))
  ├─ _ensure_container_name_available()
  └─ _start_locked()
        ├─ dotenv_values(env)         # 读模型密钥
        ├─ 拼 command（--input-file/--workspace/--knowledge/--resume）
        ├─ volumes（4 个 bind mount）
        ├─ client.containers.run(detach=True, labels)
        ├─ store.update(running)
        └─ Thread(_wait_and_record)
              └─ container.wait() → OOMKilled/137 诊断 → _finalize_from_exit()
                    └─ 读 project.json/result.json → exit 0 && completed → store.update(completed/failed)

refresh()  → containers.get → reload → running/exited → _finalize_from_exit()
stop()     → container.stop(timeout=10) + store.update(stopped)
```

### A.4 Windows Evaluator 内部调用

```text
POST /evaluate → evaluate()
  └─ EvaluationService.evaluate()
        ├─ build_input_grid()
        │     ├─ merge_with_defaults()      # 合并 default_input.json
        │     ├─ _collect_dimensions()
        │     └─ _expand_range()            # 范围展开，受 max_grid_points 限制
        └─ _evaluate_points()               # asyncio.Semaphore(max_concurrent_executions)
              └─ _evaluate_point()（每点）
                    ├─ run_exe()
                    │     └─ build_command()  # 1D_Design.exe --cli --input_file ... --out_file ...
                    │     └─ subprocess（timeout_seconds）
                    ├─ output_reader        # 读 EXE 输出
                    └─ write_result_csv()   # PointRecord + flatten_data/flatten_output_data

GET /results/{job_id} → get_result()
  └─ service.get_result_path()
        ├─ 有 columns：validate_selected_columns() + iter_selected_csv()（流式裁剪）
        └─ 无 columns：FileResponse 返回完整 CSV

GET /health → input_contract_metadata(default_input.json)  # format/version/sha256
```

### A.5 THNL 容器内部（BO 循环，镜像内）

```text
CLI: python -m subsystems.thnl.thnl --input-file ... --workspace ... [--resume]
  ├─ task.py            # Task Parse（经 Pi agent）→ task.json
  ├─ initialization.py  # 初始推荐 → history/round_000_initialization_*.json
  ├─ evaluator_contract.py / fixed_input.py / grid.py  # 契约校验与规范化
  ├─ HTTP POST Evaluator /evaluate; GET /results/{job_id}  # 评估
  ├─ surrogate.py       # 更新 belief.md（代理模型/工程判断）
  ├─ acquisition.py     # 采集函数 → round_NNN_acquisition_*.json
  └─ stop 判定          # 满足 → result.json + project.json completed
Pi 集成：integrations/pi/agent.py + session.py（RPC，no_tools=true）
```

### A.6 WebUI 前端调用

```text
App.tsx → ThnlApi（api.ts，30+ 方法）→ fetch REST
轮询循环：每 ~2s GET /progress
  └─ 比对 resource_versions 哈希，按变化按需拉取：
        task-spec / proposals / candidate-points / evaluations / belief / result
```

> 增量轮询协议：`/progress` 只返回阶段 + 计数 + 版本哈希，不返回大表格/CSV/Markdown，靠版本号变化触发按需拉取以降低带宽。
