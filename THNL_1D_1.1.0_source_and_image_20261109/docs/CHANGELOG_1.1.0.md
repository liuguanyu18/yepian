# 1.1.0-independent 修复说明

## 重点修复

- 新增统一的 `1d_design_input v1` Evaluator 输入契约及稳定 SHA-256 指纹。
- THNL 在任务解析、初始化推荐和后续推荐三个阶段统一校验字段路径、类型、级编号与候选边界。
- 自动修复安全且无歧义的模型输出：数字字符串、缺失的 stage index、错放到 `total_parameters` 的 `compressor_mass_flow_kg_s`。
- 自动移除 `command`、`reason`、`explanation` 等已知非工程元数据；其他未知工程字段仍明确拒绝，避免静默改变设计任务。
- Windows Evaluator 健康接口公开模板格式、版本和指纹；Linux Task API 在任务启动前强制核对，不匹配时停止运行并给出明确错误。
- 将镜像、部署配置、前端提示和安装脚本统一到 `thnl:1.5`。
- 容器退出码 137 现在区分 OOM 与一般 SIGKILL，并返回可操作的诊断信息。
- 缩短后续推荐阶段携带的历史上下文，降低输入超限与容器内存压力。

## 升级要求

必须同时升级以下组件，不能与 1.0/1.4 混用：

1. `THNL/image/thnl_bo_1.5_contract_fixed.tar`
2. `Linux_Task_API/`
3. `Windows_Evaluator/service/`
4. `WebUI/dist/`
5. `deploy/` 和新的部署配置

旧服务进程不会自动加载新代码。替换文件后必须重启 Windows Evaluator、Linux Task API 和 WebUI 服务。

## 验证结果

- THNL 契约与固定输入测试：11 项通过。
- Linux Task API 测试：15 项通过。
- Windows Evaluator 测试：29 项通过。
- WebUI TypeScript 检查与生产构建通过。
- `thnl:1.5` 容器内初始化、acquisition 和契约指纹冒烟测试通过。
- 镜像导出后重新加载成功，标签和契约指纹保持一致。
