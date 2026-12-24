# StatorToolchain 双包 exe 生成代码排查与核心业务模块定位报告

- 排查对象（已解压）：
  - `StatorToolchain\`（对应 `StatorToolchain_Shared.zip`，4,399 个条目）
  - `Standalone\`（对应 `StatorToolchain_Standalone.zip`，21 个条目，内含 9 个工具包）
- 排查重点：是否存在生成 exe 的构建代码；定位实现业务逻辑/业务流程的核心代码模块
- 结论口径：只把**可执行业务逻辑**算作核心代码；`README`、`validation.json`、`checksums.sha256`、打包/启动脚本不计入

---

## 0. 结论摘要

1. **两个包内不存在任何 exe 构建工程**：未发现 `*.spec`、`setup.py`、`pyproject.toml`、`nuitka` 配置、`CMakeLists.txt`、`Makefile`、`build.ps1/build.bat`。
2. **核心业务逻辑只以编译产物形式存在**：
   - `StatorToolchain\runtime\` 下 **46 个项目 Cython `.pyd`**（另有 1 个第三方 `manifold3d`）；
   - `StatorToolchain.exe`（PyInstaller 引导器，34,837,467 B）+ 9 个 17,920 B 原生启动器；
   - `map_runtime\CR15Toolkit.exe`（Nuitka，45.6 MB）与 3 个 Fortran 求解器；
   - `assets\` 与 `Standalone\*\assets\` 下的 Fortran/Qt 原生 exe。
3. **唯一可证的构建痕迹**是 pyd 内嵌的构建路径：
   `C:\Dpan\01-code\DesignSoftware\.codex_build\stator_cli_20261124\src\assemble_solid.c`
   → 说明源码曾在 `C:\Dpan\01-code\DesignSoftware\.codex_build\stator_cli_20261124|25\src\*.py` 存在，经 Cython 生成 `.c` 后编译为 `.pyd`，但**源码与构建脚本均未随包交付**。
4. **`manifest.json` 明确声明**：`adapter_source_code_included=false`、`native_solver_source_code_included=false`、`project_bytecode_included=false`。
5. **9 个 Standalone 工具包同样只有 exe + runtime + assets**，无 `.py/.pyx/.spec`（仅一个编排脚本 `Run-Reference.ps1`）。
6. 因此，“exe 生成代码”在包内**无法定位**；“业务核心代码”可定位到**模块级**（文件路径 + 业务职责），但**无法定位到函数级源码**。

---

## 1. 排查范围与文件盘点

### 1.1 包结构

| 目录 | 文件数 | 性质 |
|---|---|---|
| `StatorToolchain\runtime` | 3,367 | Python 3.13 运行库 + 第三方依赖 + 46 个项目 pyd |
| `StatorToolchain\map_runtime` | 924 | Nuitka MAP 运行时（含 config/templates/docs） |
| `StatorToolchain\assets` | 89 | 数据、模板与原生求解器 |
| `StatorToolchain\examples` | 3 | `stator.dat`、`blade.cctx` 等参考输入 |
| `StatorToolchain` 根目录 | 16 个文件 | 10 个 exe + 说明/校验文件 |
| `Standalone`（9 个工具） | 每包 exe + runtime + assets | 独立发布包 |

### 1.2 文件类型（排除 `runtime` 第三方库）

| 类型 | StatorToolchain | Standalone | 说明 |
|---|---|---|---|
| `.pyd` | 38（map_runtime 等） | 9～518/包 | 业务模块在 runtime 根目录 |
| `.exe` | 23 | 21 | 启动器/引导器/原生求解器 |
| `.py/.pyx/.pxd/.spec` | **0** | **0** | 无项目源码/构建描述 |
| `.ps1` | 1（`Run-Reference.ps1`） | 1 | 编排，不参与编译 |
| `.cmd` | 4 | 0 | MAP 启动菜单 |
| `.json` | 20 | 22 | 配置/校验/结果契约 |
| `.dat/.tab/.npz/.mat` | 42+ | 41+ | 输入数据与模板 |

---

## 2. exe 生成相关代码：逐项核查结论

### 2.1 构建文件搜索结果

| 搜索项 | 结果 |
|---|---|
| `*.spec`（PyInstaller） | **0** |
| `setup.py` / `pyproject.toml` / `setup.cfg` | **0** |
| `build.ps1` / `build.bat` / `Makefile` / `CMakeLists.txt` | **0** |
| Nuitka 配置（`*.yml/*.xml/nuitka*.txt`） | **0** |
| 项目 `.py` / `.pyx` / `.pxd`（`runtime` 外） | **0** |
| 项目 `.pyc`（`runtime` 外） | **0** |

> `StatorToolchain\runtime` 内的 `.py` 全部属于 OCP、numpy、matplotlib 等第三方包，不是项目代码。

### 2.2 可证的构建痕迹（pyd 内嵌路径）

| pyd | 内嵌路径 | 含义 |
|---|---|---|
| `assemble_solid.pyd` | `C:\Dpan\01-code\DesignSoftware\.codex_build\stator_cli_20261124\src\assemble_solid.c` | 源 `.py` → Cython `.c` → pyd |
| `release_commands.pyd` | `...\stator_cli_20261125\cython\...\src\release_commands.c`；同目录 `release_commands.py` | 2026-11-25 构建批次 |
| 其余业务 pyd | 均含 `<module>.py` 源文件名 | Cython 编译，不是 `.pyx` |

**推论**：存在一台构建机，工程根为 `C:\Dpan\01-code\DesignSoftware`，构建目录 `.codex_build\stator_cli_YYYYMMDD`，流程为：
`src\*.py → Cython 生成 cython\*\*.c → MSVC 编译为 *.cp313-win_amd64.pyd`。

### 2.3 打包形态

| 产物 | 形态 | 证据 |
|---|---|---|
| `StatorToolchain.exe` | PyInstaller 引导器（Python 3.13） | `MEI` COOKIE、`PYZ.pyz`（4,537 模块）、`python313.dll` |
| `S1.exe` 等 9 个 17,920 B | 原生启动器（MinGW） | UTF-16 字符串 `StatorToolchain.exe`、`CreateProcessW`、`Cannot start StatorToolchain.exe from the launcher directory` |
| `CR15Toolkit.exe` | Nuitka 编译 | `python311.dll`、`manifest.json` 声明源码不包含 |
| `assets\s2\GSB9/onen/mn68/look/pt5.exe` | Intel Fortran 原生 | Fortran 运行时文本 |
| `assets\onedesign\1D_Design.exe` | Qt5 原生 | `Qt5Core.dll` 等 |
| `Standalone\*\*.exe` | 各自 PyInstaller 打包 | 1.75 MB～34.7 MB，含 `runtime` |

### 2.4 结论

- **exe 生成流程所需的源代码、spec、编译脚本均不在包内**；
- 包内仅有“编译结果 + 运行库 + 数据 + 说明/校验文件”；
- 若要获取生成代码，只能去构建机的 `C:\Dpan\01-code\DesignSoftware` 或向开发方索取。

---

## 3. 核心业务代码定位（模块级）

### 3.1 统一入口与调度层

| 文件 | 功能 | 在 exe 中的角色 |
|---|---|---|
| `runtime\release_commands.cp313-win_amd64.pyd`（278,016 B） | 版本化 CLI 契约；子命令 `one / blade / section_geometry / convert_coord / mercoo / exit_pressure / s2 / s1 / h15 / stan_face / boundaries / thermal / plot / map_run` | **所有 exe 的业务总入口**；解析参数、组装输入、调用下游模块与 Fortran 求解器、写 `result.json` |
| `runtime\project_paths.pyd` | 资源/输出路径解析 | 被各阶段复用 |
| `runtime\check_project.pyd` | 项目/输入完整性检查 | CLI 前置校验 |
| `runtime\geometry_cache.pyd` | 几何中间结果缓存 | 热链复用 |

> 9 个启动器只做一件事：以自身文件名作为工具名，`CreateProcessW` 启动 `StatorToolchain.exe`；真正的命令分发在 `release_commands.pyd`。

### 3.2 叶片造型与截面几何

| 文件 | 功能 | 业务角色 |
|---|---|---|
| `runtime\blade3D.pyd`（579,072 B） | 三维叶片曲面/实体构建 | 造型主模块 |
| `runtime\bladeSection.pyd`（582,144 B） | 二维叶型截面生成与插值 | 3 段 CCTX → 7 截面 |
| `runtime\geoCal.pyd`（130,560 B） | 几何参数计算（弦长、角度、坐标变换） | 造型参数校核 |
| `runtime\geomturbo_io_v2.pyd`（222,208 B） | geomTurbo/cood 读写 | 造型输出与下游输入 |
| `runtime\geomturbo_to_iblade2d.pyd`（171,520 B） | geomTurbo → 7 个 `iblade2D.dat` | ChainIO `sections` 核心 |

### 3.3 S2 通流

| 文件 | 功能 | 业务角色 |
|---|---|---|
| `release_commands.pyd` 的 `s2 / convert_coord / mercoo / exit_pressure` | 由 cood 重建 `COORD1`、由 geomTurbo 生成 `Mercoo`、取 SLOOK 出口静压 | S2 业务编排与前后处理 |
| `assets\s2\GSB9.exe` | 几何/流道网格 | 原生 S2 第一步 |
| `assets\s2\onen.exe` | 初场/一维→二维 | 生成 `d0001`、`ONE_INFO` |
| `assets\s2\mn68.exe` | S2 流场求解 | 核心求解器 |
| `assets\s2\look.exe` / `pt5.exe` | 后处理 SLOOK/STAT | 出口静压来源 |

### 3.4 S1 二维流场

| 文件 | 功能 | 业务角色 |
|---|---|---|
| `release_commands.pyd` 的 `s1` | 组装边界、调用 S1、解析监视量 | S1 业务编排 |
| `assets\s1\MAPmains1-sa.exe`（1,710,080 B） | 二维叶栅流场求解 | 原生 S1 求解器 |
| `runtime\h15_surface_1/2/3.pyd` | 三个半径的叶面/流场提取 | S1 → H15 转换 |
| `runtime\geomturbo_to_iblade2d.pyd` | 截面准备 | S1 输入生成 |

### 3.5 STAN5 与外换热边界

| 文件 | 功能 | 业务角色 |
|---|---|---|
| `release_commands.pyd` 的 `stan_face / boundaries` | 六面 H15 调用、边界组装 | STAN5 编排 |
| `runtime\prepare_external_boundary.pyd`（142,848 B） | 构造 `q=h(Tref−Twall)` 外边界 | 热链关键输入 |
| `runtime\release_thermal.pyd`（148,480 B） | 热结果导出/报告 | 热链输出 |
| `assets\stan5\STAN5_diagnostic.exe` | 六面边界重算 | 原生 STAN5 |

### 3.6 冷却与三维固体导热（CoolingThermal 核心）

| 分组 | 模块 | 业务角色 |
|---|---|---|
| 实体/几何 | `assemble_solid`、`boolean_geometry`、`build_cooling_geometry`、`geometry_loft`、`geometry_sections`、`repair_closed_surface`、`prepare_endwall_joint` | 冷腔、扰流柱、气膜孔、端壁连接与实体装配 |
| 网格 | `generate_solid_mesh`、`clean_solid_mesh`、`mesh_backend`、`verify_mesh`、`validate_surface` | TetGen/gmsh 网格生成、清理、质量校验 |
| 管网/流动 | `build_cooling_network`、`flow_model`、`film_model`、`film_rows` | 499 节点/716 支路管网、气膜/冲击/尾缘排气阻力 |
| 求解 | `solid_solver`、`solve_thermal`、`run_thermal`、`material`、`external_model`、`external_boundary` | 流-固耦合迭代、IC6 物性、外边界映射 |
| 报告 | `export_report`、`plot_results`、`release_netcal` | 温度场报告、图表、NetCal 对接 |

> `manifold3d.cp313-win_amd64.pyd`（2,237,440 B）为**第三方布尔运算库**，被 `boolean_geometry`/`build_cooling_geometry` 调用，不属于项目自研代码。

### 3.7 出图与后处理

| 文件 | 功能 |
|---|---|
| `runtime\plot_results.pyd` | 单图渲染 |
| `runtime\release_plot.pyd` | 图集/HTML 入口 |
| `runtime\release_plot_checks.pyd` | 结果完整性检查 |
| `runtime\release_plot_detail.pyd` | 细节图/曲线 |
| `runtime\release_plot_view.pyd` | 交互视图 |
| `runtime\release_map_flowfield.pyd` | MAP 流场出图 |

### 3.8 一维设计与 MAP

| 文件 | 功能 | 业务角色 |
|---|---|---|
| `assets\onedesign\1D_Design.exe`（807,936 B，Qt5） | 一维级性能设计 | OneDesign 核心 |
| `runtime\release_commands.pyd` 的 `one` | 调用 1D_Design、解析 `stator_out.dat` | 一维编排 |
| `map_runtime\CR15Toolkit.exe`（45.6 MB，Nuitka） | MAP 工作流总控（`menu` 子命令） | MAP 核心 |
| `map_runtime\programs\NPU1\MAPmains1-sa.exe` | S1 原生求解 | MAP/S1 计算 |
| `map_runtime\programs\MAP3D\stage67\McTbmsh.exe` | 三维网格 | MAP 网格 |
| `map_runtime\programs\MAP3D\stage67\pregrid-V1.exe` | 前置网格 | MAP 网格 |
| `map_runtime\templates\map3d\solver\ILoveMAP.exe` | MAP 原生流场 | 三维气动 |
| `map_runtime\config\mesh.json`、`operating_condition.json` | 网格/工况配置 | 数据，不是代码 |
| `map_runtime\templates\*.dat` | 输入模板 | 数据，不是代码 |

### 3.9 Standalone 九个工具的角色映射

| 包 | 主 exe | 顶层业务模块 | 业务职责 |
|---|---|---|---|
| OneDesign | `OneDesign.exe` | `release_commands` + `assets\onedesign\1D_Design.exe` | 一维级设计 |
| BladeShape | `BladeShape.exe` | `blade3D`、`bladeSection`、`geoCal`、`geomturbo_io_v2`、`release_commands` | 造型 |
| ChainIO | `ChainIO.exe` | `geomturbo_to_iblade2d`、`h15_surface_1/2/3`、`release_commands` | 截面提取/H15 |
| S2 | `S2.exe` | `release_commands` + `assets\s2\*.exe` | S2 通流 |
| S1 | `S1.exe` | `h15_surface_1`、`release_commands` + `assets\s1\MAPmains1-sa.exe` | 二维流场 |
| STAN5 | `STAN5.exe` | `prepare_external_boundary`、`release_thermal`、`project_paths`、`release_commands` + `assets\stan5\STAN5_diagnostic.exe` | 换热/外边界 |
| CoolingThermal | `CoolingThermal.exe` | 34 个热链模块（见 3.6） | 冷却+三维导热 |
| MAP | `MAP.exe` | `release_commands` + `map_runtime` | 三维气动 |
| PlotResults | `PlotResults.exe` | `plot_results`、`release_plot*`、`blade3D` 等 | 出图 |

---

## 4. 非业务文件：脚本与配置逐项判定

| 文件 | 类型 | 功能 | 是否生成 exe |
|---|---|---|---|
| `Run-Reference.ps1` | PowerShell | 串行调用 OneDesign→BladeShape→ChainIO→S2→S1→STAN5→CoolingThermal（可选 PlotResults） | **否**，仅运行编排 |
| `map_runtime\START.cmd` | CMD | `CR15Toolkit.exe menu` 菜单启动 | 否 |
| `map_runtime\RUN_MAP3D.cmd` / `RUN_S1.cmd` / `VERIFY.cmd` | CMD | MAP 子流程启动/校验 | 否 |
| `checksums.sha256` | 校验清单 | 发布文件完整性 | 否 |
| `validation.json` | 结果记录 | 交付复跑/验收记录 | 否 |
| `manifest.json` | 发布元数据 | 声明源码未包含、数据集兼容性 | 否 |
| `README.md` / `README_PLOTS.md` / `INTERFACES.md` | 文档 | 使用说明与接口契约 | 否 |
| `examples\*.dat/.cctx` | 数据 | 参考输入 | 否 |
| `assets\**` | 数据/原生程序 | 模板、工况、Fortran/Qt 求解器 | 否 |

---

## 5. 重建的 exe 生成流程（证据 + 推断）

```
C:\Dpan\01-code\DesignSoftware\.codex_build\stator_cli_20261124|25\src\*.py     [推断，路径有内嵌证据]
        │  Cython
        ▼
.codex_build\...\cython\...\*.c                                                [内嵌 .c 路径]
        │  MSVC (cp313)
        ▼
StatorToolchain\runtime\*.cp313-win_amd64.pyd                                  [实存]
        │  PyInstaller（release_entry → release_commands）
        ▼
StatorToolchain.exe（PYZ 4,537 模块 + python313.dll + runtime/）                  [实存]
        │  MinGW 启动器
        ▼
S1.exe / S2.exe / ... / PlotResults.exe（17,920 B）                             [实存]

MAP 支路：*.py → Nuitka → CR15Toolkit.exe + Python311 运行库                    [实存，源码未含]
原生支路：Fortran/Qt 预编译 exe 直接放入 assets/、programs/                       [实存，源码未含]
```

- **实存证据**：pyd、exe、PYZ、启动器字符串、内嵌构建路径；
- **推断部分**：Cython/MSVC/PyInstaller 的具体版本与命令行、打包脚本内容；
- 包内**没有任何**步骤的构建脚本。

---

## 6. 限制与风险

1. **函数级不可还原**：Cython pyd 由 C 编译，函数体、控制流、常量表无法直接读出；本报告的业务职责依据模块名、CLI 子命令、`README`/`INTERFACES.md` 与文档交叉推定。
2. **无构建参数**：优化级别、宏、依赖版本锁定策略、PyInstaller hidden-import 均不可见。
3. **同名模块跨包复用**：Standalone 各包的 `release_commands.pyd` 可能为不同构建批次，需按 SHA-256 区分。
4. **第三方与自研混放**：`runtime` 根目录同时存在自研 pyd 与 `manifold3d` 等第三方单体包，需按名称/大小/来源区分。
5. **无反编译验证**：未对 pyd 做反汇编或动态调试，模块职责为静态推断。

---

## 7. 建议

1. 向开发方索取 `C:\Dpan\01-code\DesignSoftware` 下的 `src/`、`cython` 构建脚本、PyInstaller `.spec` 与 Nuitka 配置；
2. 若只能拿到包，建议对 `release_commands.pyd` 做导入表/字符串级符号分析，或在运行时 Hook 各子命令入口；
3. 要求发布包附带 SBOM/构建溯源（提交号、依赖锁文件、编译命令）；
4. 将 `manifold3d` 等第三方单体 pyd 迁入独立 `vendor/` 目录，避免与自研模块混淆；
5. 在 `manifest.json` 中补充构建批次与源文件清单，便于后续审计。

---

## 附录 A：StatorToolchain 业务 pyd 全量清单（46 个自研 + 1 个第三方）

| # | 模块 | 大小/B | 业务域 |
|---|---|---|---|
| 1 | assemble_solid | 110,080 | 冷却实体 |
| 2 | blade3D | 579,072 | 造型 |
| 3 | bladeSection | 582,144 | 造型 |
| 4 | boolean_geometry | 39,936 | 冷却几何 |
| 5 | build_cooling_geometry | 149,504 | 冷却几何 |
| 6 | build_cooling_network | 224,256 | 冷却管网 |
| 7 | check_project | 102,400 | 基础设施 |
| 8 | clean_solid_mesh | 76,288 | 网格 |
| 9 | export_report | 93,696 | 报告 |
| 10 | external_boundary | 56,320 | 热边界 |
| 11 | external_model | 144,896 | 热边界 |
| 12 | film_model | 18,432 | 气膜 |
| 13 | film_rows | 67,072 | 气膜 |
| 14 | flow_model | 237,056 | 管网流动 |
| 15 | generate_solid_mesh | 74,240 | 网格 |
| 16 | geoCal | 130,560 | 造型 |
| 17 | geometry_cache | 39,424 | 基础设施 |
| 18 | geometry_loft | 49,664 | 几何 |
| 19 | geometry_sections | 66,048 | 几何 |
| 20 | geomturbo_io_v2 | 222,208 | 造型 I/O |
| 21 | geomturbo_to_iblade2d | 171,520 | ChainIO |
| 22 | h15_surface_1 | 311,296 | S1/H15 |
| 23 | h15_surface_2 | 310,784 | S1/H15 |
| 24 | h15_surface_3 | 312,832 | S1/H15 |
| 25 | manifold3d（第三方） | 2,237,440 | 布尔运算 |
| 26 | material | 45,568 | 材料 |
| 27 | mesh_backend | 94,208 | 网格 |
| 28 | plot_results | 66,560 | 出图 |
| 29 | prepare_endwall_joint | 30,720 | 冷却几何 |
| 30 | prepare_external_boundary | 142,848 | 热边界 |
| 31 | project_paths | 77,824 | 基础设施 |
| 32 | release_commands | 278,016 | CLI 总控 |
| 33 | release_map_flowfield | 308,224 | MAP 出图 |
| 34 | release_netcal | 71,680 | 热网 |
| 35 | release_plot | 341,504 | 出图 |
| 36 | release_plot_checks | 227,328 | 出图 |
| 37 | release_plot_detail | 279,040 | 出图 |
| 38 | release_plot_view | 99,328 | 出图 |
| 39 | release_thermal | 148,480 | 热链 |
| 40 | repair_closed_surface | 121,856 | 几何修复 |
| 41 | run_thermal | 73,216 | 热求解 |
| 42 | solid_solver | 109,056 | 热求解 |
| 43 | solve_thermal | 245,248 | 热求解 |
| 44 | surface_io | 45,056 | 几何 I/O |
| 45 | surface_sections | 88,576 | 几何 |
| 46 | validate_surface | 86,016 | 网格校验 |
| 47 | verify_mesh | 85,504 | 网格校验 |

## 附录 B：exe 清单与性质

| exe | 大小/B | 性质 | 业务入口 |
|---|---|---|---|
| StatorToolchain.exe | 34,837,467 | PyInstaller 引导器 | `release_commands` |
| S1/S2/STAN5/OneDesign/BladeShape/ChainIO/CoolingThermal/MAP/PlotResults.exe | 17,920 ×9 | MinGW 启动器 | 转发到 StatorToolchain.exe |
| map_runtime\CR15Toolkit.exe | 45.6 MB | Nuitka | MAP 总控 |
| assets\onedesign\1D_Design.exe | 807,936 | Qt5 | 一维设计 |
| assets\s2\GSB9/onen/mn68/look/pt5.exe | 0.39–0.80 MB | Intel Fortran | S2 |
| assets\s1\MAPmains1-sa.exe | 1,710,080 | Intel Fortran | S1 |
| assets\stan5\STAN5_diagnostic.exe | 252,892 | Intel Fortran | 外边界 |
| map_runtime\programs\...\MAPmains1-sa/McTbmsh/pregrid-V1.exe | 0.66–2.94 MB | Intel Fortran | MAP |

## 附录 C：`release_commands` 子命令（业务能力清单）

`one`（一维）、`blade`（造型）、`section_geometry`（截面）、`convert_coord`（COORD1）、`mercoo`（Mercoo）、`exit_pressure`（出口静压）、`s2`、`s1`、`h15`、`stan_face`、`boundaries`、`thermal`、`plot`、`map_run`。

