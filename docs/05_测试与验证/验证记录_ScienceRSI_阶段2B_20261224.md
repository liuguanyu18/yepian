# 验证记录：ScienceRSI 阶段2B（镜像外置 p1 + K4 修复）

- 日期：2026-12-24
- 范围：提示词与截断常数外置到 `/app/harness`、K4（`stop.py` 始终写 checkpoint）、构建 `thnl:1.5-p1`
- 代码位置：`_integration` worktree，分支 `feature/sciencersi-stage2`
- 构建上下文：`THNL/`（`docker build -f image_p1/Dockerfile -t thnl:1.5-p1 .`），只覆盖 5 个 Python 文件；
  提示词与 `tool_policy.json` 直接取自 `THNL/harness`（治理模板单一来源），不再有镜像内第二份副本
- 结论：**p1 已构建并通过逐字节、指纹与 K4 验证；未切换生产 `THNL_IMAGE`，p0 仍在线**

---

## 1. 镜像身份

| 项 | 值 |
| --- | --- |
| 基线镜像 | `thnl:1.5-p0`，`sha256:29be401bac981dc64a8445658310bc077ce86e3061001de729e07774ba7a7d54`（未改动） |
| 候选镜像 | `thnl:1.5-p1`，`sha256:bc9269c8671f5422dd33a57fb1543d06ff7c62a786ff136471fec8d9fd54104d` |
| 标签 | `org.opencontainers.image.version=1.5-p1` |
| 治理标签 | `com.thnl.harness.externalized=prompts+context_policy`、`com.thnl.harness.default-dir=/app/harness`、`com.thnl.k4-fix=checkpoint-always` |
| 契约标签 | `1d_design_input` / `1` / `560720d8…4d4b79`（与发布契约一致） |

## 2. 外置范围

| 文件 | 行为 |
| --- | --- |
| `app/harness_prompts.py`（新增） | `THNL_HARNESS_DIR`（默认 `/app/harness`）优先；缺失/为空/不可读回退内置默认值 |
| `app/prompts.py` | `WORKFLOWS` 改为 `prompts/workflows/<phase>.md` 优先 |
| `app/subsystems/thnl/prompts.py` | `THNL_INSTRUCTIONS` 改为 `prompts/instructions/<phase>.md` 优先；`task_parser` 工作流外置 |
| `app/subsystems/thnl/modules/acquisition.py` | 截断常数改为 `tool_policy.json` 的 `context_policy`（8 / 8000 / 40000），逐项校验后回退默认 |
| `app/harness/prompts/**`（构建时来自 `THNL/harness/prompts/**`） | 4 阶段指令 + 4 阶段工作流，治理模板为唯一来源 |
| `app/harness/tool_policy.json`（构建时来自 `THNL/harness/tool_policy.json`） | `context_policy` + `route=verified` + `validation_required=true` |

## 3. 逐字节比对（p1）

四个阶段使用固定上下文渲染，比较 sha256：

| 阶段 | p0 渲染 | p1 内置默认（`THNL_HARNESS_DIR=/nonexistent`） | p1 外置默认（`/app/harness`） | p1 挂载 active 树 | 覆盖生效（改 1 个文件） |
| --- | --- | --- | --- | --- | --- |
| task_parser | `6067fcea89f2…` | 相同 | 相同 | 相同 | **变化**（13348 → 13363 字符） |
| initialization | `8f1962ec8103…` | 相同 | 相同 | 相同 | 不变 |
| surrogate | `1835b1bc8b15…` | 相同 | 相同 | 相同 | 不变 |
| acquisition | `f6a206c9867b…` | 相同 | 相同 | 相同 | 不变 |

“挂载 active 树”一列按切换时的真实形态验证：用 `THNL/harness` 的
`instructions.md` + `knowledge/` + `prompts/` + `tool_policy.json` 组成目录，只读挂到 `/app/harness`，
四个阶段渲染与内置默认值完全一致。

结论：外置默认值与内置默认值**逐字节一致**；只改一个外置文件时，只有对应阶段变化，证明文件确实被消费，而不是“读了但没用”。

覆盖实验：把 `prompts/instructions/task_parser.md` 末尾追加一行（+15 字符）后只读挂载到 `/harness`，`task_parser` 渲染长度 13348 → 13363，其余三个阶段哈希不变。

## 4. 七个关键文件指纹

容器内 `sha256` 与仓库源码逐一比对：

| 文件 | sha256 前 12 位 | 与源码一致 |
| --- | --- | --- |
| `prompts.py` | `51229a770612` | 是 |
| `subsystems/thnl/prompts.py` | `16e721d81d19` | 是 |
| `subsystems/thnl/modules/acquisition.py` | `01fabcd1c06e` | 是 |
| `subsystems/thnl/modules/stop.py` | `fa380a292fad` | 是 |
| `harness_prompts.py` | `f00efaaf7ae1` | 是 |
| `agentic_bo.py` | `c13421182a34` | 是 |
| `integrations/pi/session.py` | `83e1cbd1d269` | 是 |

## 5. K4 验证（p0 复现缺陷，p1 修复）

场景：第 2 轮 `feasible_result_count=0`、`min_feasible_results=1`。

| 镜像 | `should_stop` | checkpoint | 结论 |
| --- | --- | --- | --- |
| `thnl:1.5-p0` | `false` | `{}`（未写入） | 缺陷复现 |
| `thnl:1.5-p1` | `false` | `{"round_index": 3, "next_phase": "surrogate"}` | 已修复，字段与语义未变 |

修复只增加一次既有 `_save_checkpoint` 调用，不新增 checkpoint 字段；`next_phase` 仍为 `surrogate`，`round_index` 仍为 `round+1`。

## 6. 镜像内回归测试

把仓库 `THNL/image_fix_no_tools/tests` 挂载进 p1 并以 `/app` 为被测代码运行（symlink 兼容 `THNL.image_fix_no_tools.app` 导入路径）：

```text
Ran 17 tests in 0.008s
OK
```

覆盖 `agentic_bo`、`evaluator_contract`（含与 Windows Evaluator `default_input.json` 的契约哈希比对）、`fixed_input`。

## 7. 仓库侧回归

```text
conda run -n thnl_api311 python -m unittest discover -s tests -p "test_*.py"
Ran 88 tests in 14.229s
OK
```

新增 2 例：`test_harness_host.test_prompts_are_part_of_slot_tree_and_hash`（`prompts/` 进入槽位树与
config_hash，`capabilities.slots` 含 `prompts`）与
`test_harness_api.test_repository_prompt_slots_exist_for_image_p1`（治理模板 8 个提示词与
`context_policy` 契约）。

`THNL/harness/tool_policy.json` 增加 `context_policy` 后，槽位自检（`route`、`validation_required`）与分层密封集不受影响。

## 8. 未做与边界

| 项 | 说明 |
| --- | --- |
| 切换 `THNL_IMAGE=thnl:1.5-p1` | 未执行；需整套升级并重启 Task API（详见 wiki 05 的 2B 切换清单） |
| Harness 目录挂载 | 未接线；p1 目前用镜像内置默认值。切换时需把活动 Harness 目录只读挂到 `/app/harness` |
| 镜像归档 tar | 未导出；切换前需 `docker save` 并同步 `PACKAGE_CHECKSUMS_SHA256.txt` |
| 真实 BO 端到端 | 未运行；会调用模型与 Evaluator，属切换步骤 |
| Pi 上下文注入 | 阶段2C 结论：Pi 0.80.10 包内无 `PreModelRequest` 等价事件，按方案放弃该项 |

## 9. 复现命令

```powershell
# 构建（上下文必须是 THNL/）
cd _integration\THNL_1D_1.1.0_source_and_image_20261109\THNL
docker build -f image_p1/Dockerfile -t thnl:1.5-p1 .

# 逐字节（内置 vs 外置）
docker run --rm --entrypoint python -e THNL_HARNESS_DIR=/nonexistent -v ${PWD}\image_p1\verify:/verify:ro thnl:1.5-p1 /verify/render_hashes.py
docker run --rm --entrypoint python -v ${PWD}\image_p1\verify:/verify:ro thnl:1.5-p1 /verify/render_hashes.py

# K4
docker run --rm --entrypoint python -v ${PWD}\image_p1\verify:/verify:ro thnl:1.5-p1 /verify/k4_check.py
docker run --rm --entrypoint python -v ${PWD}\image_p1\verify:/verify:ro thnl:1.5-p0 /verify/k4_check.py
```
