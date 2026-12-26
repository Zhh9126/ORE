# Linux 误删数据恢复（ext4 文件系统层）

> 范围：Oracle / MySQL 数据文件被 `rm -rf`、误格式化等**文件系统层**事故。
> 定位：与数据库层恢复（binlog 闪回、字典重建、InnoDB 雕刻）互补，位于其**下一层**。
> 状态：已交付，CLI + Web 均已接入，全部结论来自真实内核删除实测。

---

## 1. 背景与问题

数据库层的恢复手段（闪回、unload、字典重建）都以"文件还在"为前提。一旦有人执行了
`rm -rf /u01/oradata`，文件本身消失，必须先从文件系统层把文件捞回来。

实测环境：CentOS 7.9 / kernel 3.10.0-1160.53.1 / e2fsprogs 1.42.9（mke2fs）。

### 1.1 ext4 删除时究竟发生了什么

| 阶段 | 磁盘上的事实 |
|---|---|
| `rm` 执行 | 目录项移除，`i_links_count → 0`，`i_dtime` 置位 |
| 内核 evict inode | `i_size → 0`、`i_block`（块映射）**清零**，数据块仅标记为空闲 |
| 之后 | 字节仍在盘上，直到被新数据覆盖 |

关键点：**元数据被主动破坏，数据块被动保留**。这就是为什么：

```
$ debugfs -R "lsdel" /evidence/sdb1.img
 Inode  Owner  Mode    Size      Blocks   Time deleted
0 deleted inodes found.          ← ext4 (extents+journal) 下 lsdel 已失效
```

`debugfs lsdel` 在任何实测场景下恒为 0，因此"按 inode 找回来"这条路在第一阶段之后就断了。

---

## 2. 恢复路径与实测覆盖矩阵

用 8 个**真实文件**（png / pdf / zip / tar / gzip / bz2 / sqlite / Oracle 数据文件）
在真实 ext4 镜像上实测，结果（数字 = 按 md5 校验恢复成功的文件数 / 8）：

| 场景 | inode 扫描 | journal 扫描 | 内容雕刻 | 雕刻(含占用块) | 数据块是否还在盘上 |
|---|---|---|---|---|---|
| S1 `unlink` 时持有 fd | **8/8** | 8/8（实际走 `main` 分支） | 0/8 | **8/8** | 8/8 |
| S2 普通 `rm`，挂载中快照 | 0/8 | **8/8**（journal 载荷雕刻） | **8/8** | 8/8 | 8/8 |
| S3 普通 `rm` + `umount` | 0/8 | **8/8**（journal 载荷雕刻） | **8/8** | 8/8 | 8/8 |
| S4 创建后立即删（未 fsync） | 0/8 | 0/8 | 0/8 | 0/8 | 1/8 |
| S5 普通 `rm`，4K 块文件系统 | 0/8 | **8/8**（journal 载荷雕刻） | **8/8** | 8/8 | 8/8 |

结论：

1. **S1（fd 仍被持有）**是唯一 inode 扫描可用的场景。此时块位图仍标记为"已占用"，
   故默认雕刻（只扫空闲块）为 0，用 `ALL=1` 可覆盖。
2. **S2 / S3 / S5（真实误删的常态）**inode 扫描为 0，但 journal 扫描与内容雕刻均 **8/8**。
   journal 扫描内部先做 inode 扫描（S2/S3 下为空），再从 **JBD2 日志载荷**里雕刻出删除前的
   inode 副本重建文件（`source == "carve"`）；两路互补，缺口已填平。
3. **S4 数据从未落盘**，任何方法都无法恢复（属预期内，不是缺陷）。

> 复现方式：root + loop 设备手工复现（原临时脚本已随开发目录清理移除）。

---

## 3. 内容雕刻引擎设计

模块：`linux_recovery/carve.py`（纯标准库，对源只读）。

### 3.1 三条准确性支柱

**① 块位图引导**
读取 ext4 真实块位图，只搜索**空闲块**。收益：活文件不会误报；free/used 跳变即文件边界；
扫描量大幅下降。这是与通用雕刻工具（如 photorec）最大的差异。

**② 结构性定长（不猜长度）**

| 优先级 | 策略 | 适用 |
|---|---|---|
| 1 | 格式自带长度 | sqlite 页数、ZIP EOCD、7z next-header、Oracle `kccfhfsz*bsz`、ELF 节/段表 |
| 2 | 流式解码到 EOF | gzip、bz2（**其 EOS 魔数是位打包的，字节级 footer 搜索必然失败**） |
| 3 | footer / 空闲块游程 | 兜底 |

**③ 校验 + 置信度**
每个候选经格式校验，输出 0..1 置信度与 `end_source`（`header` / `footer` / `run`），
调用方可按 `MINCONF` 过滤。

### 3.2 支持的类型（17 种签名 / 14 类）

`oracle`(2K/4K/8K/16K/32K 各一条)、`png`、`jpeg`、`gif`、`pdf`、`zip`、`gzip`、`bz2`、
`xz`、`7z`、`tar`、`sqlite`、`elf`。

Oracle 数据文件的处理经过真实文件校准（11.2.0.4，8K，`dbnx=ORCL11G`）：

```
offset 0     : 00 a2 00 00 00 00 c0 ff   ← block 0（哑 OS 块）
offset 8192  : 0b a2 00 00 01 00 00 01   ← block 1 = kcvfh（type=0x0B, frmt=0xA2, rdba 块号=1）
fsz(44)=640  bsz(48)=8192  →  640*8192 = 5242880，+block0 = 5251072 = 文件实际大小
```

因此雕刻时会自动**回退一个块**把 OS 块包含进来，否则恢复出的文件整体错位一个块。

### 3.3 两个易踩的坑（由真实测试暴露）

- **ZIP**：`PK\x05\x06` 之后还有固定 22 字节的 EOCD，早期实现少算 18 字节。
- **tar**：`ustar` 位于文件内偏移 **257**，必须回退，否则从文件中间开始切。

### 3.4 嵌套抑制

归档内部成员带有同样的魔数（第二个 `PK\x03\x04`、第二个 `ustar`），会产生截断的重复
文件。雕刻结果按"包含关系"抑制：被更高置信度候选完全包含的候选直接丢弃。

### 3.5 碎片化文件的多段重组

真实误删的文件常常是**碎片化**的：块位图里它占用的是一串不连续的空闲块。只恢复首个连续段
会得到一个截断的文件，因此引擎支持**按块自身标识符重组**：

| 概念 | 说明 |
|---|---|
| `block_size_of(head)` | 从块头推断格式块大小（Oracle 由 `frmt` 映射，见 `FRMT_BLOCK_SIZE`） |
| `block_head(head)` | 判断"这是不是本格式的块头"（Oracle 要求 `spare == 0`） |
| `block_id(head)` | 块**自身携带的编号**（Oracle 为小端 `rdba` 低 22 位），用于乱序定位 |

重组流程（`_resolve_blocks`）：锚定第一个带编号的块 → 逐块顺序匹配 → 遇到缺口时按 `block_id`
在全局空闲块中查找 → 全零块（无编号）仅在其后紧跟一个**编号连续**的块时才被接受 → 最后只
输出**连续前缀**。这样即使物理上乱序，也能按逻辑顺序拼回文件。

两条从真实测试中暴露、已修正的规则：

- **全零块不能无条件接受**：extent 边界之外的空闲块全为零，若直接吞并会让重组"走过头"，
  把后续无关数据当成文件尾。必须由下一个带编号的块证明该零块确实属于本文件。
- **格式块必须完整落在空闲空间内**：当格式块大小 > 文件系统块大小（如 8K Oracle 块落在
  1K ext4 块上），一个 extent 边界会把单个格式块**劈成两半**，边界之后字节属于别的 extent。
  空闲引导模式下因此要求每个格式块覆盖的 fs 块全部空闲，否则丢弃。

结果字典新增字段，供 CLI / Web 报告展示：

| 字段 | 含义 |
|---|---|
| `segments` | 重组用到的段数（1 = 连续） |
| `fragmented` | `segments > 1` |
| `runs` | 各段 `[offset, length]`，便于人工核对 |
| `expected_size` | 格式声明的目标长度 |
| `complete` | 实际长度是否达到 `expected_size`（未达到即部分恢复） |

CLI 报告新增 `SEGS` / `FRAG` 两列，并对不完整候选追加 `[partial]` 标记；Web 的
`/api/linux/carve` 返回 `fragmented` 计数，结果面板同样渲染这两列。

---

## 4. 使用

### 4.1 CLI

```bash
# 止血
python oracle_block_fix.py linux-recover ro /data
python oracle_block_fix.py linux-recover image /dev/sdb1 OUT=/evidence/sdb1.img

# 恢复
python oracle_block_fix.py linux-recover lsof NAME=ibdata1 OUT=/evidence/lsof
python oracle_block_fix.py linux-recover scan  /evidence/sdb1.img OUT=/evidence/scan
python oracle_block_fix.py linux-recover carve /evidence/sdb1.img OUT=/evidence/carve
python oracle_block_fix.py linux-recover carve /evidence/sdb1.img OUT=/evidence/carve \
       TYPES=dbf,zip MINCONF=0.8 ALL=1 REPORT=/evidence/report.txt
python oracle_block_fix.py linux-recover types
```

退出码沿用全局约定：`0` 成功 / `1` IO 错误 / `2` 参数错误。

### 4.2 Web

新增 **Linux 误删** 面板（`/` 顶部标签），后端端点：

| 端点 | 作用 |
|---|---|
| `/api/linux/ro` | 只读止血 |
| `/api/linux/image` | 做镜像 |
| `/api/linux/carve` | 内容雕刻 |
| `/api/linux/scan` | inode 扫描 |
| `/api/linux/lsof` | 列出/恢复仍被打开的已删文件 |
| `/api/linux/types` | 类型列表（供 UI 使用） |

### 4.3 作为库使用

```python
from linux_recovery.carve import carve_source          # 自动判定是否 ext4
res = carve_source("/evidence/sdb1.img", "/evidence/out")
for r in res:
    print(r["type"], r["size"], r["confidence"], r["output"])
```

`carve_source()` 是 CLI / Web 共用的入口：是 ext4 就用块位图引导，不是（裸设备、未知
文件系统的 dd 镜像）就退化为纯内容雕刻 —— 保证在其他环境也能直接跑。

---

## 5. 测试

| 文件 | 用例数 | 需要 root | 覆盖 |
|---|---|---|---|
| `tests/test_linux_carve.py` | 17 | 部分 | 真实 ext4 + 真实编码器产出的文件，rm 后按 md5 逐字节校验；活文件不被雕刻；各格式定长；**碎片化多段重组（合成布局 + 真实 `filefrag` 验证）** |
| `tests/test_linux_cli.py` | 23 | 部分 | CLI 解析/分发/各模式/错误码/报告文件；Web API 各端点；非 ext4 回退路径；真实镜像端到端；**报告 `SEGS`/`FRAG` 列与 `fragmented` 计数** |
| `tests/test_linux_recovery.py` | 10 | 部分 | 既有 inode / journal / lsof / safety；**真实 `rm`（不持 fd）的 journal 恢复**；**journal 假绿缺口的 `expectedFailure` 钉住** |

三个不需要 root 的维度已刻意在普通文件上验证，保证在没有 loop 设备的环境也能回归。

全量回归：`python -m unittest discover -s tests -t .`

---

## 6. 交付清单

| 文件 | 说明 |
|---|---|
| `linux_recovery/carve.py` | 雕刻引擎（含碎片化块级重组 `_resolve_blocks`） |
| `linux_recovery/ext4_undelete.py` | 新增 `carve()` 方法；journal 扫描的载荷雕刻回退 |
| `linux_recovery/__init__.py` | 导出 `ContentCarver` / `carve_source` / `SIGNATURES` |
| `cli/commands.py`、`cli/handlers.py` | `linux-recover` 命令组（scan/carve/lsof/image/ro/types）；报告含 `SEGS`/`FRAG`/`[partial]` |
| `web/api.py`、`web/static_index.py` | 6 个端点 + 一个 UI 面板；carve 返回 `fragmented` 计数并渲染碎片列 |
| `tests/test_linux_carve.py`、`tests/test_linux_cli.py`、`tests/test_linux_recovery.py` | 50 个用例 |
| `tests/fixtures/oracle8k.dbf` | 真实 Oracle 数据文件裁剪夹具（72 KB） |

---

## 7. 已知局限与后续

1. **碎片化重组已落地，但仍有边界**：块级多段拼接已实现（见 3.5），覆盖**块自带标识符**的
   格式（Oracle `rdba`、InnoDB page number）。剩余限制：① 尚无
   `block_size_of/block_head/block_id` 三元组的流式格式（png / zip / gzip 等）仍只恢复首个
   连续段；② 当格式块大小 > 文件系统块大小时，被 extent 边界劈开的块无法逐字节信任（已按
   "整块必须落在空闲空间"丢弃，宁可少恢复也不产出错数据）。
2. **文件名丢失**：目录项已删，ext4 下 `lsdel` 不可用；可考虑从 journal 里的旧目录块中
   捞文件名。
3. **journal 假绿已消除，真实缺口转为红灯**：
   - 原 `test_scan_journal_kernel_rm` 走的是 `main` 分支，用例内已断言 `source == "main"`
     明示这一点（不再冒充 journal）；新增 `test_scan_journal_after_real_rm` 用"普通 `rm` +
     `umount`"场景证明 journal 路径确实在工作（`find_unlinked_inodes()` 为空，只能来自
     journal）。
   - **仍未修复**：描述符标签解码路径（`source == "journal"`）。`_parse_journal` 的 JBD2
     tag 大小判定 / 描述符解码在真实镜像上不可靠，inode 表块从未被正确映射，该路径当前恒为空；
     已用 `test_scan_journal_tag_decoded_path`（`@unittest.expectedFailure`）钉住，恢复实际由
     **journal 载荷雕刻**（`source == "carve"`）兜底。
4. **S4 类场景**（未落盘即删）无解，属物理限制。
