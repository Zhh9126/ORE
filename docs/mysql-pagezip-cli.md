# 压缩聚簇记录只读提取

    aidbm mysql-recover recover copy.ibd PAGEZIP=1 PAGESIZE=8192 INDEX_ID=1234 SPACE_ID=7 'COLS=id:int4!,name:varchar(20)' PK=1 BLOB=1

请使用完整、离线且不会变化的单表空间副本。替换示例中的物理压缩页大小、聚簇索引号、空间号和物理列布局。要求显式非空主键在前，长度按字节。当前不支持隐藏主键、即时增删列或未知版本。逻辑页大小 16 KiB。需系统 zlib 支持 Z_BLOCK。

标准输出为逐行 JSON，末行为候选和错误计数。RECOVER_DELETED=1 纳入删除标记行。BLOB=1 尝试读取外置字段。出现页错配、残页或列解码失败时保留错误并继续。无候选或含错误返回非零。仅扫描指定索引的可识别叶页，跳过的页不表示完好。物理页 SHA-256 不代替数据库校验和。不会验证行可见性、列类型真值或整表完整性。不要直接回灌。输出含敏感原始数据。仅合成测试。

可选 START_PAGE=100 STOP_PAGE=200 扫描物理页 [100,200)，末端不包含。页面编号从零开始。仅对同一未变更的离线副本使用 next_page 继续扫描，最后一段为 null。failed_ranges 使用同样的半开区间，可逐段重试。重试可能重新输出该页成功行。scanned 含截断尾页，matched 是按索引筛选的叶页数，skipped_deleted 为过滤的删除记录数。无匹配叶页与无候选行分别报告。

可选 LEAF_MANIFEST=leaves.json 仅扫描可信清单列出的页。使用独立、同一快照的物理页摘要和目录记录数（包括删除标记行，不含空闲槽）。示例格式如下。

    {"index_id":1234,"space_id":7,"page_size":8192,"pages":[{"page":42,"records":5,"sha256":"替换为64位小写十六进制摘要"}]}

页范围与清单取交集。verified_pages 仅表示页身份、摘要、重建和目录数量核对通过，仍需检查逐行错误。清单缺项无法自动发现。CHARSET 支持 utf-8（默认）、utf8mb4、gbk、gb18030、latin1、ascii 和 binary（十六进制）。文本列宽按物理字节上限填写，非法编码和超宽行保留 raw_hex 并标记失败。
