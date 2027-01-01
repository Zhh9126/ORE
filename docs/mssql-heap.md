# SQL Server 普通数据页只读提取

在 oracle_block_fix 目录中，使用同一时点的离线副本和已知物理列布局。示例读取文件号 3 的第 132 和 133 页（从零编号）。

    python -m mssql_heap copy.ndf 132 133 --file-id 3 --layout i32,nvarchar,var,raw:2,var

仅供取证。调用方须确认目标页属于指定表，文件扩展名不作为证据。按物理列序输入，包含已删除列占位。i32 和 i64 是小端有符号整数，raw:N 是定长 N 字节，var 输出变长字节的十六进制，nvarchar 严格按 UTF-16LE 解码，失败保留原始十六进制。NULL 与空串分开。每页一行 JSON，rows 保存物理位置和原始记录，rejected 保存槽号与拒绝原因。任意页或槽失败退出码为 1，其他页继续。原始字节可能包含敏感数据。

适用范围限 8192 字节、页头版本 1、类型 1、未压缩普通行记录，状态字节 10/30（十六进制）和 00。使用前排除压缩、加密、稀疏列、位打包、版本记录、转发行、幽灵行、LOB 和行溢出。错误布局和损坏的内容可能通过结构检查。页 SHA-256 仅标记输入，未验证 SQL Server 原生页校验和、对象归属或事务可见性。禁止据此直接回灌。

| 数据源 | 版本与操作系统 | 验证情况 |
| --- | --- | --- |
| 合成 8 KiB 小端页 | Python 离线测试 | 行解析、局部损坏、CLI |
| 真实 MDF/NDF、跨版本或跨系统 | 全部未验证 | 不提供直接文件复用 |

    python -m unittest discover -s tests -p test_mssql_heap.py

变长列布局参考 [Paul Randal 的记录示例](https://www.sqlskills.com/blogs/paul/search-engine-qa-27-how-does-the-storage-engine-find-variable-length-columns/)。

## IAM allocation ownership (DBCC evidence mode)

The optional `iam_reports` manifest lets the multi-file recovery path verify that every requested MDF/NDF data page is allocated to exactly one declared allocation unit. Supply one entry per allocation unit with its `allocation_unit_id`, `object_id`, `index_id`, and ordered `reports` array containing decoded `DBCC PAGE(database, file, page, 3)` text for each IAM page in the chain.

The parser checks IAM page type 10, page-header object/index identity, sequence and reciprocal chain links, the eight mixed-extent single-page slots, closed extent ranges, extent alignment, and duplicate ownership. `m_nextPage` / `m_prevPage` must terminate at `(0:0)` and sequence numbers must be contiguous. Open-ended allocation ranges are rejected because the file extent boundary is not independently known.

This is a **DBCC-decoded evidence path**, not a raw IAM binary decoder. It does not yet discover IAM roots from MDF/NDF system catalogs, read IAM chains directly from damaged files, or validate IAM page checksums. Do not treat a successful map as real MDF/NDF recovery acceptance. Without `iam_reports`, the existing explicit page manifest behavior is unchanged.


### 实验性原始 IAM 扫描

在多文件恢复清单顶层指定整数 raw_iam_unit（目标 allocation_unit_id），与 iam_reports 互斥。
按 files 中的 file_id 和 source 实际偏移扫描，自动寻找唯一链头并检查双向链接。
仅尝试 8192 字节、类型 10 的双槽布局。从槽表读取头记录 H 和位图记录 B，
校验两条记录互不重叠，长度分别为 94 和 7992 字节，末端与 m_freeData 一致。
假定 start_pg 位于 H+40，混合页数组位于 H+46，位图位于 B+4。仅有构造页测试，
尚未以实库验证偏移和不同版本的编码。未验证 IAM 校验和，位图只作为候选归属过滤。
保留 pages 逐页摘要和独立 JSONL 行基准，不能从位图直接推断所有页面都有有效行。
输出 raw_iam_chain 按链接顺序列出文件号和页号。损坏链、重复区间和文件越界均拒绝。

如有可信损坏前页摘要，可在 files 各文件项增加 iam_sha256，键为 IAM 页号十进制字符串，
值为小写 SHA-256。扫描到指定单元的受损 IAM 页后，从相邻页双向引用、原链接与链端
空指针生成最多 64 个组合。仅在完整页摘要唯一匹配时于内存恢复链接，再校验全链。
不覆盖原文件。报告 iam_link_repairs 与 iam_slot_layouts。缺失整页、位图受损、
与目标单元不符或两侧均无足够链接证据时拒绝。不同槽位置测试不等于跨版本验收。
