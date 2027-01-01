"""cli.commands: CliRunner - argparse command registration and dispatch.

Keeps the original Go tool's positional-argument style
(e.g. 'repair block <file> <block>').  Debug commands (damage1/damage2/
testmarkdel) are only registered when --debug is given.
"""
from __future__ import annotations

import argparse
import os
import sys
import time
from typing import Dict, List, Optional

from core import constants as C
from cli import handlers as H
from recovery import deleted_rows

GLOBAL_FLAGS = ("--debug", "--version", "--verbose", "-v", "--force", "--yes")


class CliRunner:
    """Parses argv, dispatches to handlers, maps exceptions to exit codes."""

    HANDLERS: Dict[str, object] = {
        # info
        "version": H.cmd_version,
        "capabilities": H.cmd_capabilities,
        "recovery-plan": H.cmd_recovery_plan,
        "recovery-probe": H.cmd_recovery_probe,
        "mcp": H.cmd_mcp,
        "recoveries": H.cmd_recoveries,
        "info": H.cmd_info,
        "hexdump": H.cmd_hexdump,
        "rdba": H.cmd_rdba,
        "makerdba": H.cmd_makerdba,
        "parsenum": H.cmd_parsenum,
        "guess": H.cmd_guess,
        "dbv": H.cmd_dbv,
        # repair
        "tailchk": H.cmd_tailchk,
        "checksum": H.cmd_checksum,
        # modify
        "modify": H.cmd_modify,
        "cvn": H.cmd_cvn,
        "dbname": H.cmd_dbname,
        "tsname": H.cmd_tsname,
        "tsn": H.cmd_tsn,
        "fno": H.cmd_fno,
        "rfn": H.cmd_rfn,
        # scn
        "ckpscn": H.cmd_ckpscn,
        "crsscn": H.cmd_crsscn,
        "rlsscn": H.cmd_rlsscn,
        "copyscn": H.cmd_copyscn,
        # file ops
        "copy": H.cmd_copy,
        "backup": H.cmd_backup,
        "restorehdr": H.cmd_restorehdr,
        "fill": H.cmd_fill,
        "fitsize": H.cmd_fitsize,
        "initfake": H.cmd_initfake,
        "rebuildhdr": H.cmd_rebuildhdr,
        # diagnostics
        "dumpsys": H.cmd_dumpsys,
        "dumpexp": H.cmd_dumpexp,
        "dumppump": H.cmd_dumppump,
        "scandev": H.cmd_scandev,
        "recoverdev": H.cmd_recoverdev,
        "scantab": H.cmd_scantab,
        "undeltab": H.cmd_undeltab,
        "undeluser": H.cmd_undeluser,
        "undelbootstrap": H.cmd_undelbootstrap,
        "undeldict": H.cmd_undeldict,
        "markcorrupt": H.cmd_markcorrupt,
        "bbed": H.cmd_bbed,
        # mysql recovery
        "mybinlog": H.cmd_mybinlog,
        "myflash": H.cmd_myflash,
        "mypitr": H.cmd_mypitr,
        "myscan": H.cmd_myscan,
        "mycheck": H.cmd_mycheck,
        "mycarve": H.cmd_mycarve,
        "myfix": H.cmd_myfix,
        "mysql-recover": H.cmd_myrecover,
        "recover-deleted": deleted_rows.run,
        "mysql-verify": H.cmd_mysqlverify,
        # linux filesystem-level recovery
        "linux-recover": H.cmd_linuxrecover,
        "disk-recover": H.cmd_diskrecover,
        # unified recovery dispatcher (online + offline + remote)
        "recover-any": H.cmd_recoverany,
        # knowledge base (online-updatable signature/rule packs)
        "kb": H.cmd_kb,
        # licensing (machine binding + RSA offline verification)
        "machineid": H.cmd_machineid,
        "lickeygen": H.cmd_lickeygen,
        "licgen": H.cmd_licgen,
        "licverify": H.cmd_licverify,
        # postgresql recovery (pgrec)
        "pgtables": H.cmd_pgtables,
        "ogrecover": H.cmd_ogrecover,
        "pgrecover": H.cmd_pgrecover,
        "pgwal": H.cmd_pgwal,
        "pgcarve": H.cmd_pgcarve,
        # dameng + kingbase
        "dmscan": H.cmd_dmscan,
        "dmtables": H.cmd_dmtables,
        "dmrecover": H.cmd_dmrecover,
        "dmfixredo": H.cmd_dmfixredo,
        "kbdiagnose": H.cmd_kbdiagnose,
        # KingBase aliases for the /api/kb/* Web routes (same PG engine)
        "kbtables": H.cmd_pgtables,
        "kbrecover": H.cmd_pgrecover,
        "kbwal": H.cmd_pgwal,
        # Web/CLI dual entry + management mirror + no-SYSTEM workflow
        "dual": H.cmd_dual,
        "admin": H.cmd_admin,
        "workflow": H.cmd_workflow,
        # debug
        "damage1": H.cmd_damage1,
        "damage2": H.cmd_damage2,
        "testmarkdel": H.cmd_testmarkdel,
    }

    def __init__(self, argv: Optional[List[str]] = None):
        self.argv = list(sys.argv[1:] if argv is None else argv)
        self.debug = False
        self.force = False
        self.yes = False
        self.verbose = False

    # -------------------------------------------------------------- parsing
    @staticmethod
    def _extract_globals(argv: List[str]):
        debug = "--debug" in argv
        version = "--version" in argv
        verbose = ("--verbose" in argv) or ("-v" in argv)
        force = "--force" in argv
        yes = "--yes" in argv
        remaining = [a for a in argv if a not in GLOBAL_FLAGS]
        return debug, version, verbose, force, yes, remaining

    def build_parser(self, debug: bool = False) -> argparse.ArgumentParser:
        p = argparse.ArgumentParser(
            prog="aidbm",
            formatter_class=argparse.RawDescriptionHelpFormatter,
            description="AIDBM - 多引擎数据恢复平台 (CLI)\n"
                        "Oracle / MySQL / PostgreSQL / 达梦 / 金仓 / Linux 文件系统。\n"
                        "零依赖单文件，支持在线纳管恢复与离线物理抢救。\n"
                        "Web 控制台:  aidbm web   (默认 0.0.0.0:8080)",
            epilog=(
                "快速上手:\n"
                "  aidbm web                                   启动 Web 控制台 (浏览器打开 http://IP:8080)\n"
                "  aidbm machineid                             查看本机机器码 (授权绑定用)\n"
                "  aidbm licverify                             检查当前授权状态\n"
                "\n"
                "Oracle 示例:\n"
                "  aidbm dbv users01.dbf                       全文件坏块体检\n"
                "  aidbm unload users01.dbf 2 0 DELETED=1      行级卸载 (含误删行)\n"
                "  aidbm repair users01.dbf scanall            坏块扫描\n"
                "  aidbm rebuildhdr users01.dbf VERS=11g       重建损坏的文件头\n"
                "\n"
                "MySQL 示例:\n"
                "  aidbm myflash mysql-bin.000029 TABLE=t1     binlog 闪回 (DELETE→INSERT)\n"
                "  aidbm mysql-recover recover t1.ibd DB=db TABLE=t1   .ibd 离线恢复\n"
                "  aidbm myscan t1.ibd COLS=id:int4! ALL=1     残页行数据抽取\n"
                "\n"
                "PostgreSQL / 金仓 示例:\n"
                "  aidbm pgtables --pgdata /var/lib/pgsql/data 列出库与表\n"
                "  aidbm pgrecover --pgdata ... --table emp    堆文件恢复 (含死元组)\n"
                "  aidbm pgcarve /dev/sdb1 --out raw.csv       无 catalog/无 COLS 原始行取证\n"
                "  aidbm kbdiagnose --pgdata /opt/kingbase/data 金仓目录诊断\n"
                "\n"
                "达梦 示例 (全离线: 无实例/无备份/无日志):\n"
                "  aidbm dmscan SYSTEM.DBF                     数据文件诊断\n"
                "  aidbm dmtables SYSTEM.DBF                   离线字典表目录\n"
                "  aidbm dmrecover MAIN.DBF DICT=SYSTEM.DBF TABLE=EMP  字典联表行恢复\n"
                "  aidbm dmrecover MAIN.DBF DICT=SYSTEM.DBF AUTO=1     自动表归属\n"
                "  aidbm dmrecover MAIN.DBF COLS=id:int4       手写列定义行恢复\n"
                "  aidbm dmfixredo /dm/log/PROD/redo01.log     redo 头诊断(--apply 修复)\n"
                "\n"
                "Linux 文件系统 示例:\n"
                "  aidbm linux-recover carve /dev/sdb1 OUT=/rec   误删文件雕刻\n"
                "  aidbm linux-recover lsof NAME=.ibd             已删仍被持有的文件\n"
                "\n"
                "Web/CLI 双入口 示例 (v2.2k):\n"
                "  aidbm dual list                             能力对照表 + 一致性自检\n"
                "  aidbm dual oracle.unload.table FILE=u.dbf OBJ=90751 DDL=t.sql CHARSET=ZHS16GBK\n"
                "  aidbm admin audit|license|instances|jobs|parity   Web 管理能力的 CLI 入口\n"
                "  aidbm workflow FILE=u.dbf OBJ=90751 DDL=t.sql PREVIEW=1   纯预览不写盘\n"
                "  aidbm workflow FILE=u.dbf MATCH=1 DDLS=t1.sql,t2.sql       按列数建议表名\n"
                "  aidbm workflow FILE=u.dbf OBJ=90751 FORMAT=json OUTPUT=r.csv JSON 证据导出\n"
                "  aidbm workflow FILE=u.dbf OBJ=90751 INFER=1 PREVIEW=1   无 DDL 按原始字节推断列类型\n"
                "  aidbm unload table u.dbf OBJ=90751 DDL=t.sql NCHARSET=AL16UTF16  NCHAR 国家字符集\n"
                "  aidbm recover-any /path/users01.dbf --probe-only  只探测不执行\n"
                "  aidbm kbtables --pgdata /opt/Kingbase/ES/V9/data  金仓 CLI 别名\n"
                "\n"
                "恢复记录 示例:\n"
                "  aidbm recoveries                            最近恢复台账（引擎/动作/行数/输出/md5）\n"
                "  aidbm recoveries --id <ID>                 单笔完整明细（源文件/输出/参数/校验值）\n"
                "  aidbm recoveries --format json             机读台账，供审计系统对接\n"
                "  aidbm recoveries --backfill                回溯补录台账建立前的历史运行目录\n"
                "\n"
                "MCP / Skills 示例 (v2.3 上架生态):\n"
                "  aidbm mcp                                   MCP stdio 服务（桌面客户端接）\n"
                "  aidbm mcp --transport http --port 8765       MCP HTTP/SSE（连接器上架）\n"
                "  aidbm mcp --list-tools                      导出 MCP 工具目录（JSON）\n"
                "  aidbm mcp --selftest                        协议自检（initialize/tools/list）\n"
                "\n"
                "全局选项: --verbose 详细日志 · --force 允许写原文件 · --yes 自动确认\n"
                "每次成功恢复自动写入 ~/aidbm/recovery/<run>/manifest.json|txt 与 ledger.jsonl；\n"
                "操作审计另外记录于 ~/.tianshu/audit.jsonl"))
        p.add_argument("--debug", action="store_true",
                       help="show hidden debug/test commands")
        p.add_argument("--version", action="store_true",
                       help="show version and exit")
        p.add_argument("-v", "--verbose", action="store_true",
                       help="verbose output")
        p.add_argument("--force", action="store_true",
                       help="allow modifying original datafiles")
        p.add_argument("--yes", action="store_true",
                       help="auto-confirm interactive prompts")

        sub = p.add_subparsers(dest="cmd", metavar="COMMAND")

        # ---- info group
        sub.add_parser("version", help="show version")
        sub.add_parser("capabilities",
                       help="standardized capability matrix (self-check)")
        rp = sub.add_parser("recovery-plan",
                             help="evidence-gated database incident recovery plan")
        rp.add_argument("engine", help="oracle|mysql|postgresql|dameng|kingbase|opengauss")
        rp.add_argument("scenario", help="delete|update|drop_table|truncate_table|drop_database|data_corruption|datafile_loss")
        rp.add_argument("evidence", nargs="*", metavar="KEY=BOOL",
                        help="online/undo/binlog/wal/redo/backup/snapshot/datafile/dictionary/catalog/recyclebin=true|false")
        ep = sub.add_parser("recovery-probe",
                             help="discover local database recovery evidence (read-only)")
        ep.add_argument("engine", help="oracle|mysql|postgresql|dameng|kingbase|opengauss")
        ep.add_argument("root", help="local evidence directory")
        sp = sub.add_parser("mcp",
                            help="start the MCP server (every capability as one "
                                 "MCP tool; stdio by default)")
        sp.add_argument("--transport", choices=("stdio", "http"),
                        default="stdio")
        sp.add_argument("--host", default="127.0.0.1")
        sp.add_argument("--port", type=int, default=8765)
        sp.add_argument("--path", default="/mcp")
        sp.add_argument("--token", default="",
                        help="require Authorization: Bearer <token> (http)")
        sp.add_argument("--list-tools", dest="list_tools", action="store_true",
                        help="dump the MCP tool catalogue (JSON) and exit")
        sp.add_argument("--selftest", action="store_true",
                        help="run initialize + tools/list and exit")
        sp = sub.add_parser("recoveries",
                            help="detailed recovery ledger (what/where/how many)")
        sp.add_argument("--id", default="", help="show one full record")
        sp.add_argument("--limit", type=int, default=100)
        sp.add_argument("--engine", default="")
        sp.add_argument("--action", default="")
        sp.add_argument("--status", default="")
        sp.add_argument("--format", choices=("table", "json"), default="table")
        sp.add_argument("--backfill", action="store_true",
                        help="index historical run dirs that predate the ledger")
        sub.add_parser("help", help="show help")
        sp = sub.add_parser("info", help="show file/block information")
        sp.add_argument("file")
        sp.add_argument("block", nargs="?", type=int, default=None)
        sp = sub.add_parser("hexdump", help="hex dump a block")
        sp.add_argument("file")
        sp.add_argument("block", type=int)
        sp = sub.add_parser("rdba", help="parse an rdba value")
        sp.add_argument("hex")
        sp = sub.add_parser("makerdba", help="build rdba from rfile,block")
        sp.add_argument("rfile_block", metavar="rfile,block")
        sp = sub.add_parser("parsenum", help="decode an Oracle NUMBER")
        sp.add_argument("hex")
        sp = sub.add_parser("guess", help="probe block size and endian")
        sp.add_argument("file")
        sp = sub.add_parser("dbv", help="full-file health check")
        sp.add_argument("file")

        # ---- repair group
        rep = sub.add_parser("repair", help="repair bad blocks")
        rep_sub = rep.add_subparsers(dest="mode", metavar="MODE")
        rb = rep_sub.add_parser("block", help="repair blocks (tailchk/checksum/rdba)")
        rb.add_argument("file")
        rb.add_argument("blocks", nargs="*", type=int)
        rs = rep_sub.add_parser("blkscn", help="repair blocks whose SCN < file CSC")
        rs.add_argument("file")
        rs.add_argument("blocks", nargs="*", type=int)
        sp = sub.add_parser("tailchk", help="force-update tailchk")
        sp.add_argument("file")
        sp.add_argument("block", type=int)
        sp = sub.add_parser("checksum", help="recompute and apply checksum")
        sp.add_argument("file")
        sp.add_argument("block", type=int)

        # ---- modify group
        sp = sub.add_parser("modify", help="modify a block field")
        sp.add_argument("file")
        sp.add_argument("block", type=int)
        sp.add_argument("field")
        sp.add_argument("value")
        for cmd in ("cvn", "dbname", "tsname", "tsn", "fno", "rfn"):
            sp = sub.add_parser(cmd, help="set header field %s" % cmd)
            sp.add_argument("value")
            sp.add_argument("file")

        # ---- scn group
        for cmd in ("ckpscn", "crsscn", "rlsscn"):
            sp = sub.add_parser(cmd, help="set %s SCN" % cmd)
            sp.add_argument("file")
            sp.add_argument("scn")
        sp = sub.add_parser("copyscn", help="copy checkpoint SCN/time src->dst")
        sp.add_argument("src")
        sp.add_argument("dst")

        # ---- file ops group
        sp = sub.add_parser("copy", help="copy a block between files")
        sp.add_argument("src")
        sp.add_argument("src_blk", type=int)
        sp.add_argument("dst")
        sp.add_argument("dst_blk", type=int)
        sp = sub.add_parser("backup", help="backup a block")
        sp.add_argument("file")
        sp.add_argument("block", type=int)
        sp.add_argument("output", nargs="?", default=None)
        sp = sub.add_parser("restorehdr", help="restore block 1 from a backup")
        sp.add_argument("backup")
        sp.add_argument("target")
        sp = sub.add_parser("fill", help="extend/create a file to a size")
        sp.add_argument("file")
        sp.add_argument("size")
        sp = sub.add_parser("fitsize", help="fix kccfhfsz at offset 44")
        sp.add_argument("file")
        sp = sub.add_parser("initfake", help="write a fake datafile header")
        sp.add_argument("file")
        sp.add_argument("kwargs", nargs="*")
        sp = sub.add_parser("rebuildhdr", help="rebuild a full version-"
                            "correct datafile header (ransomware recovery)")
        sp.add_argument("file")
        sp.add_argument("kwargs", nargs="*")
        fx = sub.add_parser("fix", help="file-level fix operations")
        fx_sub = fx.add_subparsers(dest="mode", metavar="MODE")
        f0 = fx_sub.add_parser("block0", help="rebuild the OS header (block 0)")
        f0.add_argument("kwargs", nargs="*")

        # ---- diagnostics group
        sp = sub.add_parser("dumpsys", help="generate controlfile/DSR SQL")
        sp.add_argument("file")
        sp = sub.add_parser("dumpexp", help="export classic exp dump to CSV")
        sp.add_argument("file")
        sp.add_argument("kwargs", nargs="*")
        sp = sub.add_parser("dumppump", help="export expdp dump to CSV")
        sp.add_argument("file")
        sp.add_argument("kwargs", nargs="*")
        sp = sub.add_parser("scandev", help="scan disks/images for data blocks")
        sp.add_argument("args", nargs="+", metavar="PATH [KEY=VALUE ...]")
        sp = sub.add_parser("recoverdev", help="rebuild a datafile from scan.json")
        sp.add_argument("scan_json")
        sp.add_argument("kwargs", nargs="*")
        sp = sub.add_parser("scantab", help="scan TAB$ rows")
        sp.add_argument("file")
        sp.add_argument("kwargs", nargs="*")
        for cmd in ("undeltab", "undeluser", "undelbootstrap", "undeldict"):
            sp = sub.add_parser(cmd, help="recover deleted %s rows" % cmd)
            sp.add_argument("file")
            sp.add_argument("kwargs", nargs="*")
        # ---- mysql recovery group
        sp = sub.add_parser("mybinlog",
                            help="list MySQL binlog events (ROW images)")
        sp.add_argument("file")
        sp.add_argument("kwargs", nargs="*")
        sp = sub.add_parser("myflash",
                            help="generate flashback SQL for row events",
                            epilog="END=<position> excludes events crossing the boundary. "
                                   "STRICT=1 returns a failure status for quarantined input "
                                   "in committed undo mode.")
        sp.add_argument("file")
        sp.add_argument("kwargs", nargs="*")
        sp = sub.add_parser("mypitr",
                            help="PITR recovery plan for TRUNCATE/DROP")
        sp.add_argument("file")
        sp.add_argument("kwargs", nargs="*")
        sp = sub.add_parser("myscan",
                            help="salvage rows from InnoDB pages")
        sp.add_argument("file")
        sp.add_argument("kwargs", nargs="*")
        sp = sub.add_parser("mycheck",
                            help="page-level health check of .ibd / datadir")
        sp.add_argument("file")
        sp.add_argument("kwargs", nargs="*")
        sp = sub.add_parser("mycarve",
                            help="carve InnoDB pages from an image / device")
        sp.add_argument("file")
        sp.add_argument("kwargs", nargs="*")
        sp = sub.add_parser("myfix",
                            help="recompute a damaged page checksum")
        sp.add_argument("file")
        sp.add_argument("kwargs", nargs="*")
        deleted_rows.register(sub.add_parser("recover-deleted",
                              help="export missing before-images from JSONL or read-only ODBC"))
        sp = sub.add_parser("mysql-verify",
                            help="compare source and recovered MySQL JSONL row exports")
        sp.add_argument("source")
        sp.add_argument("target")
        sp.add_argument("kwargs", nargs="*")
        sp = sub.add_parser("mysql-recover",
                            help="MySQL/Percona/MariaDB .ibd salvage "
                                 "(unload/scan/desc/recover/droptab)")
        mr_sub = sp.add_subparsers(dest="mode", metavar="MODE")
        for _m in ("unload", "scan", "desc", "recover", "droptab"):
            _msp = mr_sub.add_parser(_m, help="%s mode" % _m)
            _msp.add_argument("file")
            _msp.add_argument("kwargs", nargs="*")

        # ---- cross-platform disk image recovery
        dp = sub.add_parser("disk-recover", help="分区识别、预览、选择恢复与SHA-256复验")
        dp.add_argument("mode", choices=("partitions", "preview", "recover", "verify"))
        dp.add_argument("file")
        dp.add_argument("kwargs", nargs="*")

        # ---- linux filesystem-level recovery (rm -rf on ext4)
        sp = sub.add_parser("linux-recover",
                            help="Linux 误删恢复 (inode 扫描/内容雕刻/lsof/只读止血)")
        lr_sub = sp.add_subparsers(dest="mode", metavar="MODE")
        lp = lr_sub.add_parser("scan", help="按 inode 扫描镜像里已删除但未覆盖的文件")
        lp.add_argument("file")
        lp.add_argument("kwargs", nargs="*")
        lp = lr_sub.add_parser("carve", help="按文件内容雕刻 (inode 已被内核截断)")
        lp.add_argument("file")
        lp.add_argument("kwargs", nargs="*")
        lp = lr_sub.add_parser("lsof", help="从 /proc 恢复仍被进程打开的已删除文件")
        lp.add_argument("kwargs", nargs="*")
        lp = lr_sub.add_parser("image", help="对设备/文件做只读镜像 (dd)")
        lp.add_argument("file")
        lp.add_argument("kwargs", nargs="*")
        lp = lr_sub.add_parser("ro", help="挂载点/块设备设为只读 (止血)")
        lp.add_argument("file")
        lp.add_argument("kwargs", nargs="*")
        lp = lr_sub.add_parser("types", help="列出支持雕刻的文件类型")
        lp.add_argument("kwargs", nargs="*")

        # ---- unified recovery dispatcher (online + offline + remote)
        sp = sub.add_parser("recover-any",
                            help="统一恢复调度: 自动探测在线/离线/远程并选路径")
        sp.add_argument("target", help="目标: oracle://user:pwd@host:1521/sid | "
                        "mysql://user:pwd@host:3306/db | ssh://user@host:22:/path | "
                        "/local/file.ibd")
        sp.add_argument("--scenario", default="delete",
                        help="delete|truncate|drop|corrupt|whole_db|fs_undelete|raw_carve")
        sp.add_argument("--outdir", default="recovered", help="输出目录")
        sp.add_argument("--cols", default="", help="列定义 (离线 MySQL/Oracle 手工指定)")
        sp.add_argument("--types", default="", help="carve 类型过滤 (逗号分隔)")
        sp.add_argument("--table", default="",
                        help="在线 Oracle 闪回查询的目标表 schema.table")
        sp.add_argument("--minutes", default="5",
                        help="在线 Oracle 闪回回溯的分钟数 (默认 5)")
        sp.add_argument("--pgdata", default="",
                        help="离线 PGDATA: PG/KES 物理路径自动重建列布局"
                             "（含 DROP 后的死元组）")
        sp.add_argument("--db", default="",
                        help="--pgdata 对应的库名或 oid")
        sp.add_argument("--probe-only", action="store_true", help="只探测不执行")

        sp = sub.add_parser("markcorrupt", help="mark a block corrupt (test)")
        sp.add_argument("file")
        sp.add_argument("block", type=int)

        # ---- knowledge base (online-updatable signature/rule packs)
        sp = sub.add_parser("kb", help="知识库: 联机更新文件签名/恢复规则 (离线可用)")
        kb_sub = sp.add_subparsers(dest="kbmode", required=False)
        u = kb_sub.add_parser("update", help="从 URL 拉取签名包到本地缓存")
        u.add_argument("--url", default="", help="签名包 URL (默认项目源)")
        e = kb_sub.add_parser("export", help="导出内置签名为样例包 JSON")
        e.add_argument("--out", default="ore-kb-pack.json")
        kb_sub.add_parser("list", help="列出已加载签名")
        kb_sub.add_parser("info", help="知识库状态(缓存/包/URL)")

        # ---- interactive BBED-compatible mode
        sp = sub.add_parser("bbed", help="BBED-compatible interactive "
                            "block browser/editor")
        sp.add_argument("kwargs", nargs="*")

        # ---- unload / dict group (row-level recovery)
        un = sub.add_parser("unload", help="unload row data (CSV/sqlldr)")
        un_sub = un.add_subparsers(dest="mode", metavar="MODE")
        ub = un_sub.add_parser("block", help="unload rows from a block range")
        ub.add_argument("file")
        ub.add_argument("start", type=int)
        ub.add_argument("end", nargs="?", type=int, default=0)
        ub.add_argument("kwargs", nargs="*")
        ut = un_sub.add_parser("table", help="unload a table (OBJ= or NAME=)")
        ut.add_argument("file")
        ut.add_argument("kwargs", nargs="*")
        uu = un_sub.add_parser("user", help="unload all tables of one user")
        uu.add_argument("file")
        uu.add_argument("kwargs", nargs="*")
        us = un_sub.add_parser("segment", help="unload rows via a segment "
                               "header's extent map (truncate recovery)")
        us.add_argument("file")
        us.add_argument("kwargs", nargs="*")
        dc = sub.add_parser("dict", help="dictionary helpers")
        dc_sub = dc.add_subparsers(dest="dmode", metavar="MODE")
        dsc = dc_sub.add_parser("scan", help="heuristic obj$/tab$/col$ scan")
        dsc.add_argument("file")
        dsc.add_argument("kwargs", nargs="*")
        dlb = dc_sub.add_parser("bootstrap", help="dump bootstrap$ rows")
        dlb.add_argument("file")
        dlb.add_argument("kwargs", nargs="*")
        dtt = dc_sub.add_parser("tables", help="user-table listing from a "
                                "standalone SYSTEM datafile")
        dtt.add_argument("file")
        dtt.add_argument("kwargs", nargs="*")
        ct = sub.add_parser("ctl", help="control file helpers")
        ct_sub = ct.add_subparsers(dest="cmode", metavar="MODE")
        ctp = ct_sub.add_parser("parse", help="parse a control file copy "
                                "(data files / log files / tablespaces)")
        ctp.add_argument("file")
        ctp.add_argument("kwargs", nargs="*")
        ex = sub.add_parser("extent", help="segment extent map helpers "
                            "(truncate recovery)")
        ex_sub = ex.add_subparsers(dest="emode", metavar="MODE")
        esc = ex_sub.add_parser("scan", help="scan for segment headers + "
                                "extent maps")
        esc.add_argument("file")
        esc.add_argument("kwargs", nargs="*")
        exl = ex_sub.add_parser("list", help="print extents of one segment "
                                "header (SEGHD=blk)")
        exl.add_argument("file")
        exl.add_argument("kwargs", nargs="*")
        am = sub.add_parser("asm", help="ASM disk read-only helpers")
        am_sub = am.add_subparsers(dest="amode", metavar="MODE")
        amd = am_sub.add_parser("disk", help="decode the ASM disk header")
        amd.add_argument("path")
        ams = am_sub.add_parser("scan", help="classify the disk AU by AU")
        ams.add_argument("path")
        ams.add_argument("kwargs", nargs="*")
        ame = am_sub.add_parser("extract", help="carve consecutive AUs "
                                "into a file")
        ame.add_argument("path")
        ame.add_argument("kwargs", nargs="*")

        # ---- licensing group
        lm = sub.add_parser("machineid", help="print this machine's code "
                            "(for issuing a bound license)")
        lg = sub.add_parser("lickeygen", help="generate a vendor RSA keypair "
                            "(signing stays off the product)")
        lg.add_argument("--bits", type=int, default=2048)
        lg.add_argument("--pub", dest="pub", default="", help="public key out")
        lg.add_argument("--priv", dest="priv", default="", help="private key out")
        lgn = sub.add_parser("licgen", help="issue a license key (vendor)")
        lgn.add_argument("--private", required=True, help="vendor_private.pem")
        lgn.add_argument("--product", default="")
        lgn.add_argument("--licensee", default="", help="customer name")
        lgn.add_argument("--machine", default="", help="target machine code")
        lgn.add_argument("--days", type=int, default=0,
                         help="validity in days (0 = perpetual)")
        lgn.add_argument("--expiry", default="", help="fixed YYYY-MM-DD")
        lgn.add_argument("--features", default="", help="comma separated flags")
        lgn.add_argument("--out", default="", help="write key to file")
        lv = sub.add_parser("licverify", help="verify a license key (offline)")
        lv.add_argument("file", nargs="?", default="",
                        help="license file (default: activated license)")

        # ---- postgresql recovery group
        pt = sub.add_parser("pgtables", help="list PG databases and tables")
        pt.add_argument("--pgdata", required=False, default="")
        pt.add_argument("--db", default="", help="database oid")
        pt.add_argument("--remote", default="",
                        help="SSH pull: [user@]host[:port]:/pgdata")
        pt.add_argument("--sshkey", default="", help="SSH private key")
        pt.add_argument("--maxmb", type=int, default=0,
                        help="per-file pull limit in MB (0 = 256)")
        og = sub.add_parser("ogrecover", help="experimental openGauss Astore candidates",
                            description="8K LE v5, 40-byte header only. JSONL physical candidates, "
                                        "no visibility inference. Issues on stderr, exit 1 on partial recovery.")
        og.add_argument("files", nargs="+", help="explicit heap segment copies")
        og.add_argument("--cols", help="id:int4,name:text (default: raw tuple hex)")
        og.add_argument("--partial-columns", action="store_true",
                        help="emit partial_values on column errors (exit 1)")
        og.add_argument("--encoding", choices=("utf-8", "gbk", "gb18030", "big5"),
                        default="utf-8", help="strict text/varchar encoding")
        og.add_argument("--dead", action="store_true", help="also recover stored LP_DEAD versions")
        og.add_argument("--page", type=int, help="only this zero-based block in each file")
        og.add_argument("--slot", type=int, help="only this one-based line pointer")
        og.add_argument("--page-hashes", help="trusted page to SHA-256 JSON map for one segment")
        og.add_argument("--mirror", action="append", default=[], help="same-snapshot segment copy")
        og.add_argument("--slice", action="append", nargs=2, default=[], metavar=("OFFSET", "FILE"),
                        help="captured fragment and its logical byte offset")
        og.add_argument("--page-image", action="append", default=[],
                        help="search a raw image for displaced Astore pages")
        og.add_argument("--export-pages", help="new directory for SHA-256 verified binary pages")

        pr = sub.add_parser("pgrecover", help="offline PG heap recovery")
        pr.add_argument("file", nargs="?", default="", help="heap file")
        pr.add_argument("--pgdata", default="")
        pr.add_argument("--db", default="")
        pr.add_argument("--table", default="")
        pr.add_argument("--cols", default="", help="COLS=id:int4,name:varchar(50)")
        pr.add_argument("--toast-file", default="", help="same-snapshot TOAST heap file")
        pr.add_argument("--toast-oid", type=int, help="relation OID of --toast-file, not its relfilenode")
        pr.add_argument("--format", default="csv", help="csv|sql|json")
        pr.add_argument("--out", default="pgrecovered")
        pr.add_argument("--stream", default="",
                        help="stream rows to this file while scanning "
                             "(csv|sql|jsonl by suffix) - flat memory for "
                             "multi-GB tables")
        pr.add_argument("--deleted", default="1", help="include deleted rows")
        pr.add_argument("--force", action="store_true",
                        help="attempt recovery even on TDE-encrypted KES "
                             "instances (pages are ciphertext)")
        pr.add_argument("--remote", default="",
                        help="SSH pull: [user@]host[:port]:/pgdata "
                             "(catalog + table heap/TOAST)")
        pr.add_argument("--sshkey", default="", help="SSH private key")
        pr.add_argument("--maxmb", type=int, default=0,
                        help="per-file pull limit in MB (0 = 2048 heap/256 cat)")
        pr.add_argument("--carve", default="",
                        help="when the heap was unlinked by TRUNCATE/DROP, "
                             "carve residual pages from this raw device, "
                             "image or tablespace directory")
        pr.add_argument("--align", type=int, default=512,
                        help="carve grid: 512 (default) or 1 (byte-level)")
        pw = sub.add_parser("pgwal", help="parse a WAL segment")
        pw.add_argument("file")
        pw.add_argument("--cols", default="")
        pw.add_argument("--table", default="")
        pw.add_argument("--out", default="")
        pw.add_argument("--pgdata", default="",
                        help="data directory for catalog mode (auto table "
                             "resolution, redo SQL / COPY bundle)")
        pw.add_argument("--db", default="",
                        help="database name or oid (catalog mode)")
        pw.add_argument("--remote", default="",
                        help="SSH pull WAL: [user@]host[:port]:/pgdata")
        pw.add_argument("--sshkey", default="", help="SSH private key")
        pw.add_argument("--maxmb", type=int, default=0,
                        help="per-file pull limit in MB (0 = 256)")
        pw.add_argument("--xid", default="0",
                        help="only this transaction")
        pw.add_argument("--start-lsn", default="",
                        help="LSN range start (0/28009BE8)")
        pw.add_argument("--end-lsn", default="",
                        help="LSN range end (SQL/COPY require the complete commit record)")
        pw.add_argument("--format", default="csv",
                        help="csv (COLS mode) | sql | copy | json "
                             "(catalog mode)")
        pw.add_argument("--rnode", default="",
                        help="only rows of this relation: spc,db,rel "
                             "(e.g. 1663,16384,16385)")
        # KingBase CLI aliases: identical flags, sys_ naming adapted at runtime
        for _alias, _parent, _label in (
                ("kbtables", pt, "pgtables"),
                ("kbrecover", pr, "pgrecover"),
                ("kbwal", pw, "pgwal")):
            sub.add_parser(_alias, parents=[_parent], add_help=False,
                           help="金仓别名 (同 %s)" % _label)
        pc = sub.add_parser("pgcarve", help="carve PG pages from raw device")
        pc.add_argument("file")
        pc.add_argument("--cols", default="",
                        help="COLS=id:int4,name:varchar(50); omit for raw "
                             "tuple evidence when no layout is known")
        pc.add_argument("--out", default="pgcarved.csv")
        pc.add_argument("--align", type=int, default=512,
                        help="512 = sector grid (default); 1 = byte-level "
                             "scan for non-sector-aligned pages")
        pc.add_argument("--pgdata", default="",
                        help="offline PGDATA: rebuild the column layout from "
                             "its catalog (dead tuples included after DROP)")
        pc.add_argument("--db", default="", help="database oid or name")
        pc.add_argument("--table", default="", help="table name")

        # ---- dameng / kingbase group
        ds = sub.add_parser("dmscan", help="diagnose a DM data file")
        ds.add_argument("file")
        dt = sub.add_parser("dmtables", help="browse the offline DM "
                                             "dictionary (SYSTEM.DBF)")
        dt.add_argument("file")
        dt.add_argument("--json", action="store_true",
                        help="also print the catalogue as JSON")
        dr = sub.add_parser("dmrecover", help="recover rows from DM data file")
        dr.add_argument("file")
        dr.add_argument("kwargs", nargs="*",
                        help="KEY=VALUE options (COLS/DICT/TABLE/AUTO/...)")
        dr.add_argument("--salvage", action="store_true",
                        help="DM candidate evidence on stdout only (requires COLS)")
        dr.add_argument("--base-offset", type=int, help="byte offset of DM image in source")
        dr.add_argument("--pages", help="physical page range START:STOP, zero-based, stop exclusive")
        dr.add_argument("--logical-page", help="match header FILE_ID:PAGE_NO even if displaced")
        dr.add_argument("--segment", type=int, help="match exact 32-bit storage id")
        dr.add_argument("--deleted-only", action="store_true", help="only deleted candidates")
        dr.add_argument("--page-hashes", help="trusted JSON array indexed by physical page number. Use null for unknown pages. Requires --page-size")
        dr.add_argument("--page-map", help='JSON {"0":{"mode":"concat","parts":[[1,32,8192]]}} '
                        'with --page-hashes. Parts are [source,absolute byte offset,length], '
                        '0=primary, 1/2=mirror order. concat joins ranges, xor combines full '
                        'pages, stripe interleaves 512-byte sectors from equal lanes. '
                        'sparse and patch add a page-relative destination offset; '
                        'sparse_choices tries conflicting overlaps against the digest. '
                        'gzip and zlib decode one mapped extent.')
        dr.add_argument("--mirror", action="append", help="same-snapshot DBF copy, up to two with --page-hashes. A verified mirror can replace a missing primary.")
        dr.add_argument("--raw-rows", action="store_true", help="include full physical row hex")
        dr.add_argument("--strict", action="store_true", help="nonzero exit on incomplete recovery evidence or export")
        dr.add_argument("--page-size", type=int, choices=(4096, 8192, 16384, 32768),
                        help="known physical page size for --salvage")
        dr.add_argument("--cols", default="",
                        help="COLS=id:int4,name:varchar,salary:float8")
        dr.add_argument("--dict-file", default="",
                        help="offline SYSTEM.DBF dictionary (no COLS needed)")
        dr.add_argument("--auto", action="store_true",
                        help="attribute each segment to a dictionary table")
        dr.add_argument("--format", default="csv", help="csv|sql")
        dr.add_argument("--out", default="dm_recovered")
        dr.add_argument("--table", default="")
        dr.add_argument("--layout", default="real", choices=["real", "dmdul"],
                        help="row layout: real=DM8 server-calibrated, "
                             "dmdul=legacy distilled model")
        fr = sub.add_parser("dmfixredo", help="diagnose/repair a DM rlog "
                                              "header running ahead of the "
                                              "physical tail")
        fr.add_argument("file")
        fr.add_argument("--apply", action="store_true",
                        help="patch the header (default: analyze only)")
        fr.add_argument("--dmmdf", default="/dm/dbms/bin/dmmdf",
                        help="vendor tool used to recompute the checksum")
        dr.add_argument("--charset", default="gbk",
                        help="DM instance charset (gbk/utf8)")
        kb = sub.add_parser("kbdiagnose",
                            help="diagnose a KingBase data directory")
        kb.add_argument("--pgdata", required=True)

        # ---- dual entry (v2.2k): same capability from CLI and Web --------
        du = sub.add_parser("dual", help="双入口桥: 用 CLI 调用任一注册能力 "
                            "(与 /api/dual 同一执行器)")
        du.add_argument("name", nargs="?", default="",
                        help="能力 id，见 'aidbm dual list'")
        du.add_argument("kwargs", nargs="*", metavar="KEY=VALUE",
                        help="FILE=... 及其余能力参数")
        du.add_argument("--list", action="store_true",
                        help="列出 Web/CLI 能力对照表并做一致性自检")
        ad = sub.add_parser("admin", help="Web 管理能力的 CLI 等价入口 "
                            "(audit/license/instances/jobs/parity)")
        ad.add_argument("mode", nargs="?", default="audit",
                        help="audit|license|instances|jobs|parity")
        ad.add_argument("kwargs", nargs="*", metavar="KEY=VALUE",
                        help="LIMIT=/ACTION=/ID=/HOST=/... 等参数")
        wf = sub.add_parser("workflow", help="Oracle 无 SYSTEM 字典工作流 "
                            "(DDL/COLS/INFER/SEGMENTS/PREVIEW/MATCH/导出)")
        wf.add_argument("file", nargs="?", default="",
                        help="数据文件，或用 FILE=<path>")
        wf.add_argument("kwargs", nargs="*", metavar="KEY=VALUE",
                        help="OBJ=/ALL=1/DDL=/DDLS=/DDLDIR=/COLS=/TYPES=/"
                             "CHARSET=/NCHARSET=/BLOBMAX=/NAME=/INFER=1/"
                             "SEGMENTS=1/SAMPLES=n/MATCH=1/DELETED=1/"
                             "LIMIT=n/SCN=min-max/FORMAT=json|txt|csv|sqlldr/"
                             "PREVIEW=1/PREVIEWLIMIT=n/OUTPUT=<path>")

        # ---- debug group (hidden unless --debug)
        if debug:
            sp = sub.add_parser("damage1", help="[debug] random damage simulation")
            sp.add_argument("file")
            sp.add_argument("percent", type=int)
            sp = sub.add_parser("damage2", help="[debug] zero head/tail simulation")
            sp.add_argument("file")
            sp = sub.add_parser("testmarkdel", help="[debug] test mark-delete")
            sp.add_argument("file")

        return p

    # ---------------------------------------------------------------- run
    def run(self) -> int:
        self._t0 = time.time()
        debug, version, verbose, force, yes, argv = self._extract_globals(self.argv)
        self.debug = debug
        self.force = force
        self.yes = yes
        self.verbose = verbose
        C.setup_logging(verbose)

        if version:
            return H.cmd_version(None)

        parser = self.build_parser(debug=debug)
        try:
            args = parser.parse_args(argv)
        except SystemExit as e:
            return int(e.code) if e.code is not None else C.EXIT_ARG

        if getattr(args, "cmd", None) is None:
            # no subcommand -> Web UI mode (matches the Go tool default)
            return self._run_web()

        if args.cmd == "help":
            parser.print_help()
            return C.EXIT_OK

        args.force = force
        args.yes = yes
        code = C.EXIT_IO
        try:
            code = self._dispatch(args, parser)
            return code
        except C.ObfError as e:
            print(e.message, file=sys.stderr)
            code = e.code
            return code
        except OSError as e:
            print("Error: %s" % e, file=sys.stderr)
            return C.EXIT_IO
        except KeyboardInterrupt:
            print("Interrupted.", file=sys.stderr)
            return C.EXIT_IO
        finally:
            self._audit(args, code)
            self._ledger(args, code)

    def _dispatch(self, args, parser: argparse.ArgumentParser) -> int:
        cmd = args.cmd
        if cmd == "repair":
            return H.cmd_repair(args)
        if cmd == "fix":
            if args.mode == "block0":
                return H.cmd_fix_block0(args)
            print("Error: fix requires a mode (block0)", file=sys.stderr)
            return C.EXIT_ARG
        if cmd == "unload":
            return self._dispatch_mode(args, args.mode, {
                "block": H.cmd_unload_block,
                "table": H.cmd_unload_table,
                "user": H.cmd_unload_user,
                "segment": H.cmd_unload_segment,
            }, "unload")
        if cmd == "dict":
            return self._dispatch_mode(args, args.dmode, {
                "scan": H.cmd_dict_scan,
                "bootstrap": H.cmd_dict_bootstrap,
                "tables": H.cmd_dict_tables,
            }, "dict")
        if cmd == "ctl":
            return self._dispatch_mode(args, args.cmode, {
                "parse": H.cmd_ctl_parse,
            }, "ctl")
        if cmd == "extent":
            return self._dispatch_mode(args, args.emode, {
                "scan": H.cmd_extent_scan,
                "list": H.cmd_extent_list,
            }, "extent")
        if cmd == "asm":
            return self._dispatch_mode(args, args.amode, {
                "disk": H.cmd_asm_disk,
                "scan": H.cmd_asm_scan,
                "extract": H.cmd_asm_extract,
            }, "asm")
        handler = self.HANDLERS.get(cmd)
        if handler is None:
            print("Error: unknown command: %s" % cmd, file=sys.stderr)
            return C.EXIT_ARG
        return handler(args)

    @staticmethod
    def _dispatch_mode(args, mode, routes: Dict[str, object], group: str) -> int:
        handler = routes.get(mode)
        if handler is None:
            print("Error: %s requires a mode (%s)"
                  % (group, "/".join(routes)), file=sys.stderr)
            return C.EXIT_ARG
        return handler(args)

    # ---------------------------------------------------------------- audit
    # commands whose invocation is worth recording (repairs / recovery / any
    # operation that reads evidence or writes target files)
    _AUDITED = {
        "repair", "tailchk", "checksum", "modify", "cvn", "dbname", "tsname",
        "tsn", "fno", "rfn", "ckpscn", "crsscn", "rlsscn", "copyscn",
        "copy", "backup", "restorehdr", "fill", "initfake", "rebuildhdr",
        "dbv", "unload", "dict", "extent", "asm", "scandev", "recoverdev",
        "fixblock0", "mybinlog", "mypitr", "myscan", "mycheck",
        "mycarve", "myfix", "mysql-recover", "linux-recover", "disk-recover", "recover-any",
        "markcorrupt", "undeltab", "undeluser", "undeldict", "undelbootstrap",
        "scantab", "pgcarve", "dmtables", "recover-deleted",
    }
    # commands that record their own detailed audit entry (avoid duplicates)
    _AUDITED_SELF = {"myflash", "pgrecover", "pgwal", "pgtables",
                     "dmscan", "dmtables", "dmrecover", "dmfixredo", "kbdiagnose",
                     "recover-any", "mysql-recover", "unload"}

    def _audit(self, args, code: int) -> None:
        """Record an audited CLI command into the operation trail."""
        try:
            from core.audit import record
            cmd = getattr(args, "cmd", "")
            if cmd in self._AUDITED_SELF or cmd not in self._AUDITED:
                return
            mode = getattr(args, "mode", None) or getattr(args, "dmode", None) \
                or getattr(args, "emode", None) or getattr(args, "amode", None) \
                or ""
            params = {k: v for k, v in vars(args).items()
                      if k not in ("cmd", "force", "yes") and v not in ("", None)
                      and not isinstance(v, argparse.Namespace)}
            if cmd == "recover-deleted":
                params.pop("dsn", None)
                params.pop("before_dsn", None)
            record(action=cmd + ((" " + str(mode)) if mode else ""),
                   params=params, ok=(code == C.EXIT_OK),
                   message="exit=%d" % code, user=os.environ.get("USER", ""),
                   source="cli",
                   target=str(getattr(args, "file", "")
                              or getattr(args, "path", "")
                              or getattr(args, "paths", "")))
        except Exception:                                  # pragma: no cover
            pass

    # ------------------------------------------------------- recovery ledger
    # Commands that actually produce recovered rows / artifacts.  Diagnostics,
    # licensing, dictionary browsing and pure queries are intentionally out:
    # the ledger is about recovered data, not about every invocation.
    _LEDGER_CMDS: Dict[str, str] = {
        "unload": "oracle", "scandev": "oracle", "recoverdev": "oracle",
        "scantab": "oracle", "undeltab": "oracle", "undeluser": "oracle",
        "workflow": "oracle", "recover-any": "mixed", "dual": "mixed",
        "myscan": "mysql", "mycarve": "mysql", "mysql-recover": "mysql",
        "myflash": "mysql", "mypitr": "mysql",
        "pgrecover": "pg", "pgwal": "pg", "pgcarve": "pg",
        "kbrecover": "kingbase", "kbwal": "kingbase",
        "dmscan": "dm", "dmrecover": "dm",
        "linux-recover": "fs", "disk-recover": "fs",
    }

    def _ledger(self, args, code: int) -> None:
        """Append one detailed record for every *successful* CLI recovery.

        CLI handlers do not return a structured result (they print to stdout),
        so the ledger is built from the parsed namespace + the artifacts that
        appeared on disk: source evidence, output paths, sizes, line counts
        and md5.  Best-effort - never fails the command.
        """
        try:
            if code != C.EXIT_OK:
                return
            cmd = getattr(args, "cmd", "")
            engine = self._LEDGER_CMDS.get(cmd)
            if not engine:
                return
            from core import recovery_store as RS
            ns = {k: v for k, v in vars(args).items()
                  if k not in ("cmd", "force", "yes") and v not in ("", None)
                  and not isinstance(v, argparse.Namespace)}
            outputs = RS.outputs_from_result(ns)
            src = []
            for k in ("file", "path", "paths", "binlog", "pgdata", "target"):
                src.extend(RS.as_paths(ns.get(k)))
            tokens = [str(t) for t in (ns.get("kwargs") or [])]
            kv: Dict[str, str] = {}
            for tok in tokens:
                if "=" not in tok:
                    continue
                key, val = tok.split("=", 1)
                ku = key.upper()
                kv[ku] = val                 # structured, searchable params
                if ku in ("FILE", "TARGET", "BINLOG", "PGDATA", "PATH"):
                    src.extend(RS.as_paths(val))
                elif ku in ("OUTPUT", "OUT", "OUTDIR", "STREAM", "DIR",
                            "CTL", "SEGMENTS", "SAMPLES"):
                    outputs.extend(RS.as_paths(val))
            params = dict(ns)
            params.update(kv)
            mode = (getattr(args, "mode", None)
                    or getattr(args, "dmode", None) or "")
            action = cmd + ((" " + str(mode)) if mode else "")
            if cmd == "dual":
                bare = [t for t in tokens if "=" not in t]
                action = "dual:" + str(ns.get("name") or
                                       (bare[0] if bare else "?"))
            upper = [t.upper() for t in tokens]
            preview = (any(t.startswith("PREVIEW=1")
                           or t.startswith("PROBE_ONLY=1") for t in upper)
                       or bool(getattr(args, "probe_only", False)))
            RS.record_recovery(
                engine, action, origin="cli",
                user=os.environ.get("USER", ""),
                db=str(ns.get("db") or ns.get("DB") or ""),
                table=str(ns.get("table") or ns.get("TABLE")
                          or ns.get("name") or ""),
                source_files=RS.unique_paths(src),
                outputs=RS.unique_paths(outputs), params=params,
                status="preview" if preview else "success",
                started=getattr(self, "_t0", None))
        except Exception:                                  # pragma: no cover
            pass

    # ----------------------------------------------------------------- web
    def _run_web(self) -> int:
        from web.server import WebServer
        server = WebServer(host="0.0.0.0", port=8080)
        try:
            # blocking serve: start() alone spawns a daemon thread and would
            # let the process exit immediately (web flash-exit bug)
            server.serve_forever()
        except C.ObfError as e:
            print(e.message, file=sys.stderr)
            return e.code
        except KeyboardInterrupt:
            server.stop()
        return C.EXIT_OK
