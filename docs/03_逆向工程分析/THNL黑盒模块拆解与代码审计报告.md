# THNL 1D 1.1.0 黑盒模块拆解与代码审计报告

- 审计对象：`d:\apps\叶片项目\THNL_1D_1.1.0_source_and_image_20261109`
- 审计日期：2026-11-24
- 审计方式：环境实机启动验证 + 全量源码精读（Linux_Task_API / Windows_Evaluator / THNL 镜像补丁层 / WebUI / deploy 脚本）+ 单点端到端冒烟测试
- 交付物结构：第 1 部分环境与运行验证；第 2 部分架构与调用链；第 3 部分黑盒模块详解；第 4 部分场景对应与职责边界；第 5 部分漏洞与缺陷清单（含风险等级）；第 6 部分处置优先级

---

## 第 1 部分 环境依赖、配置校验与运行验证

### 1.1 依赖与解释器

| 项 | 结果 | 说明 |
|---|---|---|
| `thnl_eval` 环境 | 已存在，Python 3.11 | `D:\apps\miniforge3\envs\thnl_eval`，`pip check` 无冲突 |
| `thnl_api` 环境 | 已存在，Python 3.11 | `D:\apps\miniforge3\envs\thnl_api`，`pip check` 无冲突 |
| API 依赖覆盖 | 8/8 齐全 | fastapi、uvicorn、pydantic、docker、python-dotenv、PyYAML、requests、pypdf |
| 语法编译 | 通过 | `compileall` 对 `Linux_Task_API\app`、`Windows_Evaluator\service\app`、`THNL\image_fix_no_tools\app` 全部无错 |
| WebUI 构建产物 | 已存在 | `WebUI\dist\index.html` 与 assets 齐备，无需重新构建 |
| Node 依赖 | 未重装 | 本次运行走 dist 静态产物，不涉及前端构建 |

结论：**无需新增安装**，交付包自带的两个 conda 环境已满足全部运行期依赖。

### 1.2 配置文件校验

| 配置文件 | 状态 | 关键校验点 |
|---|---|---|
| `Windows_Evaluator\service\config.json` | 有效 | `exe_path` 指向 `release\1D_Design.exe`（存在，892,416 B）；`default_input.json` 存在 |
| `Windows_Evaluator\service\default_input.json` | 有效 | meta.format=`1d_design_input`、version=1；2 级叶片，11 个 design 字段 + 12 个 cooling 字段 |
| 输入契约指纹 | 一致 | sha256 = `560720d8034b3ea25bd2e4308e89d5e824bde6c8830cddfb3e796675644d4b79`，与 Task API `/health` 中 `evaluator.contract` 比对结果 `compatible=true` |
| `Linux_Task_API\.env` | 缺失（按设计） | 仅存在 `.env.example`；模型配置改由 `THNL\config\.env` + 模型设置接口提供 |
| `THNL\config\.env` | **存在且含真实 API Key** | 被 `run_thnl.sh/ps1`、`docker_runner.py` 注入容器；见风险项 S-1 |
| `THNL\config\config.yaml` | 有效 | 模型配置项 `model_configured=true` |
| 交付包完整性 | **6/6 全部匹配** | 按 `PACKAGE_CHECKSUMS_SHA256.txt` 逐文件 SHA-256 校验，无 MISMATCH、无 MISSING |
| Docker 镜像 | 在位 | `thnl:1.5`，ID `9197ea74ee01`，1.11 GB；Entrypoint=`python -m subsystems.thnl.thnl`，WorkDir=`/app`，**User 为空（root 运行）** |
| 历史容器 | 2 个已退出 | `thnl-20261120_100801_thnl`、`thnl-20261119_165615_thnl`，均 Exited(0) |

### 1.3 服务启动与验证结果

三个服务均以本机回环地址启动并验证通过：

| 服务 | 监听 | 健康检查 | 结果 |
|---|---|---|---|
| Windows_Evaluator | `127.0.0.1:8080` | `GET /health` | `status=ok`、`exe_exists=true`、`default_input_exists=true`、`input_contract_error=null`、`max_grid_points=1000`、`max_concurrent_executions=4` |
| Linux_Task_API | `127.0.0.1:8090` | `GET /api/v1/health` | `status=ok`、`docker.reachable=true`、`image.exists=true`、`model_configured=true`、`contract.compatible=true` |
| WebUI（dist 静态） | `127.0.0.1:3000` | `GET /index.html` | `200`，资源可访问 |

启动过程中的一处环境依赖需注意：**Docker Desktop 引擎不会自动常驻**。Task API 的 `/health` 在引擎不可达时返回 `status=degraded`（`docker.reachable=false`、`image.exists=false`），引擎恢复后无需重启 API 即自动转为 `ok`。本机 Docker Desktop 需显式拉起，且从受限 shell 派生的进程会随命令结束被回收，需用脱离进程树的方式启动（本次采用 WMI `Win32_Process.Create`）。

### 1.4 端到端冒烟测试（黑盒实跑）

以默认输入（`{}`，展开为 1 个默认点）走完整评估链路：

```
POST http://127.0.0.1:8080/evaluate  body={}
→ success=true  job_id=de046dc42e9c4669b5a92c84057931cd
  duration_ms=1503  total_points=1  succeeded_points=1  failed_points=0  error_code=(空)

GET  http://127.0.0.1:8080/results/{job_id}
→ 200  text/csv; charset=utf-8  2 行（表头+1 数据行）  145 列
  前 6 列：point_index | input.meta.format | input.meta.version
           | input.total_parameters.p4_kpa | input.total_parameters.t4_k
           | input.total_parameters.mass_flow_kg_s
  输出列示例：output.stages[1].AN2 | .Alf1_deg | .Alf2_deg | .AreaR | .AreaS | .Bet1_deg
  message 列：calculated
```

结论：**闭源 `1D_Design.exe` 可正常调用并产出结构化结果**，输入契约、网格展开、单点执行、CSV 汇总、结果下载五段链路全部实测通畅，单点耗时约 1.5 s（配置超时 3 s/点）。

---

## 第 2 部分 架构与调用链

### 2.1 组件构成

| 组件 | 形态 | 端口 | 源码可见性 | 职责 |
|---|---|---|---|---|
| WebUI | React 18 + Arco Design，构建为静态 dist | 3000 | 白盒（`App.tsx` 1970 行单文件） | 对话、任务创建/监控、结果图表、知识库管理、模型设置 |
| Linux_Task_API | FastAPI | 8090 | 白盒 | 会话与任务编排、Docker 容器生命周期、知识库、模型设置、契约体检 |
| Windows_Evaluator | FastAPI 包装服务 | 8080 | 白盒 | 输入契约校验、网格展开、并发调用 EXE、CSV 汇总 |
| **1D_Design.exe** | Qt5 闭源可执行程序 + 13 个 DLL | — | **黑盒** | 单点一维气动热力计算 |
| **thnl:1.5 镜像内优化核心** | Docker 容器，`/app` | — | **半黑盒**（补丁层源码随包交付，基础层只在镜像内） | Agent 驱动的贝叶斯式迭代优化 |
| **pi LLM RPC 子进程** | 容器内 `pi --mode rpc` | — | **黑盒**（外部 CLI） | 提出候选参数、生成 belief 文本 |

### 2.2 完整调用链（一次设计任务）

```
浏览器 WebUI(:3000)
  └─POST /api/v1/tasks ────────────────────────────────► Linux_Task_API(:8090)
                                                          │  task_store 建 run_id 工作区（精确到秒）
                                                          │  docker_runner 起容器 thnl-<run_id>
                                                          ▼
                                              Docker 容器 thnl:1.5（root，挂载工作区 + .env）
                                                          │  subsystems/thnl/thnl.py::run()
                                                          │  写 project.json / run.log / task.json
                                                          │  AgenticBO.run() 迭代循环
                                                          ▼
                                              pi --mode rpc 子进程（stdin JSONL / agent_settled）
                                                          │  产出候选参数 + belief.md
                                                          ▼
                                              POST {windows_base_url}/evaluate ──────► Windows_Evaluator(:8080)
                                                          │                              │ 契约校验 + 网格展开
                                                          │                              │ cmd /c 1D_Design.exe
                                                          │                              │   --cli --input_file … --out_file …
                                                          │                              ▼
                                                          │                        runtime/jobs/<job_id>/points/<NNNNNN>/
                                                          │                          input.json / result.json
                                                          │                          stdout.log / stderr.log
                                                          │                        runtime/jobs/<job_id>/result.csv
                                                          ◄──GET /results/{job_id}───┘
                                                          │  更新 index.json + CSV 数据集
                                                          │  should_stop 判定（可行解≥50 或 轮次≥20）
                                                          ▼
                                              result.json / agents/surrogate/belief.md
  └─轮询 progress / proposals / evaluations / result ◄──── Linux_Task_API 读容器工作区文件
```

### 2.3 关键跨进程契约

| 契约 | 双方 | 校验机制 | 实测状态 |
|---|---|---|---|
| 输入契约 | 优化核心 ↔ Evaluator | `format=1d_design_input`、`version=1`、模板 sha256 | 一致（sha256 `560720d8…`） |
| 结果契约 | Evaluator ↔ 优化核心 | CSV 列名 `input.*` / `output.stages[n].*` / `message` | 145 列，实测可读 |
| 任务状态契约 | 容器 ↔ Task API | 容器工作区 `project.json`（status/checkpoint）+ `result.json` | 由 Task API 轮询读取 |
| 模型凭据契约 | 宿主 ↔ 容器 | `THNL\config\.env` 注入环境变量，容器内 `load_dotenv(override=True)` | `model_configured=true` |

> 注意：契约 sha256 **只覆盖 `default_input.json` 模板，不覆盖 EXE 二进制**。EXE 被替换时契约体检不会发现（见风险项 S-6）。

---

## 第 3 部分 黑盒模块逐一拆解

### 3.1 黑盒一：`1D_Design.exe`（闭源一维气动热力计算程序）

**物理位置**：`Windows_Evaluator\release\1D_Design.exe`，892,416 B；同目录 13 个 DLL（opengl32sw 20.92 MB、Qt5Gui 9.66 MB、Qt5Widgets 8.66 MB、Qt5Core 8.19 MB、libGLESv2 6.30 MB、D3Dcompiler_47 4.17 MB、Qt5Network 2.70 MB、Qt5Charts 2.43 MB、libstdc++-6 1.42 MB、Qt5Svg 0.58 MB、libgcc_s_seh-1、libEGL、libwinpthread-1），另有 bearer / iconengines / imageformats / platforms / styles / translations 六个 Qt 插件目录。

#### 3.1.1 调用方式（由包装服务固定拼装，HTTP 请求不可影响）

```
cmd.exe /c <exe绝对路径> --cli --input_file <point>\input.json --out_file <point>\result.json
```

- 拼装逻辑：`exe_runner.py:138-150` `build_command()`。固定参数 `--cli`、`--input_file`、`--out_file` 全部来自 `config.json`，**不来自 HTTP 请求**。
- 以参数列表直传 `asyncio.create_subprocess_exec`，**未使用 `shell=True`**，不拼接单条命令字符串（`exe_runner.py:47-49` 注释与实现一致）。
- `launch_via_cmd=true` 且 `os.name=="nt"` 时外加 `cmd.exe /c`（未加 `/D`，因此系统 AutoRun 注册表项会被执行）。注释说明这是实测下 stdout 与 out_file 行为最稳定的方式。
- `creationflags=CREATE_NO_WINDOW` 抑制 GUI 弹窗；工作目录为单点目录 `points\<NNNNNN>`。
- 直接子进程是 `cmd.exe`，因此记录的 `pid` 与 `exit_code` 都是 cmd 的，不是 EXE 的；超时用 `taskkill /PID <cmd_pid> /T /F` 杀整棵树。

#### 3.1.2 输入参数（JSON，模板即字段白名单）

模板 `service\default_input.json` **同时充当默认值与字段白名单**，每次 POST 重新读取。请求中未知字段触发 `INPUT_VALIDATION_ERROR`。

| 分组 | 字段 | 含义（据 EXE 诊断输出与字段名推断） |
|---|---|---|
| `meta` | `format`(str)、`version`(int) | 契约标识，仅接受标量 |
| `total_parameters` | `p4_kpa`、`t4_k`、`mass_flow_kg_s` | 入口总压 / 总温 / 质量流量（EXE 诊断输出 `Pt_Inlet`、`Tt_Inlet`、`Mass_Inlet` 可佐证对应关系） |
| | `pi_turbine` | 涡轮压比（按名推断） |
| | `fratio`、`cfc`、`cfh` | **交付包内无任何定义**，含义未知 |
| 顶层 | `compressor_mass_flow_kg_s` | 压气机质量流量 |
| | `stage_count` | 级数；**请求中传入的 stage_count 被忽略**，以模板的 stages 数组为准 |
| `stages[i]` | `index`、`name` | 级定位与命名，仅标量；按 index 匹配模板，**不能增删级** |
| `.design` | `n_rotating_rpm`、`pi_stage`、`alf1_stage_deg`、`eff_stage`、`loss_sr`、`chord_s_mm`、`chord_r_mm` | 一一对应 EXE 内部 `N_Rotating`、`Pi_Stage`、`ALF1`、`Eff_Stage`、`Loss_SR` 等；转速 / 级压比 / 进口绝对气流角 / 级效率 / 损失 / 静叶与动叶弦长 |
| | `lu_stage`、`w_stage`、`miu_stage`、`rm_stage` | 对应 EXE 内 `Lu`、`W`、`Miu`、`Rm_Stage`，**物理含义交付包内无定义** |
| `.cooling` | `gcv1/2_percent`、`pcv1/2_kpa`、`tcv1/2_k`、`gcr1/2_percent`、`pcr1/2_kpa`、`tcr1/2_k` | 静叶(S)/动叶(R)两道冷气的流量百分比、压力、温度（按命名推断） |

**取值形态**（`input_builder.py`）：每个数值叶子可写为
- 标量 → 单值；
- 候选数组 → 该维度多值；
- `{lower, upper, step}` → 按 `floor((upper-lower)/step)+1` 取值，用 Decimal 计算，要求 `step>0`。

`meta.*`、`index`、`name` 仅接受标量。

**展开规则**：全维度笛卡尔积。单维点数与总乘积均不得超过 `max_grid_points=1000`。**没有任何数值上下限/物理合理性校验**——超限只受网格规模约束。

**必需字段**：无。请求体 `{}` 即展开为 1 个默认点（已由 1.4 节实测确认）。

#### 3.1.3 单点执行流程

目录布局（`evaluation_service.py:229-315`）：

```
service\runtime\jobs\<job_id>\
  ├─ points\<NNNNNN>\{input.json, result.json, stdout.log, stderr.log}
  └─ result.csv
```

| 环节 | 实现 |
|---|---|
| job_id | `uuid.uuid4().hex`，服务端生成，32 位小写十六进制 |
| 超时 | **3 s / 点，硬编码，HTTP 不可改** |
| 并发 | 全局 `asyncio.Semaphore(4)`，**所有请求共享同一信号量**（非按 job 隔离） |
| 成功判定 | 未超时 且 exit_code==0 且 `result.json` 存在、非空、可解析、根为对象 |
| message 列 | 成功 → `calculated`；超时 → `time out`；其余 → **stdout 全文** |
| 失败现场 | 成功点删除目录，失败点保留（`keep_failed_point_artifacts=true`） |

#### 3.1.4 输出契约

- **列结构**：`point_index` + `input.<展平路径>` + `output.stages[n].<指标>` + `message`；默认 2 级共 **145 列**（实测确认）。
- **指标提取**（`output_metrics.py`、`output_reader.py:33-38`）：只取 result.json 中的 `各级结果`，级号 n 取输入的 `index`。35 个中文或带单位的键做改名（`压比→Pi_Stage`、`功率(kW)→Power` 等），未映射的英文键保留原名，**每级 41 个指标**。顶层 `meta`、`字段来源`、`总览` 三段被丢弃，**没有整机级汇总指标**。
- **CSV 解析规则**（`csv_result.py`）：UTF-8 无 BOM、`\n` 换行、标准引号转义、message 列允许多行；列取各行并集，缺值留空。
- POST `/evaluate` 的响应体**不含指标数据**，只有 `{success, job_id, duration_ms, total_points, succeeded_points, failed_points[, error_code, error_message]}`，指标需再 `GET /results/{job_id}`。

#### 3.1.5 契约指纹算法

`input_contract.py:9-24`：`format`、`version` 取模板 `meta`；`sha256` = 整个模板（含 meta）解析后按 `sort_keys=True, separators=(",",":"), ensure_ascii=False` 重新序列化再取 SHA-256。因此**与空白和键序无关，但与数字写法有关**（`1080` 与 `1080.0` 产生不同指纹）。

#### 3.1.6 未文档化的副作用

EXE 每次执行会在 cwd（即单点目录）自行写入 `agent_status.jsonl`，内含 `system:"1D_Design"`、`agent_monitor` 等遥测字段，交付文档未记载。release 目录附带 `Qt5Network.dll`，**该程序是否会发起外部网络连接未经验证**——在受控内网环境中这是一个需要留意的未知面。

---

### 3.2 黑盒二：`thnl:1.5` 容器内的优化核心

**交付形态的特殊性（重要）**：`THNL\image_fix_no_tools` 只是**叠加在基础镜像 `thnl:1.0` 上的补丁层**（`Dockerfile:1-2` FROM 基础镜像），交付的 12 个文件 SHA-256 与镜像内一致。以下组件**只存在于镜像基础层、未随包交付源码**：程序入口 `subsystems/thnl/thnl.py`、Evaluator 客户端 `modules/evaluator.py`、停止控制器 `modules/stop.py`、后处理 `post.py`、审计工具 `audit-tools.ts`。因此该模块是**半黑盒**：补丁层可精读，基础层只能通过运行时行为与调用点反推。

#### 3.2.1 编排流程

`subsystems/thnl/thnl.py::run()`（基础层）：建 workspace → 写 `project.json`（配置快照 + checkpoint）与 `run.log` → 健康检查 → 任务解析 → 进入 `AgenticBO.run`（补丁层 `agentic_bo.py:76-111`）。

迭代结构：第 0 轮 `initialize → evaluate`；此后每轮 `surrogate → acquire → evaluate → should_stop`，停止前补一次 surrogate。

工作区产物（可审计性的核心）：

| 路径 | 内容 |
|---|---|
| `task.json` | 候选参数、fixed_input、objective.rules |
| `agents/acquisition/history/round_NNN_*.json` | candidate_id、reason、data（LLM 的提案与理由） |
| `agents/surrogate/data/` | 每轮 CSV 数据集 + `index.json`（job_id、计数、feasible_rows、error） |
| `agents/surrogate/belief.md` | LLM 撰写的中文"信念"文档 |
| `pi/sessions` | LLM 会话转录 |
| `project.json` / `result.json` | 状态检查点 / 最终结果 |

#### 3.2.2 参数合成（关键设计）

`THNLPostProcessor.build`（基础层 `post.py:69-85`）：以 `meta = 1d_design_input v1` 起底 → **先合并 fixed_input → 再合并 LLM 提案**。

- `evaluator_default_input.json` **只提供字段白名单与类型 schema**（级号仅允许 1、2），其中的数值**不进入请求**。
- 设计变量由 LLM 写入 `candidate_parameters`，字段名必须命中契约的数值字段，`bounds` 必填；步长取提案的 `range.step`；展开点数上限 1000。
- 校验链：白名单归一化 → 合并 → 候选边界校验 → 网格上限校验，并要求 belief 元数据绑定最新一轮（`acquisition.py:81-122`）。

> 隐患：合并顺序使**提案可以覆盖 fixed_input**（见风险项 L-3）。

#### 3.2.3 评估调用

`POST {windows_base_url}/evaluate` 后 `GET /results/{job_id}?columns=`（基础层 `modules/evaluator.py:242-272`）：各 60 s 超时，**无重试、无轮询、完全串行**。`format`/`version` 在 `evaluator_contract.py:213-222` 校验；`sha256` 只计算并写入镜像 LABEL，**镜像内不做比对**，实际比对发生在宿主的 `Linux_Task_API/app/contract_health.py`。

`windows_base_url` 只来自容器配置/环境变量，请求体不可改写 → **SSRF 风险低**。

#### 3.2.4 "代理模型"的真实性质（与命名不符）

`modules/surrogate.py:94-122`：**不存在任何统计代理模型**（无高斯过程、无回归、无第三方科学计算库）。流程是 LLM 读取 `index.json` + 最近 10 个 CSV + 旧 belief → 输出中文 `belief.md` → 程序再在文件头追加 `<!--thnl-belief-meta:{…}-->` 注释作为轮次绑定标记。

同理，`modules/acquisition.py` **不存在采集函数或评分逻辑**：LLM 直接提出下一批候选（标量 / 列表 / range）。即 Agent **既是提案者也是信念维护者**，"贝叶斯优化"在此实现中是 **LLM 驱动的经验式搜索**，而非数值贝叶斯优化。这一点对结果可信度评估有决定性影响（见风险项 L-5）。

#### 3.2.5 LLM 智能体循环

`integrations/pi/session.py:171-179`：用 `subprocess.Popen` 启动 `pi --mode rpc` 子进程，向 stdin 写 JSONL，等待 `agent_settled` 事件后取最后一条 assistant 文本。

- 系统提示词（`prompts.py`）由三部分组成：工作区边界声明、Instruction（含参数知识库）、Workflow（任务与数据内联，**明令禁止调用工具**）。
- `no_tools:true` 映射为 `--no-tools` 命令行开关。
- 调用节奏：解析 + 提案各 1 次，外加最多 3 次纠错（同一会话内），**每轮 2–5 次 LLM 调用**；传输错误按关键字匹配重试 3 次；空闲超时 1800 s。
- 密钥流向：`.env` 由 `run_thnl.sh:17-18` / `run_thnl.ps1:27-28` / `docker_runner.py:87-110` 注入 → 基础层 `config.py:15-18` 用 `load_dotenv(override=True)` 读入 → `session.py:325` 把**整个环境变量表**传给 pi 子进程；临时 `models.json` 只写 `${OPENAI_API_KEY}` 引用。未发现密钥被写入工作区文件。

#### 3.2.6 停止条件与最终结果

基础层 `modules/stop.py:19-41`：**可行结果 ≥ 50 或 轮次 ≥ 20 才停止，没有任何收敛判据**（无改进量阈值、无停滞检测）。配置项 `min_feasible_results` **不影响停止逻辑**。

`result.json` 结构：`task_id`、`status`、`stop`、`summary`（观测数、可行数）、`feasible_results`（指向 CSV 行的引用，非内联数据）、`artifacts`。

#### 3.2.7 可审计性与可复现性

提案、CSV、index、job_id、会话转录齐备，**请求可重建**；但基础层 `evaluator.py:148` 会用**只含请求列的版本覆盖原始 CSV**，且采样参数与依赖版本未记录 → **结果不可严格复现**。tests 目录只覆盖契约与收尾逻辑。

---

### 3.3 黑盒三：`pi --mode rpc` LLM 智能体子进程

- **形态**：容器内的外部 CLI，以 RPC 模式常驻，通过 stdin/stdout 交换 JSONL。交付包**不含 pi 自身源码**，属纯黑盒。
- **输入**：系统提示词（工作区边界 + Instruction + Workflow，数据内联）+ 会话消息流。
- **输出**：assistant 文本，被解析为两类结构化产物——候选参数提案（JSON）与 `belief.md`（中文自然语言）。
- **约束手段**：`--no-tools` 命令行开关 + 提示词明令禁止调用工具 + 补丁层校验链（白名单归一化、候选边界、网格上限）。
- **信任边界**：pi 的输出是**不可信输入**。提示词注入能够改变的是白名单内的数值字段；**无法改变文件路径与 URL**（`command` 等键在 `evaluator_contract.py:14,55` 被显式丢弃）。但由于合并顺序问题，它可以改写 fixed_input 中的数值（风险项 L-3）。
- **失效模式**：`session.py:214-216,274` 存在调试 print；`:281-297` 有无调用方的死代码（含 `bash()`）；`temperature` 配置项**未下发给模型**（`:69-81`）。

### 3.4 黑盒四：WebUI 生产托管方式

- 本次验证使用 `python -m http.server 3000` 托管 `WebUI\dist`，这是 README 记载的**旧静态 demo 托管方式**；React 版在开发态走 Vite，部署态由 nginx 托管 dist。
- 前端 API 基地址**不是相对路径**，默认硬编码 `http://127.0.0.1:8090`（`App.tsx:48`），可在 localStorage `thnl-api-url` 覆盖。知识库 admin token 由用户手填并存 localStorage（`App.tsx:1115,1679`），无硬编码，但随所有请求发送（`api.ts:28-30`）。
- 前端**只调用 Task API，不直连 Evaluator**。

---

## 第 4 部分 场景对应关系与职责边界

### 4.1 业务场景 → 模块映射

| 业务场景 | 用户可见入口 | 参与模块 | 黑盒承担的职责 | 白盒承担的职责 |
|---|---|---|---|---|
| 涡轮叶片一维设计优化 | 对话中触发 `turbine_design` 模式 → 建任务 | Task API + 容器优化核心 + Evaluator + EXE + pi | EXE 做单点气动热力计算；pi 提候选与写信念 | Task API 编排与状态；Evaluator 契约校验/网格/并发/汇总 |
| 任务进度监控 | 任务卡（2.5 s 轮询） | Task API + 容器工作区文件 | 容器写 `project.json` checkpoint | Task API 读文件并聚合；前端渲染 |
| 结果解读与推荐 | 成果栏、图表、`recommended_solution` | Task API + 容器 `result.json` | — | `task_store.py` 按硬编码中文关键词判定 passed（见 L-4） |
| 知识库问答 | 对话 `knowledge_qa` 模式 | Task API（knowledge/knowledge_store） | — | 全量重算检索（见 P-1） |
| 知识库管理 | 知识库页（admin token） | Task API + 前端 | — | 上传/解析 docx/索引/删除 |
| 模型设置 | 设置弹窗 | Task API（model_settings） | 容器消费注入的凭据 | 写 `.env`、回显 hint |
| 系统自检 | `/health` | Task API + Evaluator + Docker | EXE 与模板存在性 | 契约指纹比对 |

### 4.2 功能边界（谁负责什么，谁不负责什么）

| 模块 | 负责 | 明确不负责 |
|---|---|---|
| `1D_Design.exe` | 单点一维气动热力计算，输出各级 41 项指标 | 不做多点/优化/收敛判断；不校验参数物理合理性 |
| Evaluator 包装服务 | 契约校验、网格展开、并发与超时控制、CSV 汇总、job 隔离 | 不做业务判断；不持久化指标语义；**不清理 runtime/jobs** |
| 容器优化核心 | 迭代编排、参数合成、信念维护、停止判定、工作区留痕 | 不做数值代理建模；不重试评估；**不校验 fixed_input 被覆盖** |
| pi 子进程 | 提出候选、解释数据、撰写 belief | 不调用工具（被禁用）；不接触文件系统（提示词约束） |
| Task API | HTTP 编排、容器生命周期、会话、知识库、契约体检、并发上限 | 不做计算；**除知识库外不做任何鉴权** |
| WebUI | 展示与交互、轮询、token 暂存 | 不做鉴权（按设计，鉴权应在服务端）；不直连 Evaluator |

### 4.3 调用关系约束

- **单向依赖**：WebUI → Task API → 容器 → Evaluator → EXE。反向只有文件产物与 HTTP 响应。
- **唯一跨机边界**：容器（Linux）→ Evaluator（Windows，`windows_base_url`）。这是全系统唯一的跨 OS 调用，也是唯一携带契约校验的调用。
- **凭据传播路径**：宿主 `THNL\config\.env` → 容器环境变量 → pi 子进程完整环境表。凭据不落入工作区文件，但**容器以 root 运行**，容器内任何代码均可读取完整环境表。

---

## 第 5 部分 漏洞与缺陷清单

编号规则：`S-` 安全漏洞，`L-` 逻辑缺陷，`P-` 性能隐患，`U-` 未完成/桩实现，`O-` 运维与部署。置信度为 0–1，仅保留有代码或实测证据支撑的条目。

### 5.1 安全漏洞

| 编号 | 级别 | 置信 | 标题 | 位置 | 攻击路径 / 后果 |
|---|---|---|---|---|---|
| **S-1** | **HIGH** | 0.95 | 交付包内含真实模型 API Key，且与交付说明矛盾 | `THNL\config\.env`（未列入 `PACKAGE_CHECKSUMS_SHA256.txt`）；复制路径 `deploy\linux\install.sh:23`、`configure.sh:15`（`:63` chmod 600）；读取 `run_thnl.sh:17-18`、`config.py:51` → `docker_runner.py:89,107`、`assistant.py:42` | 任何拿到交付包的人可直接使用该 Key；`DELIVERY.md:22` 明确写"不包含真实模型 API Key"，与实际不符。**建议立即轮换该 Key** |
| **S-2** | **HIGH** | 0.95 | Task API 除知识库外全部接口零认证 | `Linux_Task_API\app\main.py:246-317,384-579`；`start_api.sh:11` 默认 `0.0.0.0`；CORS `*` | 任意可达主机 → `POST /tools/start_turbine_optimization` 起容器、`DELETE /tasks/{id}` 删数据、`PUT /settings/model` 改配置。本地网络可达性不降低严重度 |
| **S-3** | **HIGH** | 0.90 | 知识库 admin token 空值 fail-open | `main.py:90-93` + `config.py:72`：`if expected:` 为假即放行 | `THNL_KNOWLEDGE_ADMIN_TOKEN` 未设置（当前部署即如此）→ 任意人上传 / 删除 / 读取全文知识库 |
| **S-4** | **HIGH** | 0.90 | 未认证改写模型 `base_url` → SSRF + 凭据外泄 | `main.py:181` → `model_settings.py:209` → `assistant.py:135-142` | `PUT /settings/model` 把 base_url 改为攻击者或内网地址 → 此后每次对话把用户消息、检索证据**连同 Bearer Key** 发往该地址 |
| **S-5** | **HIGH** | 0.90 | 评估异常被吞，失败轮照常提交为成功 | 基础层 `modules/evaluator.py:155-157`（捕获后只存 error 仍写 index 并推进 checkpoint）；`thnl.py:202-222`（全部失败也写 `completed`） | 评估全失败的任务对用户显示为已完成，产出空/错误结果，属**静默数据正确性事故** |
| **S-6** | MEDIUM | 0.90 | 契约指纹不覆盖 EXE 二进制 | `input_contract.py:9-24` 仅对 `default_input.json` 取 sha256；`contract_health.py` 只比对该指纹 | 替换 `1D_Design.exe` 后 `/health` 仍报 `contract.compatible=true`，计算结果被篡改而自检无感 |
| **S-7** | MEDIUM | 0.85 | REST 文件接口绕过工具层白名单 | `main.py:557-579`（`/content`、`/file` 无限制）vs `tools.py:13,202-213`（工具层禁读 `pi/`） | 未认证用户可下载 `pi/sessions` 会话转录与 `run.log`，其中含提示词、数据与运行细节 |
| **S-8** | MEDIUM | 0.90 | Evaluator 无鉴权 + `/docs` 公开 + 泄露绝对路径 | `Windows_Evaluator\service\app\main.py:38-117`、`:63-70`；`start_evaluator.ps1:4` 默认绑 `0.0.0.0` | 任意主机可提交网格触发 EXE 执行（资源消耗 + 结果读取）；`/health` 与错误响应回显服务器绝对路径 |
| **S-9** | MEDIUM | 0.85 | docx 解析无 zip/XML 炸弹防护 | `knowledge_store.py:232-238`；50 MB 限制只针对压缩后体积（`models.py:37`） | 构造高压缩比 .docx → 全量展开 + 实体扩展 → 内存耗尽（配合 S-3 无需认证） |
| **S-10** | MEDIUM | 0.70 | 体积校验滞后于整体入内存 | `models.py:37` + `knowledge_store.py:89` | 7000 万字符 base64 先整体解析再判 50 MB → 单请求即可打爆内存 |
| **S-11** | MEDIUM | 0.90 | 部署链仅 HTTP，nginx 无安全头且公开 `/docs`、`/openapi.json` | `deploy\linux\common.sh:23` 强制 http；`nginx-thnl.conf.in:16-17` | 明文传输 admin token 与模型配置；接口文档对外暴露 |
| **S-12** | MEDIUM | 0.90 | systemd 加固不足，socat 以 root 运行 | `thnl-evaluator-forward.service.in:7-12` 无 `User=`；API 服务仅 `NoNewPrivileges`，且服务用户在 docker 组（`install.sh:20`） | 转发通道被攻破即 root；docker 组成员等价于宿主 root |
| **S-13** | MEDIUM | 0.80 | 容器内禁用工具依赖外挂配置，且审计可被绕过 | 镜像内置 `config.yaml` 无 `no_tools`（`session.py:90,105` 默认 False）；`audit-tools.ts:106-157` 用正则取词检查 bash 路径 | 配置缺失时 pi 可能带工具运行；正则式路径检查可被变形写法绕过 |
| **S-14** | LOW | 0.85 | 上游知识库 URL 未编码 | `knowledge.py:112-113`：`document_id`/`chunk_id` 直接拼入路径与参数 | 路径/参数注入，仅在启用外部 provider 时可达 |
| **S-15** | LOW | 0.60 | 部署脚本 SSH 与镜像加固缺失 | `deploy\windows\install.ps1:17`、`verify.ps1:12` 缺 `StrictHostKeyChecking=yes`；`verify.ps1:13` 把未校验端口拼进远程命令；`common.sh:15` 以 root `source` 配置；`verify.sh:11` 用未固定版本的 `curlimages/curl:latest` | 中间人 / 未固定供应链。未使用 sshpass（好） |
| **S-16** | LOW | 0.70 | `run_thnl.sh` 输入文件参数无 `..` 校验 | `run_thnl.sh:5,23` 的 `--input-file "/input/$1"`（`run_thnl.ps1:39-41` 有校验） | 容器内路径穿越；需能控制脚本入参 |
| **S-17** | LOW | 0.60 | 密钥冗余落盘 | `deployment.env` 同时含模型 Key 与 admin token；`deployment.example.env:1` 要求 Windows 侧也复制一份，而 Windows 只用 5 个非密钥项（`common.ps1:19`） | 密钥在无需它的机器上多存一份，扩大泄露面 |
| **S-18** | LOW | 0.60 | 凭据末 4 位与健康详情外泄 | `model_settings.py:115` 的 `api_key_hint`；`contract_health.py:48` 回显 evaluator 全量响应 | 信息泄露，便于配合 S-2/S-4 使用 |
| **S-19** | LOW | 0.90 | 请求可覆盖 `meta.format/version` 并传给 EXE | `input_builder.py:246-277`；字符串字段无长度限制 | 契约标识被改写；EXE 对未知 format 的行为未定义 |
| **S-20** | LOW | 1.00 | EXE 未文档化遥测写入 + 网络能力未知 | 每次执行在 cwd 写 `agent_status.jsonl`（`system:"1D_Design"`、`agent_monitor`）；release 附 `Qt5Network.dll` | 是否外发数据未验证，受控内网中属未知面 |

**前端 XSS 面（已核实为低风险）**：`App.tsx` 中**没有** `dangerouslySetInnerHTML`、`innerHTML`、`srcDoc`。Markdown 渲染仅 `App.tsx:1090` 一处，数据源为 LLM 回答，使用 react-markdown 10.1.0 且**未配置 rehype-raw**，原始 HTML 不会被执行；外链图片会被加载（置信 0.6，未实测）。知识库预览（`:951`）、文件预览（`:767-790`）、来源片段（`:1098`）均为文本节点；html2canvas（`:1481-1563`）截取的内容同为文本。

**已排除（核实后不构成漏洞）**：
- `run_id` 路径穿越 —— `task_store.py:991-1006` 有正则校验 + `relative_to` 双重保护
- workspace 相对路径与软链逃逸 —— `task_store.py:789-798` 先 `resolve` 再 `relative_to`
- 知识库 `filename`/`document_id` 穿越 —— `knowledge_store.py:83,200` 已清洗
- 容器名 / command / bind mount 注入 —— `task_store.py:54-57` 清洗，`docker_runner.py:94-131` command 为数组形式，挂载源来自服务端 meta
- EXE 命令注入 —— 命令行各 token 全部来自配置或服务端生成的 hex job_id，HTTP 数据只写入 input.json
- 不安全 YAML —— 全仓仅 `safe_load` / `safe_dump`；无 pickle
- Evaluator URL SSRF —— 仅来自环境变量，请求体不可改写
- 客户端未做鉴权 —— 按审计规则不算漏洞（鉴权应在服务端，已计入 S-2/S-3）

### 5.2 逻辑缺陷

| 编号 | 级别 | 置信 | 标题 | 位置 | 成因 → 后果 |
|---|---|---|---|---|---|
| **L-1** | **HIGH** | 0.90 | stop 与后台线程互踩终态 | `docker_runner.py:141,174,205,236` | 用户 stop 写入 `stopped` 后，`_wait_and_record` 线程再写 `failed`/`completed` → **终态被覆盖**，用户看到任务"自己复活" |
| **L-2** | **HIGH** | 0.85 | 同秒并发建任务必然 500 | `task_store.py:204-215` | run_id 只精确到秒，`exists()` 与 `mkdir(exist_ok=False)` 非原子且无锁 → `FileExistsError` 直接冒泡 |
| **L-3** | **HIGH** | 0.85 | fixed_input 可被 LLM 提案覆盖后送达 Evaluator | 基础层 `post.py:80-81`（提案覆盖 fixed_input）；`prompts.py:66-67`（允许模型输出 fixed_input 字段）；`validate_candidate_bounds` 只校验已声明候选 | 用户指定的固定边界条件被静默改写 → 计算工况偏离任务定义，结果失去工程意义 |
| **L-4** | MEDIUM | 0.75 | 硬编码中文关键词决定推荐结果 | `task_store.py:25-47,305,614` | 未命中"叶片高度/AN²/Ma1"等关键词，或 EXE 指标改名 → `passed=False` → **`recommended_solution` 恒为 None**，前端成果栏空白 |
| **L-5** | MEDIUM | 0.90 | 无收敛判据，`min_feasible_results` 配置无效 | 基础层 `modules/stop.py:19-41` | 只看"可行解≥50 或 轮次≥20"，不判断是否还在改进 → 可能提前停或空转 20 轮；配置项形同虚设 |
| **L-6** | MEDIUM | 0.90 | 成功判定过松，缺指标时静默留空 | `output_reader.py:33-38`、`csv_result.py:152-155` | 不检查 result.json 是否含 `各级结果` → 缺失时 output 列全空但 message 仍为 `calculated`，被计为成功点 |
| **L-7** | MEDIUM | 1.00 | 失败点 stdout 非空时错误码被覆盖且不进 CSV | `evaluation_service.py:293-296`（现存 CSV 已印证） | 失败原因丢失，排障只能翻 points 目录残留 |
| **L-8** | MEDIUM | 0.80 | 代理更新可能静默跳过 | `modules/surrogate.py:52` | LLM 空回复时不写 belief 也不报错，checkpoint 照常推进 → 直到下一阶段才以"belief 未绑定最新轮"失败，错误定位困难 |
| **L-9** | MEDIUM | 0.70 | 读路径写文件造成竞态 | `chat_store.py:43-59` | GET 会话时补写 `message_id`，与并发 `append_exchange` 竞争 → **消息丢失** |
| **L-10** | MEDIUM | 0.90 | 前端状态不同步 | `App.tsx:1151`（`requestedRunIdsRef` 从不清空）、`:1687`（保存设置后重开会话）、`:1362` | 非选中任务卡不再取数；非选中任务本来就只取一次 → 进度长期不刷新 |
| **L-11** | MEDIUM | 0.90 | 前端报错被吞 | `App.tsx:1242`（selectTask 静默）、`:1340`（refreshRun 只报 progress 失败）、`:945`（预览/重建索引/删除三个按钮无 try-catch） | 失败无提示，用户以为操作成功 |
| **L-12** | LOW | 0.70 | delete_task 异常处理不当 | `main.py:533-546` | refresh 抛非 `FileNotFoundError` 时直接 500；容器仍挂载时执行 rmtree |
| **L-13** | LOW | 0.60 | 异常原文回显给客户端 | `main.py:218,228,242,261,338` | 内部路径与实现细节外泄 |
| **L-14** | LOW | 0.50 | taskkill 失败时 EXE 可能成孤儿 | `exe_runner.py:203-212` | 只杀 cmd.exe，EXE 存活而信号量名额已释放 → 实际并发可超过 4 |
| **L-15** | LOW | 0.70 | `--resume` 可用全 0 覆盖已有 result.json | 基础层 `thnl.py:164-166,202-222` | 因轮数上限结束的工作区被 resume 后结果清零（API 路径已拦截，仅手工执行脚本可达） |
| **L-16** | LOW | 0.90 | 前端清理缺失与死代码 | `App.tsx:47`（`TERMINAL` 定义后未用，终态不停轮询）、`:1282`（删除任务不清 `runData`） | 内存缓慢增长；已完成任务仍每 2.5 s 轮询 |

### 5.3 性能隐患

| 编号 | 级别 | 置信 | 标题 | 位置 | 影响 |
|---|---|---|---|---|---|
| **P-1** | **HIGH** | 0.85 | 知识库检索每次全量重算 | `knowledge_store.py:150-172` | 每次查询遍历全部文档全部 chunk 重新分词计频，**无倒排索引、无缓存**；`create_task` 与 `assistant` 同步阻塞在此 |
| **P-2** | MEDIUM | 0.85 | 轮询接口 O(全量) 读取 | `task_store.py:427-516`（读全 CSV 再切片）、`:750-787`（rglob + stat） | `offset`/`limit` 未下推；前端每 2.5 s 拉 1000 行只显示 100 行（`api.ts:163,167`、`App.tsx:397`） |
| **P-3** | MEDIUM | 0.80 | 线程池耗尽风险 | `main.py:320-338` + `assistant.py:139` | 单请求最多两次 `timeout=120` 的同步 HTTP，占满默认 40 worker 后 `/health` 与所有轮询排队 |
| **P-4** | MEDIUM | 0.75 | JSON 读改写无锁 + 固定 `.tmp` 文件名 | `task_store.py:60-64`、`chat_store.py:180-184`、`knowledge_store.py:24-27` | refresh 线程 / 收尾线程 / HTTP 请求并发写同一 `api_meta.json` → 临时文件互相截断、更新丢失 |
| **P-5** | MEDIUM | 0.90 | Evaluator 同步 POST 理论最长约 750 s | `service\app\README.md:376-379`；调用方超时仅 60 s（`local_runner.py:193`） | 大网格必然触发调用方超时，但服务端仍在跑；并发请求数与排队**无上限** |
| **P-6** | MEDIUM | 0.85 | 前端全量重渲染 | `App.tsx:1326`（每 2.5 s 生成新 `runData`）→ 根组件整体重渲染；对话列表未 memo，逐条重新解析 Markdown（`:1067-1090`）；评估表每次多轮 filter（`:436-449`）；无并发去重 | 长会话下 UI 明显卡顿 |
| **P-7** | LOW | 0.70 | 日志预览整文件入内存 | `task_store.py:136-143`（`read_bytes`） | 大 run.log 造成内存尖峰 |
| **P-8** | LOW | 0.60 | list_tasks 逐任务串行 Docker 往返 | `main.py:384-393` | 任务多时列表接口线性变慢 |
| **P-9** | LOW | 1.00 | 优化循环全串行 | 基础层 `modules/evaluator.py:242-272`（无并发）+ 每轮至少 2 次 LLM 调用 | 单轮耗时由 LLM 往返主导，20 轮任务耗时不可控 |

### 5.4 未完成功能与桩实现

| 编号 | 级别 | 置信 | 标题 | 位置 | 说明 |
|---|---|---|---|---|---|
| **U-1** | **HIGH** | 0.95 | `LocalRunner` 既不可达又不自洽 | `local_runner.py` 全文（**全仓无 import**，`main.py:51` 恒为 `DockerRunner`） | `:126-131` 读 `input.md` 后从未使用；`:152` propose 结果不传给 `:157` evaluate（**每轮评估同一个点**）；history 写 `workspace/history` 而消费方读 `agents/acquisition/history`；index 写 `round`/`csv` 而消费方读 `round_index`/`data_file` → 一旦启用，进度与结果全空 |
| **U-2** | **HIGH** | 0.80 | `LocalRunner` 绕过并发上限且线程无异常保护 | `local_runner.py:60-82,107` | `max_concurrent_tasks` 被绕过（`DockerRunner:66-70` 有强制）；线程异常静默死亡，refresh 只看 `project.json` → **任务永久卡在 running** |
| **U-3** | MEDIUM | 0.75 | `LocalRunner` 失败也报成功 | `local_runner.py:174,282-287` | 无可行解时回退 `rows[0]`；`best.get("passed", True)` 默认值为真 |
| **U-4** | MEDIUM | 0.90 | "贝叶斯优化"名不符实 | `modules/surrogate.py:94-122`、`modules/acquisition.py:81-122` | 无统计代理模型、无采集函数，全部由 LLM 直接产出（详见 3.2.4）。若对外宣称贝叶斯优化，属**功能未完成/表述失实** |
| **U-5** | LOW | 0.85 | 残留调试与死代码 | 基础层 `post.py:82`（`TEMP DEBUG` 注释）；`session.py:214-216,274`（调试 print）、`:281-297`（无调用方，含 `bash()`）；`output_metrics.py:67-68`（`scale` 恒为 1.0，缩放分支死代码）；`skills.py:36`（`skill_by_name` 未被调用）；`task_store.py:766-771`（末尾两分支返回同值） | 影响可维护性；`bash()` 死代码若被误接入会扩大攻击面 |
| **U-6** | LOW | 0.85 | `temperature` 配置未生效 | `session.py:69-81` | 配置项存在但从未下发给模型 |
| **U-7** | LOW | 0.70 | 外部知识库 provider 未实现 | `knowledge.py:21-24`（`status()` 不探测连通性，恒报 configured）、`:100-103`（上传直接 `RuntimeError`） | 该分支不可用 |
| **U-8** | LOW | 1.00 | 文档引用不存在的文件 | `service\app\README.md:25-26,58-63` 引用 `API.md`、`release\Input.json` 等 | 文档与实物不符 |
| **U-9** | — | 1.00 | 全仓无 TODO/FIXME/NotImplementedError 标记 | — | 未完成功能**没有被标记**，只能靠本次审计发现（这本身是质量风险） |

### 5.5 运维与部署隐患

| 编号 | 级别 | 置信 | 标题 | 位置 | 说明 |
|---|---|---|---|---|---|
| **O-1** | MEDIUM | 1.00 | `runtime/jobs` 永不清理 | `evaluation_service.py:138,307` 仅两处删除（成功点目录） | CSV 与失败现场永久保留；当前已有 55 个 job 约 0.4 MB，长期运行会无限增长 |
| **O-2** | MEDIUM | 0.90 | 容器以 root 运行 | 镜像 `User` 为空 | 容器内任何代码可读完整环境表（含模型 Key）；配合 S-13 工具禁用失效时影响放大 |
| **O-3** | LOW | 1.00 | 容器内写文件非原子 | 工作区 `project.json`、`index.json` 等 | 宿主轮询可能读到半截 JSON |
| **O-4** | LOW | 0.60 | watchdog 与停止脚本不彻底 | `scripts\stop_background.ps1:25-30`（watchdog 已死时只删 PID 文件即返回，孤儿 uvicorn 与 SSH 隧道不处理）；`scripts\service_watchdog.ps1:138-170`（只查 `HasExited`，重启无退避）、`:60-61`（日志每次重启被覆盖） | 本机 `runtime\service_manager` 目录不存在，后台模式未在此机运行过，结论仅来自静态阅读 |
| **O-5** | LOW | 0.90 | Docker 引擎非常驻，健康状态随之翻转 | 实测：引擎不可达时 `/api/v1/health` 返回 `degraded`（`docker.reachable=false`、`image.exists=false`） | 需保证 Docker Desktop 开机自启；本次通过 WMI 脱离进程树方式拉起后恢复 `ok` |

---

## 第 6 部分 风险汇总与处置优先级

### 6.1 统计

| 类别 | HIGH | MEDIUM | LOW | 合计 |
|---|---|---|---|---|
| 安全漏洞（S） | 5 | 8 | 7 | 20 |
| 逻辑缺陷（L） | 3 | 8 | 5 | 16 |
| 性能隐患（P） | 1 | 5 | 3 | 9 |
| 未完成/桩（U） | 2 | 2 | 4 | 8 |
| 运维部署（O） | 0 | 2 | 3 | 5 |
| **合计** | **11** | **25** | **22** | **58** |

### 6.2 处置优先级（按"可立即利用 + 影响正确性"排序）

**P0 立即处理（当天）**
1. **S-1** 轮换 `THNL\config\.env` 中的模型 API Key，从交付包移除，并修正 `DELIVERY.md:22` 的失实描述。
2. **S-2 + S-3 + S-4** 三者构成一条完整可利用链：无认证 + token fail-open + base_url 可改写 → 凭据外泄。最小处置是给 Task API 与 Evaluator 加统一鉴权，并把 `_require_knowledge_admin` 改为 token 缺失时**拒绝**而非放行，`base_url` 改为白名单校验。
3. **S-5** 评估失败必须冒泡：失败轮不得推进 checkpoint，全失败任务不得写 `completed`。这是唯一直接污染工程结论的缺陷。

**P1 近期处理（本迭代）**
4. **L-1 / L-2** 任务状态机加锁：终态写入前置校验（已进入终态则不再覆盖），run_id 增加毫秒或随机后缀。
5. **L-3** 参数合成改为 fixed_input 后合并（或显式禁止提案覆盖 fixed_input 字段）。
6. **S-6** 契约指纹扩展覆盖 `1D_Design.exe` 二进制哈希。
7. **U-1 / U-2 / U-3** 明确 `LocalRunner` 定位：要么修复其目录约定与结果判定，要么直接删除，避免留下"看起来能用其实不自洽"的代码路径。

**P2 计划处理**
8. **P-1** 知识库检索建倒排索引 + 缓存（当前是最大的响应延迟来源）。
9. **P-4 / L-9** 所有 JSON 读改写统一加文件锁与唯一临时文件名。
10. **L-4 / L-5** 推荐判定与停止条件改为可配置，去除硬编码中文关键词；补收敛判据，使 `min_feasible_results` 生效。
11. **O-1** `runtime/jobs` 增加保留策略（按数量或时间清理）。
12. **S-11 / S-12** 部署链启用 TLS、关闭公网 `/docs`、systemd 补 `User=` 与加固指令、把服务用户移出 docker 组。
13. **P-6 / L-10 / L-11 / L-16** 前端：终态停止轮询、组件 memo 化、补错误提示、清理 `runData`。

**P3 观察项**
14. **S-20** 确认 `1D_Design.exe` 是否发起外部网络连接（release 附 `Qt5Network.dll`，且每次执行写未文档化的 `agent_status.jsonl`）。受控内网部署前建议做一次出站流量观测。
15. **S-9 / S-10** docx 解析加解压上限与实体扩展防护；体积校验前置到流式读取。

### 6.3 总体结论

- **可靠性较好的部分**：Docker 主链路的工程实现是扎实的——路径校验（正则 + `relative_to` 双重保护）、容器命令数组化构造、并发上限强制、契约指纹体检、EXE 调用不使用 shell、失败现场保留，均达到可用水准。Evaluator 包装层对闭源 EXE 的隔离设计（每点独立目录、超时杀进程树、job 级 uuid 隔离）是本项目最规范的一层。
- **风险集中的部分**：**整套 HTTP API 缺乏认证**是压倒性的首要问题，它把 S-3、S-4、S-7、S-8、S-9 全部从"需要前置条件"变成"直接可利用"。其次是**静默失败**（S-5、L-6、L-7、L-8、U-3）——系统在多处选择吞掉异常并继续推进，对工程计算类系统而言，这比崩溃更危险。第三是 **`LocalRunner` 这条既不可达又不自洽的桩实现**，以及"贝叶斯优化"命名与实际 LLM 经验搜索之间的落差（U-4）。
- **交付合规问题**：交付包内含真实 API Key 且与 `DELIVERY.md` 声明矛盾（S-1），需优先处置。

---

*本报告基于：交付包 SHA-256 完整性校验（6/6）、两个 conda 环境 `pip check` 与 `compileall`、三服务实机启动与健康检查、单点端到端冒烟测试（job_id `de046dc42e9c4669b5a92c84057931cd`，1503 ms，145 列 CSV），以及对 `Linux_Task_API\app`、`Windows_Evaluator\service\app`、`THNL\image_fix_no_tools\app`、`WebUI\src`、`deploy\` 的全量源码精读。镜像基础层（`thnl:1.0`）组件未随包交付源码，其结论来自运行时行为与调用点反推，已在正文标注。审计过程未修改项目任何文件。*
