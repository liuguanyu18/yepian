# 1D Design 计算服务：快速复现

本服务在 **Windows** 上通过 FastAPI 调用 `1D_Design.exe`，接收 JSON 参数并生成 CSV。
调用方可以是 Windows 本机项目，也可以是通过 SSH 反向隧道连接的远程 Linux 服务。
Linux 只调用 HTTP 接口，不直接运行 Windows EXE。

## 1. 安装

先配置环境。如果已在之前通过conda环境完成配置，可以跳过这步：

```powershell
cd .\1D_Design_evaluator\service
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

如需运行测试脚本，需要进一步配置（conda环境中也需要补充），否则可跳过：

```powershell
python -m pip install -r requirements-dev.txt
python -m pytest
python .\tests\smoke_real_exe.py
```

## 2. 本机服务

前台模式(默认当前路径就在service目录下)：

```powershell
python -m uvicorn app.main:app --host 127.0.0.1 --port 8080
```

新开一个 PowerShell 验证：

```powershell
Invoke-RestMethod http://127.0.0.1:8080/health
```

响应中的 `status` 应为 `ok`，`exe_exists` 和 `default_input_exists` 应为
`true`。接口文档位于 [http://127.0.0.1:8080/docs](http://127.0.0.1:8080/docs)。

健康响应同时返回 `input_contract_format`、`input_contract_version` 和
`input_contract_sha256`。Linux Task API 会在启动任务前核对这三个值；模板与
THNL 镜像不属于同一版本时，任务会在创建阶段明确拒绝，而不会运行到中途失败。

本地其他机器需要直接访问时，可把 Uvicorn 的 `--host` 改为 `0.0.0.0`，并仅向
可信内网开放 Windows 防火墙的 8080 端口；本服务没有内置鉴权，不建议直接暴露到公网。

## 3. 让远程 Linux 调用

推荐让 Windows 主动建立 SSH 反向隧道。Linux 随后通过自己的
`http://127.0.0.1:18080` 访问服务，不需要开放 Windows 入站端口。

先在 Windows 上确认可以无密码登录 Linux（后台进程无法输入密码）：

```powershell
ssh <linux_user>@<linux_host> -p <ssh_port>
ssh -o BatchMode=yes <linux_user>@<linux_host> -p <ssh_port> "echo ssh-ok"
```

然后在 `service/` 中启动 Uvicorn、隧道和自动重启监控：

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\start_background.ps1 `
  -SshUser "<linux_user>" -SshHost "<linux_host>" -SshPort <ssh_port> `
  -LocalServicePort 8080 -RemoteForwardPort 18080
```

使用相同参数检查状态或停止：

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\status_background.ps1 `
  -SshUser "<linux_user>" -SshHost "<linux_host>" -SshPort <ssh_port> `
  -LocalServicePort 8080 -RemoteForwardPort 18080

powershell -ExecutionPolicy Bypass -File .\scripts\stop_background.ps1
```

在 Linux 上验证：

```bash
curl -fsS http://127.0.0.1:18080/health
```

Linux 的 18080 端口只绑定回环地址；若计算调用方位于另一台 Linux 机器，应由该机器
自行建立安全的 SSH 转发，不要直接把未鉴权接口暴露到公网。

## 4. 调用示例

提交局部参数；未提供的字段由 `default_input.json` 补齐：

```powershell
$baseUrl = "http://127.0.0.1:8080"   # 在 Linux 上改为 http://127.0.0.1:18080
$body = '{"total_parameters":{"p4_kpa":1200}}'
$job = Invoke-RestMethod -Method Post -Uri "$baseUrl/evaluate" `
  -ContentType "application/json" -Body $body
Invoke-WebRequest "$baseUrl/results/$($job.job_id)" -OutFile .\result.csv
```

计算结果保存在 `service/runtime/jobs/<job_id>/result.csv`。

## 5. 常用配置

`service/config.json` 中最常改的是：

- `exe_path`：EXE 路径，相对于 `config.json`；
- `timeout_seconds`：单个计算点超时；
- `max_grid_points`：单次请求最多展开的计算点数；
- `max_concurrent_executions`：全局并发 EXE 数；
- `keep_failed_point_artifacts`：是否保留失败点现场。

修改配置后需重启服务。后台日志位于 `service/runtime/service_manager/`。
