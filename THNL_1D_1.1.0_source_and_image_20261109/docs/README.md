# THNL 文档总索引

本页是项目文档的唯一入口。按角色选择阅读路径，不必按目录顺序通读。

## 按角色阅读

| 角色 | 阅读顺序 |
| --- | --- |
| 设计人员（使用平台） | [用户使用说明](用户使用说明.md) → [wiki/README](wiki/README.md) |
| 部署与运维 | [VERSION.md](../VERSION.md) → [工程师接入README](工程师接入README.md) → [wiki/05-运维与排障](wiki/05-运维与排障.md) |
| 二次开发 | [wiki/01-系统架构](wiki/01-系统架构.md) → [wiki/02-一维优化流程](wiki/02-一维优化流程.md) → [wiki/03-二阶段分析流程](wiki/03-二阶段分析流程.md) → [README.md](../README.md) 的接口章节 |
| 算法与几何 | [wiki/04-几何映射与限制](wiki/04-几何映射与限制.md) |
| 交接验收 | [DELIVERY.md](../DELIVERY.md) → [工程师接入README](工程师接入README.md) 第 8、12 节 |

## 文档清单

| 文件 | 用途 | 状态 |
| --- | --- | --- |
| [../README.md](../README.md) | 部署、运行、算法阶段与全部 REST 接口的深入参考 | 现行·主文档 |
| [../VERSION.md](../VERSION.md) | 版本号、镜像、契约指纹、支持环境 | 现行·唯一版本事实来源 |
| [../DELIVERY.md](../DELIVERY.md) | 交付包内容与部署起步步骤 | 现行 |
| [../交付给工程师说明.md](../交付给工程师说明.md) | 交付说明（中文） | 现行·英文版见下 |
| [../ENGINEER_HANDOFF.md](../ENGINEER_HANDOFF.md) | 交付说明（英文） | 现行·与上同一内容 |
| [工程师接入README.md](工程师接入README.md) | 独立部署与工程接入完整手册 | 现行·部署权威 |
| [用户使用说明.md](用户使用说明.md) | 面向设计人员的操作说明 | 现行 |
| [CHANGELOG_1.1.0.md](CHANGELOG_1.1.0.md) | 1.1.0 修复项与升级要求 | 历史·1.1.0 |
| [wiki/README.md](wiki/README.md) | 项目 wiki 索引、当前状态快照、维护规则 | 现行·持续更新 |

`交付给工程师说明.md` 与 `ENGINEER_HANDOFF.md` 是同一份交付说明的中英文版本，内容等价；两者均不重复记录版本号以外的技术细节。

## 事实来源优先级

出现冲突时按以下顺序取值：

1. **代码与运行结果**：`Phase2/service/`、`Linux_Task_API/app/`，以及 `Phase2/runs/<job_id>/` 下的产物。
2. **版本事实**：`VERSION.md`（版本号、镜像标签、契约 SHA-256）。
3. **部署步骤**：`docs/工程师接入README.md`。
4. **当前运行状态**：`docs/wiki/README.md` 的"当前状态快照"。
5. **历史变更**：`docs/wiki/06-变更日志.md`。

## 文档维护约定

- 代码变更同步更新对应文档，规则见 [.trae/rules/wiki-maintenance.md](../.trae/rules/wiki-maintenance.md)。
- 新增文档必须在本页清单登记，并标明状态（现行/历史）。
- 历史文档不删除，只标注状态；被取代时在文首注明替代文档。
- 状态类结论必须附作业 ID、日志路径或代码位置，不写推测性表述。

## 尚未整理的重复项

以下内容存在重叠，是否合并需确认后再执行（当前保留原文，避免破坏外部引用）：

- 三份交付说明（`DELIVERY.md`、`交付给工程师说明.md`、`ENGINEER_HANDOFF.md`）的信息与 `VERSION.md` 部分重复。
- 根 `README.md` 的快速启动章节与 `docs/工程师接入README.md` 第 4-7 节存在步骤重复，前者偏手动、后者偏脚本化。
