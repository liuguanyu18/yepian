# ScienceRSI 与 THNL 集成 · 阶段2 实施说明（批次 2A）

- 版本：v1.0（阶段2 批次 2A 落地版）
- 日期：2026-12-24
- 依据方案：`docs/01_需求与方案/ScienceRSI与THNL集成方案_最终版_v1.0.docx` 表 20（阶段2 任务）
- 代码位置：git 分支 `feature/sciencersi-stage2`（worktree `_integration`，阶段1 提交 `2bb810d`）
- 当前状态：2A（判定/提案/报告/指纹）已落地并提交；2B 的镜像 `thnl:1.5-p1` 已构建并通过逐字节、指纹与 K4 验证，**尚未切换生产**；2C 未实施

---

## 1. 本批次做了什么

方案表 20 把阶段2 拆成六项。本批次（2A）完成其中**不需要重建镜像、不需要改 WebUI** 的四项：

| 表 20 任务 | 本批次状态 | 落地位置 |
| --- | --- | --- |
| 守卫感知判定（优先 M3，不改上游） | 完成 | `app/harness/decision.py` |
| 提案器（先规则模板） | 完成 | `app/harness/proposal.py` + `THNL/harness/proposals/` |
| 每个候选有可复现报告 | 完成 | `app/harness/report.py` + `reports/<transaction_id>.json` |
| 指纹扩展：harness 版本进入发布指纹与版本账本 | 完成（Task API 侧） | `app/governance.py`、`app/harness/service.py`、`main.py` |
| Harness 外置 → `thnl:1.5-p1` | 完成（镜像已构建，未切换） | `THNL/image_p1/`、`app/harness_prompts.py`、`app/harness/prompts/**` |
| K4 修复（`stop.py` 始终写 checkpoint） | 完成（含 p0 复现对照） | `THNL/image_p1/app/subsystems/thnl/modules/stop.py` |
| Pi 有界上下文扩展 | **未实施** | 依赖 Pi `PreModelRequest` 契约验证 |
| WebUI 治理面板 | **未实施** | 依赖前端改动与 dist 发布 |

**为什么先做 2A**：2A 的判定与提案是 2B 的前置。镜像把提示词外置后，如果没有
“守卫回退即拒绝”的判定和“可复现报告”，外置只会把风险从代码搬到配置文件；而 2B 涉及
`THNL_IMAGE` 切换与五组件整套重启，属于生产变更，需单独授权。

## 2. 判定规则（M1 / M2 / M3）

上游 `control/transactions.py:96` 的判据是：

```text
improved = candidate.passed_count > baseline.passed_count and candidate.guards_passed
```

它有三个缺陷（方案表 27）：只比数量不比身份、基线全绿即死锁、连续量不参与判定。
本批次**不修改 vendor**，改用 `GuardAwareController` 自行编排事务，判定交给 `decide()`。

### 2.1 M1 动态守卫收紧

`guards = 基线已通过任务 ∪ 评估器声明守卫`。任何一项从通过转为失败立即拒绝，
且失败项写入 `verdict.guards_failed` 与 `verdict.regressions`。

### 2.2 M2 基线可判别

基线通过数必须落在 `[1, N-1]`：

- `passed = 0`：全红，样本或环境异常，拒绝启动事务；
- `passed = N`：全绿，没有严格改进空间，拒绝启动事务；
- 拒绝发生在**任何落盘之前**，只写一条 `transaction_refused` 审计与 `REFUSED` 账本，
  接口返回 `409`，`GET /governance` 的 `harness.baseline.discriminating=false` 并给出原因。

这条规则直接改变了阶段1 密封集的可用性：阶段1 的 7 个任务全绿，按 M2 不能用于判定，
因此本批次新增分层密封集（见第 3 节）。

### 2.3 M3 判定权外移

```text
接受 ⇔ 守卫全过
      且 无任务回退（基线通过项仍通过）
      且 无指标回退（逐任务指标，按方向与容差比较）
      且 无密封集外任务
      且 至少一项任务从失败转为通过
```

关键取舍：**指标只用于发现回退，不用于接受**。如果允许“指标上升”单独构成改进，
任何一次无关写入都会抬高 `knowledge_docs` 这类代理指标，噪声补丁会被误接受。
指标方向缺省为“越大越好”，`rounds` 为“越小越好”；容差由
`THNL_HARNESS_METRIC_TOLERANCE` 控制（默认 0，即任何回退都拒绝）。

### 2.4 事务形态

`GuardAwareController` 与上游控制器保持同形（`submit_patch` / `rollback` /
`active_version` / `audit` / `versions` / `host`），因此阶段1 的故障注入测试与运维脚本
无需改写。原子性仍是 `snapshot → stage → activate(fault_point) → evaluate`，`write` /
`load` / `register` 三点失败都会回滚到快照；重复 k=3 次重放要求逐任务 `passed` 一致。

基线评估按 `host.render()["config_hash"]` 缓存（M5），同一版本只算一次，避免候选评估双倍成本。

## 3. 分层密封集

`Linux_Task_API/sealed/replay_stage2_20261224/`（`evaluator_version=thnl-sealed-replay-stage2-20261224`）：

| 层 | 任务 | 作用 | 基线 |
| --- | --- | --- | --- |
| `L1_fingerprint` | 4 个 `REPLAY-<作业ID>` | 历史作业指纹存在且未被改写；输出 `rounds`/`total_points` 指标 | 通过 |
| `L2_contract` | `SELF-INSTRUCTIONS` / `SELF-KNOWLEDGE` / `SELF-TOOL-POLICY` | 槽位契约自检 | 通过 |
| `L3_metric` | `TARGET-KNOWLEDGE-GAP` | 要求 `bo_stall_diagnostics` 存在且含 `## 诊断步骤` | **失败** |

合计 8 个任务，基线 7/8，满足 M2。L1 的 4 个作业与阶段1 完全一致
（`20261118_150954`、`20261119_114010`、`20261119_114917`、`20261210_105341`），
失败样本 `20261210_130123`（`exit_code=137`）仍在 `exclusions.jsonl`，不参与守卫。
`manifest.json` 记录三个文件的 sha256，装载期即校验，改一个字节就会 `SealedReplayError`。

阶段1 的 `sealed/replay_20261224/` **保留不动**，作为历史与回退点。

## 4. 提案器

`RuleTemplateProposer` 把失败任务翻译成 `HarnessPatch`，完全确定，不调用模型：

| 失败任务 | 模板 | 内容来源 |
| --- | --- | --- |
| `SELF-KNOWLEDGE` / `TARGET-KNOWLEDGE-GAP` | `add_or_update_knowledge` | `THNL/harness/proposals/knowledge/<条目>.md` |
| `SELF-INSTRUCTIONS` | `replace_instruction`（原文 + 缺失小节片段） | `THNL/harness/proposals/instructions/<小节>.md` |
| `SELF-TOOL-POLICY` | `update_tool_config` | `mismatches` 中的 `expected` |
| `REPLAY-*` | 不生成操作 | 指纹层只做证据校验 |

约束：

1. 生成即校验：`HarnessPatch.from_dict`（schema）→ 槽位白名单（`policy.key_allowed`）→
   `PermissionPolicy.validate_patch`；任一失败直接 `ValueError`，不会进入暂存区；
2. 提案库缺内容时**明确拒答**并给出路径，不编造知识；
3. `patch_id` 由 `base_version + operations` 的规范化 JSON 哈希得到，同一输入得到同一补丁；
4. `POST /proposals` 默认只返回提案；`{"submit": true}` 才走同一事务通道。

## 5. 候选报告

每个**已暂存**的候选（`ACCEPTED` / `REJECTED` / `FAILED` / `BLOCKED`）落一份
`data/_harness/reports/<transaction_id>.json`：

- 补丁原文与 `patch_hash`；
- `harness.tree_sha256_before/after` 与 `tree_changed`；
- 基线与候选两侧**完整**评估结果（逐任务 `passed`、`output`、指标）；
- `verdict`（守卫、回退、改进、指标明细）；
- 密封集 `version/digest/case_count`；
- `reproduce`：请求方法、头、请求体、`repeats=3` 与“同输入应得同判定”的说明。

M2 阶段被拒的事务不落报告（未暂存），只有审计与账本记录。

## 6. 指纹与账本

开关开启时：

```json
"release": {
  "facets": {
    "harness": {
      "harness_version": "H-…",
      "harness_tree_sha256": "…",
      "sealed_version": "thnl-sealed-replay-stage2-20261224",
      "sealed_digest": "…",
      "decision_model": "guard_aware_v1",
      "stage": "stage2"
    }
  }
}
```

每次事务（含拒绝、失败、手工回滚）追加 `data/_governance/versions.jsonl`，
`kind=harness_transaction`，摘要含 `transaction_id/status/harness_version/harness_tree_sha256/
patch_id/patch_hash/sealed_version/sealed_digest`。历史条目不改写，哈希链继续可验。

开关关闭时不产生该 facet，`build_release_fingerprint` 的输入集合与阶段1 一致，指纹逐字节不变。

## 7. 接口与状态码

| 方法与路径 | 鉴权 | 说明 |
| --- | --- | --- |
| `GET /api/v1/governance` | 无 | 开启时 `harness` 块新增 `stage`、`decision`、`baseline`、`reports` |
| `POST /api/v1/governance/harness/patches` | `X-THNL-RSI-Token` | 提交补丁；新增基线不可判别 `409` |
| `POST /api/v1/governance/harness/proposals` | 同上 | 生成提案；`submit=true` 走事务；无模板 `400` |
| `POST /api/v1/governance/harness/rollback` | 同上 | 按版本回滚 |
| `GET /api/v1/governance/harness/reports` | 无 | 报告索引，`limit` 1–200，默认 20 |
| `GET /api/v1/governance/harness/reports/{transaction_id}` | 无 | 单个报告；未知事务 `404` |

关闭时所有 harness 路径返回 `404`，`/governance` 不追加字段。

## 8. 开关关闭等价性

与阶段1 相同的四项断言仍在测试中逐条锁定：不创建 `data/_harness`、`/governance` 键集合不变、
写接口 404、发布指纹不变。本批次只新增“开启时”的字段与接口。

## 9. 验证结果

| 项 | 结果 |
| --- | --- |
| 上游干跑（vendor 零修改） | `Ran 8 tests ... OK` |
| harness 测试 | 54 例全部通过（新增判定 12 + 提案 6 + 服务 5） |
| 全量测试 | `Ran 86 tests ... OK` |
| 隔离端口 8091 冒烟 | `baseline=7/8 discriminating=true`；无令牌 403；提案 `validated`；提交 `ACCEPTED`（`TARGET-KNOWLEDGE-GAP`）；报告 `accepted=true`；`audit.valid=true`；账本新增 1 条；接受后 8/8，再次提交 409 |
| 生产服务 | 8090/8081/8080 未重启、未改动；本轮全部冒烟使用临时数据根并已清理 |
| p1 逐字节比对 | 4 个阶段：p0 渲染 = p1 内置默认 = p1 外置默认；只改 1 个外置文件时仅该阶段变化 |
| p1 关键文件指纹 | 7/7 与仓库源码一致 |
| p1 K4 | p0 未写 checkpoint（缺陷复现）；p1 写入 `round_index=3, next_phase=surrogate` |
| p1 镜像内回归 | `Ran 17 tests ... OK`（agentic_bo / evaluator_contract / fixed_input） |

详细命令与输出见 `docs/05_测试与验证/验证记录_ScienceRSI_阶段2_20261224.md`。

## 10. 风险与边界

| 项 | 说明 | 处置 |
| --- | --- | --- |
| L3 只有一个目标 | 接受一次后基线 8/8，闭环进入“等待新失败样本”的终态 | 预期行为；2B 用真实重放目标替换 |
| L1/L2 指标是冻结常量 | 只能发现“任务回退”，不能发现真实指标劣化 | 2B 真实重放后才有可比的连续指标 |
| 提案器只覆盖槽位自检失败 | `REPLAY-*` 失败无模板 | 指纹层失败意味着密封集被改，应先修证据而不是打补丁 |
| 报告与账本是本地文件 | 本机高权限进程可删除 | 只追加 + 哈希链可发现篡改；2B/2C 再考虑外部留存 |
| 令牌为明文环境变量 | 泄露即被滥用 | 与现有知识令牌一致；后续统一轮换 |
| 上游无 LICENSE | 法务风险未闭合 | 仅内部使用，不对外分发 |

## 11. 下一批（2B/2C）与 G2 剩余项

| 批次 | 内容 | 前置与风险 |
| --- | --- | --- |
| 2B（构建与验证） | **已完成**：`thnl:1.5-p1` 覆盖层镜像、提示词/截断常数外置、K4 修复、逐字节与指纹验证 | 不改生产：p0 仍为 `THNL_IMAGE`，p1 仅本地构建 |
| 2B（切换收尾） | `docker save` 归档、`THNL_IMAGE=thnl:1.5-p1`、活动 Harness 目录只读挂载到 `/app/harness`、五组件整套重启、真实 BO 端到端 | 属生产变更，需单独授权；切换前保留 p0 tar 与回滚脚本 |
| 2C | Pi 有界上下文队列（已验证 Pi 包内无 `PreModelRequest` 等价事件，按方案放弃该项）；WebUI 版本/补丁/审计/回滚/趋势面板与重放基线报告 | 前端改动需构建并同步 `dist/`，面板数据须与 `/governance` 一致 |
| 收尾 | 密封集分层复核、每候选抽样复核、G2 判据逐项签核 | 2B/2C 完成后统一执行 |

## 12. 2B 实施结果（镜像 p1，未切换）

- 构建方式：`THNL/image_p1/Dockerfile` 以 `thnl:1.5-p0` 为基线，只覆盖 5 个 Python 文件；
  提示词与 `tool_policy.json` 在构建时直接取自 `THNL/harness`（治理模板是唯一来源，镜像内不再有第二份副本）；
  镜像 ID `sha256:bc9269c8…`，标签 `1.5-p1`。构建命令在 `THNL/` 下执行
  `docker build -f image_p1/Dockerfile -t thnl:1.5-p1 .`。
- 槽位树：`active/` 新增只读 `prompts/`（`instructions/` 4 个 + `workflows/` 4 个），已计入
  `config_hash` 与 `capabilities.slots`，快照/回滚/暂存都会携带；补丁动作白名单仍只覆盖
  `instructions`/`knowledge`/`tool_policy`，`prompts/` 在本批次为只读面。
- 外置机制：`app/harness_prompts.py` 以 `THNL_HARNESS_DIR`（默认 `/app/harness`）优先，
  缺失/为空/不可读时回退内置默认值；提示词文件与 `tool_policy.json` 的 `context_policy`
  都可被只读挂载替换，未挂载时行为与 p0 一致。
- 逐字节证据：4 个阶段“p0 渲染 = p1 内置默认 = p1 外置默认 = 挂载 active 树”；把
  `prompts/instructions/task_parser.md` 追加一行后仅 `task_parser` 变化（13348 → 13363 字符），
  证明文件被真实消费。
- K4 证据：同一场景 p0 的 checkpoint 为空、p1 写入 `{"round_index": 3, "next_phase": "surrogate"}`；
  只增加一次既有 `_save_checkpoint` 调用，未改字段。
- 回归：p1 镜像内 17/17 通过（含与 Windows Evaluator `default_input.json` 的契约哈希比对）；
  仓库侧 88/88 通过（新增 `prompts/` 槽位哈希与治理模板提示词契约两例）。
- 未做：`THNL_IMAGE` 切换、Harness 目录挂载、`docker save` 归档、真实 BO 端到端——均在切换收尾时执行，
  步骤与回滚见 wiki 05「2B 切换与回滚」。

详细证据：`docs/05_测试与验证/验证记录_ScienceRSI_阶段2B_20261224.md`。
