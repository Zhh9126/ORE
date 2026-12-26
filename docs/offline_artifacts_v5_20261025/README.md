# aidbm v2.2.0 离线交付（2026-10-25）

## 产物

| 文件 | 说明 |
|---|---|
| `aidbm` | Linux 单文件可执行（CLI + Web，零运行时依赖），70,740,808 字节 |
| `aidbm.md5` | md5 校验和 |

`aidbm` md5: `0645e4b4ae2f9a5c0aeab24d04cec027`（build18 v2.2.1，2026-10-25 22:4x）

## 部署

```bash
md5sum -c aidbm.md5          # 校验
scp aidbm user@host:/usr/local/bin/ && chmod +x /usr/local/bin/aidbm
aidbm --version              # aidbm v2.2.0
aidbm machineid              # 机器码（授权用）
aidbm web                    # Web 控制台，默认 0.0.0.0:8080
```

## 本版要点（v2.2 / v2.2b / v2.2c / v2.2d）

- **438 项自动化测试全绿**，含真实实例 e2e（无 mock，真值逐行比对）：
  - Oracle 11g：在线（flashback undo 回放）+ 离线（热备 .dbf → OBJ 卸载 + 死元组找回，GBK）
  - MySQL 8.0：在线（binlog undo/forward 闭环）+ 离线（SDI 卸载 / 删行抢救 / .ibd 雕刻全链）
  - PostgreSQL 16：离线（initdb 自动起实例 → decode_file / pgcarve == 真值）
  - 达梦 DM8（137 实例）：离线真值全链（17 live 逐行 == 真值 + 3 deleted 匹配）
  - 金仓 KES V9（137 实例）：SM4 整库 TDE——物理恢复不可行，已实现检测与明确拒绝提示
- 文件系统层：ext4 备份超级块/GDT 回退、journal 原文件名重建、InnoDB 页号重装、
  校验和损坏页抢救、scandev 文件头恢复、部分重装保留
- 真实缺陷修复 10+（详见 README §21.3/21.3b/21.3c）

## 已知边界

- DM 被删行主键在页上被 undo 指针顶掉（页内无真值），恢复被删行 id 需 undo 链解析
- KES TDE 实例物理层恢复不可行（密文），pgrecover 默认拒绝（--force 强扫无意义）
- 覆写数据物理不可恢复（工具恢复"仍在盘上但断链"的数据）
