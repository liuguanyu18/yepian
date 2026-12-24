# Vendor 说明：ScienceRSI 控制面副本

本目录是 **未修改的上游源码副本**，只用于阶段1 的治理控制面（补丁 / 版本 / 快照 /
审计 / 账本 / 重放评估）。上游工程位于 `D:\apps\sciencersiProject`，包版本 `0.1.0`。

## 硬规则

1. **零修改**：`UPSTREAM_MANIFEST.json` 中 `modified` 必须全部为 `false`。任何
   适配都要写在本仓库的 `app/harness/` 里，不允许改这里的文件。
2. **不混用旧版**：本副本与上游新版本不能混用；升级必须整目录替换并重算
   `UPSTREAM_MANIFEST.json`。
3. **许可**：上游未提供 LICENSE 文件，本副本仅限内部集成使用，不对外分发。

## 目录内容

| 路径 | 说明 |
| --- | --- |
| `sciencersi/control/` | 审计链、资源账本、权限策略、快照登记、事务控制器 |
| `sciencersi/domain/` | 补丁模型、版本存储、运行结果模型 |
| `sciencersi/evaluation/` | `ReplayEvaluator`、`FrozenEvaluator` |
| `sciencersi/hosts/base.py` | `HostAdapter` 八方法契约 |
| `sciencersi/hosts/toy.py` | 参考实现（仅供对照与测试，平台实际使用 `app/harness/host.py`） |
| `sciencersi/cli.py` | 上游命令行入口（保留以核对行为，不作为本平台入口） |
| `configs/permissions.yaml` | 上游默认权限样例（平台实际使用 `THNL/harness/thnl_harness_permissions.yaml`） |
| `tests/dry_run/` | 上游 DR-01 ~ DR-08 确定性干跑测试 |

**未纳入**：`hosts/openscience.py`（依赖外部运行时）、`adapters/`（上游未随源码分发）、
`tests/unit`、`tests/integration`（依赖 adapters 与 openscience host）。

## 运行上游干跑测试

Python 需 ≥ 3.11（`sciencersi/domain/runs.py` 使用 `enum.StrEnum`）。工作目录
`Linux_Task_API`：

```powershell
python tests/run_vendor_dry_run.py
```

该入口把 `vendor/` 放到 `sys.path` 首位并校验 `tests` 包解析在 `vendor/` 内，
避免与本仓库的 `tests/` 目录混淆。当前基线结果：8 个用例全部通过。

## 升级步骤

1. 用新版本整目录替换 `vendor/sciencersi`、`vendor/configs`、`vendor/tests`；
2. 重新生成 `UPSTREAM_MANIFEST.json`（sha256、行数、`modified` 标记、版本号）；
3. 跑 `python tests/run_vendor_dry_run.py` 与 `python -m unittest discover -s tests -p "test_harness_*.py"`；
4. 若上游契约有变（`HostAdapter` 方法签名、`TransactionController` 构造参数、
   `HarnessPatch` 必填字段），必须同步修订 `app/harness/` 并在变更日志中记录。
