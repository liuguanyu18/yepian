# THNL 1D 项目部署、运行与 API 对接说明

## 交付文档入口

- **文档总索引**：[docs/README.md](docs/README.md)（按角色选择阅读路径）
- 独立部署版本与支持范围：[VERSION.md](VERSION.md)
- 面向设计人员：[用户使用说明](docs/用户使用说明.md)
- 面向平台接入与部署人员：[工程师接入 README](docs/工程师接入README.md)
- 自动部署工具说明：[deploy/README.md](deploy/README.md)
- 项目 wiki（架构、流程、能力边界与排障）：[docs/wiki/README.md](docs/wiki/README.md)

本文保留完整的部署、算法阶段、工作区文件和接口细节，适合作为深入排障参考。

总体上，本包部署分为三个部分，需分别安装和配置：

1. `THNL` 业务：以 Docker 形式提供，可部署在 Windows Docker Desktop 或 Linux Docker 上；
2. `Windows_Evaluator` 计算端：需部署在 Windows 上，并按其中的环境说明启动 `1D_Design.exe` 对应的 API 服务；
3. `Linux_Task_API`：位于 THNL Docker 外部的 FastAPI 服务，负责接收业务任务、启动/停止 Docker、管理每次运行的 workspace，并把 BO 各阶段文件整理成前端易使用的 REST API。

关系：

```text
业务前端/业务后端
       │
       │ REST
       ▼
Linux_Task_API
       │
       │ Docker Engine
       ▼
THNL Docker
       │
       │ HTTP
       ▼
Windows_Evaluator / 1D_Design.exe
```

## 0.  快速使用指南

| 模块              | 运行环境        | 默认端口 | 功能   |
| :---------------- | :-------------- | :------- | :----- |
| Windows Evaluator | Windows PC      | `8080` | 计算   |
| Linux_Task_API    | Linux / Windows | `8090` | 业务   |
| 新版 WebUI        | 浏览器          | `3000` | 对话式任务编排、工具执行与成果可视化 |

---

### 前提

1. Docker：已启动 Docker Desktop（Windows）或 Docker Engine（Linux），且本地已加载 `thnl:1.5-p0` 镜像。如果尚未加载镜像，请在项目根目录执行：

   ```powershell
   # Windows
   docker load -i .\THNL\image\thnl_bo_1.5_contract_fixed.tar
   ```

   ```bash
   # Linux
   docker load -i ./THNL/image/thnl_bo_1.5_contract_fixed.tar
   ```

   加载后确认镜像标签：

   ```bash
   docker image inspect thnl:1.5-p0
   ```
2. Anaconda / Miniconda：已安装并配置好环境变量。

---

### 1. 配置与启动 Windows Evaluator（PC 计算端）

#### 1. 创建并激活 Conda 环境

Windows PowerShell：

```powershell
conda create -n thnl_evaluator python=3.10 -y
conda activate thnl_evaluator
```

#### 2. 安装依赖

```powershell
cd 1D_THNL_API\Windows_Evaluator\service
pip install -r requirements.txt
```

#### 3. 启动服务

```powershell
python -m uvicorn app.main:app --host 0.0.0.0 --port 8080
```

#### 4. 验证服务

在浏览器或终端访问：[http://127.0.0.1:8080/health](http://127.0.0.1:8080/health)

* 返回 `{"status":"ok", "exe_exists": true, ...}` 。

---

### 2. 配置与启动 Linux_Task_API（任务调度端）

#### 1. 创建并激活 Conda 环境（也可复用上一个环境）

Linux 服务器终端 或 Windows PowerShell：

```bash
conda create -n thnl_api python=3.10 -y
conda activate thnl_api
```

#### 2. 安装依赖与配置

```bash
cd 1D_THNL_API\Linux_Task_API
# (若在 Linux 服务器: cd /path/to/Linux_Task_API)
pip install -r requirements.txt
```

* 检查并确保当前目录下存在 `.env` 配置文件

  ```bash
  # Linux:
  cp .env.example .env
  # Windows PowerShell:
  Copy-Item .env.example .env
  ```

#### 3. 启动调度服务（监听 8090 端口）

* 若在 Windows 本地：

  ```powershell
  python -m uvicorn app.main:app --env-file .env --host 0.0.0.0 --port 8090 --workers 1
  ```
* 若在 Linux 服务器：

  ```bash
  chmod +x start_api.sh
  ./start_api.sh
  ```

#### 4. 验证服务

* 健康检查：[http://127.0.0.1:8090/api/v1/health](http://127.0.0.1:8090/api/v1/health)
* Swagger：[http://127.0.0.1:8090/docs](http://127.0.0.1:8090/docs)

---

### 3. 启动新版 WebUI（推荐）

新前端位于 `WebUI`，使用 React + Vite + Arco Design，直接对接本任务 API：

```powershell
cd 1D_THNL_API\WebUI
npm install
npm run dev
```

打开 [http://127.0.0.1:3000](http://127.0.0.1:3000)。页面包含任务会话、THNL 工具执行过程、设计参数、评估结果和成果文件面板。

原静态 Demo 仍保留用于接口调试：

新建终端窗口：

```
cd 1D_THNL_API\Linux_Task_API\demo
python -m http.server 3000
```

打开 [http://127.0.0.1:3000](http://127.0.0.1:3000)

---

### 4. 完整链路使用与测试

1. 打开 [http://127.0.0.1:3000](http://127.0.0.1:3000)；
2. API 地址为 `http://127.0.0.1:8090`；
3. 点击“启动任务”按钮：
   - 调度端（8090）：接收任务，自动创建并运行 Docker 优化容器；
   - 优化算法（Docker 内）：大模型进行任务解析与贝叶斯优化推荐；
   - 计算端（8080）：自动接收每轮推荐参数并调用 `1D_Design.exe` 仿真；
   - 前端页面（3000）：自动每 2 秒轮询刷新，依次呈现：
     1. 任务解析结果
     2. BO 推荐批次
     3. 展开后的候选点列表
     4. 物理计算评估结果与可行性判定
     5. 最终结果汇总表

## 1. THNL 主程序运行逻辑

主入口 CLI：

```bash
python -m subsystems.thnl.thnl --input-file /input/input.md --workspace /workspace
```

或：

```bash
python -m subsystems.thnl.thnl --input "..." --workspace /workspace
```

恢复：

```bash
python -m subsystems.thnl.thnl --input-file /input/input.md --workspace /workspace --resume
```

流程：

```text
输入文本 / input.md
       │
       ▼
[Task Parse]
       │ 产出 task.json
       ▼
[Initialization]
       │ 产出 round_000_initialization_001.json
       ▼
[Evaluate]
       │ POST Windows /evaluate
       │ GET  Windows /results/{job_id}
       │ 产出 round_000_initialization_001.csv + data/index.json
       ▼
[Surrogate]
       │ 读取 task + data + 旧 belief
       │ 更新 belief.md
       ▼
[Acquisition]
       │ 读取 task + belief + history
       │ 产出 round_NNN_acquisition_001.json
       ▼
[Evaluate]
       │ 产出 round_NNN_acquisition_001.csv + 更新 index.json
       ▼
[Stop]
       ├─ 未满足停止条件 → 下一轮 Surrogate
       └─ 满足停止条件   → result.json + project.json completed
```

THNL 内部各阶段通过 `project.json.checkpoint.next_phase` 记录恢复位置，常见值为：

```text
initialize / surrogate / acquire / evaluate / stop
```

---

## 2. 各阶段输入和产出文件

| 阶段           | 输入                                                           | 产出                                          | 业务含义                            |
| -------------- | -------------------------------------------------------------- | --------------------------------------------- | ----------------------------------- |
| 启动/配置      | `.env`、`config.yaml`、原始输入文本                        | `project.json`、`run.log`、workspace      | 任务状态、错误、运行配置            |
| Task Parse     | 原始输入、可选知识文件                                         | `task.json`                                 | 固定参数、候选参数、约束            |
| Initialization | `task.json`、参数知识                                        | `history/round_000_initialization_001.json` | 第一组 BO 推荐批次及推荐理由        |
| Evaluate       | `task.json.fixed_input + history.data`                       | `data/round_000_*.csv`、`data/index.json` | Windows 计算结果、成功/失败、可行性 |
| Surrogate      | `task.json`、`data/index.json`、各轮 CSV、旧 `belief.md` | `belief.md`                                 | 当前代理模型/工程判断               |
| Acquisition    | `task.json`、`belief.md`、历史候选                         | `history/round_NNN_acquisition_001.json`    | 下一轮 BO 推荐批次                  |
| Evaluate       | 新候选 + 固定输入                                              | 新一轮 CSV、更新`index.json`                | 本轮计算结果                        |
| Stop           | `data/index.json`、项目配置                                  | checkpoint 或停止决策                         | 判断继续/结束                       |
| Finalize       | 停止决策、各 artifact                                          | `result.json`、`project.json`             | 最终结果和汇总                      |

### 2.1 `task.json`

```json
{
  "task_id": "task_xxx",
  "thnl_task": {
    "input_summary": "...",
    "candidate_parameters": [],
    "fixed_input": {},
    "notes": [],
    "objective": {"rules": []},
    "unresolved_items": []
  }
}
```

其中：

- `fixed_input`：用户已经明确给定、计算时直接固定的量；
- `candidate_parameters`：需要推荐/搜索的参数；
- `objective.rules`：由原始任务中的约束转成的校验规则；
- `unresolved_items`：无法安全解释的输入。

### 2.2 BO 推荐 history JSON

```json
{
  "candidate_id": "cand_xxx",
  "reason": "推荐理由",
  "data": {
    "total_parameters": {},
    "stages": []
  }
}
```

`data` 保存一轮 BO 推荐的参数列表/范围。它是“推荐批次”，不等同于最终展开后的单个候选点。发送给 Windows Evaluator 时，THNL 会把：

```text
fixed_input + history.data + 必需接口字段
```

合并成完整 POST。

### 2.3 每轮 CSV

```text
round_000_initialization_001.csv
round_001_acquisition_001.csv
round_002_acquisition_001.csv
...
```

从 Windows Evaluator 只读取本任务需要的列，并在本地追加：

```text
passed
validation_failed_fields
```

计算端 `message == calculated` 才进入 objective 校验；其他 `message` 表示该行计算失败。

### 2.4 `data/index.json`

每一轮至少包括：

```text
round_index
phase
candidate_id
evaluation_id
data_file
history_file
result_count
successful_result_count
failed_result_count
feasible_result_count
feasible_rows
error
cumulative_observation_count
```

### 2.5 `result.json`

完成后用于最终结果汇总，主要包含：

- `task_id`
- `status=completed`
- `stop.reason`
- `summary.observation_count`
- `summary.feasible_count`
- `feasible_results`
- `task / data_index / belief` 的相对路径

原始 `result.json` 中的 `feasible_results` 主要保存候选和 CSV 行索引，不重复保存完整 CSV 行。`Linux_Task_API` 的 `/result` 会把这些引用重新解析成可直接展示的完整结果行。

### 2.6 API 模式下的 workspace

通过 `Linux_Task_API` 启动时，每次 `POST /api/v1/tasks` 都在：

```text
Linux_Task_API/data/
```

下创建一个独立运行目录，例如 `THNL/config/config.yaml` 中：

```yaml
project_name: "thnl"
```

则通常得到：

```text
Linux_Task_API/data/
└── 20260831_184512_thnl/
    ├── api_meta.json
    ├── input/
    │   └── input.md
    └── workspace/
        ├── project.json
        ├── task.json
        ├── run.log
        ├── agents/
        └── result.json
```

```text
Linux_Task_API/data/<run_id>/workspace
```

bind mount 到对应 Docker 容器内固定路径：

```text
/app/subsystems/thnl/workspace
```

---

## 3. Windows Evaluator 对接

计算端固定使用三个接口：

```text
GET  /health
POST /evaluate
GET  /results/{job_id}?columns=...
```

### 3.1 健康检查

```bash
curl http://WINDOWS_IP:8080/health
```

### 3.2 提交计算

```bash
curl -X POST http://WINDOWS_IP:8080/evaluate \
  -H 'Content-Type: application/json' \
  -d '{"total_parameters":{"p4_kpa":1200}}'
```

成功返回：

```json
{
  "success": true,
  "job_id": "..."
}
```

### 3.3 读取结果

```text
GET /results/{job_id}?columns=point_index&columns=...&columns=message
```

返回 CSV，会自动构造需要的列。

### 3.4 Linux THNL

如果 THNL Docker 与 Evaluator 都运行在同一台 Windows + Docker Desktop 上：

```yaml
windows_base_url: "http://host.docker.internal:8080"
```

如果 THNL/API 部署在 Linux 服务器，而 Evaluator 运行在另一台 Windows 机器：

```yaml
windows_base_url: "http://192.168.1.100:8080"
```

同时 Windows Evaluator 的 FastAPI 服务需要监听外部网卡，例如：

```text
--host 0.0.0.0 --port 8080
```

并确认 Windows 防火墙/网络策略允许 Linux 服务器访问该端口。

---

## 4. Linux Task API 部署

### 4.1 安装

项目根目录保持：

```text
<ROOT>/
├── Linux_Task_API/
├── THNL/
├── Windows_Evaluator/
└── README.md
```

进入 API 目录：

```bash
cd Linux_Task_API
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cp .env.example .env
```

默认 `.env.example` 使用相对路径，因此整个项目根目录可放在任意合适的 Linux 路径下：

```env
THNL_DATA_ROOT=./data
THNL_IMAGE=thnl:1.5-p0
THNL_EVALUATOR_CONTRACT_FORMAT=1d_design_input
THNL_EVALUATOR_CONTRACT_VERSION=1
THNL_EVALUATOR_CONTRACT_SHA256=560720d8034b3ea25bd2e4308e89d5e824bde6c8830cddfb3e796675644d4b79
THNL_ENV_FILE=../THNL/config/.env
THNL_CONFIG_FILE=../THNL/config/config.yaml
THNL_EVALUATOR_HEALTH_URL=http://127.0.0.1:8080
THNL_MAX_CONCURRENT_TASKS=1
THNL_CORS_ORIGINS=*
```

其中 `THNL_CORS_ORIGINS` 在正式环境应改为实际前端地址。

### 4.2 启动

```bash
./start_api.sh
```

默认监听：

```text
0.0.0.0:8090
```

业务端实际访问时使用 Linux 服务器 IP，例如：

```text
http://192.168.1.20:8090
```

### 4.3 Swagger

FastAPI 启动后可通过浏览器查看接口定义并直接调试：

```text
http://SERVER_IP:8090/docs
```

---

## 5. Linux Task API 接口

### 5.1 健康检查

```http
GET /api/v1/health
```

用于确认 Docker、THNL 镜像、配置文件和 Windows Evaluator 是否可访问。

Evaluator 健康检查使用 `Linux_Task_API/.env` 中的 `THNL_EVALUATOR_HEALTH_URL`，该地址由 **Linux_Task_API 所在宿主机** 直接访问。例如 API 与 Evaluator 在同一 Windows 机器上可使用 `http://127.0.0.1:8080`；API 在 Linux、Evaluator 在另一台 Windows 时应填写 `http://<WINDOWS_IP>:8080`。

这与 `THNL/config/config.yaml` 中的 `windows_base_url` 不同：后者由 **THNL Docker 容器内部** 访问，可在 Docker Desktop 同机场景使用 `host.docker.internal`。

### 5.2 启动任务

```http
POST /api/v1/tasks
Content-Type: application/json
```

请求：

```json
{
  "input_text": "指定的固定值：\n...\n\n次优的待推荐参数：\n...\n\n待智能推荐的参数：\n...\n\n判定条件：\n..."
}
```

返回 HTTP 202，例如：

```json
{
  "run_id": "20260831_184512_thnl",
  "status": "running"
}
```

后续接口统一使用返回的 `run_id`。`run_id` 表示一次 API 运行实例，同时对应 `Linux_Task_API/data/<run_id>/`。THNL 在 Task Parse 阶段还会在 `task.json.task_id` 中生成自己的算法内部任务 ID；API 将该值统一以 `algorithm_task_id` 暴露，避免与运行目录 ID 混淆。

业务端提交的文本建议固定使用以下四个标记：

```text
指定的固定值：
<已经明确、计算过程中不需要推荐的条件>

次优的待推荐参数：
<需要给出推荐值，但优先级低于智能优化参数的内容>

待智能推荐的参数：
<BO 重点搜索和优化的参数及范围>

判定条件：
<计算结果需要满足的约束和判定规则>
```

前端可以把四部分分别做成输入框，提交时再组合成上述文本写入 `input_text`。这样既保留了当前 THNL 的文本入口，也能给后续 Task Parse 提供明确的语义边界。

### 5.3 任务状态

```http
GET /api/v1/tasks/{run_id}
```

状态包括：

```text
created / running / completed / failed / stopped
```

查看当前已创建任务：

```http
GET /api/v1/tasks
```

### 5.4 当前进度

```http
GET /api/v1/tasks/{run_id}/progress
```

该接口用于前端周期查询，返回当前阶段和少量统计信息，不返回完整候选表、CSV、Belief 或最终结果。例如：

```json
{
  "run_id": "20260831_184512_thnl",
  "algorithm_task_id": "task_xxx",
  "status": "running",
  "phase": "evaluate",
  "round_index": 1,
  "counts": {
    "proposal_count": 2,
    "evaluated_round_count": 1,
    "result_row_count": 10,
    "successful_result_count": 10,
    "failed_result_count": 0,
    "feasible_result_count": 3
  },
  "current_evaluation": {
    "state": "running",
    "candidate_id": "cand_xxx"
  },
  "result_ready": false,
  "resource_versions": {
    "task": "...",
    "proposals": "...",
    "evaluations": "...",
    "belief": "...",
    "result": null
  }
}
```

推荐前端约每 2 秒请求一次 `/progress`。`resource_versions` 中某项发生变化时，再读取相应的数据接口，可避免重复传输较大的表格和文档内容。

常见 `phase`：

| phase          | 页面可显示的含义 |
| -------------- | ---------------- |
| `starting`   | 准备运行         |
| `task_parse` | 解析设计任务     |
| `initialize` | 生成初始推荐批次 |
| `evaluate`   | 评估计算         |
| `surrogate`  | 更新 Belief      |
| `acquire`    | 生成下一推荐批次 |
| `stop`       | 判断停止条件     |
| `completed`  | 已完成           |

### 5.5 任务解析结果

```http
GET /api/v1/tasks/{run_id}/task-spec
```

主要返回：

```text
original_input
submitted_sections
input_summary
fixed_input
candidate_parameters
objective
unresolved_items
notes
```

`algorithm_task_id` 对应 THNL 原始 `task.json.task_id`；`run_id` 则是 API 运行实例目录名。`submitted_sections` 对提交文本中的四个标记进行分段，便于业务页面核对原始输入。`fixed_input`、`candidate_parameters`、`objective` 等字段来自 THNL 的 `task.json`，用于展示实际解析结果。

Task Parse 尚未完成时：

```json
{"ready": false}
```

### 5.6 BO 推荐批次

```http
GET /api/v1/tasks/{run_id}/proposals
```

返回 Initialization / Acquisition 阶段已经产生的 BO 推荐批次，包括：

```text
sequence
round_index
candidate_id
reason
proposal
flat_parameters
```

这里的 `candidate_id` 是 THNL 源文件中的字段名，代表本轮推荐批次 ID。`proposal` 可能包含参数列表或范围，因此一个推荐批次可能在 Windows Evaluator 中展开为多个实际候选点。`flat_parameters` 仅用于把该推荐批次整理成表格。

### 5.7 实际候选点

```http
GET /api/v1/tasks/{run_id}/candidate-points?offset=0&limit=500
```

候选点从每轮 Evaluator 返回 CSV 的实际行中提取，只保留：

```text
point_index
input.*
```

并附带 `round_index`、`candidate_id`、`evaluation_id`。因此该接口表示真正送入/由 Evaluator 展开的设计点，可直接用于前端“候选点累加表”。候选点只有在对应 Evaluator CSV 已返回后才能被确认。

### 5.8 评估结果

```http
GET /api/v1/tasks/{run_id}/evaluations?offset=0&limit=500
```

API 根据 `data/index.json` 读取对应的每轮 CSV，并整理为统一 JSON。该接口仍保留 CSV 全部字段；最简前端展示评估结果时，建议使用 `point_index`、`output.*`、`message`、`passed`、`validation_failed_fields`，通过 `point_index + round_index + candidate_id` 与候选点表对应。

```json
{
  "columns": ["point_index", "input....", "output....", "message", "passed", "validation_failed_fields"],
  "total_rows": 20,
  "rows": [
    {
      "candidate_id": "cand_xxx",
      "values": {
        "point_index": "0",
        "message": "calculated",
        "passed": "True"
      }
    }
  ],
  "rounds": []
}
```

含义：

- `message != calculated`：Windows 计算端没有正常完成该结果；
- `message == calculated` 且 `passed=false`：计算完成，但没有通过当前判定条件；
- `passed=true`：该结果通过当前判定条件。

### 5.9 Belief

```http
GET /api/v1/tasks/{run_id}/belief
```

返回：

```json
{
  "ready": true,
  "updated_at": "...",
  "truncated": false,
  "content": "# Belief\n..."
}
```

`content` 是 `belief.md` 的 Markdown 文本。

### 5.10 最终结果

```http
GET /api/v1/tasks/{run_id}/result
```

任务未完成：

```json
{"ready": false}
```

任务完成后返回原始 `result.json`，并通过 `feasible_rows` 关联到对应 CSV 中的完整结果行，前端无需自行读取多个文件再做关联。

### 5.11 停止和恢复

```http
POST /api/v1/tasks/{run_id}/stop
POST /api/v1/tasks/{run_id}/resume
```

`resume` 继续使用该任务原有 workspace 和 checkpoint。

### 5.12 workspace 文件接口

```http
GET /api/v1/tasks/{run_id}/files
GET /api/v1/tasks/{run_id}/content?path=agents/surrogate/data/index.json
GET /api/v1/tasks/{run_id}/file?path=agents/surrogate/data/round_000_initialization_001.csv
```

这组接口主要用于工程调试、问题排查和原始文件查看。

`/content` 对常见文本文件做基础解析：

| 文件类型  | 返回方式                 |
| --------- | ------------------------ |
| JSON      | JSON 对象                |
| CSV       | `columns + rows`       |
| Markdown  | 文本                     |
| TXT / log | 文本                     |
| 其他文件  | 使用`/file` 获取原文件 |

业务前端应优先使用 `/progress`、`/task-spec`、`/proposals`、`/candidate-points`、`/evaluations`、`/belief`、`/result`。这样前端不需要依赖 THNL 内部 workspace 的具体文件路径。

### 5.13 清理已结束容器

```http
DELETE /api/v1/tasks/{run_id}/container
```

该接口只清理 Docker container，不删除：

```text
Linux_Task_API/data/<run_id>/
```

中的输入和计算结果。

---

## 6. 前端对接

### 6.1 设计输入

页面建议提供四个输入区域：

| 页面区域         | 示例内容                                                      |
| ---------------- | ------------------------------------------------------------- |
| 指定的固定值     | 设计对象、级数、膨胀比、进口总压、总温、进口流量等            |
| 待智能推荐的参数 | 反力度、速度比、ALF1、Rm1/Rm2、载荷系数、导叶弦长、动叶弦长等 |
| 次优的待推荐参数 | 转速、效率、SR_Loss、Gcv/Pcv/Tcv、Gcr/Pcr/Tcr 等              |
| 判定条件         | 叶高、AN²、Ma1、弦高比、Alf2 等约束                          |

Demo 中使用的完整示例为：

```text
指定的固定值：
设计对象：高压涡轮
涡轮级数：1级
涡轮膨胀比：1.8
进口总压：1080Kpa
总温：1913.64K
进口流量：1080.28kg/s

次优的待推荐参数：
转速、膨胀比、效率（0.9）、SR_Loss（0.75）、Gcv1(%)、Pcv1、Tcv1、Gcv2、Pcv2、Tcv2、Gcr1(%)、Pcr1、Tcr1、Gcr2、Pcr2、Tcr2

待智能推荐的参数：
反力度（0.3-0.55）、速度比（0.6-0.85）、ALF1（-60--80）、Rm1/Rm2（0.98-1.02）、载荷系数（0.5-2）、导叶弦长、动叶弦长

判定条件：
① 导叶、动叶高度H不能低于10mm
② AN^2值不能超过37*10^6
③ 涡轮导叶出口气流角度Ma1不大约1.5
④ 涡轮导叶高度/涡轮导叶弦长范围在1-3
⑤ 涡轮动叶出口气流角Alf2范围（-10-10）
```

点击“启动任务”时将四个输入框组合成以上文本，再调用：

```http
POST /api/v1/tasks
```

### 6.2 运行状态

页面顶部可展示：

```text
运行 ID
运行状态
当前阶段
优化轮次
BO 推荐批次数量
可行结果数量
计算成功/失败数量
当前评估情况
```

这些信息来自：

```http
GET /api/v1/tasks/{run_id}/progress
```

### 6.3 任务解析结果

`task-spec` 可用于核对 THNL 对设计任务的理解，建议展示：

```text
设计摘要
固定参数
待推荐参数
判定条件
未识别内容（存在时）
```

### 6.4 BO 推荐批次

BO 推荐批次区域用于解释算法每一轮“为什么推荐这一组参数范围/列表”，建议至少显示：

```text
序号
轮次
推荐批次 ID（源字段 candidate_id）
推荐理由
本轮参数列表/范围
```

数据来自：

```http
GET /api/v1/tasks/{run_id}/proposals
```

### 6.5 候选点

候选点区域用于累加展示 Evaluator 实际展开并返回的设计输入点。建议至少显示：

```text
序号
轮次
推荐批次 ID
point_index
input.*
```

数据来自：

```http
GET /api/v1/tasks/{run_id}/candidate-points
```

一个 BO 推荐批次可以对应多个候选点；因此前端不要把 `/proposals` 的一行理解成一个计算点。

### 6.6 评估结果

评估结果区域用于展示与候选点一一对应的 Windows Evaluator 计算输出。建议至少显示：

```text
序号
轮次
推荐批次 ID
point_index
output.*
message
passed
validation_failed_fields
```

数据来自：

```http
GET /api/v1/tasks/{run_id}/evaluations
```

### 6.7 Belief 文档

Belief 会随已有计算结果更新，页面在版本变化时重新读取：

```http
GET /api/v1/tasks/{run_id}/belief
```

Demo 直接按文本展示；正式页面可以使用 Markdown 组件渲染。

### 6.8 最终结果

当 `/progress` 返回：

```json
{"result_ready": true}
```

或任务状态为 `completed` 时，读取：

```http
GET /api/v1/tasks/{run_id}/result
```

建议展示停止原因、总评估结果数、可行结果数以及最终可行结果表。

### 6.9 页面数据更新

基础实现可以保持 REST 轮询：

```text
POST /tasks
    │
    ▼
保存 run_id
    │
    ▼
每约 2 秒 GET /progress
    │
    ├─ task 版本变化        → GET /task-spec
    ├─ proposals 版本变化   → GET /proposals
    ├─ evaluations 版本变化 → GET /candidate-points + GET /evaluations
    ├─ belief 版本变化      → GET /belief
    └─ result 版本变化      → GET /result
```

停止按钮调用：

```http
POST /api/v1/tasks/{run_id}/stop
```
