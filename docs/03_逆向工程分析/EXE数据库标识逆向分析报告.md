# 可执行文件数据库标识逆向分析报告

- 分析对象：`D:\apps\叶片项目` 下全部可执行文件（49 个，按 SHA-256 去重后 25 个唯一二进制）
- 重点目标：`StatorToolchain\StatorToolchain.exe`（及 Standalone 同族程序）
- 分析日期：2026-12-04
- 结构化证据：[exe_db_identifier_analysis.json](file:///D:/apps/%E5%8F%B6%E7%89%87%E9%A1%B9%E7%9B%AE/exe_db_identifier_analysis.json)
- 方法：PE 头/节区解析 → PyInstaller CArchive/PYZ 解析 → zlib 解压 → marshal TOC → 模块级字符串与 SQL 上下文扫描 → 原生 `.pyd`/Nuitka/Fortran 二进制扫描

---

## 0. 结论摘要

1. **未发现任何应用级数据库表或列定义。** 业务表数量为 **0**，业务列数量为 **0**。
2. `StatorToolchain.exe` 中出现的 `sqlalchemy / pandas / sqlite3 / pyodbc / pymysql / psycopg2` 等字样，**全部来自 PyInstaller 打包的第三方依赖**，不是项目自身代码。
3. 该 exe 只是 **PyInstaller 引导器（bootloader）**；真正的业务逻辑在 `runtime\*.cp313-win_amd64.pyd`（Cython 编译）。对这 **47 个业务 pyd 逐一扫描，SQL 关键字命中数为 0**，即运行期不会执行任何 SQL。
4. 通过 SQL 语句上下文共提取到 **110 个表名候选、75 个列名候选**。其中：
   - 真实 DBMS 系统对象：`sqlite_master`、`sqlite_temp_master`、`INFORMATION_SCHEMA`、`dual/DUAL`、`pg_prepared_xacts`、`tempdb`、`sys`；
   - 其余几乎全部是 pandas/sqlalchemy 的 **docstring 示例**（`users`、`test_data`、`my_table`、`some_table` 等）；
   - 还有一部分是正则误匹配（`the`、`for`、`statement`、`TOC`、`CookieJar` 等）。
5. **不存在数据库元数据加密或混淆。** 仅存在 PyInstaller 的 zlib 压缩（普通压缩，不是加密）与 Cython/Nuitka 的本地编译（字符串字面量仍为明文）。未发现 tinyaes/Crypto、UPX 壳、加密归档条目或内嵌 SQLite 数据库文件。
6. 技术可行性结论：**字符串级静态提取可行，但只能覆盖“硬编码 SQL 字面量”**。若真实 schema 由 ORM 模型、外部配置、运行时拼接或远程数据库提供，静态分析无法还原，需动态 Hook 或白盒源码。

---

## 1. 目标识别与分析方法

### 1.1 目标分类

49 个 exe 去重后为 25 个唯一文件，按生成方式可分为：

| 类型 | 代表文件 | 判定依据 |
|---|---|---|
| PyInstaller 单文件引导器（Python 3.13） | `StatorToolchain.exe`、`CoolingThermal.exe`、`PlotResults.exe`、`ChainIO.exe`、`BladeShape.exe`、`S1/S2/STAN5/MAP/OneDesign.exe` | `MEI\x0c\x0b\x0a\x0b\x0e` COOKIE、`PYZ.pyz`、`python313.dll` |
| Cython 扩展模块 | `runtime\release_*.cp313-win_amd64.pyd` 等 47 个 | `cp313-win_amd64.pyd` 命名、`PyInit_*` 导出 |
| Nuitka 编译（Python→C） | `map_runtime\CR15Toolkit.exe`（45.6 MB） | `Nuitka` 标记、`python3` 嵌入、`#pragma NO COVER` 常量 |
| Qt5 原生程序 | `1D_Design.exe`（807,936 / 892,416 字节） | `Qt5Core` 字符串、Qt 插件结构 |
| Intel Fortran 求解器 | `GSB9.exe`、`onen.exe`、`mn68.exe`、`look.exe`、`pt5.exe`、`MAPmains1-sa.exe`、`STAN5_diagnostic.exe`、`ILoveMAP.exe`、`McTbmsh.exe`、`pregrid-V1.exe` | Fortran 运行时错误文本、`.trace` 节 |
| 启动器 stub | `StatorToolchain\BladeShape.exe` 等 17,920 字节文件（9 个副本） | 仅含进程创建逻辑，无业务字符串 |

### 1.2 重点目标结构（StatorToolchain.exe）

| 项目 | 值 |
|---|---|
| 文件大小 | 34,837,467 字节 |
| SHA-256 | `d40e3a2ee13698b2051e7bf778dc11f52c9ec818a6761a34c5f815ecb0860290` |
| 格式 | PE32+ x64，GUI 子系统 |
| 打包 | PyInstaller（pyvers=313，pylib=`python313.dll`） |
| CArchive 条目 | 19 个（18 个普通条目 + 1 个 `PYZ.pyz`） |
| PYZ 文件偏移 | `0x0005CC63`（380,067），长度 34,456,432 |
| PYZ 模块数 | 4,537 |
| PYZ 压缩 | CArchive 层 `PYZ.pyz` 不压缩；PYZ 内部模块逐个 zlib 压缩 |
| 业务代码 | `runtime\*.cp313-win_amd64.pyd`（Cython），exe 内不含业务模块 |

> 关键点：**只对 exe 本体做 `strings` 会得出“程序使用 SQLAlchemy/MySQL/PostgreSQL”的错误结论**。这些字符串位于被 zlib 压缩的 PYZ 归档中，且属于依赖库，不属于业务代码。

### 1.3 分析步骤

1. 读取 PE 头，识别架构、节区、子系统、编译时间戳。
2. 定位 PyInstaller COOKIE，解析 CArchive TOC，按 `!IIIIBc` 解析条目。
3. 解压 `PYZ.pyz`，用 `marshal` 读取 TOC，逐模块 zlib 解压。
4. 对每个模块做 SQL 语句正则匹配（`CREATE/ALTER/DROP TABLE`、`INSERT INTO`、`SELECT ... FROM`、`PRAGMA`、`CREATE INDEX`）。
5. 记录命中模块名、模块内解压偏移、前后 300 字节上下文。
6. 对原生 `.pyd` / Nuitka / Qt / Fortran 二进制，按 PE 节区映射文件偏移，区分 ASCII 与 UTF-16LE 字符串。
7. 对应用级 pyd 单独扫描 `sqlalchemy|sqlite3|pandas` 引用，确认是否可达。

---

## 2. 技术可行性

### 2.1 总体判断

| 问题 | 结论 |
|---|---|
| 能否从 exe 提取硬编码表名/列名？ | **能**，对未加壳、未加密的程序成功率高 |
| 能否保证“完整”？ | **不能**。只能覆盖编译进二进制的字面量 |
| 动态拼接的 SQL 能否还原？ | 只能提取模板骨架（如 `CREATE TABLE %s (%s)`），无法得到运行时表名 |
| ORM 模型的表名能否提取？ | 若为字符串常量（`__tablename__="..."`）可提取；若由类名推导则不可 |
| 加密/混淆程序能否提取？ | 需先脱壳/解密；PyArmor、.NET 混淆器、商业壳会显著降低成功率 |
| 本项目的实际情况 | 无应用级 DB；第三方库示例字符串可完整提取 |

### 2.2 覆盖率影响因素

- **打包方式**：PyInstaller/Nuitka 会把 Python 依赖整体带入，产生大量“看似相关但未被调用”的字符串。
- **字符串存储**：ASCII、UTF-16LE、压缩、加密、分段拼接，都会影响提取。
- **SQL 生成方式**：常量拼接、f-string、ORM、存储过程、配置中心，静态分析逐级递减。
- **是否存在外部 schema**：表结构可能在 `.sql`、数据库服务端或安装包资源中，不在 exe 内。

---

## 3. 各目标解析结果

### 3.1 StatorToolchain.exe（重点）

扫描统计：

| 指标 | 数值 |
|---|---|
| PYZ 模块总数 | 4,537 |
| 含 SQL 样式字符串的模块 | 72 |
| SQL 样式命中总数 | 490 |
| 表名候选 | 110 |
| 列名候选 | 75 |
| 业务 pyd 中的 SQL 命中 | **0** |
| 业务 pyd 中 `sqlalchemy/sqlite3/pandas` 引用 | **0** |
| 内嵌 SQLite 数据库文件（`SQLite format 3`） | 0 |

命中来源分布（前 10）：

| 模块 | 命中类型 | 次数 | 性质 |
|---|---|---|---|
| `sqlalchemy.sql._elements_constructors` | SELECT…FROM | 28 | 框架文档 |
| `sqlalchemy.sql.selectable` | SELECT…FROM | 28 | 框架文档 |
| `sqlalchemy.dialects.postgresql.base` | SELECT…FROM | 19 | 方言文档/反射 SQL |
| `sqlalchemy.dialects.sqlite.base` | SELECT…FROM | 19 | 方言文档/反射 SQL |
| `sqlalchemy.orm.query` | SELECT…FROM | 17 | 框架文档 |
| `sqlalchemy.dialects.mysql.base` | CREATE TABLE | 16 | 方言文档 |
| `sqlalchemy.dialects.sqlite.base` | CREATE TABLE | 16 | 方言文档 |
| `sqlalchemy.sql.schema` | CREATE TABLE | 14 | 框架文档 |
| `sqlalchemy.dialects.postgresql.base` | INSERT INTO | 13 | 方言文档 |
| `pandas.io.sql` | CREATE/INSERT/SELECT | 12 | 真实动态 SQL 模板 |

**结论：这些字符串不会在本项目中执行。** 业务 pyd 未导入 pandas/sqlalchemy/sqlite3；项目数据交换使用 `.npz/.csv/.json/.mat/.vtu` 文件。`sqlalchemy` 是被 pandas 的可选依赖链带入的“死代码”。

### 3.2 Standalone 同族程序

| 程序 | `sqlalchemy` 计数 | 业务 pyd SQL 命中 | 说明 |
|---|---|---|---|
| `CoolingThermal.exe` | 192 | 0 | 与 StatorToolchain 同一依赖集 |
| `ChainIO.exe` | 192 | 0 | 同上 |
| `PlotResults.exe` | 0（仅 1 处 postgres/mysql 文本） | 0 | 依赖裁剪不同 |
| `BladeShape/S1/S2/STAN5/MAP/OneDesign.exe` | 0 | 0 | 仅科学计算依赖 |

### 3.3 CR15Toolkit.exe（Nuitka）

- 大小 45,608,960 字节，`.text` 32.5 MB，Nuitka 编译。
- 关键字初筛出现 `SELECT` 5 次、`PRAGMA` 2 次，逐条核对后均为**英文文档/注释**：
  - `Select entry points from self that match the given parameters`（matplotlib/插件文档）
  - `#pragma NO COVER`（Cython 覆盖率标记）
  - `Select a scale for the range from vmin to vmax`（matplotlib ticker 文档）
- 未发现任何 `CREATE TABLE / INSERT INTO / SELECT…FROM` 形式的 SQL。

### 3.4 1D_Design.exe（Qt5）

- 两个版本（807,936 / 892,416 字节）均无 SQL 字符串。
- 程序目录中不存在 `qsqlite.dll`、`qsqlmysql.dll`、`qsqlodbc.dll` 等 Qt SQL 驱动插件。
- 结论：无数据库访问能力。

### 3.5 Fortran 求解器

`GSB9 / onen / mn68 / look / pt5 / MAPmains1-sa / STAN5_diagnostic / ILoveMAP / McTbmsh / pregrid-V1`：

- SQL 语句命中为 0。
- 初筛出现的 `SELECT` 全部来自 Intel Fortran 运行时错误文本：
  `No matching CASE found for SELECT CASE`。
- 数据交换为 Fortran 无格式/有格式文件，不涉及数据库。

### 3.6 17,920 字节启动器

- 9 个副本哈希一致，仅包含进程创建与参数转发逻辑。
- 无 SQL、无数据库驱动字符串。

---

## 4. 表名与列名清单

### 4.1 应用级表/列

**数量：0。** 在 47 个业务 pyd 中未发现任何 `CREATE TABLE`、`INSERT INTO`、`SELECT ... FROM`、表名常量或列名常量。

### 4.2 真实 DBMS 系统对象（框架内部使用，非业务 schema）

| 名称 | 类型 | 所在模块 | 解压偏移 | 上下文 |
|---|---|---|---|---|
| `sqlite_master` | SQLite 系统表 | `pandas.io.sql` | 99,678 | `SELECT name FROM sqlite_master WHERE type IN ('table','view') AND name=?` |
| `sqlite_master` | SQLite 系统表 | `sqlalchemy.dialects.sqlite.base` | 85,634 | `SELECT sql FROM sqlite_master WHERE name = ? AND type='view'` |
| `sqlite_temp_master` | SQLite 临时系统表 | `sqlalchemy.dialects.sqlite.base` | 85,692 | `SELECT * FROM sqlite_master UNION ALL SELECT * FROM sqlite_temp_master` |
| `INFORMATION_SCHEMA` | MySQL 元数据 | `sqlalchemy.dialects.mysql.base` | 122,635 | `SELECT TABLE_NAME FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_TYPE='SEQUENCE'` |
| `pg_prepared_xacts` | PostgreSQL 系统视图 | `sqlalchemy.dialects.postgresql.base` | 137,328 | `SELECT gid FROM pg_prepared_xacts` |
| `dual` / `DUAL` | Oracle 虚拟表 | `sqlalchemy.dialects.oracle.base` | 92,175 / 9,136 | `select sys_context('userenv','current_schema') from dual` |
| `tempdb` | SQL Server 系统库 | `sqlalchemy.dialects.mssql.base` | — | 文档示例 |
| `sys` | SQL Server 系统 schema | `sqlalchemy.dialects.mssql.base` | — | `SELECT ... FROM sys...` |
| `generate_series` / `unnest` / `json_*` | PostgreSQL 表值函数 | `sqlalchemy.dialects.postgresql.base` | — | 文档示例 |

### 4.3 第三方文档示例表名（不是 schema）

以下为跨模块去重后的代表项（完整 110 项见附录 A.1）：

| 表名 | 命中 | 首个模块 | 偏移 | 上下文摘要 |
|---|---|---|---|---|
| `users` | 13 | `pandas.core.generic` | 94,910 | `df.to_sql(name='users', con=engine)`、`SELECT * FROM users` |
| `test_data` | 5 | `pandas.io.sql` | 13,633 | `SELECT int_column, date_column FROM test_data` |
| `my_table` | 31 | `sqlalchemy.dialects.mssql.base` | 30,522 | `CREATE TABLE my_table (x INTEGER NOT NULL, y INTEGER NOT NULL, ...)` |
| `some_table` | 13 | `sqlalchemy.dialects.sqlite.base` | 21,044 | `CREATE TABLE some_table (id INTEGER NOT NULL, data INTEGER, ...)` |
| `x` | 16 | `sqlalchemy.dialects.sqlite.base` | 33,345 | `create table x (a integer, b integer)` |
| `t` | 19 | `sqlalchemy.dialects.mssql.base` | 3,754 | `CREATE TABLE t (id INTEGER NOT NULL IDENTITY, x INTEGER NULL, ...)` |
| `table` | 33 | `sqlalchemy.dialects.mssql.base` | 17,430 | `SELECT TOP 5 col1, col2 FROM table` |
| `students` | 2 | `typing` | 28,474 | `run_query("SELECT * FROM students")`（PEP 675 示例） |
| `ts_test` | 3 | `sqlalchemy.dialects.mysql.base` | 38,518 | `CREATE TABLE ts_test (...)` |
| `mytable` | 10 | `sqlalchemy.dialects.mysql.base` | 13,115 | `Table("mytable", metadata, ...)` |
| `test` | 5 | `sqlalchemy.dialects.mssql.base` | 7,843 | `CREATE TABLE test (...)` |
| `customer_schema` | 1 | `sqlalchemy.dialects.mssql.base` | 29,211 | MSSQL 跨 schema 查询示例 |
| `table1` / `table2` | 各 1 | `sqlalchemy.sql._selectable_constructors` | 6,244 / 6,286 | 联表查询示例 |
| `table_a` | 1 | `sqlalchemy.sql.selectable` | 52,922 | 联表查询示例 |
| `people` / `nodes` / `product` / `othertable` | 各 1 | `sqlalchemy.sql.*` | 15,019 / 95,534 / 28,009 / 31,202 | 框架文档示例 |

### 4.4 动态拼接模板（无固定表名）

| 模块 | 模板 | 动态部分 |
|---|---|---|
| `pandas.io.sql` @91,270 | `CREATE TABLE {table} ({columns...})` | 表名、列名、类型均来自 DataFrame 运行时元数据 |
| `pandas.io.sql` @91,400 | `CREATE INDEX ix_{table}_{column} ON {table} ({column})` | 同上 |
| `pandas.io.sql` @88,563 | `INSERT INTO {table} ({cols}) VALUES ({placeholders})` | 列清单运行时生成 |
| `pandas.io.sql` @99,678 | `SELECT name FROM sqlite_master WHERE type IN ('table','view') AND name=?` | 表名通过参数绑定 |
| `sqlalchemy.sql.ddl` | `CREATE TABLE ` + 编译器生成列定义 | 全部由 `Table/Column` 对象在运行时渲染 |
| `sqlalchemy.dialects.sqlite.base` | `PRAGMA table_info(...)`、`PRAGMA foreign_keys=ON`、`PRAGMA database_list` | 参数化 |
| `platform` | `SELECT {} FROM {}` | 实为 WMI 查询（`Win32_OperatingSystem`/`Win32_Processor`），**不是数据库** |

### 4.5 列名清单（代表项 + 系统列）

系统列（真实 SQLite `sqlite_master` 结构）：

| 列名 | 模块 | 偏移 | 上下文 |
|---|---|---|---|
| `type` | `sqlite3.dump` | 2,604 | `INSERT INTO sqlite_master(type,name,tbl_name,rootpage,sql)` |
| `name` | `sqlite3.dump` | 2,604 | 同上 |
| `tbl_name` | `sqlite3.dump` | 2,604 | 同上 |
| `rootpage` | `sqlite3.dump` | 2,604 | 同上 |
| `sql` | `sqlite3.dump` | 2,604 | 同上 |

文档示例列（完整 75 项见附录 A.2）：

| 列名 | 命中 | 首个模块 | 偏移 | 上下文摘要 |
|---|---|---|---|---|
| `id` | 89 | `sqlalchemy.dialects.mssql.base` | 3,754 | `id INTEGER NOT NULL IDENTITY` |
| `data` | 57 | `sqlalchemy.dialects.postgresql.base` | — | `data INTEGER` / `INSERT INTO table (data)` |
| `x` / `y` | 28 / 13 | `sqlalchemy.dialects.mssql.base` | — | `CREATE TABLE my_table (x INTEGER, y INTEGER)` |
| `name` | 9 | `sqlalchemy.dialects.mssql.base` | 7,720 | `Column("name", String(20))` |
| `author` | 5 | `sqlalchemy.dialects.mysql.base` | 27,587 | `INSERT INTO my_table (id, data, author)` |
| `version_id` | 4 | `sqlalchemy.sql.schema` | 186,592 | `Column("version_id", Integer, primary_key=True)` |
| `address` | 3 | `sqlalchemy.sql.schema` | — | `Column("address", ...)` |
| `job_status` | 2 | `sqlalchemy.orm._orm_constructors` | — | ORM 示例 |
| `user_email` | 2 | `sqlalchemy.dialects.postgresql.base` | — | `INSERT ... (user_email)` |
| `mytable_id` / `other_id` | 2 / 2 | `sqlalchemy.dialects.mysql.base` | — | 外键示例 |
| `first_name` / `last_name` | 1 / 1 | `sqlalchemy.sql.dml` | — | 批量 INSERT 示例 |
| `login` | 1 | `sqlalchemy.dialects.mssql.base` | — | `login VARCHAR(32) COLLATE ...` |
| `product_id` | 1 | `sqlalchemy.sql.selectable` | — | JOIN 示例 |

> 这些列名全部处于 docstring/示例 SQL 中，没有与之绑定的真实表结构或业务查询。

### 4.6 疑似标识与噪声

| 候选 | 来源 | 为何不是表/列 |
|---|---|---|
| `the`、`for`、`an`、`is`、`are`、`be`、`this`、`will`、`without` | 多模块 docstring | SQL 语句跨行换行，正则把英文冠词/介词当成 `FROM` 后的表名 |
| `statement`、`statements`、`construct`、`ddl` | `pandas.io.sql`、sqlalchemy 文档 | 文本中的普通名词 |
| `sqlalchemy` | `sqlalchemy.dialects.oracle.base` | 文档句子中的库名 |
| `TOC`、`CookieJar`、`BCC`、`_ALLOWED_DIGESTS` | markdown/requests/networkx/multiprocessing | 非 SQL 语境中的“insert/select”英文用法 |
| `x`、`y`、`a`、`b`、`c`、`d`、`foo`、`bar` | 框架示例 | 占位符式变量名，不是业务列 |
| `SELECTr`、`DUALr` | 字节码常量拼接痕迹 | marshal/编译器产生的字符串相邻现象 |
| `ADD`、`DROP` | `sqlalchemy.sql.ddl` | `ALTER TABLE ... ADD/DROP` 的 SQL 关键字 |

---

## 5. 位置标注说明

- **PyInstaller 打包的字符串没有直接的 exe 文件偏移**：它们位于 `PYZ.pyz` 内部、按模块 zlib 压缩。定位坐标为：
  `exe → PYZ 条目（文件偏移 380,067）→ 模块名 → 模块解压后偏移`。
- **原生 pyd/exe**：位置为 PE 节区 + 文件偏移，例如 `.rdata + 0x00191230`（`manifold3d.pyd` 的文档字符串）。
- 完整逐条记录（模块、偏移、语句类型、300 字节上下文）已写入 [exe_db_identifier_analysis.json](file:///D:/apps/%E5%8F%B6%E7%89%87%E9%A1%B9%E7%9B%AE/exe_db_identifier_analysis.json)。
- 本项目业务 pyd 的 SQL 命中为空，因此不存在“业务代码段位置”。

---

## 6. 三类标识的区分

| 类别 | 本项目结果 | 说明 |
|---|---|---|
| **硬编码固定表/列名** | 业务代码：0；第三方库：系统对象与文档示例 | `sqlite_master`、`INFORMATION_SCHEMA` 等由框架硬编码；业务 schema 不存在 |
| **动态拼接生成** | `pandas.io.sql`、`sqlalchemy.sql.ddl`、`platform` | 模板固定、表名/列名/类型运行时注入；无法静态得到实际值 |
| **仅作为变量名/疑似标识** | `users`、`test_data`、`my_table`、`x`、`t`、`students` 等 | 只存在于文档示例；不是可执行 schema |
| **噪声** | `the`、`statement`、`TOC`、`CookieJar`、`sqlalchemy` 等 | 正则误匹配；不参与数据库操作 |

---

## 7. 加密与混淆评估

| 检查项 | 结果 | 说明 |
|---|---|---|
| PyInstaller 归档加密 | **否** | 18 个普通条目 compression_flag=1（zlib）；`PYZ.pyz` flag=0（存储） |
| tinyaes / AES 加密归档 | **否** | 二进制中无 `tinyaes`、`Crypto.Cipher`、`pyi-encrypt`、`mei_encrypt` |
| UPX 或其他壳 | **否** | 无 `UPX!` 签名，节区名正常（`.text/.rdata/.data/.pdata/.rsrc/.reloc`） |
| 内嵌 SQLite 数据库 | **否** | 无 `SQLite format 3` 魔数；全项目无 `.db/.sqlite/.sqlite3/.mdb/.accdb` 文件 |
| 业务代码保护 | Cython 本地编译 | 字符串字面量为明文；符号被编译为 C，但不是加密 |
| Nuitka 保护 | 本地编译 | 文档字符串、错误文本均为明文 |
| 数据库元数据加密 | **不存在** | 因为没有应用级数据库元数据可加密 |

**结论：不存在针对数据库元数据的加密或混淆。** PyInstaller 的 zlib 压缩会让 `strings` 命令看不到 SQL 文本，但这只是压缩封装，解压即可完整还原；Cython/Nuitka 也只是编译，不隐藏字符串常量。

---

## 8. 限制、模糊项与不可确认项

### 8.1 方法限制

1. **无源码/PDB 对照**：无法证明某个字符串一定属于执行路径，只能证明“存在于二进制且未被业务模块引用”。
2. **Python 3.13 字节码未反编译**：当前环境为 Python 3.12，`marshal` 可读 TOC，但未对 4,537 个模块做完整反编译；结论基于常量字符串与模块名。
3. **静态分析不覆盖运行时行为**：动态 SQL、用户输入、配置文件、远程 schema 均不可见。
4. **正则启发式**：`FROM` 后接换行/代词会产生误报；已人工标注噪声，但无法保证 100% 召回。
5. **未做动态 Hook**：未在 `sqlite3_prepare_v2`、`SQLExecDirect`、`QSqlQuery::exec` 下断点验证。
6. **未覆盖加密字符串**：若存在运行时解密的表名，静态扫描会漏报（本项目未发现此类迹象）。

### 8.2 无法确认的模糊匹配项

| 项 | 模糊原因 | 当前判定 |
|---|---|---|
| `user` / `users` | pandas 文档示例 vs 潜在业务表 | 文档示例 |
| `table` / `t` / `x` | 通用占位名 | 文档示例 |
| `data` / `log` / `output` / `index` | 既可能是列名也可能是普通英文 | 噪声/通用字段 |
| `related` | SQLAlchemy 关系示例中的别名 | 文档示例 |
| `ONLY` | PostgreSQL `DELETE FROM ONLY` 关键字 | 非表名 |
| `lang` | `sqlite3` 模块文档示例 | 文档示例 |
| `dual` / `DUAL` | Oracle 虚拟表 | 系统对象 |
| `INFORMATION_SCHEMA` | 元数据视图，不是业务表 | 系统对象 |
| `sqlalchemy` | 文档句子被正则截取 | 噪声 |

### 8.3 若要获得“真实 schema”的替代路径

1. 检查项目配置与数据目录：`*.json`、`*.yaml`、`*.sql`、`*.db`、`*.npz`。
2. 对业务 pyd 做 Cython 反编译或动态导入，枚举 `__pyx` 字符串表。
3. 运行时 Hook：`sqlite3_open_v2`、`sqlite3_prepare_v2`、`sqlite3_exec`、`SQLExecDirectW`、`QSqlQuery::exec`。
4. 若连接远程数据库，抓包或查服务端 `information_schema`。

---

## 9. 不同编译方式 / 开发框架的解析效果差异

| 生成方式 | 字符串存储位置 | 表名/列名可见性 | 推荐提取方法 | 主要障碍 |
|---|---|---|---|---|
| **C/C++（MSVC/MinGW）** | `.rdata` | 高（硬编码 SQL 明文） | `strings` + 反汇编交叉引用 | 加壳/字符串加密；静态链接 SQLite 时需查 `.rdata` |
| **Fortran（Intel/gfortran）** | `.rdata`/`.data` | 高（本项目无 SQL） | `strings`、格式文本扫描 | 固定长度空格填充；无 DB 语义 |
| **Qt5/Qt6** | `.rdata`，Qt 字符串常为 UTF-16 | 中高 | ASCII+UTF-16 双扫描；检查 `qsql*.dll` | SQL 可能在驱动插件而非主 exe |
| **.NET（C#/VB）** | 元数据 `#US` 堆 | 高（未混淆） | dnSpy/ILSpy、`System.Reflection.Metadata` | ConfuserEx 等混淆器；EF Core 迁移可能编译为 IL |
| **Java** | class 常量池 | 高 | `javap -c`、CFR/Procyon | ProGuard 改名；字符串仍可见 |
| **Go** | `.rodata` | 高 | `strings`、Go 符号表 | 去符号后仍可读字符串 |
| **Delphi/C++Builder** | `.rdata` | 高 | IDA/Ghidra、字符串表 | 无 |
| **PyInstaller（onefile）** | PYZ 内 zlib 压缩的 `.pyc` | 高（需解包） | 解析 COOKIE/TOC → 解压 PYZ → 扫描模块常量 | PyArmor 加密后不可直接读；Python 版本需匹配才能反编译 |
| **Nuitka** | 编译后 C 的 `.rdata` | 高（常量保留） | `strings` + 文档文本过滤 | 名称改写，源码结构难还原 |
| **Cython（.pyd）** | `.rdata` | 高（字面量明文） | `strings`、PE 节区映射 | 无源码级对应；动态拼接不可见 |
| **PyArmor** | 加密 code object | 低 | 需运行时解密/Hook | 强保护，静态提取基本不可行 |
| **Electron/Node** | `app.asar` | 高 | `asar extract` | 打包而非加密 |
| **Rust** | `.rodata` | 高 | `strings` | 符号混淆不影响字符串 |

**对本项目的适用结论：**

- 对 PyInstaller 程序，**必须解包 PYZ**，否则会漏掉全部 Python 层字符串。
- 对 Cython 业务模块，**必须扫描 `runtime\*.pyd`**，否则会漏掉业务表名（本项目恰好为 0）。
- 对 Nuitka/Fortran/Qt，普通 `strings` + 上下文过滤即可，但需排除文档/错误文本噪声。

---

## 10. 建议的后续动作

1. 若目标是确认“是否存在业务数据库”，当前证据已足够：**结论为否**。
2. 若怀疑表名来自外部配置，优先检索项目内 `.json/.yaml/.ini/.sql/.db` 与安装目录。
3. 若必须动态确认，建议对 `sqlite3_prepare_v2`、`sqlite3_exec`、`SQLExecDirectW`、`QSqlQuery::exec` 设置断点并记录参数。
4. 若需要源码级 schema，请提供 `programs/` 下的 Python 源码或 ORM 模型文件，可直接做静态 schema 提取。

---

## 附录 A：全量候选清单


### A.1 表名候选（全量 110 个）

| # | 表名 | 命中 | 首个模块 | 语句类型 | 判定 |
|---|---|---|---|---|---|
| 1 | `table` | 33 | sqlalchemy.dialects.mssql.base | CREATE,DELETE,INSERT,SELECT | 文档示例 |
| 2 | `my_table` | 31 | sqlalchemy.dialects.mssql.base | CREATE,INSERT,SELECT | 文档示例 |
| 3 | `user` | 21 | sqlalchemy.dialects.mysql.expression | SELECT | 文档示例 |
| 4 | `t` | 19 | sqlalchemy.dialects.mssql.base | CREATE,DELETE,INSERT,SELECT | 文档示例 |
| 5 | `the` | 19 | dns.query | INSERT,SELECT,UPDATE | 噪声/非表名 |
| 6 | `statement` | 16 | pandas.io.sql | ALTER,CREATE | 噪声/非表名 |
| 7 | `x` | 16 | sqlalchemy.dialects.sqlite.base | CREATE,INSERT,SELECT | 文档示例 |
| 8 | `some_table` | 13 | sqlalchemy.dialects.sqlite.base | CREATE,INSERT,SELECT,UPDATE | 文档示例 |
| 9 | `users` | 13 | pandas.core.generic | ALTER,INSERT,SELECT | 文档示例 |
| 10 | `mytable` | 10 | sqlalchemy.dialects.mysql.base | CREATE,INSERT,SELECT | 文档示例 |
| 11 | `generate_series` | 6 | sqlalchemy.dialects.postgresql.base | SELECT | 文档示例 |
| 12 | `a` | 5 | pandas.io.pytables | SELECT | 噪声/非表名 |
| 13 | `dual` | 5 | sqlalchemy.dialects.oracle.base | SELECT | DBMS 系统对象 |
| 14 | `sqlalchemy` | 5 | sqlalchemy.dialects.oracle.base | SELECT | 噪声/非表名 |
| 15 | `test` | 5 | sqlalchemy.dialects.mssql.base | CREATE,SELECT | 文档示例 |
| 16 | `test_data` | 5 | pandas.io.sql | SELECT | 文档示例 |
| 17 | `unnest` | 5 | sqlalchemy.dialects.postgresql.base | SELECT | 文档示例 |
| 18 | `DUAL` | 4 | sqlalchemy.dialects.oracle.base | SELECT | DBMS 系统对象 |
| 19 | `ONLY` | 4 | sqlalchemy.dialects.postgresql.base | DELETE,SELECT | 文档示例 |
| 20 | `for` | 4 | sqlalchemy.dialects.mssql.base | CREATE | 噪声/非表名 |
| 21 | `sqlite_master` | 4 | pandas.io.sql | INSERT,SELECT | DBMS 系统对象 |
| 22 | `an` | 3 | matplotlib.widgets | INSERT,SELECT | 噪声/非表名 |
| 23 | `lang` | 3 | sqlite3 | CREATE,INSERT,SELECT | 文档示例 |
| 24 | `options` | 3 | sqlalchemy.dialects.postgresql.base | ALTER,CREATE | 文档示例 |
| 25 | `related` | 3 | sqlalchemy.orm.relationships | SELECT | 文档示例 |
| 26 | `statements` | 3 | sqlalchemy.sql.crud | CREATE | 噪声/非表名 |
| 27 | `ts_test` | 3 | sqlalchemy.dialects.mysql.base | CREATE | 文档示例 |
| 28 | `v` | 3 | sqlalchemy.dialects.oracle.base | SELECT | 噪声/非表名 |
| 29 | `BCC` | 2 | networkx.algorithms.cycles | SELECT | 文档示例 |
| 30 | `CookieJar` | 2 | requests.cookies | INSERT | 文档示例 |
| 31 | `INFORMATION_SCHEMA` | 2 | sqlalchemy.dialects.mysql.base | SELECT | DBMS 系统对象 |
| 32 | `X` | 2 | sqlalchemy.orm.query | SELECT | 文档示例 |
| 33 | `Z` | 2 | sqlalchemy.orm.query | SELECT | 文档示例 |
| 34 | `clause` | 2 | sqlalchemy.sql.coercions | SELECT | 噪声/非表名 |
| 35 | `clauses` | 2 | sqlalchemy.sql.coercions | SELECT | 噪声/非表名 |
| 36 | `edge` | 2 | sqlalchemy.sql.selectable | SELECT | 文档示例 |
| 37 | `fn_listextendedproperty` | 2 | sqlalchemy.dialects.mssql.base | SELECT | 文档示例 |
| 38 | `is` | 2 | sqlalchemy.dialects.sqlite.base | CREATE | 噪声/非表名 |
| 39 | `output` | 2 | sqlalchemy.dialects.mysql.reflection | CREATE | 噪声/非表名 |
| 40 | `self` | 2 | importlib.metadata | SELECT | 噪声/非表名 |
| 41 | `sequence` | 2 | sqlalchemy.sql.ddl | CREATE | 文档示例 |
| 42 | `students` | 2 | typing | SELECT | 文档示例 |
| 43 | `value_a` | 2 | sqlalchemy.sql.selectable | SELECT | 噪声/非表名 |
| 44 | `y` | 2 | sqlalchemy.orm.query | SELECT | 噪声/非表名 |
| 45 | `ADD` | 1 | sqlalchemy.sql.ddl | ALTER | 噪声/非表名 |
| 46 | `DDL` | 1 | sqlalchemy.dialects.sqlite.base | CREATE | 噪声/非表名 |
| 47 | `DROP` | 1 | sqlalchemy.sql.ddl | ALTER | 噪声/非表名 |
| 48 | `DUALr` | 1 | sqlalchemy.dialects.oracle.cx_oracle | SELECT | 文档示例 |
| 49 | `MyTable` | 1 | sqlalchemy.dialects.oracle.base | CREATE | 文档示例 |
| 50 | `NT` | 1 | sqlalchemy.dialects.mysql.reflection | CREATE | 文档示例 |
| 51 | `SELECTr` | 1 | sqlalchemy.sql.roles | SELECT | 文档示例 |
| 52 | `SQLCompiler` | 1 | sqlalchemy.orm.context | SELECT | 文档示例 |
| 53 | `TOC` | 1 | markdown.extensions.toc | INSERT | 文档示例 |
| 54 | `_ALLOWED_DIGESTS` | 1 | multiprocessing.connection | SELECT | 文档示例 |
| 55 | `and` | 1 | sqlalchemy.ext.compiler | CREATE | 噪声/非表名 |
| 56 | `anon_1` | 1 | sqlalchemy.sql._selectable_constructors | SELECT | 噪声/非表名 |
| 57 | `are` | 1 | sqlalchemy.dialects.postgresql.base | CREATE | 噪声/非表名 |
| 58 | `arguments` | 1 | sqlalchemy.dialects.mysql.base | CREATE | 文档示例 |
| 59 | `be` | 1 | sqlalchemy.dialects.sqlite.base | ALTER | 噪声/非表名 |
| 60 | `being` | 1 | sqlalchemy.sql.lambdas | SELECT | 噪声/非表名 |
| 61 | `construct` | 1 | sqlalchemy.dialects.mssql.base | CREATE | 噪声/非表名 |
| 62 | `constructs` | 1 | sqlalchemy.dialects.postgresql.base | ALTER | 噪声/非表名 |
| 63 | `continuous` | 1 | pyvista.core.filters.image_data | SELECT | 噪声/非表名 |
| 64 | `customer_schema` | 1 | sqlalchemy.dialects.mssql.base | SELECT | 文档示例 |
| 65 | `data` | 1 | sqlalchemy.dialects.postgresql.base | CREATE | 文档示例 |
| 66 | `ddl` | 1 | sqlalchemy.dialects.mssql.base | CREATE | 噪声/非表名 |
| 67 | `definition` | 1 | sqlalchemy.sql.schema | CREATE | 噪声/非表名 |
| 68 | `elements` | 1 | sqlalchemy.engine.create | SELECT | 噪声/非表名 |
| 69 | `etc` | 1 | sqlalchemy.dialects.sqlite.base | CREATE | 噪声/非表名 |
| 70 | `fields` | 1 | pydantic.root_model | UPDATE | 噪声/非表名 |
| 71 | `foo` | 1 | sqlalchemy.sql.schema | CREATE | 文档示例 |
| 72 | `index` | 1 | pandas.io.pytables | CREATE | 噪声/非表名 |
| 73 | `integers` | 1 | pandas.core.generic | SELECT | 噪声/非表名 |
| 74 | `json_array_elements` | 1 | sqlalchemy.dialects.postgresql.base | SELECT | 文档示例 |
| 75 | `json_array_elements_text` | 1 | sqlalchemy.sql.selectable | SELECT | 文档示例 |
| 76 | `json_each` | 1 | sqlalchemy.dialects.postgresql.base | SELECT | 文档示例 |
| 77 | `json_populate_record` | 1 | sqlalchemy.dialects.postgresql.base | SELECT | 文档示例 |
| 78 | `json_to_record` | 1 | sqlalchemy.dialects.postgresql.base | SELECT | 文档示例 |
| 79 | `json_to_recordset` | 1 | sqlalchemy.sql.selectable | SELECT | 文档示例 |
| 80 | `list` | 1 | sqlalchemy.sql.selectable | SELECT | 文档示例 |
| 81 | `log` | 1 | sqlalchemy.sql._elements_constructors | SELECT | 文档示例 |
| 82 | `myfunction` | 1 | sqlalchemy.sql.functions | SELECT | 文档示例 |
| 83 | `nodes` | 1 | sqlalchemy.sql.selectable | SELECT | 文档示例 |
| 84 | `not` | 1 | sqlalchemy.dialects.sqlite.base | CREATE | 噪声/非表名 |
| 85 | `object` | 1 | pandas.core.internals.managers | SELECT | 噪声/非表名 |
| 86 | `or` | 1 | sqlalchemy.sql.schema | ALTER | 噪声/非表名 |
| 87 | `othertable` | 1 | sqlalchemy.sql.operators | SELECT | 文档示例 |
| 88 | `people` | 1 | sqlalchemy.sql._selectable_constructors | SELECT | 文档示例 |
| 89 | `pg_prepared_xacts` | 1 | sqlalchemy.dialects.postgresql.base | SELECT | DBMS 系统对象 |
| 90 | `phrase` | 1 | sqlalchemy.dialects.oracle.base | CREATE | 噪声/非表名 |
| 91 | `product` | 1 | sqlalchemy.sql._elements_constructors | SELECT | 文档示例 |
| 92 | `product_table` | 1 | sqlalchemy.sql._elements_constructors | SELECT | 文档示例 |
| 93 | `referring` | 1 | sqlalchemy.dialects.postgresql.base | CREATE | 噪声/非表名 |
| 94 | `some_func` | 1 | sqlalchemy.sql.selectable | SELECT | 文档示例 |
| 95 | `sometable` | 1 | sqlalchemy.sql.functions | SELECT | 文档示例 |
| 96 | `sqlite_temp_master` | 1 | sqlalchemy.dialects.sqlite.base | SELECT | DBMS 系统对象 |
| 97 | `string` | 1 | sqlalchemy.dialects.mysql.reflection | CREATE | 噪声/非表名 |
| 98 | `support` | 1 | sqlalchemy.dialects.oracle.base | CREATE | 噪声/非表名 |
| 99 | `syntax` | 1 | sqlalchemy.dialects.mysql.base | CREATE | 噪声/非表名 |
| 100 | `sys` | 1 | sqlalchemy.dialects.mssql.base | SELECT | DBMS 系统对象 |
| 101 | `table1` | 1 | sqlalchemy.sql._selectable_constructors | SELECT | 文档示例 |
| 102 | `table2` | 1 | sqlalchemy.sql._selectable_constructors | SELECT | 文档示例 |
| 103 | `table_a` | 1 | sqlalchemy.sql.selectable | SELECT | 文档示例 |
| 104 | `tempdb` | 1 | sqlalchemy.dialects.mssql.base | SELECT | DBMS 系统对象 |
| 105 | `test_schema` | 1 | sqlalchemy.dialects.postgresql.base | CREATE | 文档示例 |
| 106 | `testtable` | 1 | sqlalchemy.dialects.mysql.base | CREATE | 文档示例 |
| 107 | `this` | 1 | sqlalchemy.ext.compiler | SELECT | 噪声/非表名 |
| 108 | `vmin` | 1 | matplotlib.ticker | SELECT | 噪声/非表名 |
| 109 | `will` | 1 | sqlalchemy.dialects.mysql.base | CREATE | 噪声/非表名 |
| 110 | `without` | 1 | sqlalchemy.dialects.postgresql.named_types | CREATE | 噪声/非表名 |

### A.2 列名候选（全量 75 个）

| # | 列名 | 命中 | 首个模块 | 来源 | 判定 |
|---|---|---|---|---|---|
| 1 | `id` | 89 | sqlalchemy.dialects.mssql.base | COLUMN_DEF | 文档示例 |
| 2 | `data` | 57 | sqlalchemy.dialects.postgresql.base | COLUMN_DEF | 文档示例 |
| 3 | `x` | 28 | sqlalchemy.dialects.mssql.base | COLUMN_DEF | 通用字段/噪声 |
| 4 | `y` | 13 | sqlalchemy.dialects.mssql.base | COLUMN_DEF | 通用字段/噪声 |
| 5 | `a` | 11 | sqlalchemy.dialects.mysql.base | COLUMN_DEF | 通用字段/噪声 |
| 6 | `b` | 11 | sqlalchemy.dialects.mysql.base | COLUMN_DEF | 通用字段/噪声 |
| 7 | `name` | 9 | sqlalchemy.dialects.mssql.base | COLUMN_OBJECT | 文档示例 |
| 8 | `value` | 7 | sqlalchemy.dialects.postgresql.base | COLUMN_DEF | 文档示例 |
| 9 | `author` | 5 | sqlalchemy.dialects.mysql.base | INSERT_COLUMN | 文档示例 |
| 10 | `foo` | 5 | sqlalchemy.sql.schema | COLUMN_OBJECT | 通用字段/噪声 |
| 11 | `col1` | 4 | sqlalchemy.sql.base | COLUMN_OBJECT | 通用字段/噪声 |
| 12 | `q` | 4 | sqlalchemy.dialects.mssql.base | COLUMN_OBJECT | 通用字段/噪声 |
| 13 | `version_id` | 4 | sqlalchemy.sql.schema | COLUMN_OBJECT | 文档示例 |
| 14 | `address` | 3 | sqlalchemy.sql.schema | COLUMN_OBJECT | 文档示例 |
| 15 | `some_enum` | 3 | sqlalchemy.dialects.postgresql.named_types | COLUMN_OBJECT | 通用字段/噪声 |
| 16 | `z` | 3 | sqlalchemy.sql.ddl | COLUMN_OBJECT | 通用字段/噪声 |
| 17 | `Identifier` | 2 | sqlalchemy.dialects.oracle.base | COLUMN_DEF | 文档示例 |
| 18 | `bar` | 2 | sqlalchemy.sql.schema | COLUMN_DEF | 通用字段/噪声 |
| 19 | `c` | 2 | sqlalchemy.dialects.mysql.base | COLUMN_DEF | 通用字段/噪声 |
| 20 | `c1` | 2 | sqlalchemy.sql.selectable | INSERT_COLUMN | 通用字段/噪声 |
| 21 | `c2` | 2 | sqlalchemy.sql.selectable | INSERT_COLUMN | 通用字段/噪声 |
| 22 | `col2` | 2 | sqlalchemy.sql.util | COLUMN_OBJECT | 通用字段/噪声 |
| 23 | `d` | 2 | sqlalchemy.dialects.mysql.base | COLUMN_DEF | 通用字段/噪声 |
| 24 | `description` | 2 | sqlalchemy.ext.compiler | COLUMN_OBJECT | 通用字段/噪声 |
| 25 | `job_status` | 2 | sqlalchemy.orm._orm_constructors | COLUMN_OBJECT | 文档示例 |
| 26 | `myarray` | 2 | sqlalchemy.dialects.postgresql.array | COLUMN_OBJECT | 通用字段/噪声 |
| 27 | `mytable_id` | 2 | sqlalchemy.dialects.mysql.base | COLUMN_OBJECT | 文档示例 |
| 28 | `other_id` | 2 | sqlalchemy.dialects.mysql.base | COLUMN_DEF | 文档示例 |
| 29 | `quantity` | 2 | sqlalchemy.sql.selectable | COLUMN_OBJECT | 通用字段/噪声 |
| 30 | `user_email` | 2 | sqlalchemy.dialects.postgresql.base | INSERT_COLUMN | 文档示例 |
| 31 | `amount` | 1 | sqlalchemy.sql.selectable | COLUMN_OBJECT | 通用字段/噪声 |
| 32 | `area` | 1 | sqlalchemy.sql.schema | COLUMN_OBJECT | 通用字段/噪声 |
| 33 | `count` | 1 | sqlalchemy.sql.selectable | COLUMN_OBJECT | 通用字段/噪声 |
| 34 | `date` | 1 | sqlalchemy.sql.selectable | COLUMN_OBJECT | 通用字段/噪声 |
| 35 | `first_name` | 1 | sqlalchemy.sql.dml | INSERT_COLUMN | 文档示例 |
| 36 | `fk_id_del_set_null` | 1 | sqlalchemy.dialects.postgresql.base | COLUMN_OBJECT | 文档示例 |
| 37 | `float_data` | 1 | sqlalchemy.sql.sqltypes | COLUMN_OBJECT | 通用字段/噪声 |
| 38 | `fp_data` | 1 | sqlalchemy.dialects.oracle.base | COLUMN_OBJECT | 通用字段/噪声 |
| 39 | `gid` | 1 | sqlalchemy.dialects.mysql.base | COLUMN_OBJECT | 文档示例 |
| 40 | `group` | 1 | sqlalchemy.dialects.postgresql.ext | COLUMN_OBJECT | 通用字段/噪声 |
| 41 | `identifier` | 1 | sqlalchemy.dialects.oracle.base | COLUMN_OBJECT | 文档示例 |
| 42 | `info` | 1 | sqlalchemy.dialects.mssql.base | COLUMN_OBJECT | 通用字段/噪声 |
| 43 | `last_name` | 1 | sqlalchemy.sql.dml | INSERT_COLUMN | 文档示例 |
| 44 | `left` | 1 | sqlalchemy.sql.selectable | COLUMN_OBJECT | 通用字段/噪声 |
| 45 | `level` | 1 | sqlalchemy.sql.schema | COLUMN_OBJECT | 通用字段/噪声 |
| 46 | `login` | 1 | sqlalchemy.dialects.mssql.base | COLUMN_OBJECT | 文档示例 |
| 47 | `my_data` | 1 | sqlalchemy.dialects.mssql.base | COLUMN_OBJECT | 通用字段/噪声 |
| 48 | `my_n_data` | 1 | sqlalchemy.dialects.mssql.base | COLUMN_OBJECT | 通用字段/噪声 |
| 49 | `myenum` | 1 | sqlalchemy.dialects.mysql.enumerated | COLUMN_OBJECT | 文档示例 |
| 50 | `myset` | 1 | sqlalchemy.dialects.mysql.enumerated | COLUMN_OBJECT | 文档示例 |
| 51 | `other_data` | 1 | sqlalchemy.sql.sqltypes | COLUMN_OBJECT | 通用字段/噪声 |
| 52 | `part` | 1 | sqlalchemy.sql.selectable | COLUMN_OBJECT | 通用字段/噪声 |
| 53 | `period` | 1 | sqlalchemy.dialects.postgresql.ext | COLUMN_OBJECT | 通用字段/噪声 |
| 54 | `product` | 1 | sqlalchemy.sql.selectable | COLUMN_OBJECT | 文档示例 |
| 55 | `product_id` | 1 | sqlalchemy.sql.selectable | COLUMN_OBJECT | 文档示例 |
| 56 | `region` | 1 | sqlalchemy.sql.selectable | COLUMN_OBJECT | 通用字段/噪声 |
| 57 | `remote_id` | 1 | sqlalchemy.sql.schema | COLUMN_OBJECT | 文档示例 |
| 58 | `right` | 1 | sqlalchemy.sql.selectable | COLUMN_OBJECT | 通用字段/噪声 |
| 59 | `rootpage` | 1 | sqlite3.dump | INSERT_COLUMN | SQLite 系统表列 |
| 60 | `side` | 1 | sqlalchemy.sql.schema | COLUMN_OBJECT | 通用字段/噪声 |
| 61 | `some_column` | 1 | sqlalchemy.orm.interfaces | COLUMN_OBJECT | 文档示例 |
| 62 | `some_column_name_1` | 1 | sqlalchemy.dialects.oracle.base | COLUMN_OBJECT | 文档示例 |
| 63 | `some_column_name_2` | 1 | sqlalchemy.dialects.oracle.base | COLUMN_OBJECT | 文档示例 |
| 64 | `some_column_name_3` | 1 | sqlalchemy.dialects.oracle.base | COLUMN_OBJECT | 文档示例 |
| 65 | `some_name` | 1 | sqlalchemy.ext.compiler | COLUMN_OBJECT | 文档示例 |
| 66 | `sql` | 1 | sqlite3.dump | INSERT_COLUMN | SQLite 系统表列 |
| 67 | `sub_part` | 1 | sqlalchemy.sql.selectable | COLUMN_OBJECT | 文档示例 |
| 68 | `tbl_name` | 1 | sqlite3.dump | INSERT_COLUMN | SQLite 系统表列 |
| 69 | `textdata` | 1 | sqlalchemy.dialects.mysql.base | COLUMN_OBJECT | 通用字段/噪声 |
| 70 | `tid` | 1 | sqlalchemy.dialects.postgresql.base | COLUMN_OBJECT | 文档示例 |
| 71 | `timestamp` | 1 | sqlalchemy.ext.compiler | COLUMN_OBJECT | 文档示例 |
| 72 | `type` | 1 | sqlite3.dump | INSERT_COLUMN | SQLite 系统表列 |
| 73 | `uid` | 1 | sqlalchemy.sql.ddl | COLUMN_OBJECT | 文档示例 |
| 74 | `uuid_data` | 1 | sqlalchemy.sql.sqltypes | COLUMN_OBJECT | 文档示例 |
| 75 | `xmin` | 1 | sqlalchemy.sql.ddl | COLUMN_OBJECT | 文档示例 |