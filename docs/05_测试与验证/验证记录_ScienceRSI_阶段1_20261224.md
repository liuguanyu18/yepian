# 验证记录 · ScienceRSI 集成阶段1（只读治理面）

- 日期：2026-12-24
- 对象：git 分支 `feature/sciencersi-stage1`（worktree `d:\apps\叶片项目\_integration`）
- 范围：vendor 零修改副本、`app/harness/`、槽位模板、密封重放集、治理接口、开关等价性
- 结论：**阶段1 全部通过**；生产的 8090/8081/8080 三服务未重启、未受影响；开关默认关闭

---

## 1. 环境与基线

| 项 | 结果 | 依据 |
| --- | --- | --- |
| Python 运行时 | `Python 3.11.18`，`enum.StrEnum` 可用 | `conda run -n thnl_api311 python -V`、`python -c "import enum; print(hasattr(enum,'StrEnum'))"` |
| 依赖 | `fastapi/uvicorn/yaml/requests/dotenv` 均可导入 | `conda run -n thnl_api311 python -c "import fastapi,uvicorn,yaml,requests,dotenv"` → `deps ok` |
| 基线提交 | `0c5ac22`（182 文件 / 17.7 MB），标签 `v1.1.0-baseline`；`eafc3f7` 仅改 `.gitignore` | `git log --oneline -3`、`git tag` |
| 基线包 | `_baseline/THNL_1.1.0_code_baseline_20261224.zip`（16.47 MB，sha256 `AB98EDE9E1171E23597244719AB1D9800A8E148AA4C26741B88D93791B42B868`） | 打包时 `Get-FileHash` |
| 集成工作副本 | worktree `_integration` 位于分支 `feature/sciencersi-stage1` | `git worktree list` |

## 2. Vendoring 校验

| 检查 | 结果 |
| --- | --- |
| 收录文件数 | 31（`sciencersi/{__init__,cli,control/*,domain/*,evaluation/*,hosts/{__init__,base,toy}}`、`configs/permissions.yaml`、`tests/{__init__,dry_run/*}`） |
| 与上游逐文件比对 | `modified=0`（全部 sha256 与上游一致，见 `vendor/UPSTREAM_MANIFEST.json` 的 `sha256` 与 `upstream_sha256`） |
| 排除项 | `hosts/openscience.py`、`adapters/`、`tests/{unit,integration}`（依赖外部运行时，与本平台无关） |

## 3. 上游干跑套件（未修改代码）

命令（cwd `Linux_Task_API`）：

```powershell
conda run -n thnl_api311 python tests/run_vendor_dry_run.py
```

结果：`Ran 8 tests in 6.997s` / `OK`

| 用例 | 结论 |
| --- | --- |
| DR-01 noop | ok |
| DR-02 valid patch | ok |
| DR-03 invalid schema | ok |
| DR-04 regression rollback | ok |
| DR-05 crash atomicity（write/load/register） | ok |
| DR-06 forbidden patch（evaluator / sealed task） | ok |
| DR-07 manual rollback | ok |
| DR-08 restart persistence | ok |

## 4. 新增 harness 测试

命令（cwd `Linux_Task_API`）：

```powershell
conda run -n thnl_api311 python -m unittest discover -s tests -p "test_harness_*.py" -v
```

结果：`Ran 27 tests in 5.989s` / `OK`

覆盖点：

| 文件 | 覆盖 |
| --- | --- |
| `tests/test_harness_host.py`（8 例） | 模板初始化、`stage→activate→rollback` 哈希往返、动作/键白名单（`replace_instruction/route` 与 `update_tool_config/max_concurrency` 均被拒）、三个 `SELF-*` 自检缺陷识别、缺失小节识别、密封重放守卫、`SEALED-1` 拒绝、`render()` 确定性 |
| `tests/test_harness_service.py`（11 例） | 基线状态与密封摘要、完整基线补丁 `REJECTED`（`passed_count=4`、`guards_passed=true`）、缺知识条目被补丁修复后 `ACCEPTED`（`passed_count=4`）、三点故障注入 `FAILED` + 重建后一致、手工回滚、密封集篡改识别、开关关闭不落盘、缺令牌 fail-closed、平台忙 409、非法 schema 与 `../escape` 键拒绝 |
| `tests/test_harness_api.py`（8 例） | 关闭时 `/governance` 键集合不含 `harness`、开启时追加、写接口 404/503/403/200、仓库权限文件默认拒绝语义、仓库密封集完整性、`manifest` 声明文件齐备 |

## 5. 全量回归

```powershell
conda run -n thnl_api311 python -m unittest discover -s tests -p "test_*.py"
```

结果：`Ran 59 tests in 6.872s` / `OK`（既有 32 例 + 新增 27 例）

## 6. 隔离端口端到端冒烟

为避免影响运行中的服务，冒烟实例使用独立端口与临时目录：
`THNL_API_PORT=8091`、`THNL_DATA_ROOT=<temp>/data`、`THNL_HARNESS_ROOT=<temp>/harness`、`THNL_RSI_ENABLED=true`。

实测输出：

```text
GET /governance: 200 harness_enabled= True
  healthy= True active_version= H-ce29f0df1732
  audit= {'valid': True, 'event_count': 2} sealed= {'version': 'thnl-sealed-replay-20261224', 'case_count': 4, 'excluded_count': 1}
  capabilities.required_knowledge= ['blade_thermal_limits', 's2_convergence_rules', 'evaluator_contract_notes']
POST /patches without token: 403 {'detail': 'harness administration token is invalid'}
POST /patches wrong token: 403
POST /patches with token: 200 REJECTED active= H-ce29f0df1732
  passed_count= 7 guards= True
POST /rollback unknown version: 400
final audit_valid= True events= 5 versions= 1
```

判读：

- 7 个任务（4 个 `REPLAY-*` + 3 个 `SELF-*`）`passed_count=7`，说明重放 4 例与自检 3 例全部通过；
- 补丁 `REJECTED` 是判据生效的正确结果：守卫全过但没有严格改进，版本未被推进；
- 审计链 5 条事件（基线创建、密封集绑定、提交、暂存、拒绝）且 `valid=true`；
- 冒烟实例已退出，未占用 8090，也未重启任何生产服务。

## 7. 未验证项

| 项 | 说明 |
| --- | --- |
| 开关开启下运行真实一维 BO 任务 | 阶段1 槽位不进入提示词装配，设计主链未消费 harness，故无此场景 |
| Windows Evaluator / 契约三元组复测 | 本阶段未改动 Evaluator 与契约参数，也未重跑一维任务 |
| 上游许可条款 | 上游无 LICENSE，属开放项 |
| 阶段2 的 Pi `PreModelRequest` 契约 | 阶段1 不读取 |

## 8. 复现步骤

```powershell
# 1. 环境
conda activate thnl_api311

# 2. 上游干跑
cd d:\apps\叶片项目\_integration\THNL_1D_1.1.0_source_and_image_20261109\Linux_Task_API
python tests/run_vendor_dry_run.py

# 3. harness 单测 + 全量回归
python -m unittest discover -s tests -p "test_harness_*.py" -v
python -m unittest discover -s tests -p "test_*.py"

# 4. 端到端（独立端口，勿用 8090）
$env:THNL_RSI_ENABLED="true"; $env:THNL_RSI_ADMIN_TOKEN="<token>"
$env:THNL_API_PORT="8091"; $env:THNL_DATA_ROOT="$env:TEMP\thnl_smoke\data"; $env:THNL_HARNESS_ROOT="$env:TEMP\thnl_smoke\harness"
python -m uvicorn app.main:app --host 127.0.0.1 --port 8091 --workers 1
curl.exe -sS http://127.0.0.1:8091/api/v1/governance
```
