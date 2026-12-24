# Windows Evaluator Server

这个服务把 HTTP 请求转换成一个或多个完整的 EXE 输入，以受控并发调用
`1D_Design.exe`，最后把所有执行点汇总成一份 CSV。

```text
POST 局部 JSON
  -> 按 default_input.json 校验字段并补默认值
  -> 展开列表、范围和笛卡尔积
  -> 每个点写临时 input.json
  -> 调用 1D_Design.exe 生成临时 result.json
  -> 汇总 runtime/jobs/<job_id>/result.csv
  -> GET /results/<job_id> 下载 CSV
```

计算公式仍完全由 EXE 负责。服务只处理输入组织、进程调用、错误隔离和结果格式转换。


## 目录结构

```text
1D_Design/
├── release/
│   ├── 1D_Design.exe                 # 真正执行一维设计计算的程序
│   ├── Input.json                    # EXE 输入示例
│   └── result.json                   # EXE 输出示例
└── service/
    ├── app/
    │   ├── __init__.py               # 声明 app 是 Python 包
    │   ├── main.py                   # FastAPI 入口和三个 HTTP 接口
    │   ├── config.py                 # 读取配置、环境变量和路径
    │   ├── schemas.py                # 健康检查响应模型
    │   ├── errors.py                 # 服务异常类型和稳定错误码
    │   ├── input_builder.py          # 字段校验、默认值合并、网格展开
    │   ├── input_writer.py           # 写出每个点的 input.json
    │   ├── exe_runner.py             # 创建 EXE 进程、等待和处理超时
    │   ├── output_reader.py          # 读取并校验临时 result.json
    │   ├── output_metrics.py         # EXE 输出字段到标准指标的映射
    │   ├── csv_result.py             # 展平输入输出并生成 result.csv
    │   ├── csv_selection.py          # 校验并流式生成选列 CSV
    │   └── evaluation_service.py     # 编排一个 job 的完整执行过程
    ├── tests/
    │   ├── fake_evaluator.py         # 自动化测试使用的假 EXE
    │   ├── test_input_builder.py     # 默认值、列表、范围和字段校验
    │   ├── test_output_reader.py     # result.json 校验
    │   ├── test_csv_result.py        # CSV 表头、内容和转义
    │   ├── test_evaluation_service.py # 批量执行、失败和清理策略
    │   ├── test_exe_runner.py        # 进程取消时的清理策略
    │   ├── test_api.py               # HTTP 接口
    │   └── smoke_real_exe.py         # 使用真实 EXE 的四点测试
    ├── scripts/
    │   ├── start_background.ps1      # 一键启动服务和 SSH 反向隧道
    │   ├── service_watchdog.ps1      # 后台监控并自动重启两个进程
    │   ├── status_background.ps1     # 检查进程、Windows 和 Linux 端点
    │   └── stop_background.ps1       # 成对停止服务和 SSH 隧道
    ├── config.json                   # 本机服务配置
    ├── default_input.json            # 完整默认输入，也是字段白名单
    ├── output_metric_mapping.md       # EXE 输出指标映射说明
    ├── requirements.txt              # Python 依赖
    ├── API.md                        # 给 Linux 平台调用方的接口文档
    ├── GET_API.md                    # GET 结果下载和选列接口规范
    ├── Windows 评估器集成需求.md      # 当前需求来源
    ├── start.txt                     # Windows 后台启动和停止命令
    ├── README.md                     # 本文档
    └── runtime/
        ├── jobs/
        │   └── <job_id>/
        │       ├── result.csv        # 该 job 的最终结果
        │       └── points/           # 仅在保留失败现场时存在
        └── service_manager/          # 后台管理 PID 和日志，自动创建
```

`runtime`、`jobs` 和具体 job 目录不需要手工创建。服务会在首次执行时自动创建。



## 模块调用关系

1. `app/main.py` 在 Uvicorn 启动时读取配置并创建 FastAPI 应用。
2. `POST /evaluate` 把请求体交给 `EvaluationService`。
3. `input_builder.py` 校验字段、补齐默认值并展开参数网格。
4. `evaluation_service.py` 为每个点写 `input.json` 并调用 `exe_runner.py`。
5. `output_reader.py` 检查 EXE 生成的 `result.json`。
6. `csv_result.py` 裁剪、映射并展平输入输出，生成一份 `result.csv`。
7. `GET /results/{job_id}` 返回完整 CSV，或按 `columns` 选列后流式返回。

EXE 实际执行命令等价于：

```powershell
.\1D_Design.exe --cli --input_file .\input.json --out_file .\result.json
```

服务最多同时运行 4 个 EXE。同一个 job 的点会并行计算；多个调用方同时提交
不同 job 时，它们共享这 4 个执行名额。点的完成顺序可能不同，但 CSV 始终按
`point_index` 排列。



## 配置config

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

- `exe_path`：EXE 路径。相对路径以 `service/config.json` 所在目录为基准。
- `fixed_arguments`：每次启动 EXE 都携带的固定参数。
- `input_argument`、`output_argument`：EXE 的输入和输出参数名。
- `default_input_path`：默认模板路径，也是允许提交字段的白名单。
- `work_root`：所有 job 的运行目录。
- `timeout_seconds`：单个执行点的最长运行时间，当前为 3 秒，不是整批总时间。
- `max_grid_points`：一个 POST 展开后的最大执行点数，当前为 1000。
- `max_concurrent_executions`：整个服务同时运行的 EXE 上限，当前为 4。该上限
  由所有同时进行的 POST 共享，不是每个 POST 各自拥有 4 个名额。
- `launch_via_cmd`：在 Windows 上通过 `cmd.exe /c` 启动真实 EXE。
- `keep_failed_point_artifacts`：为 `true` 时保留失败点的输入、输出和日志；
  为 `false` 时删除所有点的中间文件。
- 成功点的中间文件始终删除，最终 `result.csv` 始终保留。

旧配置 `cleanup_success_jobs` 已取消，因为删除整个 job 会让 CSV 无法通过 GET 下载。

配置中的相对路径都相对于 `config.json` 解析，不受启动命令当前目录影响。
修改 `config.json` 后必须重启 Uvicorn，运行中的服务不会自动重新读取配置。

以下环境变量可临时覆盖部分配置：

- `WINDOWS_EVALUATOR_CONFIG`；
- `WINDOWS_EVALUATOR_EXE_PATH`；
- `WINDOWS_EVALUATOR_WORK_ROOT`；
- `WINDOWS_EVALUATOR_DEFAULT_INPUT_PATH`；
- `WINDOWS_EVALUATOR_TIMEOUT_SECONDS`；
- `WINDOWS_EVALUATOR_MAX_GRID_POINTS`；
- `WINDOWS_EVALUATOR_MAX_CONCURRENT_EXECUTIONS`。



## 安装 Python 依赖

首次配置环境时执行：

```powershell
cd <PACKAGE_ROOT>\Windows_Evaluator\service
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

如果已经使用 Conda 环境，可以跳过创建 venv，直接在当前环境安装依赖。

检查依赖是否可用：

```powershell
python --version
python -c "import fastapi, uvicorn; print('dependencies ok')"
```



## 启动和停止服务

### 前台启动

```powershell
cd <PACKAGE_ROOT>\Windows_Evaluator\service
python -m uvicorn app.main:app --host 127.0.0.1 --port 8080
```

前台启动适合首次调试，可以直接看到日志。按 `Ctrl+C` 停止。

- `--host 127.0.0.1`：只有本机可以访问；
- `--host 0.0.0.0`：监听所有网卡，仍需配置 Windows 防火墙；
- `--port 8080`：监听端口。

### 后台启动

后台模式同时管理 Uvicorn 和 SSH 反向隧道。运行前需要完成一次 SSH 公钥登录配置；
隐藏进程无法停下来等待输入密码。

首次配置时，在普通 PowerShell 中登录一次，以确认主机指纹并写入 `known_hosts`：

```powershell
ssh <LINUX_SSH_USER>@<LINUX_HOST> -p <LINUX_SSH_PORT>
```

如果这一步仍要求密码，需要把 Windows 公钥添加到目标 Linux 服务器。下面的命令只需成功
执行一次；它会要求输入一次 SSH 密码：

```powershell
Get-Content $HOME\.ssh\id_ed25519.pub |
    ssh <LINUX_SSH_USER>@<LINUX_HOST> -p <LINUX_SSH_PORT> "umask 077; mkdir -p ~/.ssh; cat >> ~/.ssh/authorized_keys"
```

验证无需密码后，一键启动：

```powershell
cd <PACKAGE_ROOT>\Windows_Evaluator\service
powershell -ExecutionPolicy Bypass -File .\scripts\start_background.ps1 `
  -SshUser "<LINUX_SSH_USER>" -SshHost "<LINUX_HOST>" -SshPort <LINUX_SSH_PORT>
```

脚本自动执行以下操作：

1. 检查当前 Python 环境是否安装 `fastapi`、`uvicorn`；
2. 检查 SSH 是否可以免密登录；
3. 在后台启动 `127.0.0.1:8080` 上的 Uvicorn；
4. 建立 `Linux:127.0.0.1:18080 -> Windows:127.0.0.1:8080` 反向转发；
5. 完成 Windows 和 Linux 两端健康检查；
6. 持续监控进程，Uvicorn 或 SSH 意外退出后自动重启。

启动完成后可关闭当前 PowerShell 窗口。它不会使用 `--reload`，也不依赖
Windows 内网 IP。Windows 注销或重启会结束后台进程，重新登录后再次运行
启动脚本即可。常用命令见根目录的 [README.md](../README.md)。

### 检查服务

```powershell
cd <PACKAGE_ROOT>\Windows_Evaluator\service
powershell -ExecutionPolicy Bypass -File .\scripts\status_background.ps1 `
  -SshUser "<LINUX_SSH_USER>" -SshHost "<LINUX_HOST>" -SshPort <LINUX_SSH_PORT>
```

该脚本同时检查 watchdog、Uvicorn、SSH 进程，以及 Windows 本地和目标 Linux 服务器
两个 `/health` 地址。健康响应中的 `exe_exists` 和 `default_input_exists`
应当都是 `true`。

### 停止后台服务

```powershell
cd <PACKAGE_ROOT>\Windows_Evaluator\service
powershell -ExecutionPolicy Bypass -File .\scripts\stop_background.ps1
```

停止脚本通知 watchdog 成对清理 Uvicorn 和 SSH，避免只关闭其中一个。后台管理日志
位于 `runtime/service_manager`：

- `watchdog.log`：启动、退出和自动重启记录；
- `uvicorn.stdout.log`、`uvicorn.stderr.log`：HTTP 服务日志；
- `ssh.stdout.log`、`ssh.stderr.log`：反向隧道日志。



## 接口快速测试

服务共有三个接口：

| 方法 | 路径 | 作用 |
|---|---|---|
| GET | `/health` | 检查服务、EXE、模板和关键配置 |
| POST | `/evaluate` | 补默认值、展开参数并等待整批计算完成 |
| GET | `/results/{job_id}` | 下载该 job 的 `result.csv` |

PowerShell 提交一个局部 JSON：

```powershell
$body = '{"total_parameters":{"p4_kpa":1200}}'
$job = Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8080/evaluate" -ContentType "application/json" -Body $body
$job | ConvertTo-Json
```

下载该 job 的 CSV：

```powershell
$jobId = $job.job_id
Invoke-WebRequest -Method Get -Uri "http://127.0.0.1:8080/results/$jobId" -OutFile ".\result_$jobId.csv"
```

只下载指定列，并按指定顺序排列：

```powershell
$columns = @("message", "point_index", "output.stages[1].Power")
$query = ($columns | ForEach-Object {
    "columns=$([uri]::EscapeDataString($_))"
}) -join "&"
Invoke-WebRequest -Method Get -Uri "http://127.0.0.1:8080/results/${jobId}?${query}" -OutFile ".\selected.csv"
```

也可以发送完整 JSON 文件：

```powershell
$body = Get-Content .\Input.json -Raw -Encoding UTF8
$job = Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8080/evaluate" -ContentType "application/json" -Body $body
```

PowerShell 中的 `$body` 和 `$job` 只存在于当前终端会话，关闭终端后变量消失。
接口结构和在线调试入口可在服务启动后通过 `/docs` 查看。



## 输入规则

请求体直接使用 `default_input.json` 的字段结构，不需要 `parameters` 外层。
模板既提供默认值，也是字段白名单。任何拼错或新增的字段都会返回
`INPUT_VALIDATION_ERROR`，而不会传给 EXE。

例如模板中同时有 `p4_kpa` 和 `t4_k`，请求只发送 `p4_kpa` 时，服务会使用
请求中的 `p4_kpa`，并继续使用模板里的默认 `t4_k`。EXE 最终收到的每个
`input.json` 都是完整输入，不会缺字段。

数值计算参数有三种写法：

```json
{
  "total_parameters": {
    "p4_kpa": 1200,
    "pi_turbine": [2.8, 3.096, 3.5]
  },
  "stages": [
    {
      "index": 1,
      "design": {
        "n_rotating_rpm": [10000, 10500],
        "miu_stage": {
          "lower": 0.3,
          "upper": 0.5,
          "step": 0.1
        }
      }
    }
  ]
}
```

- 标量只产生一个取值。
- 列表按原顺序展开，不能为空。
- 范围从 `lower` 开始，每次增加正数 `step`，直到下一个值大于 `upper`。
- 多个列表和范围取笛卡尔积。上例会产生 `3 × 2 × 3 = 18` 个执行点。
- `stages` 按 `index` 匹配默认级，只需传想修改的级和字段。
- `meta`、`index`、`name` 不能使用列表或范围。
- 请求中的 `stage_count` 不参与校验，无论传什么都会被忽略；最终输入始终使用
  `default_input.json` 中的值，当前为 2。
- 级数和级编号结构由默认模板固定，不能通过请求改变。
- 空列表、非数字候选值、`step <= 0`、`lower > upper` 都会被拒绝。
- 多个列表或范围的长度相乘后不能超过 `max_grid_points`。

范围使用十进制计算。例如 `0.3` 到 `0.55`、步长 `0.1` 会生成
`0.3, 0.4, 0.5`，不会为了接近上限而额外生成 `0.55`。



## POST 响应

```json
{
  "success": true,
  "job_id": "2db9a7c3b6c84f9691c8c81c74a3f51a",
  "duration_ms": 1534,
  "total_points": 6,
  "succeeded_points": 5,
  "failed_points": 1
}
```

只要至少一个点成功，`success` 就为 `true`。全部点失败时，服务仍生成 CSV，
但 POST 返回 `success=false` 和 `ALL_POINTS_FAILED`。

| 字段 | 含义 |
|---|---|
| `success` | 至少一个执行点成功时为 `true` |
| `job_id` | 下载 CSV 和定位服务端文件使用的任务编号 |
| `duration_ms` | 整个 job 从参数校验到 CSV 写完的总耗时 |
| `total_points` | 实际展开并执行的点数 |
| `succeeded_points` | 成功点数 |
| `failed_points` | 失败点数 |

POST 仍会等待全部点结束，但执行点会在全局并发上限内并行计算。调用方自己的
HTTP 超时时间应覆盖整批计算时间；`config.json` 中的 `timeout_seconds` 只
限制单个 EXE 进程。按 4 并发和 3 秒单点超时估算，1000 点全部超时的理论等待
约为 `ceil(1000 / 4) × 3 = 750` 秒，因此调用方建议设置至少 15 分钟超时。

参数在执行前被拒绝时，`total_points=0` 且不会生成 CSV。全部点执行失败时，
`total_points>0`，CSV 仍存在，调用方应继续下载并检查 `message` 列。



## CSV 结构

`GET /results/{job_id}` 下载 `result_<job_id>.csv`。每个实际执行点占一行，列为：

```text
point_index
完整 input.* 展平字段
映射后的 output.stages[n].* 逐级结果
message
```

多级字段带级编号，例如：

```text
input.stages[1].design.n_rotating_rpm
output.stages[1].Ma1
output.stages[2].Power
```

EXE 的 `各级结果` 会改名为 `stages`，其中含中文或单位括号的字段按
[output_metrics.py](output_metrics.py) 转成标准名称。未映射的
纯英文字段保持原名。`output.meta`、`output.字段来源` 和 `output.总览`
全部删除，但 `input.meta` 保留。`AN2(X1e6)` 仅重命名为 `AN2`，数值不变。

`message` 是面向调用方的直接提示：

- 成功点为 `calculated`；
- 超时点为 `time out`；
- 其他失败点为该点 `stdout.log` 的完整内容；
- 如果进程未启动、没有产生 stdout，则使用服务错误信息兜底。

stdout 中的换行和逗号会由标准 CSV 引号正确包裹。失败行仍包含完整输入，
输出列为空。CSV 不再重复保存状态、单点退出码、单点耗时或另一份错误文本，
执行结果统一读取 `message`。

不带 `columns` 时，GET 返回上述完整 CSV。需要少数列时可重复传递查询参数：

```text
GET /results/<job_id>?columns=message&columns=point_index&columns=output.stages[1].Power
```

返回列顺序与参数顺序一致，所有数据行都会保留。空列名、重复列名或不存在的
列名返回 HTTP 400。选列只影响本次下载，不修改服务器保存的完整 `result.csv`。



## 运行时文件

全部成功时：

```text
runtime/jobs/<job_id>/
└── result.csv
```

存在失败点且 `keep_failed_point_artifacts=true` 时：

```text
runtime/jobs/<job_id>/
├── result.csv
└── points/
    └── 000002/
        ├── input.json
        ├── result.json     # EXE 生成过时才存在
        ├── stdout.log
        └── stderr.log
```

排查失败点时建议依次查看：

1. `input.json` 是否为完整、具体且合理的输入；
2. `stderr.log` 是否有 EXE 错误；
3. `stdout.log` 是否有 EXE 提示；
4. `result.json` 是否存在且为合法 JSON。

当 `keep_failed_point_artifacts=false` 时，失败点目录也会删除，但最终 CSV
始终保留。

可以删除整个 `runtime` 目录，不会影响程序下次启动或计算，服务会自动重建。
但是删除后，旧 `job_id` 对应的 CSV 无法再通过 GET 下载。不要在任务正在
运行时删除 `runtime`。



## 错误码

| 错误码 | 含义 |
|---|---|
| `INPUT_VALIDATION_ERROR` | 字段、类型、列表或范围不合法 |
| `GRID_SIZE_EXCEEDED` | 笛卡尔积超过 `max_grid_points` |
| `ALL_POINTS_FAILED` | 所有实际执行点均失败，但 CSV 可下载 |
| `EXE_NOT_FOUND` | 服务端找不到 EXE |
| `DEFAULT_INPUT_INVALID` | 默认模板缺失、JSON 非法或级结构不一致 |
| `PROCESS_START_FAILED` | 无法启动 EXE |
| `PROCESS_EXIT_NONZERO` | 某执行点的 EXE 返回非 0 |
| `EXECUTION_TIMEOUT` | 某执行点超过本地超时时间 |
| `OUTPUT_NOT_FOUND` | 某执行点没有生成 result.json |
| `OUTPUT_INVALID` | 某执行点的 result.json 无效 |
| `INTERNAL_ERROR` | 未预期的服务内部错误 |

点级错误写入 CSV 的 `message` 列。任务提交阶段的错误直接写入 POST 失败响应。



## 测试

```powershell
cd <PACKAGE_ROOT>\Windows_Evaluator
python -m unittest discover -s service\tests
python service\tests\smoke_real_exe.py
```

第一条使用假 EXE，不依赖真实计算程序。第二条会用真实 EXE 执行一个包含
标量、两值列表和两值范围的四点网格，并检查最终 CSV。

当前自动化测试覆盖默认值、未知字段、stage 合并、级数忽略、整数和小数范围、
网格上限、并发限制、输出映射与裁剪、CSV 顺序、GET 选列、取消进程清理、
部分失败、全部失败、文件清理、健康检查及 GET 的 400/404。



## 常见问题

### /health 中 exe_exists=false

检查 `config.json` 的 `exe_path`。当前配置应解析为：

```text
<PACKAGE_ROOT>\Windows_Evaluator\release\1D_Design.exe
```

### POST 返回 INPUT_VALIDATION_ERROR

错误信息会包含字段路径，例如 `input.stages[1].design.misspelled`。对照
`default_input.json` 修正字段名、层级或数据类型。

### POST 返回 GRID_SIZE_EXCEEDED

把所有列表长度和范围点数相乘，确认总数不超过 1000。修改本地
`max_grid_points` 后必须重启服务。

### GET 返回 404

常见原因包括：

- POST 在执行前就被参数校验拒绝，没有生成 CSV；
- job ID 复制错误；
- `runtime` 或对应 job 目录已被删除；
- 请求到了另一台服务主机。

### 修改代码或配置后没有生效

停止旧 Uvicorn PID 后重新启动服务。隐藏后台进程不会自动加载变更，不建议为
正式后台服务添加 `--reload`。

### Linux 平台无法访问

先在 Windows 运行 `scripts\status_background.ps1`。它会检查本机
`127.0.0.1:8080` 和通过 SSH 执行的 Linux 服务器 `127.0.0.1:18080`。
也可以登录 Linux 后直接检查：

```bash
curl -sS http://127.0.0.1:18080/health
```

本方案不要求 Linux 路由到 Windows 内网 IP，也不要求 Windows 防火墙开放 8080。
若 Windows 检查成功而 Linux 检查失败，查看 `runtime/service_manager/ssh.stderr.log`；
常见原因是 SSH 密钥失效、远端 18080 已被其他进程占用或网络中断。



## 使用边界

当前接口没有登录、令牌或权限控制，只应部署在可信内网，并通过防火墙限制来源。
当前 POST 是同步批量接口，适合单点很快、调用方需要等待整批完成的场景。如果
未来需要任务排队、进度查询或服务重启后恢复任务，再升级为独立任务队列。
