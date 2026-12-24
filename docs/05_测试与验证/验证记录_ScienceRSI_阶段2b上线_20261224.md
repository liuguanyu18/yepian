# 验证记录：ScienceRSI 阶段2b 上线（镜像 p1 切换 + WebUI 治理面）

- 记录日期：2026-12-24
- 范围：阶段2b 的生产上线动作——镜像由 `thnl:1.5-p0` 切换到 `thnl:1.5-p1`、Task API 运行时改为
  `thnl_api311`、WebUI 新增治理面页面与侧边栏入口。
- 关联文档：[阶段2实施说明](../01_需求与方案/ScienceRSI集成_阶段2实施说明_20261224.md)、
  [验证记录 阶段2B](验证记录_ScienceRSI_阶段2B_20261224.md)、
  [wiki 05 运维与排障](../../THNL_1D_1.1.0_source_and_image_20261109/docs/wiki/05-运维与排障.md)。

## 1. 上线动作

| 序号 | 动作 | 结果 |
| --- | --- | --- |
| 1 | `docker save thnl:1.5-p1` 归档 | `THNL/image/thnl_bo_1.5_p1_harness.tar`，235.83 MB，sha256 `4ED0153D4CA4C89CFDCA5D35F30A4861DA13376FD2DABED3B82E56E1CBEF4612` |
| 2 | 代码合并到 `master` | 提交 `4fcfb16`（阶段2b 上线，含 app/harness、vendor、sealed、THNL/harness、THNL/image_p1、WebUI 前端） |
| 3 | Task API 运行时切换 | `thnl_api311`（Python 3.11.18）；预检 `import app.main` 成功、`image=thnl:1.5-p1`、`rsi=False`、`routes=58` |
| 4 | 启动脚本 | 新增 `start_api_p1.ps1`（WMI 脱离进程、日志 `logs/api.p1.log`、8090 占用前置检查）；`start_services.bat` 的 `PY_API` 改为 `thnl_api311` 并写入 `THNL_IMAGE=thnl:1.5-p1`、`THNL_RSI_ENABLED=false` |
| 5 | 重启 Task API | 停止旧进程（32732、19496），新进程 PID 9240 监听 `0.0.0.0:8090` |
| 6 | WebUI | 新增 `WebUI/public/governance.html`；`App.tsx` 侧边栏“治理面”入口；`npm run build` 产出 `index-cDY4fomO.js` |

> 启动方式的坑：从终端或脚本直接启动的 python 子进程会随启动会话结束被回收（本次两次实测进程立即消失）。
> 生产固定用 WMI 创建脱离进程，见 wiki 05「启动顺序」小节。

## 2. 接口与行为验收

| 验收项 | 期望 | 实测 | 结论 |
| --- | --- | --- | --- |
| `GET /api/v1/health` | `status=ok`、镜像为 p1、Docker 可达 | `status=ok`、`image.tags` 含 `thnl:1.5-p1`、`docker.reachable=true` | 通过 |
| `GET /api/v1/governance`（开关关闭） | 无 `harness` 字段、facets 仍为 5 项 | 顶层键 `release,read_only_targets,ledger,evaluator`；facets `image,input_contract,model_config_sha256,evaluator_binary_sha256,runtime_policy` | 通过 |
| 账本 | 哈希链有效 | `ledger.valid=true` | 通过 |
| 历史任务 | 列表与详情可读 | `/api/v1/tasks` 返回既有任务，页面轮询正常 | 通过 |
| 容器镜像 | 新任务使用 p1 | `docker ps -a` 显示 `thnl-20261224_130413_thnl … thnl:1.5-p1` | 通过 |
| 治理面板（关闭态） | 显示“治理面未启用”，无报错 | 浏览器实测：标题“治理面 · ScienceRSI”、状态“治理面未启用”、`← 返回一阶段` 可回首页 | 通过 |
| 侧边栏入口 | “二阶段分析”下方出现“治理面” | 硬刷新后出现；点击跳转 `/governance.html` | 通过（需 `Ctrl+Shift+R`，旧包 `index-B4VFb3Sq.js` 缓存会掩盖改动） |
| 治理面板（开启态口径） | 与 `/governance` 的 `harness` 块键一致 | 隔离实例 `:8097`（临时 Harness 根）：`stage=stage2_guard_aware_governance`、`baseline=7/8 discriminating=true`、`sealed.case_count=4`、`audit.valid=true`，与页面读取键一致 | 通过 |

## 3. 真实一维任务（p1）

| 任务 | 结果 |
| --- | --- |
| `20261224_130413_thnl` | **失败（首轮）**。初始化批 8/8 成功、可行 8/8；轮 1 完成 16 个观测；轮 2 更新代理模型时抛 `PiRPCError`，容器退出码 1 |
| `20261224_131035_thnl` | **通过（重试）**。同一输入在 p1 下跑完：`status=completed`、6 轮、56 个评估点、55 个可行点、`result.ready=true`、`constraint_validation.passed=true`；`recommended_solution` 为空、`result_accepted=false`（该输入下无满足全部必选约束的推荐点，属计算结果而非执行故障） |

失败原文（`docker logs thnl-20261224_130413_thnl`）：

```text
2026-12-24 05:08:05,759 | ERROR | __main__ | THNL optimization failed:
{"stopReason":"stop","usage":{"input":9606,"output":1744,"cacheRead":0,"cacheWrite":0,"reasoning":0,
"totalTokens":11350,...},"provider":"openai","model":"starlight/DeepSeek-V4.1-Flash",
"responseId":"chatcmpl-569e8910-18c9-4f06-a663-9d146b0280bc"}
  File "/app/modules/surrogate.py", line 36, in update  →  /app/integrations/pi/session.py line 249
integrations.pi.session.PiRPCError: {…同一 JSON…}
```

根因分析：

1. `integrations/pi/session.py` 在 `_prompt_once` 收到状态事件但**没有 assistant 消息内容**时抛 `PiRPCError`；
   本次状态里 `stopReason=stop`、`output=1744` tokens，说明模型确实产出了 token，但会话层没解析到消息体。
2. p1 只覆盖 5 个文件（`harness_prompts.py`、`prompts.py`、`subsystems/thnl/prompts.py`、
   `subsystems/thnl/modules/acquisition.py`、`subsystems/thnl/modules/stop.py`），
   `integrations/pi/**` 与 p0 完全一致；且未挂载 `/app/harness`，提示词渲染与 p0 逐字节一致。
3. 因此该失败不能归因于镜像切换，属于模型端点（`starlight/DeepSeek-V4.1-Flash`）在代理模型更新步骤的
   输出格式兼容问题，与阶段1 记录的路由 JSON 格式问题同类。

## 4. 未验证 / 遗留

| 项 | 状态 | 说明 |
| --- | --- | --- |
| p1 下真实 BO 全流程 | 通过（重试） | 首轮 `20261224_130413_thnl` 在轮 2 因模型 RPC 错误失败；同输入重试 `20261224_131035_thnl` 跑完 6 轮并产出 55 个可行点，说明失败为模型端点瞬时行为而非镜像缺陷 |
| `/app/harness` 只读挂载 | 未实施 | `docker_runner` 未改，当前 p1 使用镜像内置默认提示词；外置覆盖能力已在 2B 单独验证 |
| 治理面开启态生产演练 | 未实施 | 生产保持 `THNL_RSI_ENABLED=false`；开启需配令牌并重启，属单独授权的变更 |
| BO 轮次内模型输出容错 | 遗留缺陷 | `PiRPCError` 无重试；建议后续在会话层对“无消息体的 stop”做一次重试，或在端点侧固定输出格式 |
| 推荐点缺失 | 观察项 | `20261224_131035_thnl` 有 55 个可行点但 `recommended_solution` 为空、`result_accepted=false`；本次输入下无满足全部必选约束的推荐点，若后续输入反复出现需单独排查排序与必选约束口径 |

## 5. 回滚方式

1. 把 `THNL_IMAGE` 改回 `thnl:1.5-p0`（`start_services.bat` 与 `start_api_p1.ps1` 各一处）；
2. 按 wiki 05「启动顺序」用 WMI 重启 Task API；
3. 校验 `/api/v1/health` 的 `image.tags` 回到 `thnl:1.5-p0`；
4. p0/p1 的 tar 均保留，禁止 p0 代码搭配 p1 镜像。

## 6. 结论

镜像切换与治理面在接口、容器、页面三个层面均已验证通过，关闭态行为与接入前一致。真实一维任务在 p1 下
首轮因模型端点无消息体触发 `PiRPCError` 失败，同输入重试跑完 6 轮并产出 55 个可行点，证明 p1 主链可正常
执行；该错误与镜像切换无因果关系（`integrations/pi/**` 未改动、提示词渲染逐字节一致），属模型接入层
需要单独补的重试/容错。阶段2b 的生产验收结论为**通过（附一项模型端点容错遗留）**。
