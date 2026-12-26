# 分区感知的统一文件恢复流程

本次实现用户提出的十项 P0 功能，主 CLI 和 Web 调用 disk_recovery.workflow 中的同一流程。适用输入为常规磁盘或分区镜像文件。

| 功能 | 代码实现 | 当前边界 |
| --- | --- | --- |
| GPT 自动识别与 CRC | 校验主/备 GPT 头、分区数组 CRC、范围及副本一致性 | 副本不一致或损坏时拒绝自动恢复，不重建损坏 GPT |
| MBR/EBR | 主分区、扩展分区相对寻址、逻辑分区链与循环检测 | 非标准扩展布局明确拒绝 |
| 512/4096 扇区 | 自动尝试并按文件系统证据区分，支持显式 SECTOR | 不能消除歧义时需要指定扇区 |
| 文件系统识别 | NTFS、ext2/3/4、XFS 签名分流并交给对应引擎验证 | 无有效签名时不猜测格式 |
| NTFS 备份引导 | BACKUP_BOOT=1 时从分区末尾校验几何并只读回退 | 不修改源引导扇区，不证明备份新鲜度 |
| 筛选与选择导出 | NAME 通配、DB_ONLY 扩展名、候选 IDS，写出前筛选 | 数据库类型筛选依赖已知原文件名；PG 数字关系文件与未知名称需人工按 ID 选择 |
| SHA-256 | 源读取内容摘要与导出后独立重读比较，支持报告复验 | 验证本次导出一致性，历史内容与数据库一致性另行验收 |
| 主 CLI/Web | disk-recover 命令，Web 四个面板、候选勾选和任务提交 | 完整生产服务与浏览器联调尚未执行 |
| 状态与取消 | 进度、协作取消、error/partial/cancelled，已完成文件保留 | 无跨进程持久续跑；NTFS 块读取和 Linux 引擎 I/O 边界响应取消 |
| 结果和风险报告 | 每任务独立目录与原子 JSON 报告，失败和取消也保留报告 | 不提供原数据从未覆盖的保证 |

## 主 CLI

```sh
aidbm disk-recover partitions disk.img
aidbm disk-recover preview disk.img PARTITION=1 DB_ONLY=1
aidbm disk-recover recover disk.img PARTITION=1 IDS=ntfs:2,ntfs:9 OUT=/recovery
aidbm disk-recover verify /recovery/disk_TASK/recovery-report.json
```

NAME 支持通配符。DB_ONLY、ALL、BACKUP_BOOT、MFT_MIRROR 用 1 启用。MAX_RECORDS 可限定 NTFS 扫描前缀，报告会记录范围限制。空结果不代表任何文件恢复成功。多分区镜像需要明确选择分区 ID。

## Web

文件恢复导航中新增分区识别、候选预览、选择导出、报告复验面板。预览中可勾选候选，再转入恢复面板。长任务通过现有 /api/job/submit 提交 disk.recover，任务中心显示进度、取消按钮、结果和报告。接口沿用现有 HTTP 会话和授权检查。

只读接口为 /api/disk/partitions、/api/disk/preview 和 /api/disk/verify。预览可能耗时。取消请求在可协作读取边界生效。异常和部分成功任务以错误状态展示，详细结果与报告仍可查看。

## 引擎范围

NTFS 复用卷引导、MFT 映射、resident/nonresident 恢复，不支持压缩、加密、跨记录属性列表和完整目录重建。XFS 支持已有 extent/B-tree 和日志候选路径，候选历史时序仍有取证限制。统一 ext4 流程当前筛选完好但失去目录引用的 inode；截断 inode 的完整 journal 恢复仍通过原独立入口使用。文件系统特征不支持时明确报错，不将错误内容标记为成功。

导出文件使用生成名称、独立任务目录和禁止覆盖写入。报告中的原名只作为元数据。源大小及 mtime 在任务前后比较，这不替代不可变镜像或完整源摘要。

## 验证记录

49 项针对性检查通过，涵盖新分区/流程测试及已有 NTFS/ext4/XFS/JBD2 回归。包括 512/4096 GPT 和 MBR、GPT 两级 CRC、EBR 循环、三类文件系统识别、备份 VBR、NTFS/Linux 选择导出、摘要复验与篡改、取消保留成果、异常/部分成功报告、主 CLI 注册/处理器和 Web 工作器状态。CLI/Web 测试隔离了无关数据库客户端和完整 HTTP 启动依赖。

Python 编译和页面 JavaScript 语法检查通过。真实 GPT/MBR/NTFS 事故镜像、完整 CLI 程序启动、Web HTTP/浏览器联调、全套测试与离线构建尚未执行。不将合并等同于完成交付验收。

格式依据

- https://uefi.org/specs/UEFI/2.9_A/05_GUID_Partition_Table_Format.html
- https://learn.microsoft.com/en-us/windows/win32/devnotes/attribute-record-header
- Linux NTFS3 与 ext4/XFS 既有格式定义及本仓库引擎
