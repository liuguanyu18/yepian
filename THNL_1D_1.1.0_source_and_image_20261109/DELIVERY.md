# THNL 平台交付包说明

> 文档总索引：[docs/README.md](docs/README.md)。

## 开始部署

1. 阅读 `VERSION.md` 和 `docs/工程师接入README.md`；
2. 复制 `deploy/config/deployment.example.env` 为 `deployment.env`，填写部署者自己的环境参数；
3. 按手册运行 Linux 和 Windows 预检查、安装、启动脚本；
4. 最后执行手册第 8 节的真实任务验收。

## 交付内容

- `Linux_Task_API/`：FastAPI 任务、对话和知识库服务；
- `THNL/`：THNL 配置、固定版 Docker 镜像和镜像修复源码；
- `WebUI/`：前端源码及已构建的 `dist/`；
- `Windows_Evaluator/`：计算服务、完整 Windows 运行库和 `1D_Design.exe`；
- `Phase2/`：二阶段分析服务与九工具链（OneDesign、BladeShape、ChainIO、S2、S1、STAN5、CoolingThermal、PlotResults、MAP），作为本地扩展随包交付；`deploy/` 脚本暂未覆盖 Phase2 的安装与 :8081 隧道，详见部署手册 Phase2 章节；
- `docs/`：用户说明和工程师从零部署手册；
- `deploy/`：统一参数文件、Linux/Windows 安装及验收脚本；
- `PACKAGE_CHECKSUMS_SHA256.txt`：包内关键文件校验值。

## 安全说明

交付包不包含真实模型 API Key、任务历史、知识库数据、运行日志、Python 虚拟环境或 `node_modules`。真实密钥只填写在部署者自己的 `deployment.env` 中，并应限制文件权限。

## 打包前验证

- WebUI TypeScript 检查和 Vite 生产构建通过；
- Linux Task API 与 Windows Evaluator Python 源码编译通过；
- 两个 FastAPI 应用均可导入并生成路由；
- 固定版镜像包内部标签和 SHA-256 已核对；
- Evaluator 模板契约指纹与 THNL 镜像标签、Linux Task API 预期值一致；
- 字段规范化、未知字段拒绝、候选边界和模板不匹配回归测试通过；
- 交付压缩包在生成后还需执行解压、结构、敏感文件和校验清单复核。

