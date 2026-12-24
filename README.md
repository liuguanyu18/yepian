# 叶片项目 · 总入口

航空发动机涡轮叶片一维方案智能设计平台（THNL 1D）的工作区根目录。
平台采用四层架构：WebUI → Linux_Task_API → THNL Docker → Windows_Evaluator，另含 Phase2 二阶段气动/传热分析本地扩展。

- 平台版本：`1.1.0-independent` ｜ Docker 镜像：`thnl:1.5-p0` ｜ 输入契约：`1d_design_input v1`
- 本 README 只做导航，不复制内容；细节以各层文档为准，冲突时以代码和实际运行结果为准。

## 从哪里开始

| 你是谁 | 先看 |
| --- | --- |
| 新接手，想全面了解项目 | [docs/README.md](docs/README.md)（项目文档中心索引） |
| 部署/运维工程师 | [docs/02_部署与运维/THNL_1D_部署操作手册.md](docs/02_部署与运维/THNL_1D_部署操作手册.md) |
| 交付包内部细节 | [THNL_1D_1.1.0_source_and_image_20261109/README.md](THNL_1D_1.1.0_source_and_image_20261109/README.md) |
| 要一套可部署的包 | `release/` 下的 core.zip + phase2.zip（见下文） |

## 目录导航

| 目录 | 性质 | 说明 |
| --- | --- | --- |
| `docs/` | 项目文档中心 | 8 个分类：01 需求与方案、02 部署与运维、03 逆向工程分析、04 工具链盘点、05 测试与验证、06 归档_原始交付、07 行业调研、08 汇报材料 |
| `THNL_1D_1.1.0_source_and_image_20261109/` | 交付项目本体 | 服务源码、Docker 镜像、Phase2 九工具链、内嵌文档与 wiki；权威版本信息见其 `VERSION.md` |
| `release/` | 部署包 | 见下文「部署包」 |
| `StatorToolchain_Standalone/` | 工具链解压目录 | 独立包原始交付件的解压（9 个工具包），归档原件在 `docs/06_归档_原始交付/` |
| `StatorToolchain_Shared/` | 工具链解压目录 | 共享包原始交付件的解压（运行库 + 启动器） |
| `verification/` | 验证产物 | 各工具专项验证的输出；被 `docs/05_测试与验证/` 的验证记录以绝对路径引用，勿移动 |
| `rea_decompiled/` | 逆向反编译产物 | 被 `docs/03_逆向工程分析/` 的逆向报告引用，勿移动 |
| `.trae/` | IDE 配置 | 编辑器工作区配置 |

## 部署包（release/）

| 对象 | 大小 | 用途 |
| --- | ---: | --- |
| `THNL_Platform_1.1.0_20261217_core.zip` | 495 MB | 四层主链：Linux_Task_API、THNL 镜像、WebUI、Windows_Evaluator、deploy 脚本、文档 |
| `THNL_Platform_1.1.0_20261217_phase2.zip` | 793 MB | Phase2 二阶段服务 + 九工具运行时（Windows） |
| `THNL_Platform_1.1.0_20261217/` | 解压目录 | 上述两包合并后的完整目录，便于直接查阅 |

使用方式：两个 zip 解压到**同一个空目录**即组成完整部署根目录，再按其内 `docs/工程师接入README.md` 与本项目部署手册执行。

> 注意：上述 zip 与解压目录是 2026-12-17 的快照；源包文档（交付清单、checksum 等）已于 2026-12-21 更新（补充 Phase2 登记、修正 `WebUI/dist/index.html` 校验值）。**对外发版前请基于源包重新打包**，不要直接发送旧 zip。

## 快速启动（本机联调）

```bat
start_services.bat
```

按顺序拉起 Evaluator（:8080）、Task API（:8090）、WebUI（:3000）；Phase2 需单独启动（:8081），见部署手册 3.5 节。
生产部署不要使用该脚本，走 `THNL_1D_1.1.0_source_and_image_20261109/deploy/` 的安装流程。

## 约定

1. 文档一律归档到 `docs/` 的 8 个分类，不在根目录堆放；根目录只保留本 README 与启动脚本。
2. 交付包内部文档（含 wiki）随包维护，不迁移到 `docs/`；维护规则见其 `.trae/rules/wiki-maintenance.md`。
3. 事实来源优先级：运行结果 → 交付包 wiki → `docs/05_测试与验证` → `docs/03、04` 静态分析 → `docs/01` 设计意图。
4. 镜像、Linux_Task_API、Windows_Evaluator、WebUI、deploy 必须整套升级，禁止与 `thnl:1.0` / `thnl:1.4` 混用。
