# 金仓 V9（KES）物理恢复结论

137 实例 initdb 参数：

```
--encrypt-algorithm=sm4 --dbmode=mysql --block-size=8
```

整库 SM4 TDE：数据页内容为密文，`pgrec` / `linux-recover` 在物理层读到的都是密文，
行级恢复不可行。建议下一版在 `pgrec` 入口检测 `data/kingbase.conf` 或 `initdb.conf`
中的 `encrypt-algorithm`，直接给出"该实例启用了透明加密，物理恢复不可用"的明确提示。
