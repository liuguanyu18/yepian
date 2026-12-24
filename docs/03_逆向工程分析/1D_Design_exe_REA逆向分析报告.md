# 1D_Design.exe REA 逆向分析报告

> 分析方式：**纯静态**（REA + Ghidra 12.2 反编译 + PE 结构解析）。全程未运行目标可执行文件。
> 分析日期：2026-12-07

---

## 1. 目标标识

| 项 | 值 |
|---|---|
| 路径 | `D:\apps\叶片项目\StatorToolchain\assets\onedesign\1D_Design.exe` |
| 大小 | 807,936 字节 |
| SHA-256 | `5E6CE8BECA4FDB6AB35244B166FA1C6028444CCB419303E367C1E02351674D30` |
| MD5 | `9e11c44a045fb7895c94fca2894bd619` |
| 架构 | x86-64（machine `0x8664`） |
| 子系统 | GUI（subsystem = 2） |
| 链接时间戳 | 1780043936 → **2026-05-29 08:38:56 UTC** |
| ImageBase | 固定 `0x400000` |
| 编译器 | **MinGW-W64 GCC 8.1.0**（`GCC: (x86_64-posix-seh-rev0, Built by MinGW-W64 project) 8.1.0`） |
| 链接器 | GNU ld 2.30 |
| 应用元数据 | `QCoreApplication::setApplicationName("1D_Design")` / `setOrganizationName("1D_Design")` / `setApplicationVersion("1.0")` — [0x404110.c:76-83](file:///D:/apps/%E5%8F%B6%E7%89%87%E9%A1%B9%E7%9B%AE/rea_decompiled/1D_Design/functions/0x404110.c#L76-L83) |

**定性**：原生 C++/Qt 5 桌面 GUI 程序，非 PyInstaller / Nuitka / Cython 打包产物。二进制中未检出任何 Python 引导器特征。这是 StatorToolchain 工具链中**唯一的原生 Qt 前端**，其余 8 个工具均为 Python 编译产物。

### 反编译证据链

| 项 | 值 |
|---|---|
| REA Evidence ID | `ev_47f962e29a3f25103b305ce840dc312699d469efaf858216451250e140a5d695` |
| Provider | Ghidra 12.2（`--provider ghidra`） |
| Analysis profile | `8231b2eb81f4a698ef0c7bbb1bc985ef67ef2e13086e15d58c204ee9f1c2938d` |
| 识别函数总数 | 1316 |
| 成功反编译出实体 | 679 |
| 反编译失败 | 0 |
| 产出目录 | `D:\apps\叶片项目\rea_decompiled\1D_Design\functions\*.c`（11.9 MB） |

---

## 2. 节区与熵值

| 节区 | VA | 虚拟大小 | 文件偏移 | 原始大小 | 特征 | 熵 |
|---|---|---|---|---|---|---|
| `.text` | 0x001000 | 0x09cd50 | 0x000400 | 0x09ce00 | `0x60500060` R-X CODE | **6.016** |
| `.data` | 0x09e000 | 0x000230 | 0x09d200 | 0x000400 | `0xc0600040` RW INIT | 0.884 |
| `.rdata` | 0x09f000 | 0x00ea00 | 0x09d600 | 0x00ea00 | `0x40600040` R-- INIT | **6.360** |
| `.pdata` | 0x0ae000 | 0x001d94 | 0x0ac000 | 0x001e00 | `0x40300040` R-- | 5.759 |
| `.xdata` | 0x0b0000 | 0x00d52c | 0x0ade00 | 0x00d600 | `0x40300040` R-- | 6.276 |
| `.bss` | 0x0be000 | 0x0009c0 | — | 0 | `0xc0600080` RW UNINIT | n/a |
| `.idata` | 0x0bf000 | 0x009af0 | 0x0bb400 | 0x009c00 | `0xc0300040` RW | 5.362 |
| `.CRT` | 0x0c9000 | 0x000068 | 0x0c5000 | 0x000200 | `0xc0400040` RW INIT | 0.280 |
| `.tls` | 0x0ca000 | 0x000010 | 0x0c5200 | 0x000200 | `0xc0400040` RW INIT | ~0 |

**判读**：所有节区熵值均落在 5.3–6.4 区间，为未加壳、未加密的正常编译产物特征（加壳/加密通常 > 7.2）。`.CRT` / `.tls` / `.bss` / `.idata` 的节名组合是 MinGW-W64 的典型布局。

---

## 3. 安全加固状态 ⚠️

### 3.1 DllCharacteristics = `0x0000`

这是本次分析**最严重的结构性缺陷**：

| 缓解措施 | 标志位 | 状态 |
|---|---|---|
| ASLR（动态基址） | `IMAGE_DLLCHARACTERISTICS_DYNAMIC_BASE` (0x40) | ❌ **关闭** |
| DEP / NX（数据执行保护） | `IMAGE_DLLCHARACTERISTICS_NX_COMPAT` (0x100) | ❌ **关闭** |
| 高熵 ASLR（64 位） | `HIGH_ENTROPY_VA` (0x20) | ❌ **关闭** |
| 强制完整性校验 | `FORCE_INTEGRITY` (0x80) | ❌ **关闭** |
| SEH 保护 | `NO_SEH` (0x400) | ❌ 未声明 |
| 终端服务感知 | `TERMINAL_SERVER_AWARE` (0x8000) | ❌ 未声明 |

配合固定 `ImageBase = 0x400000`，意味着**该进程每次加载都在同一地址，且不启用 DEP**。任何内存破坏漏洞都可以用固定的 ROP gadget 地址稳定利用，没有 ASLR 熵增作为防线。

> 归因判断：这是 MinGW-W64 GCC 8.1.0 时代的默认行为——`-Wl,--dynamicbase` / `-Wl,--nxcompat` 不是默认开启项，需要开发者显式传入。属于**构建配置疏漏**，非恶意设计。

### 3.2 代码签名

- Authenticode 证书表（DataDir `SECURITY`）大小 = **0** → **未签名**
- 与工具链中其他 exe 一致（整个 StatorToolchain 包均无签名）

### 3.3 资源目录

- DataDir `RESOURCE` 大小 = **0** → **无任何内嵌资源**
- 所有配置文件均为**外部磁盘文件**（见 §6）

### 3.4 反调试 / 反分析特征

**未检出**。导入表中无 `IsDebuggerPresent`、`CheckRemoteDebuggerPresent`、`NtQueryInformationProcess`、`OutputDebugString` 时序探测、`GetTickCount` 差值检测等任何反调试 API。

> 对比：同批分析的 `MAPmains1-sa.exe` 检出了反调试 API 导入；`1D_Design.exe` 干净。

---

## 4. 导入表

共 **11 个 DLL、665 个导入函数**。

| DLL | 数量 | 说明 |
|---|---|---|
| `Qt5Widgets.dll` | 256 | GUI 控件（QTabWidget / QBoxLayout / QStatusBar / QDoubleValidator …） |
| `Qt5Core.dll` | 250 | QString / QJsonObject / QSettings / QCoreApplication / **`qEnvironmentVariable`** / **`qputenv`** |
| `Qt5Gui.dll` | 32 | QPen / QColor / QDoubleValidator |
| `Qt5Charts.dll` | 31 | QChartView / QValueAxis —— 用于绘制一维计算结果曲线 |
| `msvcrt.dll` | 28 | MinGW 链接的 MSVC 运行时 |
| `KERNEL32.dll` | 27 | 临界区、进程/线程、`GetCommandLineW` |
| `libstdc++-6.dll` | 19 | **`std::thread::_M_start_thread`** / `std::thread::detach` |
| `Qt5Network.dll` | 11 | QNetworkRequest / QNetworkReply / `setTransferTimeout` |
| **`WINHTTP.dll`** | **9** | `WinHttpOpen` / `WinHttpConnect` / `WinHttpOpenRequest` / `WinHttpSendRequest` / `WinHttpReceiveResponse` / `WinHttpQueryHeaders` / `WinHttpReadData` / `WinHttpCloseHandle` |
| `SHELL32.dll` | 1 | `CommandLineToArgvW` |
| `libgcc_s_seh-1.dll` | 1 | `_Unwind_Resume`（SEH 异常展开） |

**符号状态说明**：679 个内部函数在反编译产出中**全部为 `FUN_xxxxxxxx` 形式**，二进制内不含 C++ 修饰名；所有 `_ZN...` 修饰符号仅出现在导入表（由 Qt/库 DLL 导出）。因此本报告中所有功能定位均通过**字符串常量 + Qt API 名交叉印证**得出，属于强证据但**不等同于拥有原始符号**。

**风险相关导入**：`WINHTTP.dll`（9 个函数）+ `qEnvironmentVariable` + `qputenv` 的组合，构成了完整的"可被环境变量重定向的对外网络请求"能力。详见 §5、§7。

---

## 5. AI 助手子系统（核心发现）

### 5.1 出站请求的唯一构造点

[FUN_0044af80](file:///D:/apps/%E5%8F%B6%E7%89%87%E9%A1%B9%E7%9B%AE/rea_decompiled/1D_Design/functions/0x44af80.c) 是全程序**唯一**拼装 chat-completions 载荷的函数，签名 `void FUN_0044af80(QObject *param_1 /*AIAssistant*/, QString *param_2 /*user prompt*/)`。

载荷结构（**字面量确证**）：

```json
{
  "model": "<ai/model 配置值，默认 gpt-4o-mini>",
  "messages": [
    { "role": "system", "content": "<固定字面量 @0x4a6970>" },
    { "role": "user",   "content": "<param_2 —— 唯一可变载荷>" }
  ],
  "temperature": 0.2
}
```

| 字段 | 来源 | 代码位置 |
|---|---|---|
| `messages[0].role` | 字面量 `"system"` @ `0x4a6961` | L247 / L259 |
| `messages[0].content` | 字面量 @ `0x4a6970`（见下） | L272 / L284 |
| `messages[1].role` | 字面量 `"user"` @ `0x4a6b79` | L301 / L313 |
| `messages[1].content` | **`param_2`**（`QJsonValue::QJsonValue(&local_88, param_2)`） | **L326 / L327** |
| `model` | `FUN_0044ad00()` → `ai/model` 配置 | L344 / L345 |
| `temperature` | 立即数 `0.2`，**不可配置** | L372 / L373 |

**system prompt 全文**（@ `0x4a6970`，硬编码常量，不含任何运行时数据）：

> 你是 1D_Design 软件中的涡轮一维设计智能助手。默认使用中文回答，除非用户明确要求其他语言。回答应优先服务工程任务，风格要求准确、克制、可执行。如果用户给出的是普通咨询，就直接回答，不要捏造软件状态。如果用户给出的是参数生成或参数检测类请求，请严格遵守用户消息中的结构化输出要求。涉及可回填 JSON 时，必须保证字段名准确、JSON 合法、不要输出多余代码块或注释。

### 5.2 传输链（Qt 构造 + WinHTTP 发送）

L442-522 将 JSON 用 `QJsonDocument::toJson(Compact)` 序列化后，填入一个 0x40 字节的堆 functor 对象，其 vtable 指向 `.rdata` 中的 `PTR_FUN_004a6c70`。

**vtable 内容（从 PE `.rdata` 直接读出，8 字节小端）**：

| 地址 | 指向 | 角色 |
|---|---|---|
| `0x4a6c70` | `0x447b10` | 析构 |
| `0x4a6c78` | `0x447bc0` | 辅助/克隆 |
| `0x4a6c80` | **`0x449720`** | **invoke —— 线程体** |

**functor 字段偏移映射**（构造端与消费端逐项对上）：

| 偏移 | `FUN_0044af80` 写入 | `FUN_00449720` 读取 |
|---|---|---|
| `+0x08` | `ExternalRefCountData::getAndRef(param_1)` | 引用计数 |
| `+0x10` | `param_1`（AIAssistant QObject） | 回调目标对象 |
| `+0x18` | `local_78` = QUrl | **url** |
| **`+0x20`** | **`local_148` = `toJson()` 结果** | **body** |
| `+0x28` | `local_140` = `local_170`（API Key） | **apikey** |
| `+0x30` | 请求序号 `lVar2 + 1` | 回调携带 |
| `+0x38` | `1200000`（超时 20 分钟） | 传给 WinHTTP |

随后 `std::thread::_M_start_thread(...)`（L522）+ `std::thread::detach()`（L556）：**WinHTTP POST 在游离线程上同步执行**，结果通过 `QMetaObject::invokeMethodImpl(..., Qt::QueuedConnection)` 投递回 GUI 线程。

[FUN_00449720.c:53](file:///D:/apps/%E5%8F%B6%E7%89%87%E9%A1%B9%E7%9B%AE/rea_decompiled/1D_Design/functions/0x449720.c#L53) 是全程序**唯一**的 WinHTTP 传输层调用点：

```c
FUN_004486a0(local_98, param_1 + 0x18 /*url*/, (longlong*)(param_1 + 0x20) /*body*/, param_1 + 0x28 /*apikey*/);
```

[FUN_004486a0](file:///D:/apps/%E5%8F%B6%E7%89%87%E9%A1%B9%E7%9B%AE/rea_decompiled/1D_Design/functions/0x4486a0.c) 的传输细节（**字面量确证**）：

- `WinHttpOpen(L"1D_Design/1.0", ...)` —— User-Agent 暴露软件名与版本
- `WinHttpSetTimeouts(15000, 15000, 30000, ...)`
- scheme 为 `https` 时 `flags |= 1<<23`（`WINHTTP_FLAG_SECURE`）
- `WinHttpOpenRequest(h, L"POST", path, ...)`
- 请求头字面量 @ `0x4a6650`：
  ```
  Content-Type: application/json\r\nAuthorization: Bearer %1\r\nConnection: close\r\n
  ```
- `WinHttpQueryHeaders(0x20000013)` 取 HTTP 状态码
- `WinHttpReadData(buf, 0x2000)` 循环累积响应体
- 返回结构 `{ok, httpStatus, body, error}`

> **注意**：`FUN_0044af80` 中 L195-244 构造了一个 `QNetworkRequest` 并设置 `Content-Type` / `Authorization` 头，但该对象**从未用于发送**——实际发送走 WinHTTP 线程。这段 QNetworkRequest 代码仅用于 URL 合法性校验路径（`QUrl::isValid` / `scheme` / `host`）。`Qt5Network.dll` 的 11 个导入属于此类残留使用。

### 5.3 响应解析

[FUN_00447fb0](file:///D:/apps/%E5%8F%B6%E7%89%87%E9%A1%B9%E7%9B%AE/rea_decompiled/1D_Design/functions/0x447fb0.c) 负责解析回包，按 OpenAI 格式读取 `choices[].message.content`：

- @ `0x4a65e0` `"AI response is not valid JSON: %1"`
- @ `0x4a6588` `"AI response does not contain choices."`
- @ `0x4a65be` `"AI response content is empty."`
- 键名字面量：`"choices"` @ `0x4a657f`、`"message"` @ `0x4a65ae`、`"content"` @ `0x4a65b6`

### 5.4 配置项与默认值

| 配置项 | 读取函数 | 环境变量覆盖 | 默认值 |
|---|---|---|---|
| API URL | [FUN_0044aa80](file:///D:/apps/%E5%8F%B6%E7%89%87%E9%A1%B9%E7%9B%AE/rea_decompiled/1D_Design/functions/0x44aa80.c) | `AI_ASSISTANT_API_URL` @ `0x4a67c4` | `https://api.openai.com/v1/chat/completions` @ `0x4a6778`（`DAT_004be058`） |
| API Key | [FUN_0044a880](file:///D:/apps/%E5%8F%B6%E7%89%87%E9%A1%B9%E7%9B%AE/rea_decompiled/1D_Design/functions/0x44a880.c) | `AI_ASSISTANT_API_KEY` @ `0x4a67af` | `""`（`DAT_004be060`） |
| Model | [FUN_0044ad00](file:///D:/apps/%E5%8F%B6%E7%89%87%E9%A1%B9%E7%9B%AE/rea_decompiled/1D_Design/functions/0x44ad00.c) | `AI_ASSISTANT_MODEL` @ `0x4a67d9` | `gpt-4o-mini` @ `0x4a67a3`（`DAT_004be050`） |

设置对话框 [FUN_00441120](file:///D:/apps/%E5%8F%B6%E7%89%87%E9%A1%B9%E7%9B%AE/rea_decompiled/1D_Design/functions/0x441120.c) 的模型输入框占位符为 `"gpt-4o-mini / deepseek-v4-pro"`，日志键 `has_model` / `has_api_key`。

**持久化位置**：`QSettings::QSettings(ptr, 0)` 使用默认 `NativeFormat`，在 Windows 上即注册表。结合 org/app 名均为 `"1D_Design"`：

```
HKCU\Software\1D_Design\1D_Design
    ├── ai_api_url        (REG_SZ)
    └── ai\
        ├── api_key       (REG_SZ)   ← 明文
        └── model         (REG_SZ)
```

写入点：[FUN_0044cb60](file:///D:/apps/%E5%8F%B6%E7%89%87%E9%A1%B9%E7%9B%AE/rea_decompiled/1D_Design/functions/0x44cb60.c)（`setValue ai/api_key`）；环境变量同步：[FUN_0044c990](file:///D:/apps/%E5%8F%B6%E7%89%87%E9%A1%B9%E7%9B%AE/rea_decompiled/1D_Design/functions/0x44c990.c)（`qputenv AI_ASSISTANT_MODEL`）、[FUN_0041ec70](file:///D:/apps/%E5%8F%B6%E7%89%87%E9%A1%B9%E7%9B%AE/rea_decompiled/1D_Design/functions/0x41ec70.c)（`qputenv` URL + Key 两者）。

---

## 6. `content` 赋值链 —— 外发数据字段级清单

### 6.1 六条入口路径

| # | 入口 | 传入 `param_2` | 性质 |
|---|---|---|---|
| 1 | [0x42f8f0.c:75](file:///D:/apps/%E5%8F%B6%E7%89%87%E9%A1%B9%E7%9B%AE/rea_decompiled/1D_Design/functions/0x42f8f0.c#L75) | `param_1` 原样 | 直接透传（对应 CLI `--agent_prompt`） |
| 2 | [0x4425e0.c:68](file:///D:/apps/%E5%8F%B6%E7%89%87%E9%A1%B9%E7%9B%AE/rea_decompiled/1D_Design/functions/0x4425e0.c#L68) | `param_2` 原样 | 直接透传（`Dispatch direct AI follow-up prompt`） |
| 3 | [0x443130.c:694](file:///D:/apps/%E5%8F%B6%E7%89%87%E9%A1%B9%E7%9B%AE/rea_decompiled/1D_Design/functions/0x443130.c#L694) | `param_2` = `message_text` | 聊天框原文（键名由同函数 L141 确证） |
| 4 | [0x443130.c:675](file:///D:/apps/%E5%8F%B6%E7%89%87%E9%A1%B9%E7%9B%AE/rea_decompiled/1D_Design/functions/0x443130.c#L675)<br>[0x441f30.c:129](file:///D:/apps/%E5%8F%B6%E7%89%87%E9%A1%B9%E7%9B%AE/rea_decompiled/1D_Design/functions/0x441f30.c#L129) | `FUN_004653a0` 产物 | **参数检测 —— 数据量最大** |
| 5 | [0x443130.c:882](file:///D:/apps/%E5%8F%B6%E7%89%87%E9%A1%B9%E7%9B%AE/rea_decompiled/1D_Design/functions/0x443130.c#L882) | `QStringList_join(..., "\n")` | 技能驱动（含条件式设计快照） |
| 6 | [0x443130.c:950](file:///D:/apps/%E5%8F%B6%E7%89%87%E9%A1%B9%E7%9B%AE/rea_decompiled/1D_Design/functions/0x443130.c#L950) | `FUN_00457340 → FUN_004557f0` | 参数生成 |

主派发器 [FUN_00443130](file:///D:/apps/%E5%8F%B6%E7%89%87%E9%A1%B9%E7%9B%AE/rea_decompiled/1D_Design/functions/0x443130.c) 签名：`(QObject *param_1, QString *param_2 /*message_text*/, QString *param_3 /*设计上下文*/, longlong param_4, int param_5)`。埋点标签确证：`agent_chat_dispatch` / `agent_skill_dispatch` / `agent_focused_parameter_inspection` / `agent_recommendation` / `agent_parameter_generation`。

### 6.2 路径 4：参数检测 prompt — [FUN_004653a0](file:///D:/apps/%E5%8F%B6%E7%89%87%E9%A1%B9%E7%9B%AE/rea_decompiled/1D_Design/functions/0x4653a0.c)

用 `QTextStream` 逐段拼接，共 8 个区块：

#### ① `[分析目标]` / `[输出规则]`（L62-84）
纯静态指令文本 @ `0x4a9660`–`0x4a9de0`，含角色定义（`你是涡轮一维设计软件中的"参数检测智能体"`）、四段正文标题（`总体判断` / `主要问题` / `调整建议` / `是否建议修改`）、`[AUTO_APPLY_JSON]` 回填协议。**无运行时数据**。

其中明确声明了允许回填的字段白名单：
- `general`：`P4, T4, G0, Pi_Turbine, FRATIO, CFC, CFH, G0_Comp, N_Stage`
- `stages[].fields`：`N_Rotating, Pi_Stage, Lu_Stage, W_Stage, Miu_Stage, ALF1_Stage, Eff_Stage, Rm_Stage, Loss_SR, Gcv1, Chord_S, Chord_R, Pcv1, Tcv1, Gcv2, Pcv2, Tcv2, Gcr1, Pcr1, Tcr1, Gcr2, Pcr2, Tcr2`

#### ② `[参数推荐技能参考]`（L85-104）⚠️
由 `FUN_00458da0 → `[FUN_004586e0](file:///D:/apps/%E5%8F%B6%E7%89%87%E9%A1%B9%E7%9B%AE/rea_decompiled/1D_Design/functions/0x4586e0.c#L45) 加载**本地磁盘文件全文**并原样拼入 prompt：

- 候选相对路径：`skills/parameter_recommendation_skill.md`（@ `0x4a9090`）、`parameter_recommendation_skill.md`（@ `0x4a90c0`）
- 搜索起点：`QDir::currentPath()` 与 `QCoreApplication::applicationDirPath()` **两个**
- 搜索深度：每个起点向上 `QDir::cdUp()` **最多 5 级**（`local_84 = 5`）
- 读取方式：`QFile::open(0x11)`（ReadOnly|Text）+ `QIODevice::readAll()`，**全文无过滤**

> **风险**：这是一条**任意文件内容外带通道**。只要攻击者能在程序工作目录或安装目录的向上 5 级路径中放置同名 `.md` 文件，其全部内容会随下一次 AI 请求上传到配置端点。当前项目中该文件不存在（Glob 未命中），实际发送为空。

#### ③ `[本轮重点关注]`（L129-133）
调用方传入的焦点文本，`trimmed()` 后原样拼接。

#### ④ `[推荐参考范围-总体参数]`（L145-160）
数据源：全局单例 `FUN_0042b5e0()`（Meyers singleton，`&DAT_004be048`，由 `FUN_0042a600` 刷新）。
记录步长 0x30 字节，逐条格式化为：`<字段名>: <min> ~ <max>；提示：<hint>\n`

这些范围是**编译进二进制的静态表** —— [0x42a600.c:114+](file:///D:/apps/%E5%8F%B6%E7%89%87%E9%A1%B9%E7%9B%AE/rea_decompiled/1D_Design/functions/0x42a600.c#L114) 硬编码了 `("P4","VAL_P4",...)`、`("T4","VAL_T4",...)`、`("Massflow","VAL_MASSFLOW",...)`、`("Pi_Turbine","VAL_PI",...)`、`("N_Stage","VAL_STAGE",...)` 等四元组（字段名 / 配置键 / 单位 / 提示）。

#### ⑤ `[推荐参考范围-级参数]`（L161-179）
数据源：全局单例 `FUN_0042d280()`。记录步长 0x38 字节，格式：`<字段名> (row=<r>, col=<c>): <min> ~ <max>；提示：<hint>\n` —— **额外泄露 GUI 表格的行列坐标**。

#### ⑥ `[当前总体输入]`（L182-232）—— **9 项实测设计输入**

| 输出标签 | 结构体偏移 | 备注 |
|---|---|---|
| `P4(kPa)=` | `param_2 + 8`（QString） | **特殊处理**：若 `toDouble() >= 10000` 则 `/1000` 并按 `'f'`/6 位格式化（推断内部单位为 Pa，外发自动转 kPa）；否则原字符串外发 |
| `T4(K)=` | `param_2 + 0` | |
| `G0(kg/s)=` | `param_2 + 0x18` | |
| `Pi_Turbine=` | `param_2 + 0x10` | |
| `FRATIO=` | `param_2 + 0x20` | 流量分配比 |
| `CFC=` | `param_2 + 0x28` | |
| `CFH=` | `param_2 + 0x30` | |
| `G0_Comp(kg/s)=` | `param_2 + 0x38` | |
| `N_Stage=` | `param_2 + 0x40` | 级数 |

#### ⑦ `[各级设计参数]`（L236-302）—— **每级 20 项**

数组遍历 `iVar7 = 0 .. N_Stage-1`，每项经 `FUN_00463600(&out, param_2 + <off>, iVar7)` 取第 `iVar7` 级的值：

| 输出标签 | 偏移 | | 输出标签 | 偏移 |
|---|---|---|---|---|
| `N=` | `+0x50` | | `Gcv1(%)=` | `+0xa8` |
| `Pi=` | `+0x58` | | `Pcv1(kPa)=` | `+0xb0` |
| `Lu=` | `+0x68` | | `Tcv1(K)=` | `+0xb8` |
| `W=` | `+0x70` | | `Gcv2(%)=` | `+0xc0` |
| `Miu=` | `+0x80` | | `Pcv2(kPa)=` | `+0xc8` |
| `ALF1(deg)=` | `+0x78` | | `Tcv2(K)=` | `+0xd0` |
| `Eff=` | `+0x60` | | `Gcr1(%)=` | `+0xd8` |
| `Rm=` | `+0x88` | | `Pcr1(kPa)=` | `+0xe0` |
| `Loss_SR=` | `+0x90` | | `Tcr1(K)=` | `+0xe8` |
| | | | `Gcr2(%)=` | `+0xf0` |
| | | | `Pcr2(kPa)=` | `+0xf8` |
| | | | `Tcr2(K)=` | `+0x100` |

> 注：检测路径**不含** `Chord_S`(+0x98) / `Chord_R`(+0xa0)（导叶/动叶弦长），但生成路径含（见 §6.4）。

#### ⑧ `[一维计算结果摘要]`（L577-641）—— **求解器输出**

判空条件：`*(int*)(*param_3 + 0xc) == *(int*)(*param_3 + 8)`（结果数组为空）时改发 `当前输入尚未形成稳定的一维计算结果，请主要基于输入本身给出诊断与建议。`

否则发送：

**总体 3 项**（取自结果数组首元素）：
- `总压比=` ← `+0x158`
- `总功率(kW)=` ← `+0x150`
- `总效率=` ← `+0x160`

**每级 16 项**：
`Power(W)`(+0x18)、`AN2`(+0x20)、`Coef_Mass`(+0x28)、`Loss_S`(+0x30)、`Loss_R`(+0x38)、`Ma1`(+0xb0)、`MaW1`(+0xc0)、`Ma2`(+0x110)、`MaW2`(+0x120)、`Alf1`(+0xc8)、`Bet1`(+0xd0)、`Alf2`(+0x128)、`Bet2`(+0x130)、`Rotor_R(m)`(+0x48)、`Height_1(m)`(+0x50)、`Height_2(m)`(+0x58)

#### ⑨ `[最终提醒]`（L645-646）
静态文本：`请严格遵守四段正文结构，并在末尾输出 [AUTO_APPLY_JSON] 与对应 JSON。`

### 6.3 路径 5：技能驱动 prompt — [FUN_00443130](file:///D:/apps/%E5%8F%B6%E7%89%87%E9%A1%B9%E7%9B%AE/rea_decompiled/1D_Design/functions/0x443130.c#L429) 内联构造

`QStringList` 逐行 append（`FUN_00494760`），最后 `QtPrivate::QStringList_join(list, "\n")`（L594-597）：

```
[Skill]
id=<skill_id>
name=<skill_name>
description=<description>
[Instruction]
<技能指令原文 / instruction_lines>
[User Request]
<用户输入原文>
[Current Design Summary]        ← 仅当 include_design_snapshot 为真
P4=%1, T4=%2, G0=%3, Pi_Turbine=%4, FRATIO=%5, CFC=%6, CFH=%7, G0_Comp=%8, N_Stage=%9
```

- 9 参数格式化经 `QtPrivate::argToQString(&local_2d8, &local_2f8, 9, ...)`（L481），字面量 @ `0x4a6060`
- 各段前均先 `QString::trimmed_helper`（L433-441）
- 设计快照受 **`include_design_snapshot`** 布尔开关控制（键名 @ `0x4a6484`）

**技能定义来源**：外部文件 `agent_skills.json`（[0x445dd0.c:145](file:///D:/apps/%E5%8F%B6%E7%89%87%E9%A1%B9%E7%9B%AE/rea_decompiled/1D_Design/functions/0x445dd0.c#L145)）。JSON 键名白名单（@ `0x4a6442`–`0x4a64a0`）：`skills` / `name` / `description` / `keywords` / `instruction` / `instruction_lines` / `include_design_snapshot`。

失败降级消息：
- `无法读取 agent_skills.json，已跳过动态 skills 加载。` @ `0x4a63b8`
- `agent_skills.json 解析失败，已跳过动态 skills 加载。` @ `0x4a6400`
- `检测到未完整配置的 skill 条目，已自动跳过。` @ `0x4a64a0` + 埋点 `SKILL_LOAD_WARNING` / `agent_skill_load`

技能匹配还内置了中文关键词表（@ `0x4a6221`–`0x4a639d`）：触发词 `合理` / `是否合适` / `是否正常` / `是否偏大` / `是否偏小` / `看看` / `帮我看` / `检查` / `检测` / `评估`；参数别名 `转速`→`N_Rotating`、`压比`/`膨胀比`→`Pi_Turbine`/`Pi_Stage`、`载荷系数`→`Lu_Stage`、`反动度`→`Miu_Stage`、`速度比`→`W_Stage`、`效率`→`Eff_Stage`、`中径比`→`Rm_Stage`、`导叶弦长`→`Chord_S`、`动叶弦长`→`Chord_R`、`冷气`→`Gcv1/Gcr1` 等。

### 6.4 路径 6：参数生成 prompt — [FUN_004557f0](file:///D:/apps/%E5%8F%B6%E7%89%87%E9%A1%B9%E7%9B%AE/rea_decompiled/1D_Design/functions/0x4557f0.c)

采用**"小轮次阶段生成"策略**（字面量 @ `0x4a8748`：`当前必须采用"小轮次阶段生成"策略，每一轮只输出极少量字段，降低 35B 模型生成负担。` —— 说明目标模型是本地/私有部署的 **35B 参数级模型**）。

区块构成：

| 区块 | 内容 | 来源 |
|---|---|---|
| 角色定义 | `你是涡轮一维设计软件中的"参数生成智能体"。` | 静态 @ `0x4a8700` |
| `[当前阶段]` | `第 %1 / %2 组：%3` + `本组任务：%1` | 阶段表 |
| `[本轮优先处理字段]` | 缺失字段清单，或 `无。当前上下文中本组字段已基本齐全…` | 运行时比对 |
| `[本轮输出规则]` | 15 条规则，含 `general 本轮只允许这些字段：%1` / `stages[].fields 本轮只允许这些字段：%1` / `本轮目标输出字段数：0-%1 个` | 静态 + 动态字段名 |
| 单位约束 | `11. P4 如在本轮出现，必须按 GUI 显示单位输出，也就是 kPa。`<br>`12. Pcv1、Pcv2、Pcr1、Pcr2 如在本轮出现，必须按 GUI 表格显示单位输出，也就是 kPa。` | 静态 @ `0x4a8ce0` / `0x4a8d30` |
| 级隔离 | `13. 本轮只处理第 %1 级；stages 数组中只允许 1 个对象，且 index 必须等于 %1。` / `14. 不要为其他级输出任何字段。` | 静态 @ `0x4a8da0` |
| `[用户需求]` | **用户原文** | 静态标签 @ `0x4a7b56` |
| `[必要上下文]` | 上下文数据 | 静态标签 @ `0x4a7b65` |
| `当前目标级：第 %1 级` | 目标级号 | @ `0x4a8ede` |
| `当前目标级现有参数：%1` | **该级 23 个字段现值** | [FUN_0044d400](file:///D:/apps/%E5%8F%B6%E7%89%87%E9%A1%B9%E7%9B%AE/rea_decompiled/1D_Design/functions/0x44d400.c#L51) @ `0x4a8f00` |
| `[前序已确认建议]` | 之前轮次已确认的字段值 | @ `0x4a8f21` |
| `[上一轮本组回复]` | **上一轮 LLM 的回答原文回传** | @ `0x4a8fb6` |

`FUN_0044d400` 输出的 **23 个级字段**（`,` 分隔，字面量确证）：

```
N_Rotating=%1  Pi_Stage=%1  Lu_Stage=%1  W_Stage=%1  Miu_Stage=%1
ALF1_Stage=%1  Eff_Stage=%1  Rm_Stage=%1  Loss_SR=%1
Gcv1=%1  Chord_S=%1  Chord_R=%1
Pcv1=%1  Tcv1=%1  Gcv2=%1  Pcv2=%1  Tcv2=%1
Gcr1=%1  Pcr1=%1  Tcr1=%1  Gcr2=%1  Pcr2=%1  Tcr2=%1
```

偏移映射与 §6.2 ⑦ 完全一致，额外含 `Chord_S`(+0x98) 与 `Chord_R`(+0xa0)。

回填协议（静态 @ `0x4a6f00` / `0x4a7c70`）：
```
1. 第一行必须是 [AUTO_APPLY_JSON]。
2. 第二行必须是一个且仅一个合法 JSON 对象，格式固定为：
   {"general": {...}, "stages": [{"index": 1, "fields": {...}}]}
```

### 6.5 输入校验门禁

三条数据路径在发送前均有校验，失败时**不发请求**，改回错误码：

| 路径 | 校验函数 | 失败错误码 | 埋点标签 |
|---|---|---|---|
| 参数检测 | `FUN_004645f0(param_3+8, param_3, ...)` | `INSPECTION_INPUT_INVALID` | `parameter_inspection_validation` |
| 推荐/建议 | `FUN_004645f0(...)` | `RECOMMENDATION_INPUT_INVALID` | `chat_recommendation_validation` |
| Agent CLI | 输入文件 JSON 解析 | `Input JSON is invalid: %1` / `Could not open input file:\n%1` | — |

校验错误消息（@ `0x4a92c2`–`0x4a9630`）：`Design data pointer is null.` / `Unsupported general field: %1` / `Invalid stage index in suggestions.` / `Unsupported stage field: %1` / `总体参数缺少 %1` / `第 %1 级缺少 %2` / `N_Stage 无效，必须大于 0。` / `第 %1 级参数表不存在。` / `第 %1 级存在未填写参数，位置为第 %2 行第 %3 列。` / `第 %1 级参数 %2 不是有效数字。`

---

## 7. 数据外发结论与风险清单

### 7.1 净结论

| 路径 | 离开本机的数据 |
|---|---|
| 直接聊天（路径 1/2/3） | 仅用户输入原文 |
| **参数检测（路径 4）** | **总体 9 项 + 每级 20 项设计参数 + 每级 16 项求解器计算结果 + 总体 3 项汇总 + 推荐范围表（含 GUI 行列坐标）+ 焦点文本 + 本地 skill md 文件全文** |
| 技能驱动（路径 5） | 用户原文 + 技能定义 + （条件性）总体 9 项设计快照 |
| **参数生成（路径 6）** | 用户需求原文 + 目标级 23 项现值 + 前序已确认建议 + **上一轮 LLM 回复原文** |

所有数据以 **JSON 明文** 经 `Authorization: Bearer <key>` 的 HTTPS POST 发往配置端点；默认端点为 `https://api.openai.com/v1/chat/completions`。**载荷本身不加密**，机密性完全依赖 TLS 与端点可信度。

### 7.2 风险清单

| 编号 | 风险 | 严重度 | 证据 |
|---|---|---|---|
| **R1** | **API Key 明文存于注册表** `HKCU\Software\1D_Design\1D_Design\ai\api_key`，无 DPAPI 保护，同机任意用户态进程可读 | **高** | `QSettings::QSettings(ptr, 0)` 默认 NativeFormat；`FUN_0044cb60` setValue |
| **R2** | **环境变量可完全重定向数据流**：`AI_ASSISTANT_API_URL` / `AI_ASSISTANT_API_KEY` / `AI_ASSISTANT_MODEL` 三者均可被同机低权限进程通过设置环境变量覆盖，从而把**全套涡轮设计参数**导向任意服务器 | **高** | `qEnvironmentVariable` 导入；`FUN_0044c990` / `FUN_0041ec70` 的 `qputenv` |
| **R3** | **任意文件内容外带通道**：`parameter_recommendation_skill.md` 从 currentPath / applicationDirPath 向上 5 级搜索，`readAll()` 全文无过滤拼入 prompt | **中** | `FUN_004586e0` L45-170；候选路径 @ `0x4a9090` / `0x4a90c0` |
| **R4** | **无 ASLR + 无 DEP**（`DllCharacteristics = 0x0000`）+ 固定 ImageBase `0x400000`，内存破坏漏洞可稳定利用 | **中** | PE Optional Header |
| **R5** | **未代码签名**，无法验证二进制来源与完整性，易被替换 | **中** | DataDir `SECURITY` size = 0 |
| **R6** | **20 分钟请求超时**（`1200000` ms）+ 游离 `std::thread` detach，网络异常时线程资源回收依赖 WinHTTP 自身超时 | **低** | `FUN_0044af80` L473 `local_98 = 1200000` |
| **R7** | **User-Agent 暴露软件身份**：`WinHttpOpen(L"1D_Design/1.0")`，端点侧可精确识别客户端 | **低** | `FUN_004486a0` |
| **R8** | **AI 回填直接改写设计参数**：`[AUTO_APPLY_JSON]` 协议 + `--agent_confirm_apply` CLI 开关，LLM 输出可回写 `general` / `stages[].fields` 共 32 个字段 | **中** | prompt 规则 @ `0x4a9bc8`–`0x4a9c88`；字段白名单校验 `Unsupported general/stage field: %1` |

**缓解现状（正面发现）**：
- R8 有**字段白名单硬校验**——`Unsupported general field: %1` / `Unsupported stage field: %1` / `Invalid stage index in suggestions.`，LLM 无法注入未列出的字段
- 单位口径有显式约束（P4 / Pcv* / Pcr* 强制 kPa）
- 三条数据路径均有发送前门禁校验（§6.5）
- 无反调试、无混淆、无加壳、无可疑 API —— **不是恶意样本**

### 7.3 加固建议

| 优先级 | 建议 | 对应风险 |
|---|---|---|
| P0 | API Key 改用 Windows DPAPI（`CryptProtectData`）或凭据管理器存储，不落明文注册表 | R1 |
| P0 | 生产构建加链接选项 `-Wl,--dynamicbase,--nxcompat,--high-entropy-va` | R4 |
| P1 | 移除 `AI_ASSISTANT_API_URL` 环境变量覆盖能力，或改为仅允许白名单域名 | R2 |
| P1 | 对 exe 做 Authenticode 签名并在启动时自校验 | R5 |
| P2 | skill md 文件改为**固定安装目录 + 内容长度上限 + 关键字段抽取**，禁止全文外发 | R3 |
| P2 | 设置对话框增加"本次请求将上传以下数据"的可视化清单与一键关闭开关 | 全部 |

---

## 8. Agent CLI 接口

[FUN_0041e710](file:///D:/apps/%E5%8F%B6%E7%89%87%E9%A1%B9%E7%9B%AE/rea_decompiled/1D_Design/functions/0x41e710.c) / [FUN_0041f1b0](file:///D:/apps/%E5%8F%B6%E7%89%87%E9%A1%B9%E7%9B%AE/rea_decompiled/1D_Design/functions/0x41f1b0.c) 提供无 GUI 的命令行模式：

| 参数 | 帮助文本（字面量原文） |
|---|---|
| `--agent_input_file` | `Design input JSON file used by inspect/recommend/autofill modes.` |
| `--agent_prompt` | `Prompt text used by chat/autofill modes.` |
| `--agent_confirm_apply` | 确认回填开关 |
| 输出格式 | `json` \| `text` |

模式：`inspect` / `recommend` / `autofill` / `chat`。配置键与 GUI 共用：`ai_api_url` / `ai_api_key` / `ai_model` 及 `ai/api_key` / `ai/model`。

---

## 9. 外部依赖文件清单

资源目录大小为 0，所有数据文件均为**外部磁盘文件**：

| 文件 | 用途 | 引用位置 |
|---|---|---|
| `recommendation_search_config.json` | 参数推荐范围配置 | [0x429e40.c:105](file:///D:/apps/%E5%8F%B6%E7%89%87%E9%A1%B9%E7%9B%AE/rea_decompiled/1D_Design/functions/0x429e40.c#L105)、[0x467300.c:18](file:///D:/apps/%E5%8F%B6%E7%89%87%E9%A1%B9%E7%9B%AE/rea_decompiled/1D_Design/functions/0x467300.c#L18)、[0x46fcc0.c:35](file:///D:/apps/%E5%8F%B6%E7%89%87%E9%A1%B9%E7%9B%AE/rea_decompiled/1D_Design/functions/0x46fcc0.c#L35) |
| `agent_skills.json` | 动态技能定义 | [0x445dd0.c:145](file:///D:/apps/%E5%8F%B6%E7%89%87%E9%A1%B9%E7%9B%AE/rea_decompiled/1D_Design/functions/0x445dd0.c#L145) |
| `skills/parameter_recommendation_skill.md`<br>`parameter_recommendation_skill.md` | 参数推荐技能参考（全文外发） | [0x4586e0.c:73-78](file:///D:/apps/%E5%8F%B6%E7%89%87%E9%A1%B9%E7%9B%AE/rea_decompiled/1D_Design/functions/0x4586e0.c#L73-L78) |

> 当前项目中三个文件**均不存在**（Glob 未命中），程序走降级分支。

运行时 DLL 依赖（需随包分发）：`Qt5Core.dll` / `Qt5Gui.dll` / `Qt5Widgets.dll` / `Qt5Network.dll` / `Qt5Charts.dll` / `libstdc++-6.dll` / `libgcc_s_seh-1.dll` / `msvcrt.dll`。

---

## 10. 确证 vs 推断

### 字面量确证（直接从 `.rdata` 读出字节）
- 全部 JSON 键名：`model` / `messages` / `role` / `content` / `temperature` / `choices` / `message`
- 两条 message 的 role 取值：`system` / `user`
- `temperature = 0.2`（立即数）
- 全部中文字段标签与单位（`P4(kPa)=`、`ALF1(deg)=`、`总功率(kW)=` 等）
- 结构体偏移映射（functor `+0x18/+0x20/+0x28/+0x30/+0x38`）
- vtable 三指针 `0x447b10 / 0x447bc0 / 0x449720`
- skill md 文件的两个候选路径与 5 级搜索深度
- WinHTTP 请求头模板、User-Agent、超时三元组
- 三个环境变量名与三个默认配置值
- PE 头全部字段、节表、导入表（665 函数 / 11 DLL）
- 编译器标识 `GCC: (x86_64-posix-seh-rev0, Built by MinGW-W64 project) 8.1.0`

### 推断（依据代码形态，非字面量）
- **P4 内部单位为 Pa**：依据 `toDouble() >= 10000` 则 `/1000` 的分支逻辑，以及 prompt 规则 11 明确要求"按 GUI 显示单位输出，也就是 kPa"
- **目标模型为本地/私有 35B 模型**：依据字面量 `降低 35B 模型生成负担`（@ `0x4a8748`）—— 这是**开发者的部署意图声明**，实际 model 字段由配置决定
- **推荐范围表为编译期静态数据**：依据 `FUN_0042a600` 中的硬编码四元组；未追踪 `VAL_*` 键是否可被 `recommendation_search_config.json` 覆盖
- **system prompt 不参与数据外发**：依据它是纯字面量、无 `QString::arg` 或流式拼接
- **`FUN_00449720` 为线程体**：依据它仅通过 vtable `0x4a6c80` 被引用、且内部调用 `QMetaObject::invokeMethodImpl` 做跨线程投递；反编译产出中无直接调用点

### 已知分析局限
1. Ghidra 12.2 伪代码非原始源码，MinGW `-O2` 优化导致大量引用计数样板代码（`QArrayData::deallocate` / `LOCK/UNLOCK`）淹没业务逻辑，需人工剥离
2. 679 个内部函数**全部无符号名**（`FUN_xxxxxxxx`），类名/方法名靠字符串常量 + Qt API 名交叉推断
3. 未执行动态验证（硬约束：**绝不运行目标可执行文件**），网络行为、注册表实际写入、AI 回填闭环均为静态推导
4. `FUN_0042b5e0` / `FUN_0042d280` 两张推荐范围表的完整字段清单未逐项展开（仅确认了结构与格式化方式）
5. Ghidra 已知缺陷 `ghidra-9996`（clang `-O0` x86-64 switch 跳转表）—— 本目标为 MinGW `-O2`，**不适用**

---

## 附录 A：关键地址速查

| 地址 | 内容 |
|---|---|
| `FUN_0044af80` | **出站 JSON 唯一构造点** |
| `FUN_00449720` | WinHTTP 线程体（唯一传输调用点 L53） |
| `FUN_004486a0` | WinHTTP 传输层实现 |
| `FUN_00447fb0` | 响应解析（`choices[].message.content`） |
| `FUN_00443130` | **主派发器**（chat / skill / focused-inspection / recommendation / parameter-generation） |
| `FUN_00441f30` | 参数检测派发（`INSPECTION_INPUT_INVALID`） |
| `FUN_004425e0` | 直接 AI 追问派发 |
| `FUN_0042f8f0` | AIAssistant 对象创建 + 信号连接 + 首次请求 |
| **`FUN_004653a0`** | **参数检测 prompt 构造（数据量最大）** |
| `FUN_004557f0` | 参数生成 prompt 构造 |
| `FUN_00457340` | 参数生成入口（→ `FUN_004557f0`） |
| `FUN_0044d400` | 目标级 23 字段现值序列化 |
| `FUN_00463600` | 按级索引取字段值 |
| `FUN_004586e0` | skill md 文件搜索与全文读取 |
| `FUN_0042b5e0` | 总体参数推荐范围表（全局单例 `&DAT_004be048`） |
| `FUN_0042d280` | 级参数推荐范围表（全局单例） |
| `FUN_0042a600` | 推荐范围表初始化（硬编码 `VAL_*` 四元组） |
| `FUN_004645f0` | 输入校验门禁 |
| `FUN_0044aa80` / `FUN_0044a880` / `FUN_0044ad00` | 读 URL / Key / Model |
| `FUN_0044cb60` / `FUN_0044c990` / `FUN_0041ec70` | 写 Key / qputenv Model / qputenv URL+Key |
| `FUN_00441120` | AI 设置对话框 |
| `FUN_0041e710` / `FUN_0041f1b0` | Agent CLI 参数解析 |
| `FUN_00404110` | `main()` —— QApplication 初始化 |
| `FUN_0047b620` | 埋点/日志（dispatch 事件） |
| `FUN_0047bc50` | 埋点/日志（validation 失败事件） |
| `FUN_0047d540` | 错误上报到 UI |
| `PTR_FUN_004a6c70` | WinHTTP functor vtable |
| `DAT_004be050` / `DAT_004be058` / `DAT_004be060` | model / url / key 默认值 |

## 附录 B：字面量地址速查

| 地址 | 内容 |
|---|---|
| `0x4a6650` | `Content-Type: application/json\r\nAuthorization: Bearer %1\r\nConnection: close\r\n` |
| `0x4a6778` | `https://api.openai.com/v1/chat/completions` |
| `0x4a67a3` | `gpt-4o-mini` |
| `0x4a67af` / `0x4a67c4` / `0x4a67d9` | `AI_ASSISTANT_API_KEY` / `AI_ASSISTANT_API_URL` / `AI_ASSISTANT_MODEL` |
| `0x4a67f0` | AI 接口未配置：API Key 缺失提示 |
| `0x4a6890` | AI 接口未配置正确：URL 无效提示 |
| `0x4a6961` / `0x4a6b79` | `system` / `user` |
| `0x4a6970` | **system prompt 全文** |
| `0x4a6060` | `P4=%1, T4=%2, ..., N_Stage=%9` |
| `0x4a63a4` / `0x4a6442`–`0x4a64a0` | `agent_skills.json` 及其键名 |
| `0x4a9090` / `0x4a90c0` | skill md 两个候选路径 |
| `0x4a9660`–`0x4a9de0` | 参数检测 prompt 静态段 |
| `0x4a9fd0`–`0x4aa0aa` | `[推荐参考范围]` / `[当前总体输入]` / `[各级设计参数]` 区块标题 |
| `0x4aa194`–`0x4aa2f8` | `[一维计算结果摘要]` / `[最终提醒]` |
| `0x4a8700`–`0x4a8f40` | 参数生成 prompt 静态段（15 条规则） |
| `0x4a6f00` / `0x4a7c70` | `[AUTO_APPLY_JSON]` 回填协议 |
| `0x4a92c2`–`0x4a9630` | 输入校验错误消息 |
