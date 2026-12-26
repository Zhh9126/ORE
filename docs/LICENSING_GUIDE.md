# AIDBM 授权操作手册

> 适用版本：aidbm v2.1.x（CLI 与 Web 界面同一套授权内核）
> 授权机制：机器码绑定 + RSA-2048 离线签名——**完全离线**，无需联网激活。

---

## 1. 流程总览（三步）

```
┌──────────────┐   ①机器码    ┌──────────────┐   ②授权码    ┌──────────────┐
│  现场机器     │ ──────────→ │  授权管理员    │ ──────────→ │  现场机器     │
│ aidbm        │             │  licgen 签发  │  粘贴/文件   │  激活/licverify│
│ machineid    │             │ (私钥只在管理员)│             │              │
└──────────────┘             └──────────────┘             └──────────────┘
```

1. **现场**：取机器码（Web 首页"激活授权"卡片，或 `aidbm machineid`），发给授权管理员
2. **管理员**：用**供应商私钥**对机器码签发授权码（`licgen`），回传给现场
3. **现场**：Web 激活页粘贴授权码点"激活"，或命令行写入授权文件

> 授权码形如 `PHOENIX1.<payload>.<signature>` 的**单行文本**，RSA-2048 签名，
> 与机器码唯一绑定——换机器/换系统盘/换网卡后机器码变化，需重新签发。

---

## 2. 现场侧操作

### 2.1 取机器码

**Web 界面**：打开 `http://<现场IP>:8080` → "激活授权"卡片 → 复制"本机机器码"
（形如 `M1-41BB-CBE3-3DF5-7040`）。

**命令行**：

```bash
aidbm machineid
# machine code : M1-41BB-CBE3-3DF5-7040
```

### 2.2 激活（二选一）

**方式 A — Web 粘贴（推荐）**：同一"激活授权"卡片 → "输入授权码"框粘贴管理员回传的
`PHOENIX1.…` 整行 → 点"激活"。页面显示激活状态、到期日与已启用特性。

**方式 B — 命令行**：把授权码（或管理员给的 `license.key` 文件，二者内容相同）
写入授权文件路径：

```bash
mkdir -p ~/.phoenix
cat > ~/.phoenix/license.key <<'EOF'
PHOENIX1.<粘贴管理员回传的整行授权码>
EOF
aidbm licverify
```

`license.key` 也可以直接用管理员给的文件覆盖：

```bash
mkdir -p ~/.phoenix
cp license.key ~/.phoenix/license.key
aidbm licverify
```

### 2.3 验证

```bash
aidbm licverify
# VALID
#   product : phoenix
#   licensee: AIDBM-xxx
#   expires : 2027-10-12
#   features: oracle, mysql, pg, fs, web
```

- `VALID` = 全部恢复命令可用
- 状态异常见 [§5 故障排查](#5-故障排查)
- 所有恢复操作自动记录审计日志：`~/.tianshu/audit.jsonl`

---

## 3. 授权管理员操作（持有 vendor_private.pem 的机器）

> ⚠️ `vendor_private.pem` **只存放在管理员机器**，严禁拷贝到现场/进入代码仓库/进入镜像。

### 3.1 签发授权码

```bash
aidbm licgen \
  --private  vendor_private.pem \
  --licensee "客户名-现场编号" \
  --machine  M1-41BB-CBE3-3DF5-7040 \
  --days     365 \
  --features oracle,mysql,pg,fs,web \
  --out      license.key
```

| 参数 | 说明 |
|---|---|
| `--private` | 供应商 RSA 私钥（与产品内置公钥配对） |
| `--licensee` | 授权对象标识（写入授权码，建议 客户-现场 格式） |
| `--machine` | 现场回传的机器码（**缺省则绑定签发机自身**，远程签发必须显式给） |
| `--days` | 有效天数；`0` = 永久 |
| `--features` | 特性开关逗号分隔：`oracle` `mysql` `pg` `fs` `web` |
| `--out` | 授权码输出文件（内容即单行授权码，可直接粘贴 Web） |

输出文件 `license.key` 的**首行就是授权码**——可直接复制整行发给现场，
也可整文件发过去（方式 B）。

### 3.2 续期 / 变更

- **到期续期**：同机器码重新 `licgen`（新 `--days`），现场重复 2.2 即可覆盖旧授权
- **增减特性**：调整 `--features` 重签（如只买 Oracle：`--features oracle`）
- **换机器**：取新机器码重签；旧机器授权自然失效（机器码不同无法验证）

---

## 4. 特性矩阵

| 特性 | 开关 | 覆盖命令 |
|---|---|---|
| `oracle` | Oracle | `recover-any oracle://` `unload` `repair` `rebuildhdr` `bbed` `asm` `scantab` 等 |
| `mysql` | MySQL | `myscan` `myflash` `mypitr` `mycarve` `myfix` `mysql-recover` |
| `pg` | PostgreSQL / 金仓 / GaussDB 系 | `pgtables` `pgrecover` `pgwal` `pgcarve` `kbdiagnose` |
| `fs` | 文件系统 | `linux-recover scan/carve/lsof/image/ro` |
| `web` | Web 界面 | `aidbm web`（CLI 不受 web 特性影响） |

---

## 5. 故障排查

| 现象 | 原因 | 处置 |
|---|---|---|
| `未激活：尚未提供授权码` | `~/.phoenix/license.key` 不存在或为空（0 字节） | 按 §2.2 重新写入；`ls -la` 确认非 0 字节 |
| `机器码不匹配` | 授权码签给别的机器；或换硬件/重装系统后机器码变化 | 取当前 `machineid` 重新签发 |
| `授权已过期` | `--days` 到期 | 按 §3.2 续期重签 |
| `特性未授权: xxx` | 授权码未含该特性 | 重签并补 `--features` |
| Web 激活后 CLI 仍提示未激活 | 激活与运行是不同系统用户（授权文件按用户主目录存放） | 在运行 `aidbm` 的同一用户下重复 §2.2，或把文件拷到该用户 `~/.phoenix/` |
| 克隆机/虚拟机模板机器码相同 | 克隆携带相同 MAC/machine-id | 如需授权隔离：修改克隆机 MAC 或 machine-id 后机器码即变化，重新签发 |

机器码构成：`M1-` + MAC 地址 + `/etc/machine-id` 摘要——**改网卡或 machine-id 会使
机器码变化**，跨机器复制授权文件无效（签名校验拒绝）。

---

## 6. 完整示例（从零到可用）

```bash
# ── 现场机器 (192.168.220.x) ─────────────────────────────
aidbm machineid
# machine code : M1-41BB-CBE3-3DF5-7040     ← 发给管理员

# ── 授权管理员 (持有 vendor_private.pem) ─────────────────
aidbm licgen --private vendor_private.pem \
  --licensee "AIDBM-DEMO" --machine M1-41BB-CBE3-3DF5-7040 \
  --days 30 --features oracle,mysql,pg,fs,web --out license.key
# 把 license.key（或首行授权码）回传现场

# ── 现场机器 ────────────────────────────────────────────
mkdir -p ~/.phoenix && cp license.key ~/.phoenix/license.key
aidbm licverify        # VALID
aidbm web              # Web 界面可用 (0.0.0.0:8080)
```

> Web 界面已内置同样的激活页（首页"激活授权"卡片）：粘贴授权码 → 激活，
> 与命令行方式等效、共享同一授权文件。
