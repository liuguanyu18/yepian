# 验证记录：ScienceRSI 阶段2（批次 2A）

- 日期：2026-12-24
- 范围：守卫感知判定（M1/M2/M3）、分层密封集、规则模板提案器、候选报告、指纹与账本扩展
- 代码位置：`_integration` worktree，分支 `feature/sciencersi-stage2`（基于阶段1 提交 `2bb810d`）
- 环境：Windows 10/11 + conda `thnl_api311`（Python 3.11.18）
- 结论：**通过**（机制级验证；真实 BO 重放与镜像外置未在本批次范围）

---

## 1. 上游零修改回归

```text
conda run -n thnl_api311 python tests\run_vendor_dry_run.py
Ran 8 tests in 7.019s
OK
```

`vendor/` 文件未改动，`UPSTREAM_MANIFEST.json` 仍为 31 文件、`modified=false`。

## 2. harness 测试

```text
conda run -n thnl_api311 python -m unittest discover -s tests -p "test_harness_*.py"
Ran 54 tests in 12.829s
OK
```

阶段1 为 27 例，本批次新增 27 例：

| 文件 | 新增 | 覆盖 |
| --- | --- | --- |
| `tests/test_harness_decision.py` | 12 | M1 守卫收紧、M2 全绿/全红/单任务拒绝、3 任务全组合的守卫回退性质、严格改进要求、密封集外任务拒绝、指标方向与容差 |
| `tests/test_harness_proposal.py` | 6 | 知识缺口/指令小节/工具策略三类模板、提案库缺失拒答、`REPLAY-*` 无模板、策略缺动作时阻断生成、`patch_id` 稳定性 |
| `tests/test_harness_service.py` | 5 | 基线全绿拒事务（审计 + 哈希链）、守卫回退拒候选（含报告）、目标任务改进被接受并落报告、提案经事务提交、事务钩子携带树哈希 |
| `tests/test_harness_api.py` | 4 | 关闭时报告接口 404、仓库密封集分层与目标声明、阶段1 密封集保留 |

## 3. 全量回归

```text
conda run -n thnl_api311 python -m unittest discover -s tests -p "test_*.py"
Ran 86 tests in 13.429s
OK
```

含原有 32 例（任务、治理、评估器契约等），全部通过；未修改生产代码路径。

## 4. 隔离端口端到端冒烟

方式：临时数据根 + 独立端口 8091，`THNL_RSI_ENABLED=true`、
`THNL_RSI_ADMIN_TOKEN=smoke-token-stage2`、`THNL_HARNESS_ROOT=<临时目录>`；
使用仓库内真实模板与 `sealed/replay_stage2_20261224`。进程为一次性实例，验证后已退出并清理临时目录。

关键返回（节选，中文按 UTF-8 解码）：

```json
{
  "stage": "stage2_guard_aware_governance",
  "healthy": true,
  "baseline": {"passed_count": 7, "task_count": 8, "guards_passed": true, "discriminating": true},
  "sealed": "thnl-sealed-replay-stage2-20261224",
  "harness_facet": {
    "harness_version": "H-8f3dbb6f4b26",
    "harness_tree_sha256": "e711757486e6ae5d36ad3a32409d4b07243a898d346e3fe9e6a830d1013f7f30",
    "sealed_version": "thnl-sealed-replay-stage2-20261224",
    "sealed_digest": "2b91f5fd445f838a5132d157c6831f58a6dbf79accdbe6e86a23310d685ce253",
    "decision_model": "guard_aware_v1",
    "stage": "stage2"
  },
  "proposal_without_token": 403,
  "proposal_validation": "validated",
  "proposal_ops": "add_or_update_knowledge/bo_stall_diagnostics",
  "tx_status": "ACCEPTED",
  "tx_improvements": "TARGET-KNOWLEDGE-GAP",
  "tx_guards_failed": "",
  "report_count": 1,
  "report_accepted": true,
  "report_reproduce_repeats": 3,
  "active_version_after": "H-f1a44292c1bb",
  "audit_valid": true,
  "ledger_entries": 1,
  "baseline_after": {"passed_count": 8, "task_count": 8, "guards_passed": true, "discriminating": false,
                     "reason": "密封集基线通过 8/8，全绿时不存在严格改进空间，需先扩充失败样本"},
  "fingerprint_after": "H-f1a44292c1bb",
  "second_submit_status": 409
}
```

逐项判定：

| 断言 | 结果 |
| --- | --- |
| 开关开启后 stage 为阶段2 | 通过 |
| 基线 7/8 且可判别 | 通过 |
| 发布指纹含 harness facet | 通过（`harness_tree_sha256` 非空） |
| 无令牌写请求被拒 | 通过（403） |
| 提案生成即校验 | 通过（`validated`，仅 1 个操作） |
| 提交后补丁被接受且改进项正确 | 通过（`TARGET-KNOWLEDGE-GAP`） |
| 每个候选有可复现报告 | 通过（`report_accepted=true`、`repeats=3`） |
| 审计链与 P0 账本 | 通过（`audit_valid=true`，账本新增 1 条 `harness_transaction`） |
| M2 终态 | 通过（接受后 8/8，再次提交 409） |

## 5. 开关关闭等价性

由 `tests/test_harness_api.py`、`tests/test_harness_service.py` 锁定：

- `status()` 返回 `{"enabled": false}`，不创建 `data/_harness`；
- `/governance` 键集合仍为 `evaluator / ledger / read_only_targets / release`；
- 写接口与报告接口 404；
- `build_release_fingerprint` 不传 harness facet，指纹与阶段1 一致。

## 6. 未验证与遗留

| 项 | 说明 |
| --- | --- |
| 镜像 `thnl:1.5-p1` 外置 | 未重建镜像，未做“内置默认与外置渲染逐字节一致”比对 |
| K4（`stop.py` 始终写 checkpoint） | 未修改镜像内文件 |
| Pi 有界上下文扩展 | 未验证 Pi 0.80.10 是否提供 `PreModelRequest` 等价事件 |
| WebUI 治理面板 | 未改前端与 `dist/` |
| 真实 BO 重放与连续指标 | L1 指标为冻结常量，只能发现任务回退，不能发现真实劣化 |
| 生产服务 | 8090/8081/8080 未重启、未改动；本轮所有写入都在临时目录 |

## 7. 复现步骤

```powershell
# 1) 上游零修改回归
conda run -n thnl_api311 python tests\run_vendor_dry_run.py

# 2) harness 单测
conda run -n thnl_api311 python -m unittest discover -s tests -p "test_harness_*.py" -v

# 3) 全量
conda run -n thnl_api311 python -m unittest discover -s tests -p "test_*.py"

# 4) 隔离冒烟（示例：临时数据根 + 8091）
$root = Join-Path $env:TEMP "thnl_s2_manual"
$env:THNL_API_HOST="127.0.0.1"; $env:THNL_API_PORT="8091"
$env:THNL_DATA_ROOT="$root\data"; $env:THNL_KNOWLEDGE_DATA_ROOT="$root\knowledge"
$env:THNL_RSI_ENABLED="true"; $env:THNL_RSI_ADMIN_TOKEN="smoke-token-stage2"
$env:THNL_HARNESS_ROOT="$root\harness"
python -m uvicorn app.main:app --host 127.0.0.1 --port 8091
# 另开终端：
curl.exe -sS http://127.0.0.1:8091/api/v1/governance
curl.exe -sS -X POST http://127.0.0.1:8091/api/v1/governance/harness/proposals `
  -H "Content-Type: application/json" -H "X-THNL-RSI-Token: smoke-token-stage2" -d '{"submit":true}'
curl.exe -sS http://127.0.0.1:8091/api/v1/governance/harness/reports
```
