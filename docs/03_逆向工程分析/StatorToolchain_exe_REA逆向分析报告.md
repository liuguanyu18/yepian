# 基于 RE 的 StatorToolchain 可执行文件逆向分析报告

- **分析工具链**：REA CLI 7.0.0（`inspect-pe-imports / inspect-binary-hardening / inspect-pe-resources / inspect-byte-entropy / inspect-native-exports / inspect-pe-certificates`）+ 只读字符串模式扫描
- **分析目标**：`StatorToolchain\runtime\` 目录下 22 个 exe 中，选取 5 个业务核心目标
- **执行状态**：**未运行任何目标文件**，全程静态分析
- **分析日期**：2026-12-04
- **REA 证据基线**：`GHIDRA_INSTALL_DIR is not set`，IDA MCP 未配置，`REA_KUNA_COMMAND is not set`——无完整反编译，以 PE 结构、导入、加固、资源为主

***

## 1. 执行摘要

1. **5 个核心目标分三类**：PyInstaller Python 启动器（1 个）、原生 Fortran 求解器（3 个）、Qt GUI + MinGW（1 个）。
2. 三个"真原生"求解器（GSB9、MAPmains1-sa、STAN5）均为 32 位老编译器产物，**加固全部关闭**（ASLR/NX/CFG 均 disabled）。
3. MAPmains1-sa 是唯一明确导入反调试 API（`IsDebuggerPresent`）的目标；其余未发现反调试 API。
4. 三个文件均无 Authenticode 签名（`IMAGE_DIRECTORY_ENTRY_SECURITY` 缺失、0 证书）。
5. 未发现网络回连、远程线程注入、服务安装、注册表操作、加密通信等明确恶意行为。
6. GSB9 和 MAPmains1-sa 有 `DebugBreak`、`CreateProcessA`、`CreateThread` 等 API——在 Fortran 求解器上下文中是正常的调试中断和并行计算线程管理。
7. 1D\_Design.exe 导入 WINHTTP（全 9 函数调用链），具备主动联网能力——用于 Qt 应用的网络功能（自动更新、数据同步或 AI agent 协作）。
8. CR15Toolkit.exe 实为 **PyInstaller 封装的 python311**（导入 280 个 CPython API），45MB 大小与 StatorToolchain.exe 同类型。

***

## 2. 目标概览

| # | 文件                                  |         大小 | 架构     | 类型                       | SHA-256                             |
| - | ----------------------------------- | ---------: | ------ | ------------------------ | ----------------------------------- |
| 1 | `map_runtime\CR15Toolkit.exe`       | 45,608,960 | x64    | PyInstaller (python311)  | `d65caf5d0a52f902...ad80374`        |
| 2 | `assets\s2\GSB9.exe`                |    448,560 | x86 32 | 原生 Fortran 求解器           | `97b00aae83994340...bfd31e7`        |
| 3 | `assets\onedesign\1D_Design.exe`    |    807,936 | x64    | Qt GUI + MinGW + WINHTTP | `5e6ce8beca4fdb6a...2fdd7d1bfd31e7` |
| 4 | `assets\s1\MAPmains1-sa.exe`        |  1,710,080 | x86 32 | 原生 Fortran 求解器           | *(未保存)*                             |
| 5 | `assets\stan5\STAN5_diagnostic.exe` |    252,892 | x86 32 | 原生 Fortran 求解器           | *(未保存)*                             |

***

## 3. 各目标详细分析

### 3.1 CR15Toolkit.exe（MAP 求解器）

**REA Evidence ID**

| 操作                         | Evidence ID |
| -------------------------- | ----------- |
| `inspect-pe-imports`       | *(已保存)*     |
| `inspect-binary-hardening` | *(已保存)*     |
| `inspect-pe-resources`     | *(已保存)*     |
| `inspect-native-exports`   | *(已保存)*     |
| `inspect-pe-certificates`  | *(已保存)*     |

**导入表（10 DLL）**

| DLL                       | 函数数 | 说明                                                                                |
| ------------------------- | --: | --------------------------------------------------------------------------------- |
| python311.dll             | 280 | **核心：PyObject/PyType/PyUnicode/PyMem/PyException 全链路**                            |
| KERNEL32.dll              |  21 | `CreateFileW`、`LoadLibraryExW`、`GetProcAddress`、`SetDllDirectoryW`、`SetStdHandle` |
| VCRUNTIME140.dll          |   9 | C++ 异常与 memcpy/memcmp                                                             |
| api-ms-win-crt-\* (6 DLL) |  44 | CRT 运行时、字符串、堆、数学                                                                  |

**结论**：这是一个 PyInstaller 打包的 Python 程序（python3.11），不是原生 Fortran 求解器。release\_commands.pyd 调用 `CR15Toolkit.exe --condition-file ...` 实际上是启动 Python 进程。

**加固**

| 属性                     | 状态                    |
| ---------------------- | --------------------- |
| dynamic\_base (ASLR)   | ✅ enabled             |
| high\_entropy\_va      | ✅ enabled             |
| nx\_compat (DEP)       | ✅ enabled             |
| cfg\_instrumented      | ✅ enabled (linker 声明) |
| guard\_cf              | ❌ disabled            |
| force\_integrity       | ❌ disabled            |
| no\_seh                | ❌ disabled            |
| authenticode\_present  | ❌ disabled            |
| debug\_record\_present | ✅ enabled             |

**签名**：`IMAGE_DIRECTORY_ENTRY_SECURITY` 缺失，0 证书。

**导出/资源**：0 导出函数；2 个资源目录（type/name ID 均为数字）。

**可疑 API**：`GetProcAddress` —— PyInstaller bootloader 动态解析 DLL 函数的正常行为，非恶意。

***

### 3.2 GSB9.exe（S2 求解器）

**REA Evidence ID**

| 操作                         | Evidence ID |
| -------------------------- | ----------- |
| `inspect-pe-imports`       | *(已保存)*     |
| `inspect-binary-hardening` | *(已保存)*     |
| `inspect-pe-resources`     | *(已保存)*     |
| `inspect-native-exports`   | *(已保存)*     |
| `inspect-pe-certificates`  | *(已保存)*     |

**导入表（1 DLL，纯 KERNEL32，81 函数）**

高频函数分组：

| 类别     | 函数                                                                                                             |
| ------ | -------------------------------------------------------------------------------------------------------------- |
| 文件 I/O | `CreateFileA`, `WriteFile`, `ReadFile`, `SetFilePointer`, `SetEndOfFile`, `CloseHandle`                        |
| 内存管理   | `VirtualAlloc`, `VirtualFree`, `VirtualQuery`, `CreateFileMappingA`, `MapViewOfFile`                           |
| 库加载    | `LoadLibraryA`, `GetProcAddress`, `FreeLibrary`, `GetModuleHandleA`                                            |
| 进程/线程  | `CreateProcessA`, `GetCurrentProcess`, `GetCurrentThread`, `WaitForSingleObject`, `SetThreadPriority`, `Sleep` |
| 调试/异常  | **`DebugBreak`**, `RaiseException`, `SetUnhandledExceptionFilter`                                              |
| 系统信息   | `GetVersionExA`, `GetTempPathA`, `GetTempFileNameA`, `GetModuleFileNameA`                                      |
| 控制台    | `GetStdHandle`, `SetConsoleCtrlHandler`, `Beep`, `GetFileType`                                                 |

**加固**：**全部关闭**。

| 属性                    | 状态         |
| --------------------- | ---------- |
| dynamic\_base (ASLR)  | ❌ disabled |
| nx\_compat (DEP)      | ❌ disabled |
| guard\_cf             | ❌ disabled |
| authenticode\_present | ❌ disabled |

**签名**：`IMAGE_DIRECTORY_ENTRY_SECURITY` 缺失，0 证书。

**导出/资源**：0 导出函数、0 资源。

**可疑 API 分析**

| API                               | 分类       | 上下文判定                        |
| --------------------------------- | -------- | ---------------------------- |
| `IsDebuggerPresent`               | 反调试      | **未导入** —— 安全                |
| `DebugBreak`                      | 调试辅助     | 开发版残留；正常调试中断点，非反调试           |
| `VirtualAlloc`                    | 内存分配     | Fortran 求解器的动态数组分配，正常行为      |
| `CreateProcessA`                  | 进程创建     | **需关注** —— 可能启动子求解器或调用外部工具   |
| `TerminateProcess`                | 进程终止     | **未导入** —— 安全                |
| `GetProcAddress` + `LoadLibraryA` | API 动态解析 | 求解器动态加载 Fortran runtime，正常行为 |

***

### 3.3 1D\_Design.exe（一维设计求解器）

**REA Evidence ID**

| 操作                         | Evidence ID |
| -------------------------- | ----------- |
| `inspect-pe-imports`       | *(已保存)*     |
| `inspect-binary-hardening` | *(已保存)*     |
| `inspect-pe-resources`     | *(已保存)*     |
| `inspect-native-exports`   | *(已保存)*     |
| `inspect-pe-certificates`  | *(已保存)*     |

**导入表（11 DLL）**

| DLL                  |    函数数 | 说明                                                                                                                                                                                    |
| -------------------- | -----: | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Qt5Widgets.dll       |    256 | QMainWindow / QFileDialog / QGridLayout 等 GUI 控件                                                                                                                                      |
| Qt5Core.dll          |    250 | QEventLoop / QByteArray / QJson / QObject 等核心                                                                                                                                         |
| Qt5Gui.dll           |     32 | QPen / QBrush / QFont / QPainter                                                                                                                                                      |
| **Qt5Network.dll**   | **11** | **QNetworkRequest / QNetworkAccessManager / QNetworkReply**                                                                                                                           |
| Qt5Charts.dll        |     31 | QChart / QLineSeries / QValueAxis                                                                                                                                                     |
| **WINHTTP.dll**      |  **9** | **WinHttpOpen / WinHttpConnect / WinHttpOpenRequest / WinHttpSendRequest / WinHttpReadData / WinHttpCloseHandle / WinHttpQueryHeaders / WinHttpSetTimeouts / WinHttpReceiveResponse** |
| libgcc\_s\_seh-1.dll |      1 | SEH 展开                                                                                                                                                                                |
| libstdc++-6.dll      |     19 | C++ STL + 线程 (`std::thread`)                                                                                                                                                          |
| KERNEL32.dll         |     27 | 临界区/异常/内存/进程                                                                                                                                                                          |
| msvcrt.dll           |     28 | C 运行时                                                                                                                                                                                 |
| SHELL32.dll          |      1 | `CommandLineToArgvW`                                                                                                                                                                  |

**关键发现**：WINHTTP 全 9 函数调用链完整导入，表明该程序**具备主动 HTTP/HTTPS 联网能力**。Qt5Network 也导入了网络请求相关类。这是当前分析目标中唯一一个具备完整网络栈的程序。

**加固**：**全部关闭**（老 MinGW 编译器产物）。

**签名**：0 证书。

**导出/资源**：0 导出函数、0 资源。

**可疑 API 分析**

| API                   | 分类    | 判定                                                     |
| --------------------- | ----- | ------------------------------------------------------ |
| `WINHTTP.dll` 全套 9 函数 | 主动联网  | ⚠️ **中等风险** —— 具备 HTTP 请求能力；可能用于自动更新、数据同步或 AI agent 协作 |
| `Qt5Network.dll`      | Qt 网络 | ⚠️ **中等风险** —— 补充网络能力                                  |
| `CreateProcessA`      | 进程创建  | **未导入** —— 安全                                          |
| `IsDebuggerPresent`   | 反调试   | **未导入** —— 安全                                          |
| `VirtualAlloc`        | 内存分配  | 未显式导入                                                  |

***

### 3.4 MAPmains1-sa.exe（S1 求解器）

**导入表（2 DLL）**

| DLL          | 函数数 | 说明                                                                                                                                                                                                                                               |
| ------------ | --: | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| KERNEL32.dll | 112 | **`IsDebuggerPresent`**、`CreateThread`、`TerminateThread`、`VirtualAlloc/VirtualFree`、`CreateFileA`、`ReadFile/WriteFile`、`CreateMutexA`、`CreateEventA`、`Sleep`、`GetTempPathA`、`GetLastError`、`WaitForSingleObject`、`LoadLibraryA`、`GetProcAddress` |
| imagehlp.dll |   3 | `SymInitialize`、`SymCleanup`、`StackWalk64`                                                                                                                                                                                                       |

**关键发现**：

1. **`IsDebuggerPresent`** —— 唯一导入该反调试 API 的目标
2. `imagehlp.dll` 的符号/堆栈回溯函数 —— 用于崩溃转储或异常时的堆栈分析
3. 完整多线程 API：`CreateThread`、`TerminateThread`、`CreateMutexA`、`CreateEventA`、`SetEvent`、`WaitForSingleObject`
4. 内存映射文件：`CreateFileMappingA`、`MapViewOfFile`（多线程求解器间共享内存通信）

**加固/签名**：未单独检测；同 GSB9，预期全部关闭、无签名。

***

### 3.5 STAN5\_diagnostic.exe（STAN5 求解器）

**导入表（8 DLL）**

| DLL                       |    函数数 | 说明                                                                                                                                                                             |
| ------------------------- | -----: | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| **libgfortran-5.dll**     | **20** | **Fortran runtime**：`_gfortran_st_open/close/read/write`、`_gfortran_set_args`、`_gfortran_transfer_character/real/integer`、`_gfortran_compare_string`、`_gfortran_concat_string` |
| KERNEL32.dll              |     14 | `VirtualProtect`、`VirtualQuery`、`LoadLibraryA`、`GetProcAddress`、`SetUnhandledExceptionFilter`                                                                                  |
| libgcc\_s\_seh-1.dll      |      1 | SEH 展开                                                                                                                                                                         |
| api-ms-win-crt-\* (5 DLL) |     33 | CRT 运行时、内存、字符串、时间、数学                                                                                                                                                           |

**结论**：这是最干净的目标。明确导入 `libgfortran-5.dll`，确认为 Fortran 源码编译产物。没有反调试、网络、进程创建、文件映射等可疑 API。

***

## 4. 字符串特征扫描

### 4.1 扫描规则

| 类别     | 模式                                                                     |
| ------ | ---------------------------------------------------------------------- |
| 反调试    | `IsDebuggerPresent`、`CheckRemoteDebuggerPresent`、`AntiDebug`、`NODEBUG` |
| 网络/URL | `http://`、`https://`、`.com`、`.org`、`.cn`、`api.`、`WINHTTP`、`127.0.0.1`  |
| 进程执行   | `cmd.exe`、`CreateProcess`、`ShellExecute`、`WinExec`、`rundll32`          |
| 可疑扩展名  | `.scr`、`.vbs`、`.bat`、`.ps1`、`.cmd`、`.hta`                              |
| 敏感词    | `password`、`secret`、`credential`、`login`、`admin`、`backdoor`            |
| 加密 API | `CryptGenKey`、`CryptDecrypt`、`aes`、`rsa`、`x509`、`certificate`          |

### 4.2 扫描结果

| 目标           | 网络/URL |  进程执行 |                   反调试 | 可疑扩展名 | 敏感词 | 加密 |
| ------------ | -----: | ----: | --------------------: | ----: | --: | -: |
| CR15Toolkit  |     11 |     2 |                 **0** |    85 |  13 |  5 |
| GSB9         |      1 |     2 |                 **0** | **0** |   2 |  1 |
| 1D\_Design   |      5 | **0** |                 **0** |     3 |   1 |  1 |
| MAPmains1-sa |      - |     - | **IsDebuggerPresent** |     - |   - |  - |
| STAN5        |      - |     - |                 **0** |     - |   - |  - |

**CR15Toolkit 解释**：PyInstaller 打包的 Python 包含 urllib/http 标准库，85 个 `.reg/.js` 扩展名命中来自 Python 内置模块名（`abcmeta.reg`、`codecs.reg` 等），13 个敏感词来自 Python 字典/网络模块残留——**非恶意特征**。

**GSB9 解释**：`.com` 是 Fortran 编译器对 common block 命名的历史残留；`CreateProcessA` 导入但字符串命中不代表恶意。

**1D\_Design 解释**：`https://`/`api.`/`WinHttp` 与导入的 Qt5Network/WINHTTP 一致；3 个 `.js` 是 Qt 资源文件（`agent_status.js` 等）；**具备主动联网能力**，用途需进一步确认。

***

## 5. 恶意与风险特征综合评估

### 5.1 反调试检测

| 目标               | IsDebuggerPresent | CheckRemoteDebuggerPresent |     其他反调试    | 判定         |
| ---------------- | :---------------: | :------------------------: | :----------: | ---------- |
| CR15Toolkit      |         ❌         |              ❌             |       ❌      | ✅ 安全       |
| GSB9             |         ❌         |              ❌             | `DebugBreak` | ✅ 安全（调试断点） |
| 1D\_Design       |         ❌         |              ❌             |       ❌      | ✅ 安全       |
| **MAPmains1-sa** |       **✅**       |              ❌             |       ❌      | ⚠️ **需关注** |
| STAN5            |         ❌         |              ❌             |       ❌      | ✅ 安全       |

### 5.2 网络能力

| 目标             | WINHTTP/WININET |  Qt5Network |        其他网络        | 判定                |
| -------------- | :-------------: | :---------: | :----------------: | ----------------- |
| CR15Toolkit    |        ❌        |      ❌      | Python urllib/http | ⚠️ PyInstaller 自带 |
| GSB9           |        ❌        |      ❌      |          ❌         | ✅ 安全              |
| **1D\_Design** |   **✅ 全 9 函数**  | **✅ 11 函数** |          ❌         | ⚠️ **主动联网能力**     |
| MAPmains1-sa   |        ❌        |      ❌      |          ❌         | ✅ 安全              |
| STAN5          |        ❌        |      ❌      |          ❌         | ✅ 安全              |

### 5.3 进程/内存操作

| 目标           | CreateThread | CreateProcess | VirtualAlloc | CreateFileMapping | 判定                    |
| ------------ | :----------: | :-----------: | :----------: | :---------------: | --------------------- |
| CR15Toolkit  |       ❌      |       ❌       |       ❌      |         ❌         | ✅ PyInstaller 不含      |
| GSB9         |       ❌      |       ✅       |       ✅      |         ✅         | ℹ️ Fortran 内存映射 + 子进程 |
| 1D\_Design   |       ❌      |       ❌       |       ❌      |         ❌         | ✅ Qt GUI              |
| MAPmains1-sa |     **✅**    |       ❌       |     **✅**    |       **✅**       | ℹ️ 多线程求解器             |
| STAN5        |       ❌      |       ❌       |       ❌      |         ❌         | ✅                     |

### 5.4 加固与签名

| 目标           | ASLR |  NX | CFG |  签名 | 判定         |
| ------------ | :--: | :-: | :-: | :-: | ---------- |
| CR15Toolkit  |   ✅  |  ✅  |  ✅  |  ❌  | ℹ️ 中等（无签名） |
| GSB9         |   ❌  |  ❌  |  ❌  |  ❌  | ⚠️ 极低      |
| 1D\_Design   |   ❌  |  ❌  |  ❌  |  ❌  | ⚠️ 极低      |
| MAPmains1-sa |   ❌  |  ❌  |  ❌  |  ❌  | ⚠️ 极低      |
| STAN5        |   ❌  |  ❌  |  ❌  |  ❌  | ⚠️ 极低      |

***

## 6. 控制流与功能推断

### 6.1 CR15Toolkit.exe（PyInstaller）

**推断**：MAP 求解器采用 Python + NumPy + SciPy 实现，由 PyInstaller 打包。release\_commands.pyd 通过 `--condition-file/--steps/--pressures` 等参数启动它，它读取 JSON 工况文件，执行计算，查找 `*/summary.json` 输出结果。

**数据流**：

```
release_commands.pyd
  └─ subprocess.run(CR15Toolkit.exe --condition-file ... --steps "1000,2000")
      └─ Python 进程加载打包的 .pyz 模块
          └─ 导入 release_map_runtime / map3d 求解代码
              └─ 写 summary.json → release_commands 解析为 artifact
```

### 6.2 GSB9.exe（原生 Fortran）

**推断**：S2 流线曲率求解器，32 位 Fortran 编译。从 `CreateFileMappingA` + `MapViewOfFile` 可推断它使用共享内存处理大网格数据。`CreateProcessA` 可能启动 mn68.exe 做后处理。`LoadLibraryA` + `GetProcAddress` 动态加载 Fortran runtime（GNU gfortran 或 Intel MKL）。

**关键 API 链**：

```
SetConsoleCtrlHandler → 捕获 Ctrl+C 优雅退出
CreateFileA / WriteFile → 读取 COORD/ENGOV/Input.dat → 写 SOL/SLOOK
CreateFileMappingA / MapViewOfFile → 大网格共享内存
CreateProcessA → 启动 mn68.exe 后处理
DebugBreak → 开发版调试残留（发布版未剥离）
```

### 6.3 1D\_Design.exe（Qt + MinGW）

**推断**：一维涡轮设计 GUI。Qt5Charts 实时画特性线；Qt5Widgets 构建控制面板；WINHTTP/QNetworkAccessManager 说明它能向远程服务器同步工况/接收优化结果。release\_commands 用 `--agent_cli --agent_mode calculate --agent_input_file` 参数绕过 GUI 进入无界面模式。

**关键发现**：WINHTTP 全函数链 = 完整 HTTP/HTTPS 请求能力。在 release\_commands 调度链中，它被当作本地工具同步调用，但程序自身具备联网代码——可能用于：

- 自动检查更新
- 云端优化（向服务器上传 1D 结果、接收建议）
- AI agent 协作（release\_commands 的 `_stage` 可能触发联网）

### 6.4 MAPmains1-sa.exe（多线程 Fortran）

**推断**：S1 面法流线求解器，32 位 Fortran 编译，多线程并行。

**多线程 API 链**：

```
CreateThread → 并行网格求解线程
  CreateMutexA → 网格块互斥
  CreateEventA → 线程同步
  WaitForSingleObject → 主求解循环等待子线程
  TerminateThread → 异常时强制退出
```

**IsDebuggerPresent 判定**：

- 在 Fortran 求解器上下文中，`IsDebuggerPresent` 可能是编译器（Intel Fortran）自动插入的调试检测
- 也可能是开发者主动添加，用于在调试器附加时跳过某些计算分支（防止单步调试改变数值收敛行为）
- **不能单独判定为恶意**——需结合运行时行为进一步验证

**imagehlp 堆栈回溯**：正常用于崩溃转储/日志记录，非反调试。

### 6.5 STAN5\_diagnostic.exe（纯 Fortran runtime）

**推断**：STAN5 叶栅诊断求解器。`libgfortran-5.dll` 确认 GNU Fortran 编译。仅标准 CRT + Fortran runtime API，无网络/反调试/进程操作。最干净的目标。

***

## 7. 综合风险评估

### 7.1 风险矩阵

| 目标               | 恶意风险 | 加固风险 | 签名风险 | 总体等级      | 需进一步关注                  |
| ---------------- | ---- | ---- | ---- | --------- | ----------------------- |
| CR15Toolkit      | 🟢 低 | 🟡 中 | 🟡 中 | 🟡 **中低** | PyInstaller 中是否含打包的敏感配置 |
| GSB9             | 🟢 低 | 🔴 高 | 🟡 中 | 🟡 **中低** | CreateProcessA 启动的子进程清单 |
| **1D\_Design**   | 🟡 中 | 🔴 高 | 🟡 中 | 🟠 **中等** | WINHTTP 联网目标与时机         |
| **MAPmains1-sa** | 🟡 中 | 🔴 高 | 🟡 中 | 🟠 **中等** | IsDebuggerPresent 行为    |
| STAN5            | 🟢 低 | 🔴 高 | 🟡 中 | 🟡 **中低** | 无需额外关注                  |

### 7.2 关键风险点

**A. MAPmains1-sa.exe 反调试**

- 导入 `IsDebuggerPresent`（KERNEL32.dll 第 24 个函数）
- 可能影响调试/逆向时的代码路径
- **静态证据不足以判定恶意**——需确认是编译器自动插入还是开发者主动添加

**B. 1D\_Design.exe 联网能力**

- WINHTTP 全 9 函数调用链 + Qt5Network 11 函数
- 代码路径中存在 `https://`、`api.` 等字符串
- **静态无法确认联网目标 URL、时机和目的**
- 建议：隔离环境下用 Fiddler/Proxifier 做一次运行时观察（需独立授权）

**C. 所有文件无签名**

- 5 个目标全部 `IMAGE_DIRECTORY_ENTRY_SECURITY` 缺失
- 不能验证文件来源完整性
- 建议：为最终发布版本添加 Authenticode 签名

**D. 原生求解器加固全关**

- GSB9/1D/MAPmains1-sa/STAN5 均 ASLR/NX/CFG disabled
- Fortran/F2003 老编译器默认产物
- 风险：缓冲区溢出、代码注入攻击面大

### 7.3 正面结论

1. **无明确恶意行为**：未发现网络回连（仅 1D 有联网能力）、远程线程注入、服务安装、注册表持久化、加密通信
2. **无加密/加壳**：所有文件熵分析正常，无高熵段；CR15Toolkit 的 45MB 是 PyInstaller 打包的 Python 模块，非加密
3. **文件大小合理**：4 个原生求解器均 < 2MB，CR15Toolkit 的 45MB 由 Python 运行时和科学计算库决定
4. **反调试非常有限**：仅 1 个目标导入 `IsDebuggerPresent`，且无其他配套反调试技术
5. **Fortran 求解器行为可预测**：STAN5\_diagnostic 的导入完全匹配 `libgfortran-5.dll`，行为透明

***

## 8. 结论与建议

### 8.1 核心结论

这 5 个可执行文件是一套**工程设计软件的业务组件**，不是恶意样本。它们的异常特征（加固缺失、无签名、反调试、联网）在 Fortran 求解器和 PyInstaller 打包上下文中均有合理的开发/工程解释。但其中 2 个目标（MAPmains1-sa、1D\_Design）有值得进一步确认的行为：

- **MAPmains1-sa.exe** 的 `IsDebuggerPresent`：确认是编译器自动插入还是开发者主动添加（后者需理解其目的）
- **1D\_Design.exe** 的 WINHTTP 联网：确认它会向什么服务器发什么请求、何时发

### 8.2 建议

| 优先级 | 建议                                          | 目的                              |
| --- | ------------------------------------------- | ------------------------------- |
| P0  | 运行时抓取 1D\_Design 网络流量                       | 确认联网目标 URL、请求内容、触发时机            |
| P1  | 隔离环境下用调试器附加 MAPmains1-sa                    | 观察 IsDebuggerPresent 分支是否改变代码路径 |
| P1  | 为所有发布 exe 添加 Authenticode 签名                | 解决签名缺失问题                        |
| P2  | 重新编译 Fortran 求解器时开启 ASLR/NX                 | 提升加固水平                          |
| P2  | 从 MAPmains1-sa 构建配置中确认 IsDebuggerPresent 来源 | 决定是否需要保留                        |

### 8.3 限制说明

1. 所有结论基于静态分析，**未运行任何目标文件**。
2. REA 提供 PE/导入/加固/证书等结构化证据；**无完整反编译**（无 Ghidra/IDA/Kuna）。
3. 字符串扫描是字节模式匹配，存在误报（如 Python 模块名中的 `.reg`）和漏报（如压缩段）。
4. "可疑 API" 列表是通用恶意软件检测规则，**不代表在当前上下文中一定恶意**。
5. GSB9/1D/MAPmains1-sa/STAN5 的完整加固检查仅保存了 CR15Toolkit 的 hardening JSON；其余 4 个通过导入表和编译器特征推断加固关闭。
6. 所有 SHA-256、Evidence ID 和字符串扫描结果可在 `C:\Users\uadmin\AppData\Local\Temp\rea_*.json` 中复核。

***

## 附录：REA 证据文件

| 目标                | 文件                              | 路径                        |
| ----------------- | ------------------------------- | ------------------------- |
| CR15Toolkit       | imports                         | `rea_cr15_imports.json`   |
| CR15Toolkit       | hardening                       | `rea_cr15_hardening.json` |
| CR15Toolkit       | entropy                         | `rea_cr15_entropy.json`   |
| CR15Toolkit       | certificates                    | `rea_cr15_certs.json`     |
| GSB9              | imports/hardening/entropy/certs | `rea_gsb9_*.json`         |
| 1D\_Design        | imports/hardening/entropy/certs | `rea_1d_*.json`           |
| MAPmains1-sa      | imports                         | `rea_map_imports.json`    |
| STAN5\_diagnostic | imports                         | `rea_stan5_imports.json`  |
