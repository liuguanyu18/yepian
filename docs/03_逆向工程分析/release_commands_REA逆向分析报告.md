# 基于 REA 的 release_commands.pyd 逆向分析报告

- 分析工具：REA CLI 7.0.0；辅助使用 Capstone 5.0.9 与只读 Python 脚本
- 分析目标：`D:\apps\叶片项目\StatorToolchain\runtime\release_commands.cp313-win_amd64.pyd`
- SHA-256：`f4dcba5fa236f4a5e800fcc3424597cf39421abbdb90e54c41937f26d0995669`
- 文件大小：278,016 字节
- 文件类型：Windows x64 PE、CPython 3.13 扩展模块，包含 Cython 3.3.1 生成代码特征
- ImageBase：`0x180000000`
- 执行状态：**未运行目标文件，未调用其中任何外部求解器**
- 分析日期：2026-12-04

---

## 1. 结论摘要

1. 该文件是 StatorToolchain 的**业务调度核心**，不是普通 DLL。唯一普通导出为 `PyInit_release_commands`（RVA `0x27ef0`），真正的业务入口通过 Cython `PyMethodDef` 注册。
2. 共定位 38 个方法定义，其中 **22 个属于业务/CLI 入口**，其余 16 个为 Cython 运行时支持方法。已恢复 `cli`、`run`、`invoke`、`one`、`blade`、`s2`、`s1`、`h15`、`stan_face`、`thermal`、`map_run` 等函数地址及主要职责。
3. 模块版本常量为 **`2026.11.25`**。CLI 使用 `argparse`，观测到 OneDesign、BladeShape、S2、S1、MAP、STAN5、CoolingThermal、ChainIO、PlotResults 九个工具域及其子命令。
4. 普通业务命令统一要求 `--out`；多数命令把最终结果写入 **`result.json`**。成功结果包含 `ok/version/tool/command` 并合并 handler 返回字典；异常结果包含 `ok/version/tool/command/error`。最终返回码为成功 `0`、失败 `1`。
5. 调度器会调用多个外部程序：`1D_Design.exe`、`MAPmains1-sa.exe`、`STAN5_diagnostic.exe`、`CR15Toolkit.exe`，以及 S2 的 GSB9/mn68 相关程序；同时调用 `blade3D`、`geomturbo_to_iblade2d`、`release_thermal`、`release_plot` 等 Python 模块。
6. 已完整验证并解压 Cython LZSS 字符串表：压缩输入 7,846 字节、解压输出 10,121 字节，均与机器码常量一致。精确恢复 **501 个 Unicode 常量**；剩余 5,124 字节包含尚未精确拆分的二进制常量，不能宣称所有常量均已恢复。
7. 本报告不是完整反编译。当前环境没有 Ghidra、IDA 或 Kuna，REA 提供 PE/加固/unwind 等证据，函数级逻辑由 Capstone 反汇编、RIP 引用和常量表交叉恢复。动态调用顺序、部分路径拼接和 `_stage` 的完整 choices 仍未完全确定。

---

## 2. 证据等级与边界

| 标记 | 含义 |
|---|---|
| 观测 | REA 直接返回的 PE、导入、加固、资源、unwind 等字段，或文件中可直接读取的常量 |
| 派生 | 通过 Capstone 反汇编、RIP-relative xref、LZSS 解码和指针映射计算得到 |
| 推断 | 根据 Python API 调用序列、参数关键字、字典键和错误文本恢复的高层语义 |
| 未知 | 静态证据不足，必须结合源码、完整反编译或另行授权的运行时观测才能确认 |

以下“函数职责”和伪代码属于**有地址与常量证据支持的推断**，不是原始源码，也不表示已观察程序执行。

---

## 3. REA 证据索引

| REA 操作 | Evidence ID | 主要结果 |
|---|---|---|
| `inspect_native_exports` | `ev_486ca4283fd3a58c6a3044a4c75015084f3bc8525647825c88ba8a45ecb985fb` | 仅普通导出 `PyInit_release_commands` |
| `inspect_pe_imports` | `ev_1ad131e42b164bf3a237eb5eb8d26436b74d5ed237f4cbc851c58a0812b2ebbf` | CPython 与 Windows/CRT 导入 |
| `inspect_binary_hardening` | `ev_0ca0cafab4bc4e4ba39706ae504be865b090819e6983464bcb088fd7d8422538` | ASLR、NX、CFG instrumentation 等 |
| `inspect_pe_load_config` | `ev_f991b1b477f4533fd9618570be7cd8d0c4dcd2f9b89110585a391093b2e9aee4` | PE load configuration |
| `inspect_pe_unwind_ranges` | `ev_b215a1438773938a4b18d121f244795d4cf1b8c3a766b209d9d6a787fab6bdf8` | 498 个 unwind 项，用于辅助定位函数边界 |
| `inspect_pe_overlay` | `ev_ab42892fa199043ec02c58831d8aed6dcca9f137f7f3c97ad0de9bac2d8426d0` | 无 overlay |
| `inspect_pe_resources` | `ev_89027b6c972ecea5bfda23a582121ebfe2f7851119202d9c6e87713cc8f2d87e` | PE 资源声明 |
| `inspect_byte_entropy` | `ev_25d4954f033b0b27c71a8a0b37588b37d56d328b1cac80f1a87046bd4eddc7b7` | 文件熵约 6.1942；不据此判断加密 |

REA 环境检查同时显示：`GHIDRA_INSTALL_DIR is not set`、IDA MCP 未配置、`REA_KUNA_COMMAND is not set`。因此没有把辅助反汇编称为“REA 反编译”。

---

## 4. PE 与模块结构

### 4.1 节区

| 节区 | RVA |
|---|---:|
| `.text` | `0x1000` |
| `.rdata` | `0x38000` |
| `.data` | `0x41000` |
| `.pdata` | `0x46000` |
| `.rsrc` | `0x48000` |
| `.reloc` | `0x49000` |

REA overlay 检查显示 image end 与文件大小均为 278,016 字节，未发现附加 overlay。

### 4.2 导入

| 模块 | 导入函数数 | 说明 |
|---|---:|---|
| `python313.dll` | 192 | CPython 对象、异常、字典、调用等 API |
| `KERNEL32.dll` | 6 | Windows 基础 API |
| `VCRUNTIME140.dll` | 6 | MSVC 运行时 |
| CRT 相关模块 | 8 | C 运行时 |

大量 `PyObject_*`、`PyDict_*`、`PyErr_*` 导入与 Cython 扩展身份一致。业务并非静态链接进 `StatorToolchain.exe`，而是由该扩展在 Python 层调度。

### 4.3 加固与 unwind

- 启用：ASLR、HIGH_ENTROPY_VA、NX、CFG instrumentation。
- 未启用/未观察到：Guard CF、Force Integrity、NO_SEH、Authenticode。
- unwind 共 498 项：274 个 primary、224 个 chained，0 unknown、0 issues。
- 这些属性只描述当前文件声明，不证明运行时可安全调用，也不等同于签名有效性验证。

### 4.4 内嵌构建路径

可观测到以下构建路径片段：

```text
C:\Dpan\01-code\DesignSoftware\.codex_build\stator_cli_20261125\...\src\release_commands.c
release_commands.py
```

这与版本常量 `2026.11.25` 相互印证，但不表示本机存在对应源码。

---

## 5. Cython 字符串表恢复

### 5.1 LZSS 参数与验证

| 项目 | 值 |
|---|---|
| 错误文本 VA | `0x18003a2e0` |
| 错误文本代码引用 RVA | `0x3661e` |
| 解压实现 RVA | `0x364f0-0x36660` |
| 压缩 cstring RVA | `0x3a480` |
| 压缩长度 | `0x1ea6` = 7,846 |
| 原始长度 | `0x2789` = 10,121 |
| 压缩流 SHA-256 | `806d5a10a09e35ad275ff80666846c51184baa91c43db18a78aeb3d321d7e6a4` |
| 解压数据 SHA-256 | `3698b24473b4ad1081353055de2e7460674a0156d26751d58cb49c231ae9db03` |

自写只读解码器严格按 Cython `StringTools.c` 的 LZSS 格式解码，输出长度和消耗输入长度均与机器码常量完全一致。

### 5.2 Unicode 常量映射

- Unicode 长度表：RVA `0x3c420`，501 项，长度掩码 `0x7f`。
- 精确拆分出 501 个 Unicode 字符串，共消耗 4,997 字节。
- 模块状态基址：RVA `0x43f00`。
- Unicode 指针对象从 RVA `0x44400` 开始，索引 `i` 对应 `0x44400 + i * 8`。
- 该映射使反汇编中的全局指针可以还原为 CLI 参数、文件名、错误文本和字段名。

剩余 5,124 字节表现为二进制 bytes/代码对象相关常量。由于长度索引尚未完全解释，本报告不强行拆分，也不把其中的字节碎片当成业务文本或混淆证据。

---

## 6. 业务函数地址

“包装器 RVA”来自 `PyMethodDef`；“实现体 RVA”来自包装器末尾跳转、REA unwind 和反汇编交叉定位。内部业务函数 flags 常为 `0x82`，即 `METH_FASTCALL | METH_KEYWORDS`。

| 函数 | 包装器 RVA | 实现体/范围 RVA |
|---|---:|---:|
| `read` | `0x10b0` | `0x10b0-0x1493` |
| `write` | `0x14a0` | `0x14a0-0x19f4` |
| `sha` | `0x1a00` | `0x1ba0-0x23e9` |
| `artifact` | `0x23f0` | `0x23f0-0x27aa` |
| `run` | `0x27b0` | `0x2b30-0x5b29` |
| `invoke` | `0x5b30` | `0x5d50-0x6a7e` |
| `one` | `0x6a80` | `0x6c20-0x7716` |
| `blade` | `0x7720` | `0x78c0-0x8561` |
| `section_geometry` | `0x8570` | `0x8710-0x8e18` |
| `convert_coord` | `0x8e20` | `0x9560-0xae06` |
| `mercoo` | `0xae10` | `0xd7d0-0xecd2` |
| `exit_pressure` | `0xece0` | `0x10090-0x11665` |
| `s2` | `0x11670` | `0x11f60-0x144d5` |
| `s1` | `0x144e0` | `0x15590-0x19986` |
| `h15` | `0x19990` | `0x19b30-0x1b585` |
| `stan_face` | `0x1b590` | `0x1b730-0x1c7e4` |
| `boundaries` | `0x1c7f0` | `0x1c7f0-0x1cb01` |
| `thermal` | `0x1cb10` | `0x1cb10-0x1ce21` |
| `plot` | `0x1ce30` | `0x1ce30-0x1d063` |
| `map_run` | `0x1d070` | `0x1d210-0x1e609` |
| `command` | `0x1e620` | `0x1e900-0x1ed21` |
| `cli` | `0x1e610` | thunk 至 `0x1f1f0`，实现 `0x1f1f0-0x25450` |

业务函数之间大量通过 Python 属性、模块对象和函数对象动态调用，直接 native call 扫描几乎不能形成完整内部调用图。因此，下文数据流是逻辑关系，不是无条件执行顺序。

---

## 7. 公共 I/O 与执行原语

### 7.1 JSON 与 artifact

| 函数 | 恢复的高层行为 |
|---|---|
| `read` | `Path.read_text(encoding="utf-8-sig")`，随后 `json.loads` |
| `write` | `json.dumps`，追加换行，以 UTF-8 `write_text` |
| `sha` | 以 `rb` 打开文件，执行 `hashlib.file_digest(..., "sha256").hexdigest()` |
| `artifact` | 构造包含路径字符串与 `sha256` 的字典 |

### 7.2 外部进程 `run`

观测到以下行为：

1. 创建 `logs` 目录。
2. 以二进制方式写 `<label>.stdout.txt` 和 `<label>.stderr.txt`。
3. 调用 `subprocess.run`，并检查 `returncode`。
4. 调整 `PATH`，处理 `SystemRoot/System32`，调用 `SetDllDirectoryW`。
5. 识别 `sys.frozen` 与 `_MEIPASS`，说明同时考虑 PyInstaller 冻结环境。
6. 非零退出时，错误文本包含退出状态以及日志路径提示：` exited `、`; see `。

### 7.3 Python 模块 `invoke`

`invoke` 会调整 `sys.argv`，结合 `redirect_stdout`/`stderr` 调用目标模块的 `main`。它用于把模块型工具包装成与 exe 相似的命令行阶段。

---

## 8. CLI 结构

### 8.1 顶层与工具映射

观测到：

- `ArgumentParser`
- `--version`，版本来自 `VERSION = "2026.11.25"`
- `add_subparsers(dest="command", required=True)`
- 工具名与 handler 名称映射：

| 工具域 | 内部名称 |
|---|---|
| OneDesign | `one` |
| BladeShape | `blade` |
| S2 | `s2` |
| S1 | `s1` |
| MAP | `map` |
| STAN5 | `stan5` |
| CoolingThermal | `thermal` |
| ChainIO | `io` |
| PlotResults | `plot` |

`cli` 还引用 `sys.frozen`、`sys.executable`、路径 `stem`、`CORE_NAME`、`TOOL_OPTION` 和 `sys.argv`。这说明解析器注册/工具选择会受启动 exe、环境变量或参数影响。**不能据此断言所有工具标签始终在同一个顶层 parser 中同时出现。**

### 8.2 公共命令构建器

近似接口：

```python
command(label, handler, single_input=False)
```

其行为为：

- `add_parser(label)` 并 `set_defaults(handler=handler)`。
- 始终添加 `--out`：`required=True`、`type=Path`，帮助文本为 `New output directory or a path that does not exist`。
- `single_input=True` 时添加 `--input`：`required=True`、`type=Path`。

### 8.3 已恢复的子命令与参数

下表列出工具域内的子命令，不额外臆造完整 argv 前缀。

| 工具域 | 子命令 / handler | 参数约束 |
|---|---|---|
| OneDesign | `calculate` → `one` | 公共 `--input/--out`，均必填 Path |
| BladeShape | `export` → `blade` | 公共 `--input/--out`，均必填 Path |
| S2 | `run` → `s2` | 必填 `--out`；`--inputs/--cood/--geometry` 为 Path，未观测到 required |
| S1 | `run` → `s1` | 必填 `--input/--out`；详见下方 |
| MAP | `run` → `map_run` | 详见下方 |
| STAN5 | `face` → `stan_face` | 公共 `--input/--out`，均必填 Path |
| STAN5 | `boundary` → `boundaries` | 必填 `--out`；`--h15` 必填；详见下方 |
| CoolingThermal | `run` → `thermal` | 必填 `--out/--geometry`；详见下方 |
| PlotResults | `render` → `plot` | 必填 `--out`；详见下方 |
| ChainIO | `sections` → `section_geometry` | 公共 `--input/--out`，均必填 Path |
| ChainIO | `h15` → `h15` | 公共 `--input/--out`，均必填 Path |

#### S1

| 参数 | 类型/约束 |
|---|---|
| `--radius` | int，`choices=SECTIONS`，required |
| `--s2` | Path；与 `--back-pressure` 组成必填互斥组 |
| `--back-pressure` | float；与 `--s2` 组成必填互斥组 |
| `--temperature` | float |
| `--total-pressure` | float，default=`2500000` |
| `--iterations` | int；业务函数另要求至少 100 |

`SECTIONS` 是模块常量；本报告不把所有已见数值常量强行解释为它的完整 choices。

#### MAP

| 参数 | 类型/约束 |
|---|---|
| `--condition` | Path，required |
| `--data-dir` | Path，required |
| `--sample-id` | required |
| `--steps` | default=`"1000,2000"` |
| `--pressures` | 已观测，完整元素类型/默认行为未确认 |
| `--mesh` | `store_true` |
| `--historical` | `store_true` |

#### STAN5 boundary

| 参数 | 类型/约束 |
|---|---|
| `--h15` | `nargs=3`，Path，required |
| `--stan-records` | `nargs=6`，Path；未观测到 required |

#### CoolingThermal

| 参数 | 类型/约束 |
|---|---|
| `--geometry` | Path，required |
| `--boundary` | Path |
| `--conditions` | Path |
| `--film-holes` | Path |
| `--phase` | choices=`["geometry", "all"]`，default=`"all"` |

#### PlotResults

| 参数 | 类型/约束 |
|---|---|
| `--run --one --shape --cctx --s2 --boundary --thermal --map` | 均为 Path |
| `--s1` | `nargs="+"`，Path |
| `--s1-inlet-span` | `nargs="+"`，float，metavar=`PERCENT` |
| `--map-radius-mm` | float |
| `--map-grid --map-solution --map-names --map-monitor` | 均为 Path |
| `--compare-temperature` | `nargs=2`，Path，metavar=`("BASE", "VARIANT")` |

### 8.4 动态 `_stage`

- 动态导入 `release_thermal` 并取得 `stages`。
- 当命令行第二阶段为 `_stage` 时，观测到添加 `_stage` parser 的分支。
- 位置参数 `stage` 的 choices 来自动态 `stages`。
- `--case` 为 required Path。
- 精确 stages 列表、该分支的所有注册条件和返回值契约仍属动态未知项。

---

## 9. 最终结果与返回码

在普通 handler 调度路径中，成功分支先构造：

```python
{
    "ok": True,
    "version": VERSION,
    "tool": tool,
    "command": args.command,
}
```

随后通过 `PyDict_Update` 合并 handler 返回字典。异常分支捕获 `Exception`，调用 `traceback.print_exc()`，并构造：

```python
{
    "ok": False,
    "version": VERSION,
    "tool": tool,
    "command": args.command,
    "error": str(exception),
}
```

公共收尾逻辑：

1. 调用 `write(args.out / "result.json", result)`。
2. 对结果调用 `json.dumps` 并输出到控制台；具体格式化关键字未全部命名，故不补写 `indent/ensure_ascii/sort_keys` 等猜测。
3. 检查 `result["ok"]`：真值返回整数 `0`，否则返回整数 `1`。
4. handler 执行前还观测到 `redirect_stdout(sys.stderr)`，符合“保持最终 stdout 为机器可读 JSON”的设计意图；该意图属于推断。

---

## 10. 各业务阶段与关键校验

### 10.1 OneDesign：`one`

- 外部程序：`DATA/onedesign/1D_Design.exe`。
- 参数：`--agent_cli --agent_mode calculate --agent_input_file ... --agent_output_format json --out ...`。
- 读取 `one_design` JSON 并检查 `ok`。
- 失败文本：`One-dimensional calculation did not return a successful JSON result`。
- 写出 `stator_out.dat`，生成 artifact，结果中含 `calculation` 字段。

### 10.2 BladeShape：`blade`

- 引用 `blade3D.cctxLoad`、`stackingGeneration`、`gTurbo53Save`、`coordSave`。
- 输出 `blade.geomTurbo` 与 `blade.cood`。
- 结果中观测到 `geometry`、`cood` 字段。

### 10.3 ChainIO sections：`section_geometry`

- 通过 `invoke` 调用 `geomturbo_to_iblade2d`。
- 参数：`--geom/--template/--output`。
- 使用 `s1/316/iblade2D.dat` 模板，输出 `sections_summary.csv` 并生成 artifact。

### 10.4 坐标与子午线校验

| 函数 | 校验/错误文本 |
|---|---|
| `convert_coord` | UTF-8-SIG 读取、COOD footer 和布局检查；`COOD footer does not match the documented reference format`、`Unexpected COOD layout` |
| `mercoo` | 检查 meridional 坐标顺序与曲线有效性；`Unordered ... meridional coordinates`、`Invalid ... meridional curve` |
| `exit_pressure` | 以 latin1 读取 SLOOK，检查出口平均值为有限数；`SLOOK has no valid stator exit average` |

### 10.5 S2：`s2`

- 复制/使用 `COORD1`、`COORD2`、`Mercoo`、`ENGOV`、`gasdy`、`INIT_CP`、`INP`、`INPG`、`Input.dat`、`VISC` 等输入。
- 引用 `convert_coord`、`mercoo`、`run`、`exit_pressure`、`artifact`。
- 调用 GSB9/mn68 相关 `.exe`；完整动态 exe 路径和无条件执行顺序未完全恢复。
- 检查后处理选择：`The reference S2 reader requires postprocessor selection 1 (bar)`。
- 检查 MN68 输出中的 `Zadacha soshlas`，否则报 `MN68 did not print its convergence marker`。
- 结果记录 `solver_printed_convergence`、SLOOK artifact 和 `stator_exit_static_pressure_pa`。
- 使用 `input_files_before_run` 等字段进行来源/一致性记录。

### 10.6 S1：`s1`

- 可读取既有 S2 结果，检查成功状态、收敛标记、artifact 哈希和出口压力。
- 校验：`S2 pressure does not match SLOOK`、`S2 result failed provenance checks`。
- 校验半径、温度和压力：`The stream-surface radius differs from --radius`、`Invalid S1 operating condition`。
- 写 `infbdc.dat`、`ctrlvar.dat`，要求 `iterations >= 100`：`Use at least 100 iterations`。
- 外部程序：`s1/MAPmains1-sa.exe`。
- 读取 `pltflw.plt`、`vsface.dat`、`averes.dat`，调用 Tecplot 读取与 NumPy 有限性检查。
- 校验：`Missing or nonfinite S1 solution`、`Nonfinite residual`。
- 结果字段包括 `radius_mm`、`temperature_K`、`total_pressure_pa`、`back_pressure_pa`、`flow`、`surface`、`inlet`、`last_iteration`、`last_energy_residual`、`energy_below_1e_5` 等。

### 10.7 H15：`h15`

- 要求 S1 结果成功：`S1 result is not successful`。
- 根据半径/`SECTIONS` 定位阶段，动态导入 `h15_surface_*`。
- 参数：`--input-dir/--input-list/--output-dir`，使用 `input_files.dat`。
- 输出 `H15_HPV_*_1.dat` face 文件并生成 artifact。
- 检查 S1 artifact 未变化：`S1 artifact changed: ...`。

### 10.8 STAN5：`stan_face`

- 外部程序：`stan5/STAN5_diagnostic.exe`。
- 使用 `input.dat`、`--files`、`output.dat`、`profiles.dat`、`fort.81`。
- NumPy 读取并检查响应存在且有限：`Missing or nonfinite STAN5 response`。
- 结果涉及 `stations`、`profiles`、`output`、`fort81` 和 artifact。

### 10.9 热链与绘图

| 函数 | 委托目标 |
|---|---|
| `boundaries` | `release_thermal.boundaries` |
| `thermal` | `release_thermal.run` |
| `plot` | `release_thermal` 之外的 `release_plot.render` |

这些函数本身主要是薄包装，具体热边界、换热和绘图算法不在此 pyd 的对应实现体内。

### 10.10 MAP：`map_run`

- 外部程序：`ROOT/map_runtime/CR15Toolkit.exe`。
- 参数：`--data-dir/--sample-id/--output-root/--condition-file/--steps/--export-flow/--pressures`。
- 检查 condition 的入口总温、`mesh`、`historical`、`inlet_profile` 等。
- 旧均匀 1850 K case 必须显式选择：`Use --historical to intentionally select the old uniform 1850 K case`。
- 对分截面温度限制：`This MAP engine uses a scalar inlet total temperature; supply a separate MAP case`。
- 查找 `*/summary.json`，缺失时报 `MAP summary missing`，并生成 summary artifact。

---

## 11. 外部程序与模块清单

| 类型 | 静态观测到的目标 | 调用阶段 |
|---|---|---|
| exe | `DATA/onedesign/1D_Design.exe` | OneDesign |
| exe | GSB9/mn68 相关 `.exe` | S2，完整拼接路径部分未知 |
| exe | `s1/MAPmains1-sa.exe` | S1 |
| exe | `stan5/STAN5_diagnostic.exe` | STAN5 |
| exe | `ROOT/map_runtime/CR15Toolkit.exe` | MAP |
| Python 模块 | `blade3D` | 叶片造型与导出 |
| Python 模块 | `geomturbo_to_iblade2d` | 截面几何转换 |
| Python 模块 | `h15_surface_*` | H15 动态阶段 |
| Python 模块 | `release_thermal` | 边界、热链与动态 stage |
| Python 模块 | `release_plot` | 结果绘图 |

从数据依赖可推断主要链路为：

```text
OneDesign → BladeShape → sections → S2 → S1 → h15 → STAN5 / Thermal → Plot
MAP 作为相对独立的工具域运行
```

该图不表示 `cli` 会自动依次执行所有阶段；各阶段由子命令分别触发。

---

## 12. 数值常量

已恢复整数常量对象 RVA `0x454d0 + i * 8` 对应：

```text
[0, -1, 1, 2, 3, 4, 5, 6, 7, 10, 80, 100, 300, 316, 358,
 400, 1200, 1400, 1600, 1850, 2000, 1920, 100000, 2500000]
```

浮点常量：RVA `0x454c0` 为 `1e-5`，RVA `0x454c8` 为 `1e-6`。

其中 `100` 与 S1 最小迭代次数、`2500000` 与默认总压、`1850` 与 MAP historical 提示有直接文本/代码上下文；其他数值不能在缺少具体操作数上下文时全部赋予物理意义。

---

## 13. 已回答、部分回答与未知项

| 问题 | 状态 | 结论 |
|---|---|---|
| 文件身份与业务定位 | 已回答 | CPython/Cython 业务调度扩展 |
| 业务入口 | 已回答 | 22 个业务/CLI 方法入口及地址已恢复 |
| CLI 子命令与主要参数 | 已回答 | 九个工具域、公共参数及主要约束已恢复 |
| 最终输出契约 | 已回答 | `result.json`、成功/异常字段、0/1 返回码 |
| 外部求解器与关键文件 | 已回答 | 主要 exe、模块、输入输出和校验文本已定位 |
| 完整函数级伪代码 | 部分回答 | 恢复核心语义，但不是全量反编译 |
| 精确动态调用图 | 部分回答 | Python 动态调用导致 native 直接边不完整 |
| `_stage` 完整 choices 与模式选择 | 未完全回答 | 依赖 `release_thermal.stages` 和动态 argv 条件 |
| 所有 bytes 常量精确拆分 | 未完成 | 501 个 Unicode 已精确恢复，剩余二进制常量未强行解释 |
| 实际运行结果与外部工具可用性 | 未评估 | 全程未执行目标，需要独立运行时授权与环境 |

---

## 14. 限制说明

1. 本报告全部基于静态分析，未运行 pyd、StatorToolchain 或任何求解器，不声称观察到运行时行为。
2. REA 当前无 Ghidra/IDA/Kuna 深度原生引擎，未生成完整伪代码、全覆盖 CFG 或经过验证的源码级调用图。
3. Capstone 反汇编、字符串解压和指针映射是辅助分析，不属于 REA 原生反编译能力。
4. 函数范围由方法表、unwind 与控制流交叉定位；异常清理路径和 Cython 内联辅助代码使边界不等同于原始 Python 函数源码范围。
5. 字符串存在只证明当前文件引用该文本，不证明对应分支在任意运行中必然可达。
6. 外部 exe 是否存在、参数是否被目标版本接受、数值结果是否正确，均未通过执行验证。
7. 熵值只描述字节分布；未据此作出加密或混淆结论。

---

## 附录：本地证据文件

| 内容 | 路径 |
|---|---|
| REA 导入证据 | `C:\Users\uadmin\AppData\Local\Temp\rea_rc_imports.json` |
| REA 加固证据 | `C:\Users\uadmin\AppData\Local\Temp\rea_rc_hardening.json` |
| REA load config | `C:\Users\uadmin\AppData\Local\Temp\rea_rc_loadconfig.json` |
| REA unwind | `C:\Users\uadmin\AppData\Local\Temp\rea_rc_unwind_all.json` |
| REA overlay | `C:\Users\uadmin\AppData\Local\Temp\rea_rc_overlay.json` |
| REA resources | `C:\Users\uadmin\AppData\Local\Temp\rea_rc_resources.json` |
| REA entropy | `C:\Users\uadmin\AppData\Local\Temp\rea_rc_entropy.json` |
| 方法表恢复结果 | `C:\Users\uadmin\AppData\Local\Temp\rea_rc_methoddefs.json` |
| 501 个 Unicode 常量 | `C:\Users\uadmin\AppData\Local\Temp\rea_rc_unicode_strings.json` |
| 业务函数证据摘要 | `C:\Users\uadmin\AppData\Local\Temp\rea_rc_business_summary.txt` |
| 辅助反汇编脚本 | `C:\Users\uadmin\AppData\Local\Temp\rea_rc_disasm.py` |
