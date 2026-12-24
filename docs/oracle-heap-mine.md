# Oracle 普通堆表坏块只读挖掘

在 oracle_block_fix 下对离线副本运行。块号为文件内从零开始的物理块号。以下示例指定 8K 小端块、两个物理存储列和可选类型预览。

    python -m core.heap_mine copy.dbf 132 133 --size 8192 --columns 2 --types 2,1

行目录破坏时，确认数据区起始偏移后可加 --scan-from 4096（示例值，单位为块内字节）。仅在已知普通堆表块上使用。启发扫描按地址贪心匹配，要求连续两条候选或紧邻后方已解析的目录行，可能漏报或误报。--deleted 包含带删除标记的残留行。大端使用 --order big。

每块一行 JSON。sha256 标识输入块，rdba_hint 和 object_hint 可能已损坏。checksum_ok 为 null 表示未校验。raw 为十六进制列数组，null 为显式空值，unknown_columns 为未能读取的尾列数量。preview 仅供参考。source 为 directory 或 heuristic。读取失败会继续下一块并以状态 1 退出。状态 0 不保证找到了行。保护输出中的敏感数据。

默认仅处理 0x2c/0x3c、实际存储列数完全匹配的单片行。尾部省略 NULL 时可能需要另选列数。不能确认事务可见性或表归属，不支持加密、压缩。链行见下文。外置 LOB 取证见下文。所有结果均需与独立证据核对，不应直接回灌。

    python -m unittest discover -s tests -p test_heap_mine.py

## 外置 LOB 片段

在上述命令加 --lob，可对同一离线文件内的 Oracle 11g BASICFILE 20 字节定位器进行只读取证。首次遇到定位器时全文件扫描一次，缓存索引块和数据块位置。输出可能包含敏感原文。lobs 的键是从 1 开始的列号。保留原始定位器，CLOB 按原始字节提取，避免跨缺口解码。

indexed 表示通过索引定位全部片段，partial 表示有缺口，unresolved 表示缺少可用的唯一索引。每片给出逻辑字节偏移、长度、RDBA，可读片另含物理块号、hex 和 SHA-256。gap 不补零，不跨缺口拼接。lob_scan_issues 列出扫描中读不到或索引校验失败的块。未启用校验和时 checksum_checked 为 false。仅处理地址列表在定位 ID 前以零终止的短索引，不处理多级索引。跨文件和 SecureFile 限制见下文。基于字节模式的关联可能误判，不能证明事务可见性或数据完整性。

## 链行取证

    python -m core.heap_mine copy.dbf 132 --columns 300 --chains

指定起始物理块与预计存储列数（1–1000）。只读跟踪 smallfile 普通堆表的目录行，最多 64 片。可配合 --types、--lob 使用。源块地址须与文件偏移吻合，目标须有与指针一致的相对文件号、与源块一致的对象号、匹配的 RDBA 与唯一行槽。支持 0x28/0x29 头片以及带 0x20 零列迁移桩的行。迁移目标必须有指向原块和行槽的 HRID，可继续跟踪后续 NRID。已删除链、压缩、缺目录链不支持。

chain 逐片保留块地址、行槽、块内范围、块摘要和校验结果。chain_status 为 assembled 仅表示片段结构及列数吻合。损坏块仍可能返回候选，必须检查每片校验和并独立核对内容。断链时 raw 仅保留完整前缀，未结束的列单独保存在 partial_column_hex。unknown_columns 包括未结束的列。退出码不能用于判断链完整性。

跨文件时增加 --chain-file 3=other.dbf，可重复指定不同的相对文件号。仅使用经独立核实来自同一数据库、表空间及相同快照的 smallfile 副本，块大小和字节序须一致。工具不验证 DBID 或快照一致性。未映射的文件会停止跟踪并保留可读前缀。chain 中的 file_id 和 block_no 可用于复核。跨文件路径仅有合成测试。

## 跨文件 LOB 和 SecureFile 取证

    python -m core.heap_mine copy.dbf 132 --columns 3 --chains --lob --chain-file 3=lob.dbf

--lob 可独立使用 --chain-file。对 BASICFILE 同时搜索映射文件中的短索引和片段，按地址、LOB ID 和序号匹配。mapped_lob_issues 列出映射文件的扫描问题。使用者须先确认各文件身份及快照。请检查缺片和冲突，勿直接回灌。

仅识别 v1 SecureFile BLOB 的特定短 INODE 布局。inline_candidate 是按长度提取的候选字节，不能证明内容正确。行外 INODE 保留原始字节，--lob 同时查找 8K、单 ITL、短 ROWID 数据块。按 10 字节 LOB ID 在源文件及 --chain-file 映射中筛选，重读时复核块摘要、物理块号、内部地址和已启用的校验和。高水位限制提取范围。physical_candidates 表示独立物理候选，ordered=false。未校验事务版本，可能包含历史片段。不会按块号拼接或写回。

stored_hex 是物理字节。独立 zlib 流通过结尾检查且没有多余字节时才提供 inflated_hex，不能证明逻辑 LOB 正确。每个定位器最多列出 256 块，解压结果合计最多 4 MiB。缺少关联块时保留 unresolved。无独立映射时不重组。尚未实现原生索引自动解析或加密数据解码。仅有合成测试。
参考 [Oracle SecureFiles Internals，第 38–40 页](https://www.nocoug.org/download/2014-11/NoCOUG-2014_11_LOB_Internals.pdf)。

## 使用外部索引重组

在 --lob 后加 --secure-map map.json。只用于已核验同一快照的 8K smallfile 副本和受信任的外部映射。键是定位器原始字节的 SHA-256，取自第一次扫描的 locator_sha256。下列示例中的摘要和地址须替换成独立证据中的值。不要用待恢复结果反推预期摘要。

    {"定位器摘要":{"length":6,"sha256":"整份逻辑摘要","root":"r","nodes":{
      "r":{"children":["group"]},"group":{"children":["a","a"]},
      "a":{"codec":"zlib","blocks":[{"rdba":8388610,"block_sha256":"整块摘要"}],"sha256":"解压后片段摘要"}
    }}}

按 children 的顺序展开多级引用。重复节点只读取一次，按每次引用的位置输出。blocks 按映射顺序串接各块高水位以内的载荷，支持 raw 或单个完整 zlib 流。去重共享块允许来自另一 LOB，必须验证块、逻辑片段及整份摘要。单份最多 16 MiB，深度最多 32，访问节点最多 4096，单叶最多 256 块。mapped_verified 表示与所给映射一致，不能证明映射的数据库来源。失败时不输出部分逻辑结果。

## 批量筛选和副本重试

    python -m core.heap_mine primary.dbf 10:50 71 --columns 2 --block-hashes trusted.json --mirror copy.dbf --summary
    python -m core.heap_mine primary.dbf --retry prior.jsonl --columns 2 --object-id 77 --slot 0 --summary

区间含起点不含终点，重复块只读取一次。可信 JSON 以十进制物理块号为键，值为独立来源的整块 SHA-256。副本按参数顺序选择，0 为主文件，1 为首个副本。副本模式仅限单块挖掘，不混用跨块链或 LOB。--object-id 依据目录和数据对象号筛选，--slot 可重复。--retry 从同一源副本的旧报告提取 error 或 incomplete 块号，不继承其他选项。请使用独立输出文件。incomplete 表示需要复核，不表示已确认数据丢失。退出码 0 也应检查汇总。

--strict 在有不完整候选时退出 2，读取错误仍优先退出 1。默认保持原退出码。review_reasons 标注块及链片的校验失败与启发式候选。--retry 同时检查旧报告中的原始校验标记，即使旧版误报 incomplete=false。未启用校验和不等同于已验证。

## LOB 复核

--lob --summary 按定位器出现次数统计 lob_status，lob_gaps 统计带 gap 的片段。BASICFILE 的 sha256 对索引顺序下去除填充的完整候选字节计算，不代表块校验通过。重读变化标记 changed_block，空索引与已有片段冲突标记 empty_index_with_chunks。--strict 和 --retry 同时检查扫描异常、片段缺口、块尾与未解析状态。扫描异常涉及整个文件，可能使多行进入复核。
