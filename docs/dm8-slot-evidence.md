# DM8 坏页行取证

在已有 dmrecover 入口调用，输入离线副本、已知物理列布局和字符集。示例参数需按实际文件调整。

    aidbm dmrecover MAIN.DBF COLS=id:int4,name:varchar LAYOUT=real CHARSET=gbk --salvage --page-size 8192

只输出 JSON 到标准输出。避免将敏感行内容写入公共日志。不支持本模式直接 SQL 导出或 AUTO 归属。省略页大小时仍执行原有探测。Python 调用 dmrec.carve.scan_file(path, cols, layout="real", salvage=True, page_size=8192)。

行区末端越过目录或落入页头时，仅尝试普通数据页，并要求两个相邻、唯一且不重叠的槽对应连续记录。孤立行无法通过此规则。槽数量或页头严重损坏时可能整页跳过。16K/32K 扫描采用保护尾布局。damaged_pages 记录可解析数据页中检测到的问题，trailing_bytes 标识文件尾未解析字节。每条候选含 file_offset、length、slot 和 source。同值记录按物理位置保留。live、deleted 仅是候选分类，不能证明事务可见性、完整性或表归属。

合成小端页测试覆盖 4K/8K/16K/32K。尚无真实损坏 DM8 文件、具体小版本、跨系统或跨版本复用验证。请用独立证据核对，勿直接回灌。
