# Oracle 普通堆表坏块只读挖掘

在 oracle_block_fix 下对离线副本运行。块号为文件内从零开始的物理块号。以下示例指定 8K 小端块、两个物理存储列和可选类型预览。

    python -m core.heap_mine copy.dbf 132 133 --size 8192 --columns 2 --types 2,1

行目录破坏时，确认数据区起始偏移后可加 --scan-from 4096（示例值，单位为块内字节）。仅在已知普通堆表块上使用。启发扫描按地址贪心匹配，要求连续两条候选或紧邻后方已解析的目录行，可能漏报或误报。--deleted 包含带删除标记的残留行。大端使用 --order big。

每块一行 JSON。sha256 标识输入块，rdba_hint 和 object_hint 可能已损坏。checksum_ok 为 null 表示未校验。raw 为十六进制列数组，null 为显式空值，unknown_columns 为未能读取的尾列数量。preview 仅供参考。source 为 directory 或 heuristic。读取失败会继续下一块并以状态 1 退出。状态 0 不保证找到了行。保护输出中的敏感数据。

仅处理 0x2c/0x3c、实际存储列数完全匹配的单片行。尾部省略 NULL 时可能需要另选列数。不能确认事务可见性或表归属，不支持加密、压缩、链行或外置 LOB 重组。所有结果均需与独立证据核对，不应直接回灌。

    python -m unittest discover -s tests -p test_heap_mine.py
