# THNL Research Workbench WebUI

面向航发涡轮叶片一维方案设计的对话式 Web 前端。第一版直接连接现有 `Linux_Task_API`，提供：

- 设计任务创建与历史任务切换；
- THNL 工具执行过程、优化轮次和计算状态可视化；
- 参数、评估结果与 workspace 成果文件查看；
- 任务停止、失败恢复和实时轮询。

## 启动

先启动 `Linux_Task_API`（默认 `http://127.0.0.1:8090`），再执行：

```powershell
cd WebUI
npm install
npm run dev
```

浏览器访问 `http://127.0.0.1:3000`。API 地址可以在左下角“服务设置”中修改。

生产构建：

```powershell
npm run build
```

## 技术与复用边界

界面采用 React、Vite 和 Arco Design，沿用 AionUI 的多会话工作台、对话式工具卡与成果侧栏产品结构。没有引入 AionUI 的 Electron 主进程、聊天渠道、通用电脑控制或模型供应商管理。

执行状态采用显式的 `created/running/completed/failed/stopped` 状态和工具阶段事件，参考 Open Interpreter/ACP 的客户端—执行器分离方式；THNL 优化循环仍由原有后端确定性执行。

详见 [THIRD_PARTY_NOTICES.md](./THIRD_PARTY_NOTICES.md)。
