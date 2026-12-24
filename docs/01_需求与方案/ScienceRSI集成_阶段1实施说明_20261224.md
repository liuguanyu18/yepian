# ScienceRSI 与 THNL 集成 · 阶段1 实施说明

- 版本：v1.0（阶段1 落地版）
- 日期：2026-12-24
- 依据方案：`docs/01_需求与方案/ScienceRSI与THNL集成方案_最终版_v1.0.docx`
- 代码位置：git 分支 `feature/sciencersi-stage1`（worktree `_integration`），基线标签 `v1.1.0-baseline`
- 当前状态：阶段1（只读治理面）代码完成、测试通过、开关默认关闭；未启用生产主链

---

## 1. 为什么先做阶段1

集成方案要求“候选修改必须经过确定性校验，固定工况、Evaluator、封闭测试集、发布规则、资源账本只读”，
即模型只能提交修改请求，不能直接改这些对象。要满足这条，先需要的不是“更强的提示词”，而是：

1. 一个能原子地**快照 → 暂存 → 激活 → 评估 → 接受或回滚**的事务通道；
2. 一条**只追加、可校验**的审计链与资源账本；
3. 一个**默认拒绝**的权限白名单；
4. 一套**不能被候选版本改写**的评估依据（密封重放集）。

这四件事都不依赖改动设计主链，也不依赖改动镜像。因此阶段1 只接入治理面，并保证
**开关关闭时平台的行为、指纹与接口响应与接入前一致**（逐字节级，见第 6 节）。

## 2. 阶段0 闸门结论

| 闸门 | 结论 | 依据 |
| --- | --- | --- |
| 上游授权 | **未闭合（开放项）** | 上游 `D:\apps\sciencersiProject` 无 LICENSE 文件；本副本仅内部集成使用，不对外分发 |
| Python 运行时 | **已闭合** | 控制面 `sciencersi/domain/runs.py` 使用 `enum.StrEnum`（需 ≥3.11）；原 `thnl_api` 为 3.10.22，已建 `thnl_api311`（3.11.18）并安装 `requirements.txt`；上游干跑套件在该环境 8/8 通过 |
| 平台形态 | **已闭合** | Windows 单机 + Docker Desktop；方案C（跨机拆分治理面）不采用 |
| 主链可复用性 | **已闭合** | 上游 `TransactionController` / `HostAdapter` / `FrozenEvaluator` 可直接复用；`adapters/` 与 `hosts/openscience.py` 与本平台无关，不引入 |
| 密封集候选 | **已闭合** | `Linux_Task_API/data/` 下 4 个 `completed` 作业可冻结为守卫样本；1 个 `failed`（`exit_code=137`）列入 exclusion；运行中的任务不纳入、不停止 |
| Pi PreModelRequest 契约 | **未验证（阶段2 才需要）** | 阶段1 不读取该契约 |

## 3. 阶段1 范围与边界

**做（已交付）**

- `Linux_Task_API/vendor/`：上游控制面零修改副本 + `UPSTREAM_MANIFEST.json` + `VENDORING.md`；
- `Linux_Task_API/app/harness/`：`policy.py` / `host.py` / `replay.py` / `service.py`；
- `THNL/harness/`：槽位模板（`instructions.md`、`knowledge/*.md`、`tool_policy.json`）与权限策略；
- `Linux_Task_API/sealed/replay_20261224/`：密封重放集与哈希清单；
- `GET /api/v1/governance` 的 `harness` 块与两个写接口；
- `THNL_RSI_ENABLED` 等 6 个环境变量；新增 27 例测试。

**不做（明确排除）**

- 不修改镜像 `thnl:1.5-p0`、不改 WebUI、不改 Phase2；
- 不引入“提案器”（模型自动生成补丁）——阶段2；
- 不让 harness 槽位进入一维 BO 主链的提示词装配——阶段2；
- 不改 `thnl_api`（3.10）环境的任何代码。

## 4. 结构

```text
Linux_Task_API/
  app/harness/
    __init__.py     # 把 vendor/ 放进 sys.path（上游绝对导入 sciencersi.* 才能工作）
    policy.py       # HarnessSlotPolicy：allowed_actions + harness_slots（同一份 yaml）
    host.py         # ThnlHarnessHost：HostAdapter 八方法 → 文件槽位
    replay.py       # SealedReplay 装载 + StableEvaluator(k=3) + FrozenEvaluator
    service.py      # HarnessService：装配事务、忙判定、令牌 fail-closed、状态输出
  vendor/sciencersi/  # 上游零修改副本
  sealed/replay_20261224/
THNL/harness/
  instructions.md
  knowledge/{blade_thermal_limits,s2_convergence_rules,evaluator_contract_notes}.md
  tool_policy.json
  thnl_harness_permissions.yaml
```

运行时状态全部落在 `THNL_HARNESS_ROOT`（默认 `Linux_Task_API/data/_harness`）：
`active/`、`staging/`、`snapshots/`、`transactions/`、`recovery/`、`versions.json`、
`version_snapshots.json`、`audit.jsonl`、`ledger.jsonl`。

## 5. 契约细节

### 5.1 槽位与动作

| 动作 | 允许的键 | 写入位置 |
| --- | --- | --- |
| `replace_instruction` | `instructions` | `active/instructions.md` |
| `add_or_update_knowledge` | 任意 `[A-Za-z0-9][A-Za-z0-9_.-]{0,63}` | `active/knowledge/<key>.md` |
| `update_tool_config` | `validation_required`、`route` | `active/tool_policy.json` |

`operation.key` 额外受上游 `PatchOperation` 约束：禁止 `/`、`\`、`..`，仅允许 `[A-Za-z0-9_.-]+`。

### 5.2 两类任务（都不触发 Docker）

| 任务 | 判定 |
| --- | --- |
| `REPLAY-<作业ID>` | 密封集登记的历史作业指纹存在且未被改写（`manifest.json` 哈希校验在装载期完成） |
| `SELF-INSTRUCTIONS` | `instructions.md` 非空、不超 `max_instruction_chars`、含全部 `required_sections` |
| `SELF-KNOWLEDGE` | `required_knowledge` 列出的知识条目全部存在且非空 |
| `SELF-TOOL-POLICY` | `required_tool_config`（`route=verified`）一致，且 `validation_required` 为布尔 |

`healthcheck()` 只做**结构**校验（可读、JSON 合法、`validation_required` 是布尔），业务契约由
`SELF-*` 判定。二者分开是为了允许回滚到“缺业务条目但结构完整”的历史版本，否则回滚会被
自身校验拦住。

### 5.3 接受判据

沿用上游 `control/transactions.py`：

```text
improved = candidate.passed_count > baseline.passed_count and candidate.guards_passed
```

阶段1 的 `evaluator.json` 把**全部**任务都放进 `guard_tasks`，因此：

- 接受 ⇔ 守卫全过 **且** 相对基线有严格改进；
- 不存在“牺牲守卫项换指标”的路径；
- 基线槽位完整时，正常结果是 `REJECTED`（无严格改进），这是预期而非故障。

重复 k=3 次重放并要求 `passed_count`、`guards_passed`、逐任务 `passed` 完全一致，
不一致抛 `ReplayInstability`，事务回滚为 `FAILED`。

### 5.4 原子性

`ThnlHarnessHost.activate()` 保留上游三个故障注入点，用于验证“写前失败 / 移动后失败 / 注册前失败”
三种情况下都能恢复到快照：

| `fault_point` | 注入位置 |
| --- | --- |
| `write` | 激活写之前 |
| `load` | 已把 `active/` 挪到 `transactions/backup-*` 之后 |
| `register` | 候选已就位、版本登记之前 |

测试 `test_fault_points_roll_back_and_survive_rebuild` 逐点验证：状态恢复、版本数不变、审计链有效、
重建服务后仍一致。

## 6. 开关关闭时的等价性

| 方面 | 关闭时行为 |
| --- | --- |
| 文件系统 | `HarnessService.status()` 直接返回 `{"enabled": false}`，不创建 `data/_harness`（测试断言目录不存在） |
| `GET /api/v1/governance` | 不追加 `harness` 字段，键集合仍为 `evaluator/ledger/read_only_targets/release`（测试断言） |
| 写接口 | `404 harness governance is disabled` |
| 发布指纹 | `_release_fingerprint()` 未改动，指纹逐字节一致 |
| 一维/二阶段主链 | 未触碰任何调用路径 |

## 7. 接口

| 方法与路径 | 鉴权 | 返回 |
| --- | --- | --- |
| `GET /api/v1/governance` | 无 | 关闭：原样；开启：追加 `harness{enabled,healthy,token_configured,busy,paths,capabilities,active_version,versions,version_snapshots,audit,ledger,sealed,acceptance_rule}` |
| `POST /api/v1/governance/harness/patches` | `X-THNL-RSI-Token` | `transaction_id/status/active_version/patch_id/patch_hash/evaluation/error/audit_valid` |
| `POST /api/v1/governance/harness/rollback` | 同上 | `status/from_version/active_version/target_version/audit_valid` |

状态码：关闭 `404`、未配令牌 `503`、令牌错误 `403`、平台忙 `409`、请求不合法（schema / `base_version`
不匹配 / 动作或键不在白名单 / 未知版本）`400`。

## 8. 风险与开放项

| 项 | 影响 | 处置 |
| --- | --- | --- |
| 上游无 LICENSE | 法务风险 | 仅内部使用；对外交付前需取得授权或替换 |
| 上游 `modified=false` 依赖人工纪律 | 升级时易被顺手改坏 | `UPSTREAM_MANIFEST.json` + `python tests/run_vendor_dry_run.py` 作为回归闸门 |
| 审计链与账本是本地文件 | 本机高权限进程可删除整个 `data/_harness` | 只追加 + 哈希链可发现篡改，但不能阻止删除；阶段2 需外部副本或只增日志 |
| 密封集为“冻结指纹”而非工件副本 | 只能证明历史作业存在，不能重算 | 方案既定：阶段1 不做重算；阶段2 才接真实评估 |
| 令牌为明文环境变量 | 泄露即被滥用 | 与现有 `THNL_KNOWLEDGE_ADMIN_TOKEN` 一致；后续统一轮换与权限隔离 |
| 阶段1 槽位未被主链消费 | 补丁不影响设计结果 | 设计如此；阶段2 才把槽位接入提示词装配 |

## 9. 阶段2 预告（未实施）

1. 把 `instructions`/`knowledge` 接入一维任务提示词装配（镜像内读取，只读挂载）；
2. 引入真实评估器（固定工况 + 分层密封集 + 指标回退判定，M1/M2/M3）；
3. 提案器：模型产出 `HarnessPatch`，经同一事务通道提交；
4. 版本指纹扩展 harness 版本，写入 `result.json`/`release.json`，使历史经验自动降级；
5. 密钥与令牌治理（轮换、最小权限、审计留存）。
