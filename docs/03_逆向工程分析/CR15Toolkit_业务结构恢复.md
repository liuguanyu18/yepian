# CR15Toolkit.exe 业务结构恢复（Nuitka 编译产物）

- 目标：`D:\apps\叶片项目\StatorToolchain\map_runtime\CR15Toolkit.exe`
- SHA-256：`d65caf5d0a52f90257106b58529d965c13f1781f2555b653fe2814062ad80374`
- 大小：45,608,960 字节
- 性质：**Nuitka 编译的 Python 程序**（非 PyInstaller），嵌入 python311.dll
- 证据：文件内存在 `Nuitka`、`nuitka`、`NUITKA_PACKAGE_aimap`、`NUITKA_PACKAGE_kiwisolver` 标识
- 执行状态：未运行

---

## 1. 先说结论

该文件**无法还原成原始 .py 源码**，原因是：

| 事实 | 证据 |
|---|---|
| 无源码 | `manifest.json`: `adapter_source_code_included: false` |
| 无原生求解器源码 | `manifest.json`: `native_solver_source_code_included: false` |
| 无 Python 字节码 | `manifest.json`: `project_bytecode_included: false` |
| 无 PyInstaller CArchive | 文件内无 `MEI\x0c\x0b\x0a\x0b\x0e` |
| 是 Nuitka | 常量池含 `nuitka`、`NUITKA_PACKAGE_aimap` |

Nuitka 的工作方式是把 Python 翻译成 C 再编译成机器码。因此：
- **类名、方法名、字段名、常量、错误码、文档字符串** 会作为符号保留 → 可恢复
- **语句级控制流、局部变量、表达式结构** → 已被编译掉，不可恢复

---

## 2. 可恢复的模块与入口

| 项 | 观测值 |
|---|---|
| 源文件 | `cr15_toolkit.py` |
| 业务包 | `aimap`、`aimap.blade_generator`、`aimap.config` |
| 包常量 | `NUITKA_PACKAGE_aimap`、`NUITKA_PACKAGE_kiwisolver` |
| 入口帮助 | `CR15Toolkit.exe [menu \| s1 \| map3d \| mesh \| verify \| --version]` |
| 版本标题 | `CR15 S1 MAP EXE Toolkit` |
| 启动脚本 | `START.cmd` → `menu`；`RUN_S1.cmd` → `s1`；`RUN_MAP3D.cmd` → `map3d` |

推断：`menu` 是交互向导，`s1`/`map3d`/`mesh`/`verify` 是四个功能子命令。

---

## 3. 已恢复的类与方法

### 3.1 叶片几何生成（`aimap.blade_generator`）

类：`IBladeGenerator`、`ForIBladeGenerator`，配置类 `BladeRowConfig`、`BladeGridParams`

`IBladeGenerator` 方法（按符号出现顺序）：

```text
__init__
set_flowpath_coords       # 设置流道坐标
_read_dat_file            # 读取 .dat 流道数据
add_blade_row             # 添加叶片排
add_gap_settings          # 添加叶尖间隙/篦齿封严设置
generate_iblade_header    # 生成 iblade 文件头
generate_blade_row_section# 生成单个叶片排数据段
generate_gap_section      # 生成间隙配置段
generate                  # 生成完整内容
save                      # 保存文件
```

`ForIBladeGenerator` 方法：

```text
__init__
generate_section          # 生成单个截面叶片坐标
generate
save
```

### 3.2 文件命名器 `FilenameGenerator`

```text
set_case_name
add_blade_row_config
clear_blade_rows
```

### 3.3 网格相关（`map3d` / `mesh` 阶段）

```text
generate_mesh
generate_geometry_mesh
compare_geometry_meshes
diagnose_mesh_quality
analyze_mesh_quality_hotspots
build_topology_preserving_blade_control_mesh
convert_mesh_to_su2
convert_mesh_to_paths
convert_mesh_to_triangles
export_mesh_preview
inspect_mesh
mesh_quality_preflight
parse_mesh_quality
parse_turbomesh_bounds
read_iblade_flowpath_radial_clustering
materialize_solver_parameters
bind_paired_blade_endpoints
```

网格类：`TurboMesh`、`NuTurboMesh`、`PolyQuadMesh`、`QuadMesh`、`TriMesh`、`_MeshData`

### 3.4 求解器阶段控制

```text
_init_stage_2
_interpolation_stage
get_interpolation_stage
_stage_
_ver_stages
invalid_stage
last_stage
```

---

## 4. 已恢复的常量与错误码

| 常量 | 含义（推断） |
|---|---|
| `MAP3D` / `MESH` / `BLADE` / `CASE` | 阶段名枚举 |
| `MAP_MESH_GENERATION_FAILED` | 网格生成失败 |
| `MAP_SOLVER_FAILED` | 求解失败 |
| `MAP_SOLVER_TIMEOUT` | 求解超时 |
| `MESH_REQUIRED_INPUTS` / `MESH_REQUIRED_OUTPUTS` | 网格必需输入/输出清单 |
| `DEFAULT_FLOWPATH_RADIAL_CLUSTERING` | 默认径向聚拢系数 |
| `MIN_FLOWPATH_RADIAL_CLUSTERING` / `MAX_...` | 聚拢系数上下限 |
| `TERNARY_LEFT_STAGE1/2`、`TERNARY_RIGHT_STAGE1/2` | 三元流道左右阶段标识 |
| `AIMAP_MPIEXEC_EXECUTABLE` | MPI 并行可执行文件变量 |
| `CR15S_0042`、`CR15W_0100` | 数据集/工况版本号 |

---

## 5. 已恢复的数据文件与字段

### 5.1 输入/输出文件

```text
FLPT.dat              # 流道坐标
iblade.dat            # 叶片几何
for-iblade.dat        # Fortran 侧叶片数据
for-iblade-X.dat      # 变体叶片数据
flowpath-oriread.dat  # 流道读取原始文件
hub.dat / shroud.dat  # 轮毂 / 机匣
filename.dat          # 命名生成结果
```

### 5.2 关键数据字段（示例）

```text
case_name, case_file, case_root, case_payload
blade_row_count, blade_row_speeds, blade_row_speeds_rpm
blade_axial_range_m, blade_axial_coordinates_preserved
blade_layers, blade_count, blade_type
flowpath_radial_clustering
mesh_file, mesh_sha256_changed, mesh_quality_ok, mesh_quality_passed
baseline_mesh_sha256, engineering_mesh_ready
solver_parameters, normalized_solver_parameters
```

---

## 6. 交互提示（中文，原文保留）

```text
双击 EXE 或执行 menu：交互向导。叶型数据需另行提供。
CR15Toolkit.exe s1 --help       二维 S1 参数
CR15Toolkit.exe map3d --help    三维网格…
设置流道坐标文件
读取流道数据文件
添加叶片排
添加间隙设置
生成 iblade 头部
生成单个叶片排的数据段
生成间隙配置段
生成单个截面的叶片坐标数据
设置项目名称 / 设置工况名称
设置流道读取文件 / 设置轮毂和机匣文件
叶尖间隙和篦齿封严
输出目录不能是盘符根目录
请指定项目子目录
进口流角或湍流强度不合法
此包仅支持已确认的…
改变叶片数或转速需重新适配
请选择含 … 的已解压单批数据目录
样本列表为空或存在重复
```

---

## 7. 与 release_commands.pyd 的调用关系（已由前序分析确认）

`release_commands.map_run` 调用：

```text
CR15Toolkit.exe  --data-dir <dir>  --sample-id <id>  --output-root <dir>
                 --condition-file <json>  --steps "1000,2000"
                 --export-flow  --pressures <...>
```

随后查找 `*/summary.json` 作为 MAP 结果。本文件内的 `MAP_SOLVER_TIMEOUT`、`MAP_MESH_GENERATION_FAILED` 等常量正好对应这条链路。

---

## 8. 无法恢复的部分

| 缺失内容 | 原因 |
|---|---|
| 语句级 Python 代码 | Nuitka 已编译为机器码 |
| 局部变量与表达式 | 无调试符号（无 .pdb） |
| 数值算法内部实现 | 在机器码中，需 Ghidra 反编译（当前不可用） |
| 原生求解器源码 | manifest 明确未包含 |

---

## 9. 附录：恢复方法

1. `inspect-artifact --detail summary` 确认不是标准 PyInstaller 容器（`root_format: pe`，1 节点）。
2. 字节级搜索确认无 `MEI`/`PYZ`，排除 PyInstaller。
3. 搜索到 `Nuitka`、`NUITKA_PACKAGE_aimap`，确定为 Nuitka。
4. 在常量池区域（约 `0x25b0000–0x2620000`）提取 marshal 字符串、模块名、方法名、字段名、中文提示。
5. 与 `manifest.json`、`RUN_*.cmd` 交叉验证入口与子命令。
