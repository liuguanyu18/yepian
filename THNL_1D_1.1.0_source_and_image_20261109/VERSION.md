# THNL Platform Independent Deployment

- 交付版本：`1.1.0-independent`
- THNL 镜像：`thnl:1.5-p0`
- Evaluator 输入契约：`1d_design_input v1`
- 契约 SHA-256：`560720d8034b3ea25bd2e4308e89d5e824bde6c8830cddfb3e796675644d4b79`
- 构建日期：`2026-11-09`
- 支持环境：Ubuntu Server 22.04/24.04 LTS x86_64；Windows 10/11/Server x86_64
- 部署模式：联网独立部署

本版本将服务器地址、SSH 账户、端口、安装目录、模型配置和公共访问地址集中到 `deploy/config/deployment.env`，不依赖交付方现有服务器或开发目录。

本版本新增 Evaluator 输入契约指纹校验、模型输出字段规范化、候选参数边界校验及 OOM/SIGKILL 诊断。镜像、Windows Evaluator 和模板必须整套升级。

## Phase2 本地扩展

自 2026-12-21 起，交付清单补充登记 `Phase2/` 本地扩展：二阶段分析服务（FastAPI，Windows `:8081`）+ 九工具链（OneDesign、BladeShape、ChainIO、S2、S1、STAN5、CoolingThermal、PlotResults、MAP）。`deploy/` 脚本暂未覆盖 Phase2 的依赖安装与 :8081 端口隧道，需手动启动；MAP 支路另需独立交付的 v1/v2 叶型库（包外，由 `PHASE2_MAP_DATA_ROOTS` 白名单约束）。详见部署手册 Phase2 章节与 wiki `03-二阶段分析流程.md`。

