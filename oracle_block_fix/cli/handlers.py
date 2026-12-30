"""cli.handlers: thin implementations for every CLI command.

Each handler receives the argparse Namespace and returns an exit code.
Formatting stays aligned with the Go baseline (English strings).
"""
from __future__ import annotations

import os
import stat
import struct
import sys
import time
from pathlib import Path
from typing import Dict, Tuple

from core import constants as C
from core.blockio import BlockIO
from core.header import DatafileHeader
from core.oracle import OracleBlock
from repair.engine import RepairEngine
from repair.modify import ModifyEngine
from recovery.dictrec import DictRecovery  # noqa: F401 (used by undel*)
from recovery.expparse import ExpParser
from recovery.recoverdev import RecoverDev
from recovery.scandev import BlockScanner
from recovery.unloader import Unloader


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
def open_io(path: str, block_size: int = 0, endian: str = ">",
            force: bool = False, *, read_only: bool = False) -> BlockIO:
    io = BlockIO(path, block_size=block_size, endian=endian, force=force)
    io.open(read_only=read_only)
    return io


def parse_kwargs(tokens, allowed):
    """Parse trailing KEY=VALUE / FORCE tokens into a dict (upper-cased keys)."""
    kw = {}
    for t in tokens or []:
        if "=" in t:
            k, v = t.split("=", 1)
            k = k.upper()
            if k not in allowed:
                raise C.ArgError("Error: unknown option: %s" % t)
            kw[k] = v
        elif t.upper() == "FORCE":
            kw["FORCE"] = True
        else:
            raise C.ArgError("Error: unexpected argument: %s" % t)
    return kw


def _parse_int_arg(value, name: str) -> int:
    try:
        return C.parse_int(value)
    except C.ArgError:
        raise C.ArgError("Error: invalid %s: %r" % (name, value))


def _vote_endian(path: str, blksize: int) -> str:
    """Pick the byte order from surviving data blocks.

    Used when the datafile header is destroyed: BlockIO's default is big
    endian, which silently mis-parses little-endian files (x86) and makes a
    rebuilt header useless for row recovery.  Votes by parsing data blocks
    with each order and trusting the one that yields valid kcbh structures.
    """
    from core.rowdata import TableDataBlock
    votes = {"<": 0, ">": 0}
    try:
        size = os.path.getsize(path)
    except OSError:
        return ">"
    bs = blksize or 8192
    n = min(size // bs, 500)
    if n < 3:
        return ">"
    with open(path, "rb") as fh:
        for i in range(2, n):
            fh.seek(i * bs)
            raw = fh.read(bs)
            if len(raw) < bs:
                break
            for e in ("<", ">"):
                odb = TableDataBlock(raw, bs, e)
                if odb.valid:
                    votes[e] += 1
    return "<" if votes["<"] > votes[">"] else ">"


# ---------------------------------------------------------------------------
# info group
# ---------------------------------------------------------------------------
def cmd_capabilities(args) -> int:
    """Standardized capability matrix - the product self-check entry.

    每项能力：固定命令、固定参数名、固定输出契约、离线/无日志行为、回归状态。"""
    from core.capabilities import capability_matrix
    m = capability_matrix()
    print("AIDBM standardized capabilities: %d (engines: %s)"
          % (m["count"], ", ".join(m["engines"])))
    print("standard row header: %s" % ",".join(m["std_header"]))
    for eng, caps in m["engines"].items():
        print("\n[%s]" % eng)
        for c in caps:
            flag = "offline" if c["offline"] else "online "
            log = "" if not c["needs_log"] else "  (needs log)"
            print("  %-16s %-7s%s %s" % (c["id"], flag, log, c["desc"]))
            print("  %-26s %s" % ("", c["cmd"]))
    d = m.get("dual") or {}
    if d:
        print("\nWeb/CLI dual entry: %d capabilities "
              "(%d dedicated Web endpoints, %d via /api/dual)"
              % (d["total"], d["web_dedicated"], d["web_bridge"]))
        print("  %-26s %s" % ("", d["cli"]))
        print("  %-26s %s" % ("", d["parity"]))
    print("\nall capabilities are regression-guarded by tests/test_capabilities.py")
    return C.EXIT_OK


def cmd_recovery_plan(args) -> int:
    """Print an evidence-gated recovery plan; never executes a recovery path."""
    import json

    from recovery.scenario_planner import EVIDENCE_KEYS, plan_recovery

    allowed = {key.upper() for key in EVIDENCE_KEYS}
    raw = parse_kwargs(getattr(args, "evidence", []), allowed)
    evidence = {}
    for key, value in raw.items():
        normalized = str(value).strip().lower()
        if normalized not in ("true", "false"):
            raise C.ArgError("Error: %s must be true or false" % key.lower())
        evidence[key.lower()] = normalized == "true"
    try:
        result = plan_recovery(args.engine, args.scenario, evidence)
    except (TypeError, ValueError) as exc:
        raise C.ArgError("Error: %s" % exc)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return C.EXIT_OK


def cmd_recovery_probe(args) -> int:
    """Discover local recovery artifacts without connecting or modifying data."""
    import json
    from recovery.evidence_probe import probe_evidence

    try:
        result = probe_evidence(args.engine, args.root)
    except (OSError, TypeError, ValueError, RuntimeError) as exc:
        raise C.ArgError("Error: %s" % exc)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return C.EXIT_OK


def cmd_recoveries(args) -> int:
    """Detailed recovery ledger - CLI mirror of ``POST /api/recoveries``.

    Reads the exact same JSONL the Web "恢复记录" panel renders, so a CLI
    query and a Web query can never disagree about what was recovered.
    """
    import json

    from core import recovery_store as RS

    # argparse-style attributes (native CLI) and KEY=VALUE tokens (the
    # /api/dual bridge) must resolve to the same query - no entry drift.
    kw = {k.upper(): v for k, v in
          _kv_tokens(getattr(args, "kwargs", [])).items()}

    def opt(attr: str, key: str, default: str = "") -> str:
        v = getattr(args, attr, "")
        return v if v not in ("", None) else kw.get(key, default)

    fmt = str(opt("format", "FORMAT", "table") or "table").lower()
    if fmt not in ("table", "json"):
        fmt = "table"
    if (getattr(args, "backfill", False)
            or str(kw.get("BACKFILL", "")).lower() in ("1", "true", "yes", "on")):
        res = RS.backfill_run_dirs()
        print("AIDBM recovery ledger backfill: %d run dir(s) scanned, "
              "%d added, %d skipped"
              % (res["scanned"], len(res["added"]), res["skipped"]))
        print("legacy entries record only what still exists on disk "
              "(size / lines / md5); source evidence, params and row counts "
              "were not recorded at the time and stay unknown.")
        for rid_ in res["added"][:20]:
            print("  + " + rid_)
        for err in res["errors"][:10]:
            print("  ! " + err, file=sys.stderr)
        return C.EXIT_OK
    rid = opt("id", "ID")
    if rid:
        rec = RS.get_record(rid)
        if rec is None:
            print("Error: unknown recovery id: %s" % rid, file=sys.stderr)
            return C.EXIT_ARG
        if fmt == "json":
            print(json.dumps(rec, ensure_ascii=False, indent=2))
        else:
            print(RS.manifest_text(rec))
        return C.EXIT_OK
    try:
        limit = min(max(int(opt("limit", "LIMIT", 100) or 100), 1), 500)
    except (TypeError, ValueError):
        limit = 100
    records = RS.list_records(limit,
                             engine=opt("engine", "ENGINE"),
                             action=opt("action", "ACTION"),
                             status=opt("status", "STATUS"))
    if fmt == "json":
        print(json.dumps({"records": records, "summary": RS.summary()},
                         ensure_ascii=False, indent=2))
        return C.EXIT_OK
    s = RS.summary()
    print("AIDBM recovery ledger: %d run(s) / %d success / %d row(s) / "
          "%d byte(s)" % (s["total"], s["success"], s["rows"], s["bytes"]))
    print("ledger: %s" % s["ledger"])
    print("%-19s %-21s %-9s %-9s %-24s %-9s %s"
          % ("time", "id", "status", "engine", "action", "rows", "output"))
    for r in records:
        out = (r.get("outputs") or [{}])[0]
        print("%-19s %-21s %-9s %-9s %-24s %-9s %s"
              % (r.get("ts", ""), r.get("id", ""), r.get("status", ""),
                 r.get("engine", ""), str(r.get("action", ""))[:24],
                 "-" if r.get("rows") is None else r.get("rows"),
                 out.get("path", "(no file)")))
    print("\ndetail: aidbm recoveries --id <ID> [--format json]")
    return C.EXIT_OK


def cmd_version(args) -> int:
    print("%s v%s" % (C.PROG, C.VERSION))
    print(C.COPYRIGHT)
    print("Python %s" % sys.version.split()[0])
    return C.EXIT_OK


def _info_directory(dir_path: str) -> int:
    """Offline inventory of a directory: identify datafiles by their header.

    No extension filtering - a renamed .dbf is still a datafile.  This is the
    first step when SYSTEM is gone and only business files remain.
    """
    import os
    names = sorted(n for n in os.listdir(dir_path)
                   if os.path.isfile(os.path.join(dir_path, n)))
    found = []
    for name in names:
        p = os.path.join(dir_path, name)
        try:
            io = open_io(p)
            try:
                hdr = DatafileHeader(io.read_block(1))
                if not hdr.is_valid_header():
                    continue
                found.append((getattr(hdr, "fno", 0), name,
                              getattr(hdr, "tnm", "") or
                              "ts#%s" % getattr(hdr, "tsn", "?"),
                              p, io.block_size))
            finally:
                io.close()
        except Exception:
            continue                       # not a datafile / too small / torn
    print("physical datafile inventory [dir: %s]" % dir_path)
    print("%-6s %-30s %-22s %-6s %s"
          % ("file#", "name", "tablespace", "blksz", "path"))
    for fno, name, ts, p, bs in found:
        print("%-6s %-30s %-22s %-6s %s" % (fno, name[:30], str(ts)[:22],
                                             bs, p))
    print("total: %d file(s) in dir, %d Oracle datafile(s)"
          % (len(names), len(found)))
    if not found:
        print("[WARN] no Oracle datafile identified - header broken / not a "
              "datafile / wrong directory")
    elif any("SYSTEM" in str(f[2]).upper() for f in found):
        print("note: SYSTEM tablespace present -> the dictionary is "
              "available; use NAME=... SYSTEM=... for the standard path")
    else:
        print("note: only business tablespaces -> no-dictionary direct "
              "unload applies (unload table <file> ALL=1)")
    return C.EXIT_OK


def cmd_info(args) -> int:
    import os
    if os.path.isdir(args.file):
        return _info_directory(args.file)
    io = open_io(args.file)
    try:
        hdr = DatafileHeader(io.read_block(1))
        print("File: %s" % io.path)
        print("  size: %d bytes, blocks: %d, block size: %d, endian: %s"
              % (io.file_size(), io.num_blocks(), io.block_size,
                 "big" if io.endian == ">" else "little"))
        if hdr.is_valid_header():
            print(hdr.format_info())
        else:
            print("Error: block 1 is not a datafile header (type=0x%02x)"
                  % hdr.block.type)
            print("Hint: run 'fix block0 FILE=%s BLKSIZE=%d' to write the OS "
                  "header (block 0)." % (io.path, io.block_size))
        if args.block is not None:
            ob = io.read_block(args.block)
            print("\nBlock %d:" % args.block)
            print("  frmt=%d type=0x%02x(%s) rdba=0x%08X scn=%d seq=%d "
                  "flg=0x%02x chkval=0x%04X"
                  % (ob.frmt, ob.type, C.BLOCK_TYPES.get(ob.type, "unknown"),
                     ob.rdba, ob.scn(), ob.seq, ob.flg, ob.chkval))
            print("  tailchk: 0x%08X (computed 0x%08X) %s"
                  % (ob.tailchk_actual(), ob.tailchk_value(),
                     "OK" if ob.check_tailchk() else "ERR"))
            print("  checksum: 0x%04X (computed 0x%04X) %s"
                  % (ob.chkval, ob.compute_checksum(),
                     "OK" if ob.check_checksum() else "ERR"))
    finally:
        io.close()
    return C.EXIT_OK


def cmd_hexdump(args) -> int:
    io = open_io(args.file)
    try:
        data = io.read_raw(args.block)
        for line in C.format_hexdump(data, base_offset=args.block * io.block_size):
            print(line)
    finally:
        io.close()
    return C.EXIT_OK


def cmd_rdba(args) -> int:
    val = _parse_int_arg(args.hex, "rdba")
    rfile = val >> 22
    block = val & 0x3FFFFF
    print("rdba is : 0x%08x" % val)
    print("rfile=%d block=%d" % (rfile, block))
    return C.EXIT_OK


def cmd_makerdba(args) -> int:
    text = args.rfile_block
    parts = text.replace(",", " ").split()
    if len(parts) != 2:
        raise C.ArgError("Error: makerdba expects <rfile,block>")
    rfile = _parse_int_arg(parts[0], "rfile")
    block = _parse_int_arg(parts[1], "block")
    rdba = (rfile << 22) | block
    print("rdba=0x%08X (rfile=%d, block=%d)" % (rdba, rfile, block))
    return C.EXIT_OK


def cmd_parsenum(args) -> int:
    text = args.hex.lower().replace("0x", "").replace(" ", "")
    if len(text) % 2:
        raise C.ArgError("Error: odd number of hex digits")
    try:
        raw = bytes.fromhex(text)
    except ValueError:
        raise C.ArgError("Error: invalid hex: %r" % (args.hex,))
    print("%s = %s" % (args.hex, C.decode_oracle_number(raw)))
    return C.EXIT_OK


def cmd_guess(args) -> int:
    path = Path(args.file)
    if not path.exists():
        raise C.ObfIOError("Error: file not found: %s" % path)
    fsize = path.stat().st_size

    # 1) authoritative probe: a real datafile header (kcbh type 0x0B at
    #    offset bs, rdba block#==1, cross-checked with block 2) or a legacy
    #    OS header (acid magic) pins block size, endianness and layout.
    try:
        probe_io = BlockIO(str(path))
        probe_io.open()
        p_bs, p_endian, p_layout = probe_io.probe()
        probe_io.close()
    except (C.ObfError, OSError):
        p_bs, p_endian, p_layout = 0, ">", "legacy"
    if p_bs and p_layout == "oracle":
        print("We guess the block size is : %d bytes" % p_bs)
        print("endian: %s" % ("big" if p_endian == ">" else "little"))
        print("layout: oracle (real datafile header, type=0x0B)")
        return C.EXIT_OK

    # 2) fallback: statistical scan for files whose header block is damaged
    hits_total = []
    for bs in C.BLOCK_SIZES:
        if fsize < bs * 2:
            continue
        for endian in (">", "<"):
            with open(path, "rb") as f:
                hits = 0
                n = min(10, fsize // bs)
                for bno in range(1, n):
                    f.seek(bno * bs)
                    data = f.read(bs)
                    if len(data) < 20:
                        continue
                    try:
                        ob = OracleBlock(data, bs, endian)
                    except Exception:
                        continue
                    if ob.type in C.BLOCK_TYPES and ob.type != 0:
                        if ob.check_tailchk() and ob.check_checksum():
                            hits += 1
                hits_total.append((bs, endian, hits))
    hits_total.sort(key=lambda x: x[2], reverse=True)
    best = hits_total[0] if hits_total else None
    if best and best[2] >= 2:
        print("We guess the block size is : %d bytes" % best[0])
        print("endian: %s" % ("big" if best[1] == ">" else "little"))
        return C.EXIT_OK
    print("cannot determine block size")
    return C.EXIT_IO


def cmd_dbv(args) -> int:
    io = open_io(args.file)
    try:
        eng = RepairEngine(io, interactive=False)
        stats = eng.scan_all()
        print("tailchk error: %d, checksum error: %d, rdba error: %d, "
              "soft corrupted: %d"
              % (stats["tailchk"], stats["checksum"], stats["rdba"],
                 stats["soft"]))
    finally:
        io.close()
    return C.EXIT_OK


# ---------------------------------------------------------------------------
# repair group
# ---------------------------------------------------------------------------
def cmd_repair(args) -> int:
    io = open_io(args.file, force=getattr(args, "force", False))
    try:
        eng = RepairEngine(io, interactive=not getattr(args, "yes", False))
        if args.mode == "block":
            if not args.blocks:
                stats = eng.scan_all()
                print("tailchk error: %d, checksum error: %d, rdba error: %d, "
                      "soft corrupted: %d"
                      % (stats["tailchk"], stats["checksum"], stats["rdba"],
                         stats["soft"]))
                return C.EXIT_OK
            for bno in args.blocks:
                res = eng.fix_block(bno, auto_confirm=args.yes)
                _print_repair_result(res)
        elif args.mode == "blkscn":
            hdr = DatafileHeader(io.read_block(1))
            if not args.blocks:
                args.blocks = list(range(1, io.num_blocks()))
            for bno in args.blocks:
                res = eng.fix_blkscn(bno)
                _print_repair_result(res, scn=True)
    finally:
        io.close()
    return C.EXIT_OK


def _print_repair_result(res: dict, scn: bool = False) -> None:
    bno = res["block"]
    if res["status"] == "OK":
        print("block %d: OK" % bno)
        return
    before = res.get("before", {})
    after = res.get("after", {})
    if scn:
        print("block %d: SCN %s -> %s (%s)"
              % (bno, res.get("before"), res.get("after"), res.get("note", "")))
        return
    print("block %d: FIXED (backup: %s)" % (bno, res.get("backup", "")))
    for k in ("tailchk", "checksum", "rdba"):
        print("  %s: %s -> %s" % (k, before.get(k), after.get(k)))


def cmd_tailchk(args) -> int:
    io = open_io(args.file, force=getattr(args, "force", False))
    try:
        ob = io.read_block(args.block)
        old = ob.tailchk_actual()
        ob.fix_tailchk()
        io.check_write_permission()
        io.backup_block(args.block, io.read_raw(args.block))
        io.write_block(args.block, ob.data, backup=False)
        print("Updating tailchk from %#08x to computed value %#08x"
              % (old, ob.tailchk_value()))
    finally:
        io.close()
    return C.EXIT_OK


def cmd_checksum(args) -> int:
    io = open_io(args.file, force=getattr(args, "force", False))
    try:
        ob = io.read_block(args.block)
        old = ob.chkval
        ob.fix_checksum()
        io.check_write_permission()
        io.backup_block(args.block, io.read_raw(args.block))
        io.write_block(args.block, ob.data, backup=False)
        print("NEW chkval_kcbh: compute chkval is: %#04x (was %#04x)"
              % (ob.chkval, old))
    finally:
        io.close()
    return C.EXIT_OK


# ---------------------------------------------------------------------------
# modify group
# ---------------------------------------------------------------------------
def _modify_header_field(args, field: str) -> int:
    io = open_io(args.file, force=getattr(args, "force", False))
    try:
        eng = ModifyEngine(io)
        res = eng.modify(1, field, args.value)
        print("block %d: %s = %s (backup: %s)"
              % (res["block"], res["field"], res["value"], res["backup"]))
    finally:
        io.close()
    return C.EXIT_OK


def cmd_modify(args) -> int:
    io = open_io(args.file, force=getattr(args, "force", False))
    try:
        eng = ModifyEngine(io)
        res = eng.modify(args.block, args.field, args.value)
        print("block %d: %s = %s (kind=%s, backup: %s)"
              % (res["block"], res["field"], res["value"], res["kind"],
                 res["backup"]))
    finally:
        io.close()
    return C.EXIT_OK


def cmd_cvn(args) -> int:
    return _modify_header_field(args, "cvn")


def cmd_dbname(args) -> int:
    return _modify_header_field(args, "dbname")


def cmd_tsname(args) -> int:
    return _modify_header_field(args, "tsname")


def cmd_tsn(args) -> int:
    return _modify_header_field(args, "tsn")


def cmd_fno(args) -> int:
    return _modify_header_field(args, "fno")


def cmd_rfn(args) -> int:
    return _modify_header_field(args, "rfn")


# ---------------------------------------------------------------------------
# SCN group
# ---------------------------------------------------------------------------
def cmd_ckpscn(args) -> int:
    return _set_scn(args, "ckpscn")


def cmd_crsscn(args) -> int:
    return _set_scn(args, "crsscn")


def cmd_rlsscn(args) -> int:
    return _set_scn(args, "rlsscn")


def _set_scn(args, kind: str) -> int:
    io = open_io(args.file, force=getattr(args, "force", False))
    try:
        eng = ModifyEngine(io)
        res = eng.set_scn(kind, args.scn)
        print("%s: field=%s scn=%d (backup: %s)"
              % (kind, res["field"], res["scn"], res["backup"]))
    finally:
        io.close()
    return C.EXIT_OK


def cmd_copyscn(args) -> int:
    src = open_io(args.src)
    dst = open_io(args.dst, force=getattr(args, "force", False))
    try:
        eng = ModifyEngine(dst)
        res = eng.copy_scn(src)
        print("dst checkpoint SCN/Time updated to src values, fuzz=%d"
              % res["fuzz"])
        print("csc=%d cpc_time=%d (backup: %s)"
              % (res["csc"], res["cpc_time"], res["backup"]))
    finally:
        src.close()
        dst.close()
    return C.EXIT_OK


# ---------------------------------------------------------------------------
# file group
# ---------------------------------------------------------------------------
def cmd_copy(args) -> int:
    src = open_io(args.src)
    dst = open_io(args.dst, block_size=src.block_size, endian=src.endian,
                  force=getattr(args, "force", False))
    try:
        data = src.read_raw(args.src_blk)
        dst.check_write_permission()
        dst.backup_block(args.dst_blk, dst.read_raw(args.dst_blk))
        dst.write_block(args.dst_blk, data, backup=False)
        print("copied block %d from %s to block %d of %s"
              % (args.src_blk, src.path, args.dst_blk, dst.path))
    finally:
        src.close()
        dst.close()
    return C.EXIT_OK


def cmd_backup(args) -> int:
    io = open_io(args.file)
    try:
        data = io.read_raw(args.block)
        if getattr(args, "output", None):
            out = Path(args.output)
            out.parent.mkdir(parents=True, exist_ok=True)
            with open(out, "wb") as f:
                f.write(data)
            print("backup written: %s" % out)
        else:
            path = io.backup_block(args.block, data)
            print("backup written: %s" % path)
    finally:
        io.close()
    return C.EXIT_OK


def cmd_restorehdr(args) -> int:
    backup_path = Path(args.backup)
    if not backup_path.exists():
        raise C.ObfIOError("Error: backup file not found: %s" % backup_path)
    with open(backup_path, "rb") as f:
        data = f.read()
    io = open_io(args.target, force=getattr(args, "force", False))
    try:
        if len(data) < io.block_size:
            raise C.ObfIOError("Error: backup too small for target block size %d"
                               % io.block_size)
        io.check_write_permission()
        io.backup_block(1, io.read_raw(1))
        io.write_block(1, data[:io.block_size], backup=False)
        print("block 1 header restored to %s" % io.path)
    finally:
        io.close()
    return C.EXIT_OK


def cmd_fill(args) -> int:
    target = C.parse_size(args.size)
    path = Path(args.file)
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "wb") as f:
            f.truncate(target)
        print("created %s (%d bytes)" % (path, target))
        return C.EXIT_OK
    cur = path.stat().st_size
    if target <= cur:
        print("file already %d bytes (>= %d), nothing to do" % (cur, target))
        return C.EXIT_OK
    with open(path, "rb+") as f:
        f.seek(cur)
        remaining = target - cur
        chunk = b"\x00" * min(1024 * 1024, max(1, remaining))
        while remaining > 0:
            w = min(len(chunk), remaining)
            f.write(chunk[:w])
            remaining -= w
    print("extended %s to %d bytes" % (path, target))
    return C.EXIT_OK


def cmd_fitsize(args) -> int:
    io = open_io(args.file, force=getattr(args, "force", False))
    try:
        eng = ModifyEngine(io)
        res = eng.fitsize()
        print("kccfhfsz at offset 44 set to %d (backup: %s)"
              % (res["fsz"], res["backup"]))
    finally:
        io.close()
    return C.EXIT_OK


def cmd_initfake(args) -> int:
    kw = parse_kwargs(args.kwargs, {"DBNAME", "TSNAME", "FNO", "RFN", "TSN",
                                    "DBID", "VERS", "CVN", "SWV"})
    io = open_io(args.file, force=getattr(args, "force", False))
    try:
        eng = ModifyEngine(io)
        res = eng.initfake({
            "dbname": kw.get("DBNAME", "FAKE"),
            "tsname": kw.get("TSNAME", "SYSTEM"),
            "fno": kw.get("FNO", "1"),
            "rfn": kw.get("RFN", kw.get("FNO", "1")),
            "tsn": kw.get("TSN", "0"),
            "dbi": kw.get("DBID", "0"),
            "vers": kw.get("VERS", ""),
            "cvn": kw.get("CVN", ""),
            "swv": kw.get("SWV", ""),
        })
        print("fake header written to block 1 (backup: %s)" % res["backup"])
        print("dbname=%s tsname=%s dbi=0x%08X fno=%d rfn=%d tsn=%d fsz=%d bsz=%d"
              % (res["dbname"], res["tsname"], res["dbi"], res["fno"],
                 res["rfn"], res["tsn"], res["fsz"], res["bsz"]))
        print("cvn=0x%08X swv=0x%08X (%s) version=%s"
              % (res["cvn"], res["swv"],
                 res["vers"] or C.DEFAULT_VERSION_PROFILE,
                 C.version_from_cvn(res["cvn"])))
    finally:
        io.close()
    return C.EXIT_OK


def cmd_fix_block0(args) -> int:
    kw = parse_kwargs(args.kwargs, {"FILE", "BLKSIZE"})
    path = kw.get("FILE") or getattr(args, "file", None)
    if not path:
        raise C.ArgError("Error: fix block0 requires FILE=<path>")
    blksize = int(kw.get("BLKSIZE", "8192"))
    io = open_io(path, block_size=blksize, force=getattr(args, "force", False))
    try:
        data = bytearray(b"\x00" * io.block_size)
        # 36-byte OS header (best-effort): acid + bsz + zero filler
        struct.pack_into(">I", data, 0, 1)
        struct.pack_into(">I", data, 4, blksize)
        ob = OracleBlock(bytes(data), io.block_size, io.endian)
        ob.fix_checksum()
        io.check_write_permission()
        io.backup_block(0, io.read_raw(0))
        io.write_block(0, ob.data, backup=False)
        print("OS header (block 0) rebuilt: %s (blocksize=%d, checksum=0x%04X)"
              % (io.path, blksize, ob.chkval))
    finally:
        io.close()
    return C.EXIT_OK


# ---------------------------------------------------------------------------
# diagnostics group
# ---------------------------------------------------------------------------
def cmd_dumpsys(args) -> int:
    io = open_io(args.file)
    try:
        hdr = DatafileHeader(io.read_block(1))
        if not hdr.is_valid_header():
            raise C.ObfIOError("Error: block 1 is not a datafile header (type=0x%02x)"
                               % hdr.block.type)
        print("# Create Control File SQL")
        print("CREATE CONTROLFILE REUSE DATABASE %s NORESETLOGS NOARCHIVELOG "
              "MAXLOGFILES 16 MAXLOGDATAFILES 32 MAXINSTANCES 8 "
              "MAXLOGHISTORY 292" % hdr.dbnx)
        print("LOGFILE GROUP 1 '/u01/app/oracle/oradata/%s/redo01.log' SIZE 200M,"
              % hdr.dbnx)
        print("       GROUP 2 '/u01/app/oracle/oradata/%s/redo02.log' SIZE 200M,"
              % hdr.dbnx)
        print("       GROUP 3 '/u01/app/oracle/oradata/%s/redo03.log' SIZE 200M"
              % hdr.dbnx)
        print("DATAFILE")
        print("  '%s' SIZE %dM," % (io.path, max(1, hdr.fsz * hdr.bsz // (1024 * 1024))))
        print("  ;")
        print()
        print("# DSR SCRIPT")
        print('ALTER SYSTEM SET "_system_trig_enabled"=FALSE SCOPE=memory;')
        print("ALTER SYSTEM SET job_queue_processes=0 SCOPE=memory;")
        print("ALTER DATABASE OPEN UPGRADE;")
        print("# demo: use RMAN or the following to recover each datafile")
        print("SQL> recover datafile %d;" % hdr.fno)
        print("SQL> alter database open;")
    finally:
        io.close()
    return C.EXIT_OK


def _dump_generic(args, kind: str) -> int:
    kw = parse_kwargs(args.kwargs, {"OUTPUT"})
    # real dump formats first: classic exp (EXPORT:V) / Data Pump (MPFILE:V)
    with open(args.file, "rb") as f:
        magic = f.read(16)
    from recovery.expparse import RealDumpParser, EXP_MAGIC, DPUMP_MAGIC
    if magic.startswith(EXP_MAGIC) or magic.startswith(DPUMP_MAGIC):
        res = RealDumpParser(args.file, output=kw.get("OUTPUT", "")).parse()
        # Data Pump (MPFILE:V) only exposes the header, so charset fields are
        # absent; classic exp (EXPORT:V) carries both charset id and name.
        if res.get("charset") is not None:
            print("real %s dump: version=%s charset=%s (id=%d) tables=%d"
                  % (res["kind"], res["version"], res["charset"],
                     res.get("charset_id", 0), res["tables_found"]))
        else:
            print("real %s dump: version=%s tables=%d"
                  % (res["kind"], res["version"], res["tables_found"]))
        for t in res["tables"][:50]:
            print("  CREATE TABLE %s (at offset %d)" % (t["name"], t["offset"]))
        if res.get("note"):
            print("note: %s" % res["note"])
        if res.get("csv"):
            print("csv: %s" % res["csv"])
        if res.get("undecodable_identifiers"):
            print("warning: %d table identifiers could not be decoded" % res["undecodable_identifiers"])
            return C.EXIT_IO
        return C.EXIT_OK
    parser = ExpParser(args.file, output=kw.get("OUTPUT", ""))
    res = parser.parse()
    print("%s done: %d tables OK, %d failed, output dir %s"
          % (kind, res["tables_ok"], res["tables_failed"], res["output"]))
    for failure in res["failures"]:
        print("  table %s: %s" % (failure["name"], failure["reason"]))
        if failure["csv"]:
            print("  partial csv: %s" % failure["csv"])
    return C.EXIT_IO if res["tables_failed"] else C.EXIT_OK


def cmd_dumpexp(args) -> int:
    return _dump_generic(args, "dumpexp")


def cmd_dumppump(args) -> int:
    return _dump_generic(args, "dumppump")


def cmd_rebuildhdr(args) -> int:
    kw = parse_kwargs(args.kwargs, {"VERS", "DBNAME", "TSNAME", "FNO", "RFN",
                                    "TSN", "DBID", "CSC", "CRS", "RLS",
                                    "RLC", "CRT", "STA", "AUTO", "BLKSIZE",
                                    "ENDIAN"})
    # a destroyed header defeats block-size auto-detection, so BLKSIZE= is
    # the reliable way to pin it down
    blksize = _parse_int_arg(kw["BLKSIZE"], "BLKSIZE") if kw.get("BLKSIZE") else 0
    endian = str(kw.get("ENDIAN", "") or "").strip()
    if endian:
        endian = "<" if endian.upper().startswith("L") else ">"
    else:
        # a destroyed header also defeats endian auto-detection; vote from
        # the surviving data blocks instead of silently assuming big endian
        endian = _vote_endian(args.file, blksize)
        print("rebuildhdr: endian auto-voted from surviving blocks: %s "
              "(override with ENDIAN=LITTLE|BIG)" %
              ("little" if endian == "<" else "big"))
    io = open_io(args.file, block_size=blksize, endian=endian,
                 force=getattr(args, "force", False))
    try:
        eng = ModifyEngine(io)
        res = eng.rebuildhdr({k.lower(): v for k, v in kw.items()})
        print("rebuildhdr: full datafile header written to block 1 "
              "(backup: %s)" % res["backup"])
        print("  dbname=%s tsname=%s dbi=0x%08X fno=%d rfn=%d tsn=%d "
              "fsz=%d bsz=%d"
              % (res["dbname"], res["tsname"], res["dbi"], res["fno"],
                 res["rfn"], res["tsn"], res["fsz"], res["bsz"]))
        print("  cvn=0x%08X swv=0x%08X version=%s csc=%d crs=%d rls=%d"
              % (res["cvn"], res["swv"], C.version_from_cvn(res["cvn"]),
                 res["csc"], res["crs"], res["rls"]))
        if res["auto"]:
            print("  AUTO: fno/rfn harvested from %d surviving data block(s)"
              % res["guessed_blocks"])
        print("  header valid: %s" % ("yes" if res["valid"] else "NO"))
    finally:
        io.close()
    return C.EXIT_OK


def cmd_scandev(args) -> int:
    paths = [t for t in args.args if "=" not in t and t.upper() != "FORCE"]
    kw_tokens = [t for t in args.args if t not in paths]
    kw = parse_kwargs(kw_tokens, {"BLKSIZE", "MAXBLK", "OUTPUT", "MINBLKS",
                                  "ENDIAN", "AUSIZE", "TAIL"})
    if not paths:
        raise C.ArgError("Error: scandev requires at least one path")
    endian_text = kw.get("ENDIAN", "BIG")
    endian = ">"
    if endian_text.upper().startswith("L"):
        endian = "<"
    scanner = BlockScanner(
        endian=endian,
        blksize=_parse_int_arg(kw.get("BLKSIZE", "8192"), "BLKSIZE"),
        maxblk=_parse_int_arg(kw.get("MAXBLK", "0"), "MAXBLK"),
        minblks=_parse_int_arg(kw.get("MINBLKS", "0"), "MINBLKS"),
        ausize=_parse_int_arg(kw.get("AUSIZE", "0"), "AUSIZE"),
        tail=kw.get("TAIL", "STRICT").upper() != "RELAXED",
    )
    stats = scanner.scan(paths, output=kw.get("OUTPUT", ""))
    print("scan complete: blocks_scanned=%d classified=%d fragments=%d "
          "dup_blocks=%d copies=%d rejected=%d contentdiff=%d gap_filled=%d"
          % (stats["blocks_scanned"], stats["classified"], stats["fragments"],
             stats["dup_blocks"], stats["copies"], stats["rejected"],
             stats["contentdiff"], stats["gap_filled"]))
    return C.EXIT_OK


def cmd_recoverdev(args) -> int:
    kw = parse_kwargs(args.kwargs, {"ID", "DBNAME", "OUTPUT",
                                    "SKIPENCRYPTED", "ENTROPY"})
    skip_enc = kw.get("SKIPENCRYPTED", "").lower() in ("1", "yes", "true")
    rec = RecoverDev(
        args.scan_json,
        id=_parse_int_arg(kw["ID"], "ID") if kw.get("ID") else None,
        dbname=kw.get("DBNAME", ""),
        output=kw.get("OUTPUT", ""),
        skip_encrypted=skip_enc,
        entropy_limit=float(kw["ENTROPY"]) if kw.get("ENTROPY") else 7.8,
    )
    res = rec.rebuild()
    print("Recovered: %s (%s, %d blocks, %d KB)"
          % (res["output"], args.scan_json, res["blocks"], res["size_kb"]))
    if res.get("header_restored"):
        print("file header (kcvfh, block 1) restored from scan - the rebuilt "
              "file carries its own block size")
    if res.get("skipped_encrypted"):
        print("skipped %d encrypted-looking block(s) (entropy > %.2f) - "
              "left zero-filled"
              % (res["skipped_encrypted"], res["entropy_limit"]))
    if res["missing"]:
        print("WARN: %s missing %d of %d blocks (recovered %d, remaining gaps "
              "zero-filled)"
              % (res["output"], res["missing"], res["blocks"],
                 res["recovered_blocks"]))
    return C.EXIT_OK


def cmd_scantab(args) -> int:
    kw = parse_kwargs(args.kwargs, {"OUTPUT"})
    io = open_io(args.file)
    try:
        rec = DictRecovery(io)
        rows = rec.scantab(output=kw.get("OUTPUT", ""))
        for r in rows:
            print("blk=%d off=%d flag=0x%02x lock=%d cols=%d %s"
                  % (r["blk"], r["off"], r["flag"], r["lock"], r["cols"],
                     r["name"]))
        print("scantab: %d row(s) found" % len(rows))
    finally:
        io.close()
    return C.EXIT_OK


def _undel_generic(args, tag: str) -> int:
    kw = parse_kwargs(args.kwargs, {"DIR", "FORCE"})
    force = bool(kw.get("FORCE")) or bool(getattr(args, "force", False))
    io = open_io(args.file, force=force)
    try:
        rec = DictRecovery(io, force=force)
        if tag == "dict":
            res = rec.undel_dict(output_dir=kw.get("DIR", ""), force=force)
            print("undeldict: rows_found=%d deleted=%d recovered=%d (csv %s)"
                  % (sum(r["rows_found"] for r in res.values()
                         if isinstance(r, dict)),
                     sum(r["deleted"] for r in res.values() if isinstance(r, dict)),
                     res["total_recovered"], res["tab"]["csv"]))
        else:
            res = rec.undel_tab(output_dir=kw.get("DIR", ""), force=force) \
                if tag == "tab" else \
                (rec.undel_user(output_dir=kw.get("DIR", ""), force=force)
                 if tag == "user" else
                 rec.undel_bootstrap(output_dir=kw.get("DIR", ""), force=force))
            print("undel%s: rows_found=%d deleted=%d recovered=%d csv=%s"
                  % (tag, res["rows_found"], res["deleted"], res["recovered"],
                     res["csv"]))
            if res["deleted"] and not force:
                print("Note: deleted rows found; add FORCE to write them back "
                      "to the datafile.")
    finally:
        io.close()
    return C.EXIT_OK


def cmd_undeltab(args) -> int:
    return _undel_generic(args, "tab")


def cmd_undeluser(args) -> int:
    return _undel_generic(args, "user")


def cmd_undelbootstrap(args) -> int:
    return _undel_generic(args, "bootstrap")


def cmd_undeldict(args) -> int:
    return _undel_generic(args, "dict")


# ---------------------------------------------------------------------------
# unload / dict group (row-level recovery)
# ---------------------------------------------------------------------------
_UNLOAD_KW = {"TYPES", "COLS", "DDL", "CHARSET", "NCHARSET", "BLOBMAX",
              "OUTPUT", "FORMAT", "DELETED", "OBJ", "NAME", "OWNER",
              "LIMIT", "DIR", "BLOCKS", "SEGHD", "SYSTEM", "SCN", "ALL",
              "SEGMENTS"}


def _parse_scn(text: str) -> Tuple[int, int]:
    """SCN=min-max / SCN=min -> (min, max); either bound 0 = unbounded."""
    text = str(text).strip().replace(",", "-")
    try:
        if "-" in text:
            lo, hi = text.split("-", 1)
            return int(lo or 0), int(hi or 0)
        return int(text or 0), 0
    except ValueError:
        raise C.ArgError("Error: invalid SCN range: %r (use MIN-MAX)" % (text,))


def _dict_from_system(path: str):
    """Offline dictionary from a standalone SYSTEM datafile."""
    from recovery.oradict import OracleDict
    od = OracleDict(path)
    od.load()
    return od


def _parse_types(text: str) -> List[int]:
    try:
        return [int(x) for x in text.replace(",", " ").split() if x]
    except ValueError:
        raise C.ArgError("Error: invalid TYPES list: %r" % (text,))


def _unload_layout(kw):
    """Resolve (colnames, types, charset, blob_limit) for a cold datafile.

    DDL= is the no-SYSTEM workflow: the original CREATE TABLE becomes column
    names + Oracle type codes.  COLS=/TYPES= override individual parts.  A
    forced charset is honoured exactly; an unknown name is rejected because
    silently decoding GBK bytes as UTF-8 produces plausible-looking garbage.
    """
    from core import rowdata as R
    from core.rowdata import resolve_charset
    from recovery.ddl import parse_ddl
    colnames = None
    types = None
    if kw.get("DDL"):
        spec = parse_ddl(kw["DDL"])
        colnames = list(spec["columns"])
        types = list(spec["types"])
        print("ddl: %s (%d columns)" % (spec["name"], len(colnames)))
        for w in spec["warnings"]:
            print("warning: %s" % w)
    if kw.get("COLS"):
        colnames = [c.strip().strip('"') for c in
                    str(kw["COLS"]).replace(";", ",").split(",")
                    if c.strip()]
    if kw.get("TYPES"):
        types = _parse_types(kw["TYPES"])
    if colnames and types and len(colnames) != len(types):
        print("warning: %d column name(s) vs %d type(s); the first %d "
              "column(s) use the given types, the rest auto-detect"
              % (len(colnames), len(types),
                 min(len(colnames), len(types))))
    charset = None
    if kw.get("CHARSET"):
        try:
            charset = resolve_charset(kw["CHARSET"])
        except ValueError as e:
            raise C.ArgError("Error: %s" % e)
        print("charset: %s (forced, no auto-detection)" % charset)
    blob_limit = 0
    if kw.get("BLOBMAX"):
        try:
            blob_limit = int(kw["BLOBMAX"])
        except ValueError:
            raise C.ArgError("Error: invalid BLOBMAX: %r" % kw["BLOBMAX"])
        if blob_limit < 1:
            raise C.ArgError("Error: BLOBMAX must be >= 1")
    ncharset = None
    if kw.get("NCHARSET"):
        try:
            ncharset = resolve_charset(kw["NCHARSET"])
        except ValueError as e:
            raise C.ArgError("Error: %s" % e)
        print("ncharset: %s (national charset, forced)" % ncharset)
    elif types and any(t in (R.TYPE_NCHAR, R.TYPE_NVARCHAR2)
                       for t in types):
        print("warning: layout has NCHAR/NVARCHAR2 columns but no NCHARSET=; "
              "NLS_NCHAR_CHARACTERSET differs from CHARSET= - "
              "decoded text may be wrong")
    return colnames, types, charset, blob_limit, ncharset


def _print_unload_result(res: dict) -> None:
    print("unloaded %d row(s) from %d/%d table block(s) (deleted skipped: %d)"
          % (res["rows"], res["blocks_hit"], res["blocks_scanned"],
             res["deleted_skipped"]))
    if res.get("chained"):
        print("chained rows reassembled: %d (row pieces merged by nrid)"
              % res["chained"])
    if res.get("orphans"):
        print("WARNING: %d orphan row piece(s) skipped; re-run over the "
              "whole segment to find their heads"
              % res["orphans"])
    if res.get("rejected"):
        print("WARNING: rejected row evidence: " + ", ".join(
            "%s=%d" % (reason, count) for reason, count in sorted(res["rejected"].items())))
    if res.get("layout_mismatch"):
        print("WARNING: %d row(s) have a column count different from the "
              "supplied DDL/COLS layout - short rows were padded, long rows "
              "kept; verify against the primary key before import"
              % res["layout_mismatch"])
    if not res.get("blocks_hit"):
        # Hit=0 is easy to misread as "no rows": the blocks may be index
        # leaf blocks (IOT), bitmap/free-space blocks or unformatted blocks.
        print("NOTE: no table data block (Oracle block type 0x06) in this "
              "range - nothing to unload. Index-organized tables (IOT) keep "
              "rows in index leaf blocks (type 0x0a) and are NOT supported "
              "by block scraping yet; bitmap (0x20-0x23) and unformatted "
              "blocks hold no rows.")
    elif not res.get("rows") and res.get("deleted_skipped"):
        print("NOTE: %d row(s) are marked deleted in these blocks; add "
              "DELETED=1 to unload them." % res["deleted_skipped"])
    print("output: %s" % res["output"])
    if res.get("ctl"):
        print("control file: %s" % res["ctl"])


def cmd_unload_block(args) -> int:
    kw = parse_kwargs(args.kwargs, _UNLOAD_KW)
    colnames, types, charset, blob_limit, ncharset = _unload_layout(kw)
    scn_min, scn_max = _parse_scn(kw["SCN"]) if kw.get("SCN") else (0, 0)
    limit = _parse_int_arg(kw["LIMIT"], "LIMIT") if kw.get("LIMIT") else 0
    if limit < 0:
        raise C.ArgError("Error: LIMIT must be nonnegative")
    io = open_io(args.file, read_only=True)
    try:
        u = Unloader(io, ncharset=ncharset)
        objd = _parse_int_arg(kw["OBJ"], "OBJ") if kw.get("OBJ") else None
        res = u.unload_blocks(
            args.start, args.end or 0,
            objd=objd,
            with_objd=(objd is None),
            output=kw.get("OUTPUT", ""),
            fmt=kw.get("FORMAT", "csv"),
            types=types,
            colnames=colnames,
            include_deleted=kw.get("DELETED", "").lower() in ("1", "yes", "true"),
            limit=limit,
            scn_min=scn_min, scn_max=scn_max,
            charset=charset, blob_limit=blob_limit,
        )
        _print_unload_result(res)
        from core.audit import record as _ar
        _ar(action="unload-block", source="cli", user=_cli_user(),
            target=args.file, ok=True,
            detail={"blocks": "%s-%s" % (args.start, args.end or "end"),
                    "rows": res.get("rows"),
                    "deleted_skipped": res.get("deleted_skipped"),
                    "output": res.get("output"),
                    "include_deleted":
                        kw.get("DELETED", "").lower() in ("1", "yes", "true")})
    finally:
        io.close()
    return C.EXIT_IO if res.get("rejected") or res.get("orphans") else C.EXIT_OK


def cmd_unload_table(args) -> int:
    kw = parse_kwargs(args.kwargs, _UNLOAD_KW)
    colnames, types, charset, blob_limit, ncharset = _unload_layout(kw)
    scn_min, scn_max = _parse_scn(kw["SCN"]) if kw.get("SCN") else (0, 0)
    io = open_io(args.file, read_only=True)
    try:
        u = Unloader(io, ncharset=ncharset)
        objd = None
        label = kw.get("NAME", "")
        all_objects = str(kw.get("ALL", "")).lower() in ("1", "yes", "true")
        if kw.get("OBJ"):
            objd = _parse_int_arg(kw["OBJ"], "OBJ")
        elif kw.get("NAME") and kw.get("SYSTEM"):
            # dictionary from a standalone SYSTEM datafile (offline join)
            with _dict_from_system(kw["SYSTEM"]) as od:
                rec, dict_cols = od.find_table(kw["NAME"])
                objd = int(rec["dataobj"])
                label = "%s.%s" % (rec["owner"], rec["name"])
                print("offline dictionary: %s" % kw["SYSTEM"])
                if od.charset:
                    print("database charset: %s" % od.charset)
                print("table: %s (obj#=%d dataobj#=%d rows=%s ts=%s file#=%d)"
                      % (label, rec["obj"], objd,
                         rec["rowcnt"] or "?", rec["ts"] or "?",
                         rec["file#"] or "?"))
                if colnames is None:
                    colnames = dict_cols
                print("columns: %s" % ", ".join(colnames or dict_cols))
        elif kw.get("NAME"):
            _, objd, dict_cols = u.find_object(kw["NAME"])
            if colnames is None:
                colnames = dict_cols
            if colnames:
                print("columns: %s" % ", ".join(colnames))
        elif all_objects:
            # Dictionary-free last resort: only the cold data file remains.
            # Every table block is unloaded, tagged with its on-disk object
            # id so the operator can split the rows later.  No table names,
            # no column names and no type inference are claimed.
            print("no-dictionary scan: no OBJ/NAME/SYSTEM supplied; "
                  "unloading every table block with _OBJD")
            if colnames:
                print("note: column names/types come from DDL=/COLS=; "
                      "table names and the SYSTEM dictionary are unavailable")
            else:
                print("note: table and column names are unavailable offline; "
                      "rows are raw column values, IOT/bitmap/unformatted "
                      "blocks are not decoded")
        else:
            raise C.ArgError("Error: unload table requires OBJ=<dataobj> "
                             "or NAME=<table> (or ALL=1 for a "
                             "dictionary-free full scan)")
        label = label or ("ALL_OBJECTS" if objd is None
                          else "TABLE_%d" % objd)
        res = u.unload_blocks(
            2, 0, objd=objd, with_objd=(objd is None),
            output=kw.get("OUTPUT", ""),
            fmt=kw.get("FORMAT", "csv"),
            types=types,
            colnames=colnames,
            include_deleted=kw.get("DELETED", "").lower() in ("1", "yes", "true"),
            limit=_parse_int_arg(kw["LIMIT"], "LIMIT") if kw.get("LIMIT") else 0,
            table_label=label.upper(),
            scn_min=scn_min, scn_max=scn_max,
            charset=charset, blob_limit=blob_limit,
        )
        if objd is not None:
            print("data object id: %d" % objd)
        _print_unload_result(res)
        if str(kw.get("SEGMENTS", "0")).lower() in ("1", "yes", "true"):
            base = Path(kw.get("OUTPUT") or (label.lower() + "_rows.csv"))
            seg_path = base.with_name(base.stem + ".segments.csv")
            smp_path = base.with_name(base.stem + ".samples.csv")
            segs, smps = u.scan_segments(
                2, 0, samples=5, charset=charset, blob_limit=blob_limit)
            u.write_segments_csv(seg_path, segs, smp_path, smps)
            print("segments: %d (rows=%d, no-rows=%d)"
                  % (len(segs), sum(int(s["rows"]) for s in segs),
                     sum(1 for s in segs if s["status"] == "NO_ROWS")))
            for s in segs:
                print("  dataobj# %-8s blocks=%-6s rows=%-8s cols=%-4s %s"
                      % (s["objd"], s["blocks"], s["rows"],
                         s["cols"], s["status"]))
            print("written: %s" % seg_path)
            print("written: %s" % smp_path)
    finally:
        io.close()
    return C.EXIT_IO if res.get("rejected") or res.get("orphans") else C.EXIT_OK


def cmd_unload_user(args) -> int:
    kw = parse_kwargs(args.kwargs, _UNLOAD_KW)
    if not kw.get("OWNER"):
        raise C.ArgError("Error: unload user requires OWNER=<owner id>")
    owner = _parse_int_arg(kw["OWNER"], "OWNER")
    limit = _parse_int_arg(kw["LIMIT"], "LIMIT") if kw.get("LIMIT") else 0
    outdir = kw.get("DIR", ".")
    io = open_io(args.file, read_only=True)
    try:
        u = Unloader(io)
        tables = u.find_user_tables(owner)
        if limit:
            tables = tables[:limit]
        if not tables:
            print("no tables found for owner=%d" % owner)
            return C.EXIT_OK
        _, obj_to_dataobj, obj_to_cols = u.dict_maps()
        total = 0
        partial = False
        for name, obj, dataobj in tables:
            objd = obj_to_dataobj.get(obj, dataobj)
            res = u.unload_blocks(
                2, 0, objd=objd,
                output=str(Path(outdir) / ("%d_%s.csv" % (owner, name))),
                fmt=kw.get("FORMAT", "csv"),
                types=_parse_types(kw["TYPES"]) if kw.get("TYPES") else None,
                colnames=obj_to_cols.get(obj),
                include_deleted=kw.get("DELETED", "").lower() in ("1", "yes", "true"),
                table_label=name,
            )
            total += res["rows"]
            if res.get("rejected") or res.get("orphans"):
                partial = True
                _print_unload_result(res)
            print("  %s (obj=%d dataobj=%d): %d row(s) -> %s"
                  % (name, obj, objd, res["rows"], res["output"]))
        print("unload user: %d table(s), %d row(s) total" % (len(tables), total))
    finally:
        io.close()
    return C.EXIT_IO if partial else C.EXIT_OK


def cmd_dict_scan(args) -> int:
    kw = parse_kwargs(args.kwargs, _UNLOAD_KW)
    io = open_io(args.file)
    try:
        u = Unloader(io)
        scan = u.dict_scan(output=kw.get("OUTPUT", ""))
        counts = scan["counts"]
        print("dict scan: obj$=%d tab$=%d col$=%d unclassified=%d"
              % (counts["obj$"], counts["tab$"], counts["col$"],
                 counts["unclassified"]))
        shown = 0
        for kind, rows in (("obj$", scan["objs"]), ("tab$", scan["tabs"])):
            for r in rows:
                if shown >= 200:
                    print("... (more rows in OUTPUT csv)")
                    break
                if kind == "obj$":
                    print("  %s blk=%d slot=%d obj=%s name=%s owner=%s%s"
                          % (kind, r["blk"], r["slot"], r["obj"], r["name"],
                             r["owner"],
                             " DELETED" if r["deleted"] else ""))
                else:
                    print("  %s blk=%d slot=%d obj=%s dataobj=%s%s"
                          % (kind, r["blk"], r["slot"], r["obj"],
                             r["dataobj"],
                             " DELETED" if r["deleted"] else ""))
                shown += 1
        if kw.get("OUTPUT"):
            print("csv: %s" % kw["OUTPUT"])
    finally:
        io.close()
    return C.EXIT_OK


def cmd_dict_bootstrap(args) -> int:
    kw = parse_kwargs(args.kwargs, _UNLOAD_KW)
    if kw.get("BLOCKS"):
        blocks = [int(x) for x in kw["BLOCKS"].replace(",", " ").split() if x]
    else:
        blocks = [2, 3, 4, 5]
    io = open_io(args.file)
    try:
        u = Unloader(io)
        rows = u.dict_bootstrap(blocks)
        for r in rows:
            mark = " DELETED" if r["deleted"] else ""
            print("blk=%d slot=%d obj=%s cc=%d%s" % (
                r["blk"], r["slot"], r["obj"], r["cc"], mark))
            if r["text"]:
                print("  %s" % r["text"][:200])
        print("dict bootstrap: %d row(s) from blocks %s" % (len(rows), blocks))
    finally:
        io.close()
    return C.EXIT_OK


def cmd_dict_tables(args) -> int:
    """dict tables: user-table listing from a standalone SYSTEM datafile
    (system schemas filtered, BIN$ recyclebin tables marked, row counts
    from tab$ statistics)."""
    kw = parse_kwargs(args.kwargs, {"ALL", "RECYCLEBIN", "LIMIT"})
    include_system = kw.get("ALL", "").lower() in ("1", "yes", "true")
    include_recycle = kw.get("RECYCLEBIN", "").lower() in ("1", "yes", "true")
    with _dict_from_system(args.file) as od:
        info = od.info()
        print("offline dictionary: %s" % args.file)
        if od.charset:
            print("database charset: %s (from PROPS$)" % od.charset)
        print("users: %d | tablespaces: %d | data files: %d | tables: %d "
              "(recyclebin: %d)"
              % (info["users_total"], info["tablespaces"], info["files"],
                 info["tables_total"], info["recyclebin_total"]))
        tables = od.table_list(include_system=include_system,
                               include_recyclebin=True)
        shown = 0
        for r in tables:
            if r["recyclebin"] and not include_recycle:
                continue
            if kw.get("LIMIT") and shown >= _parse_int_arg(kw["LIMIT"],
                                                           "LIMIT"):
                print("... (%d more, use LIMIT=)" % (len(tables) - shown))
                break
            mark = " [BIN$ recyclebin]" if r["recyclebin"] else ""
            print("  %-24s %-30s obj#=%-8d dataobj#=%-8d rows=%-10s "
                  "ts=%s file#=%s%s%s"
                  % (r["owner"], r["name"], r["obj"], r["dataobj"],
                     r["rowcnt"] if r["rowcnt"] else "-",
                     r["ts"] or "-", r["file#"] or "-", mark,
                     " DELETED" if r["deleted"] else ""))
            shown += 1
        print("dict tables: %d table(s) listed" % shown)
    return C.EXIT_OK


def _ctl_diff(cf, dir_path: str) -> None:
    """Compare the control-file inventory with the files actually on disk."""
    import os
    import re

    def base(n):
        return re.split(r"[\\/]", str(n))[-1].lower()

    expected = {}
    for fno, name in list(cf.datafiles) + list(cf.tempfiles):
        expected[base(name)] = (fno, name)
    present = {}
    if os.path.isdir(dir_path):
        for n in sorted(os.listdir(dir_path)):
            p = os.path.join(dir_path, n)
            if os.path.isfile(p):
                present[n.lower()] = p
    else:
        print("[WARN] DIR=%s is not a directory - skipped comparison"
              % dir_path)
        return
    missing = sorted((fno, n) for key, (fno, n) in expected.items()
                     if key not in present)
    extra = sorted(p for key, p in present.items() if key not in expected)
    print("control-file inventory vs disk [dir: %s]" % dir_path)
    print("  recorded: %d  on disk: %d" % (len(expected), len(present)))
    print("  MISSING (%d) - in control file, absent on disk:" % len(missing))
    for fno, name in missing:
        print("    #%d %s" % (fno, name))
    print("  EXTRA (%d) - on disk, not in control file:" % len(extra))
    for p in extra:
        print("    %s" % p)
    print("  => %d datafile(s) present, %d missing"
          % (len(expected) - len(missing), len(missing)))


def cmd_ctl_parse(args) -> int:
    """ctl parse: read a control file copy offline - list data files /
    log files / temp files / tablespaces + DBID + db name.  DIR=<path>
    additionally compares the inventory with the files actually present."""
    from recovery.ctlfile import ControlFile
    cf = ControlFile(args.file)
    print("control file: %s (block size %d)"
          % (args.file, cf.block_size))
    if cf.dbname:
        print("database name: %s | DBID: %d" % (cf.dbname, cf.dbid))
    elif cf.dbid:
        print("database DBID: %d" % cf.dbid)
    print("data files (%d):" % len(cf.datafiles))
    for fno, name in cf.datafiles:
        print("  #%d %s" % (fno, name))
    print("temp files (%d):" % len(cf.tempfiles))
    for fno, name in cf.tempfiles:
        print("  #%d %s" % (fno, name))
    print("log files (%d):" % len(cf.logfiles))
    for grp, name in cf.logfiles:
        print("  group#%d %s" % (grp, name))
    print("tablespaces (%d):" % len(cf.tablespaces))
    for ts_no, name in cf.tablespaces:
        print("  ts#%d %s" % (ts_no, name))
    kw = parse_kwargs(getattr(args, "kwargs", None), ("DIR",))
    if kw.get("DIR"):
        _ctl_diff(cf, kw["DIR"])
    return C.EXIT_OK


# ---------------------------------------------------------------------------
# extent group (v1.2: truncate recovery via segment header extent maps)
# ---------------------------------------------------------------------------
def cmd_extent_scan(args) -> int:
    kw = parse_kwargs(args.kwargs, {"OUTPUT", "MAXBLK", "START", "END"})
    io = open_io(args.file)
    try:
        from recovery.extent import ExtentScanner
        esc = ExtentScanner(io)
        start = _parse_int_arg(kw["START"], "START") if kw.get("START") else 2
        end = _parse_int_arg(kw["END"], "END") if kw.get("END") else 0
        res = esc.scan(output=kw.get("OUTPUT", ""), start=start, end=end)
        print("extent scan: %d segment header(s) found" % res["count"])
        for s in res["segments"][:100]:
            print("  blk=%d type=%d(%s) ext_num=%s extents=%s first_dba=%s "
                  "blocks=%d"
                  % (s["blk"], s["seg_type"], s["type_name"], s["ext_num"],
                     s["extents"], s["first_dba"], len(s["blocks"])))
        if kw.get("OUTPUT"):
            print("csv: %s" % kw["OUTPUT"])
    finally:
        io.close()
    return C.EXIT_OK


def cmd_extent_list(args) -> int:
    kw = parse_kwargs(args.kwargs, {"SEGHD"})
    if not kw.get("SEGHD"):
        raise C.ArgError("Error: extent list requires SEGHD=<block>")
    seghd = _parse_int_arg(kw["SEGHD"], "SEGHD")
    io = open_io(args.file)
    try:
        from recovery.extent import ExtentScanner
        sh = ExtentScanner(io).parse_segment(seghd)
        print(sh.summary())
        if sh.valid:
            total = 0
            for e in sh.extents:
                print("  ext#%d dba=0x%08X (file=%d block=%d) length=%d"
                      % (e["ext"], e["dba"], e["file"], e["block"], e["length"]))
                total += e["length"]
            print("extent list: %d extent(s), %d block(s) total"
                  % (len(sh.extents), total))
    finally:
        io.close()
    return C.EXIT_OK


def cmd_unload_segment(args) -> int:
    kw = parse_kwargs(args.kwargs, _UNLOAD_KW)
    if not kw.get("SEGHD"):
        raise C.ArgError("Error: unload segment requires SEGHD=<segment "
                         "header block>")
    seghd = _parse_int_arg(kw["SEGHD"], "SEGHD")
    colnames, types, charset, blob_limit, ncharset = _unload_layout(kw)
    io = open_io(args.file, read_only=True)
    try:
        from recovery.extent import ExtentScanner
        esc = ExtentScanner(io)
        sh = esc.parse_segment(seghd)
        if not sh.valid:
            raise C.ObfIOError("Error: %s" % sh.summary())
        print(sh.summary())
        blocks = sh.extent_blocks()
        u = Unloader(io, ncharset=ncharset)
        scn_min, scn_max = _parse_scn(kw["SCN"]) if kw.get("SCN") else (0, 0)
        res = u.unload_block_list(
            blocks,
            objd=_parse_int_arg(kw["OBJ"], "OBJ") if kw.get("OBJ") else None,
            output=kw.get("OUTPUT", ""),
            fmt=kw.get("FORMAT", "csv"),
            types=types,
            colnames=colnames,
            include_deleted=kw.get("DELETED", "").lower() in ("1", "yes", "true"),
            limit=_parse_int_arg(kw["LIMIT"], "LIMIT") if kw.get("LIMIT") else 0,
            table_label="SEGMENT_%d" % seghd,
            scn_min=scn_min, scn_max=scn_max,
            charset=charset, blob_limit=blob_limit,
        )
        print("extent blocks: %d -> table blocks parsed: %d"
              % (res["blocks_requested"], res["blocks_hit"]))
        _print_unload_result(res)
    finally:
        io.close()
    return C.EXIT_IO if res.get("rejected") or res.get("orphans") else C.EXIT_OK


# ---------------------------------------------------------------------------
# asm group (v1.2: read-only disk header / AU scan / AU carving)
# ---------------------------------------------------------------------------
def cmd_asm_disk(args) -> int:
    from recovery.asm import AsmScanner
    disk, _f = AsmScanner.read_disk(args.path)
    print(disk.format_info())
    return C.EXIT_OK


def cmd_asm_scan(args) -> int:
    from recovery.asm import AsmScanner
    kw = parse_kwargs(args.kwargs, {"OUTPUT", "MAXAU"})
    scanner = AsmScanner(maxau=_parse_int_arg(kw["MAXAU"], "MAXAU")
                         if kw.get("MAXAU") else 0)
    res = scanner.scan(args.path, output=kw.get("OUTPUT", ""))
    d = res["disk"]
    print("disk: %s group=%s fg=%s ausize=%d aus=%d"
          % (d["dskname"], d["grpname"], d["fgname"], res["ausize"],
             res["aus_scanned"]))
    print("AU classification: metadata=%d oracle-data=%d unknown=%d"
          % (res["metadata_aus"], res["oracle_data_aus"], res["unknown_aus"]))
    if res["datafile_headers"]:
        print("datafile headers found:")
        for h in res["datafile_headers"]:
            print("  au=%d dbname=%s fno=%d rfn=%d tsn=%d tsname=%s "
                  "fsz=%d blocks bsz=%d"
                  % (h["au"], h["dbname"], h["fno"], h["rfn"], h["tsn"],
                     h["tsname"], h["fsz_blocks"], h["bsz"]))
    else:
        print("no datafile headers found in the scanned AUs")
    if kw.get("OUTPUT"):
        print("csv: %s" % kw["OUTPUT"])
    return C.EXIT_OK


def cmd_asm_extract(args) -> int:
    from recovery.asm import AsmScanner
    kw = parse_kwargs(args.kwargs, {"AUSTART", "AUCOUNT", "OUTPUT"})
    for req in ("AUSTART", "AUCOUNT", "OUTPUT"):
        if not kw.get(req):
            raise C.ArgError("Error: asm extract requires %s=..." % req)
    res = AsmScanner.extract(
        args.path,
        _parse_int_arg(kw["AUSTART"], "AUSTART"),
        _parse_int_arg(kw["AUCOUNT"], "AUCOUNT"),
        kw["OUTPUT"],
    )
    print("extracted %d byte(s) (AUs %d..%d, ausize=%d) -> %s"
          % (res["bytes"], res["au_start"],
             res["au_start"] + res["au_count"] - 1, res["ausize"],
             res["output"]))
    return C.EXIT_OK


def cmd_bbed(args) -> int:
    kw = parse_kwargs(args.kwargs, {"FILENAME", "BLOCKSIZE", "MODE",
                                    "LISTFILE"})
    filenames = []
    if kw.get("FILENAME"):
        filenames = [p for p in kw["FILENAME"].replace(",", " ").split() if p]
    blocksize = (_parse_int_arg(kw["BLOCKSIZE"], "BLOCKSIZE")
                 if kw.get("BLOCKSIZE") else 0)
    if kw.get("LISTFILE"):
        # BBED listfile format: '<path> <size>' per line (size ignored here;
        # block counts come from the files themselves)
        for line in Path(kw["LISTFILE"]).read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            filenames.append(line.split()[0])
    if not filenames:
        raise C.ArgError("Error: bbed requires FILENAME=<path>[,path2...]")
    from cli.bbed import BbedSession
    session = BbedSession(filenames, blocksize=blocksize,
                          mode=kw.get("MODE", "BROWSE"))
    try:
        return session.repl()
    finally:
        session.close()


def cmd_markcorrupt(args) -> int:
    io = open_io(args.file, force=getattr(args, "force", False))
    try:
        ob = io.read_block(args.block)
        io.check_write_permission()
        io.backup_block(args.block, ob.data)
        # corrupt both tailchk and chkval
        ob.data = ob.data[:-4] + struct.pack(io.endian + "I", 0xDEADBEEF)
        ob.data = ob.data[:16] + struct.pack(io.endian + "H", 0x0000) + ob.data[18:]
        io.write_block(args.block, ob.data, backup=False)
        print("marked block %d corrupt (tailchk=0xDEADBEEF chkval=0x0000)"
              % args.block)
    finally:
        io.close()
    return C.EXIT_OK


# ---------------------------------------------------------------------------
# debug group (only registered with --debug)
# ---------------------------------------------------------------------------
def cmd_damage1(args) -> int:
    percent = args.percent
    io = open_io(args.file, force=True)
    try:
        import random
        random.seed(0)
        n = io.num_blocks()
        count = max(1, int(n * percent / 100.0))
        for _ in range(count):
            bno = random.randint(1, n - 1)
            data = bytearray(io.read_raw(bno))
            for i in range(20, min(len(data), 20 + 64)):
                data[i] = random.randint(0, 255)
            io.write_block(bno, bytes(data), backup=False)
        print("damage1: corrupted %d block(s) of %d at %d%%" % (count, n, percent))
    finally:
        io.close()
    return C.EXIT_OK


def cmd_damage2(args) -> int:
    io = open_io(args.file, force=True)
    try:
        size = io.file_size()
        with open(io.path, "rb+") as f:
            f.seek(0)
            f.write(b"\x00" * min(256 * 1024, size))
        with open(io.path, "rb+") as f:
            f.seek(max(0, size - 1024 * 1024))
            f.write(b"\x00" * min(1024 * 1024, size))
        print("damage2: zeroed first 0.25MB and last 1MB of %s" % io.path)
    finally:
        io.close()
    return C.EXIT_OK


def cmd_testmarkdel(args) -> int:
    io = open_io(args.file, force=True)
    try:
        ob = io.read_block(1)
        io.check_write_permission()
        io.backup_block(1, ob.data)
        # toggle a marker byte in block 1 (test only)
        ob.data = ob.data[:15] + bytes([ob.data[15] ^ 0x01]) + ob.data[16:]
        ob.fix_checksum()
        io.write_block(1, ob.data, backup=False)
        print("testmarkdel: toggled marker byte in block 1")
    finally:
        io.close()
    return C.EXIT_OK


# ---------------------------------------------------------------------------
# MySQL recovery group (mybinlog / myflash / mypitr / myscan)
# ---------------------------------------------------------------------------
def _split_list(value: str) -> List[str]:
    return [x.strip() for x in (value or "").split(",") if x.strip()]


def _open_binlog_output(path, source, *, errors="strict"):
    # Test the open descriptor before truncation, including aliases to source.
    fd = os.open(path, os.O_WRONLY | os.O_CREAT, 0o666)
    try:
        target = os.fstat(fd)
        if os.path.samestat(source, target):
            raise ValueError("OUT points to the input binlog")
        if stat.S_ISREG(target.st_mode):
            os.ftruncate(fd, 0)
        return os.fdopen(fd, "w", encoding="utf-8", errors=errors)
    except BaseException:
        os.close(fd)
        raise


def cmd_mybinlog(args) -> int:
    """List / dump MySQL binlog events."""
    from mysqlrec.binlog import BinlogReader
    from mysqlrec.flashback import matches_table

    kw = parse_kwargs(getattr(args, "kwargs", None),
                      ("TYPE", "TABLE", "SCHEMA", "LIMIT", "POS", "END",
                       "ROWS", "OUT", "CHARSET"))
    only = [t.upper() for t in _split_list(kw.get("TYPE", ""))]
    out_lines: List[str] = []
    try:
        reader = BinlogReader(args.file, charset=kw.get("CHARSET") or "utf-8")
        reader.open()
    except Exception as e:
        print("Error: %s" % e)
        return C.EXIT_IO
    limit = int(kw.get("LIMIT", "0") or 0)
    shown = 0
    out = kw.get("OUT")
    fh = None
    try:
        if out:
            fh = _open_binlog_output(out, os.fstat(reader.fh.fileno()), errors="replace")
        for ev in reader.events(start_pos=int(kw.get("POS", "4") or 4),
                                stop_pos=(int(kw["END"]) if kw.get("END")
                                          else None)):
            if only and ev.type_name.upper() not in only:
                continue
            if not matches_table(ev, kw.get("TABLE", ""), kw.get("SCHEMA", "")):
                continue
            if fh:
                fh.write("%-14s %8d %8d  %s  %s\n"
                         % (ev.type_name, ev.start_pos, ev.end_pos,
                            ev.when, ev.statement or ev.table))
            else:
                out_lines.append("%-14s %8d %8d  %s  %s"
                                 % (ev.type_name, ev.start_pos, ev.end_pos,
                                    ev.when, ev.statement or ev.table))
            if ev.rows and kw.get("ROWS", "1") not in ("0", "no", "off"):
                for before, after in ev.rows:
                    if fh:
                        fh.write("    %-6s before=%s after=%s\n"
                                 % (ev.kind, before, after))
                    else:
                        out_lines.append("    %-6s before=%s after=%s"
                                         % (ev.kind, before, after))
            shown += 1
            if limit and shown >= limit:
                break
        if fh:
            fh.flush()
            print("written: %s" % kw["OUT"])
        out_lines.insert(0, "Binlog %s (server %s, checksum %d bytes)"
                         % (args.file, reader.server_version,
                            reader.checksum_len))
    except (OSError, ValueError) as e:
        print("Error: %s" % e)
        return C.EXIT_IO
    finally:
        if fh:
            fh.close()
        reader.close()
    text = "\n".join(out_lines)
    if not fh:
        print(text)
    if reader.framing_error:
        print("Error: %s" % reader.framing_error)
        return C.EXIT_IO
    return C.EXIT_OK


def cmd_myflash(args) -> int:
    """Generate transaction-gated MySQL flashback SQL from committed row events."""
    from mysqlrec.binlog import BinlogReader
    from mysqlrec.binlog_transactions import build_committed_undo
    from mysqlrec.flashback import forward_sql, stats, undo_sql

    kw = parse_kwargs(getattr(args, "kwargs", None),
                      ("TABLE", "SCHEMA", "COLS", "OUT", "POS", "END",
                       "MODE", "CHARSET", "STRICT"))
    mode = (kw.get("MODE") or "undo").lower()
    if kw.get("STRICT", "0") not in ("0", "1") or (
            kw.get("STRICT") == "1" and mode not in ("undo", "committed-undo")):
        print("Error: STRICT=1 requires undo or committed-undo")
        return C.EXIT_ARG
    try:
        reader = BinlogReader(args.file, charset=kw.get("CHARSET") or "utf-8")
        reader.open()
    except Exception as e:
        print("Error: %s" % e)
        return C.EXIT_IO
    try:
        # Preserve transaction markers and decoder failures; row-only filtering
        # would make commit/rollback and truncated-tail detection impossible.
        events = list(reader.events(start_pos=int(kw.get("POS", "4") or 4),
                                    stop_pos=(int(kw["END"]) if kw.get("END") else None)))
        framing_error = reader.framing_error
        source = os.fstat(reader.fh.fileno())
    finally:
        reader.close()
    cols = _split_list(kw.get("COLS", "")) or None
    row_events = [e for e in events if e.is_row_event()]
    if framing_error and mode in ("forward", "undo-unsafe"):
        print("Error: %s; refusing to emit SQL from an incomplete binlog stream" %
              framing_error)
        return C.EXIT_IO
    if mode in ("undo", "committed-undo"):
        report = build_committed_undo(events, cols=cols, table=kw.get("TABLE", ""),
                                      schema=kw.get("SCHEMA", ""))
        stmts = report["sql"]
        if framing_error:
            warning = "incomplete binlog stream: %s" % framing_error
            report.setdefault("stream_warnings", []).append(warning)
            stmts.insert(0, "-- WARNING: " + warning)
    elif mode == "forward":
        stmts = forward_sql(row_events, cols=cols, table=kw.get("TABLE", ""),
                            schema=kw.get("SCHEMA", ""))
        report = {"summary": {"row_events": len(row_events)},
                  "rejected_transactions": []}
    elif mode == "undo-unsafe":
        stmts = undo_sql(row_events, cols=cols, table=kw.get("TABLE", ""),
                         schema=kw.get("SCHEMA", ""))
        report = {"summary": {"row_events": len(row_events)},
                  "rejected_transactions": []}
    else:
        print("Error: MODE must be undo|committed-undo|forward|undo-unsafe")
        return C.EXIT_ARG
    rejected = report.get("rejected_transactions", [])
    warnings = report.get("stream_warnings", [])
    incomplete = kw.get("STRICT") == "1" and (
        warnings or any(tx["reason"] != "transaction explicitly rolled back" for tx in rejected))
    failed = bool(framing_error or incomplete)
    st = stats(row_events, kw.get("TABLE", ""), kw.get("SCHEMA", ""))
    output = "\n".join(stmts)
    out = kw.get("OUT")
    if out:
        try:
            with _open_binlog_output(out, source) as fh:
                fh.write(output + ("\n" if output else ""))
        except (OSError, ValueError) as e:
            print("Error: %s" % e)
            return C.EXIT_IO
        print("row changes: insert=%d update=%d delete=%d" %
              (st["insert"], st["update"], st["delete"]))
        print("transaction summary: %s" % report.get("summary", {}))
        print("rejected transactions: %d" % len(rejected))
        for item in rejected:
            print("quarantined %s: %s" % (item.get("token"), item.get("reason")))
        for warning in warnings:
            print("stream warning: %s" % warning)
        print("written: %s" % out)
    else:
        print(output)
        print("-- transaction report: %s" % report.get("summary", {}))
        for item in rejected:
            print("-- QUARANTINED %s: %s" % (item.get("token"), item.get("reason")))
        for warning in warnings:
            print("-- STREAM WARNING: %s" % warning)
    if framing_error:
        print("Error: %s" % framing_error)
    from core.audit import record as _ar
    _ar(action="myflash", source="cli", user=_cli_user(), target=args.file,
        ok=not failed, detail={"table": kw.get("TABLE", "") or None,
                         "schema": kw.get("SCHEMA", "") or None,
                         "insert": st["insert"], "update": st["update"],
                         "delete": st["delete"], "out": out or None,
                         "transaction_summary": report.get("summary", {}),
                         "rejected_transactions": len(rejected),
                         "mode": mode})
    return C.EXIT_IO if failed else C.EXIT_OK

def cmd_mypitr(args) -> int:
    """Locate TRUNCATE / DROP and emit a PITR recovery plan."""
    from mysqlrec.pitr import (binlog_chain, build_plan, render_plan,
                               render_script, scan_ddl)

    kw = parse_kwargs(getattr(args, "kwargs", None),
                      ("TABLE", "SCHEMA", "ACTION", "BACKUP", "POS", "OUT",
                       "MYSQL", "MYSQLBINLOG", "SCRIPT", "START"))
    # START=<binlog-file>:<pos> as recorded by the full backup
    start_file, start_pos = "", int(kw.get("POS", "4") or 4)
    if kw.get("START"):
        if ":" in kw["START"]:
            start_file, pos_s = kw["START"].rsplit(":", 1)
            start_pos = int(pos_s or 4)
        else:
            start_file = kw["START"]
    files = binlog_chain(args.file)
    hits = scan_ddl(files, schema=kw.get("SCHEMA", ""),
                    table=kw.get("TABLE", ""), action=kw.get("ACTION", ""))
    if not hits:
        print("no TRUNCATE / DROP event found in: %s"
              % ", ".join(files) or args.file)
        return C.EXIT_OK
    chunks = []
    for hit in hits:
        plan = build_plan(
            hit, files, backup_sql=kw.get("BACKUP", ""),
            start_pos=start_pos, start_file=start_file,
            mysql=kw.get("MYSQL", "mysql -uroot -p"),
            mysqlbinlog=kw.get("MYSQLBINLOG", "mysqlbinlog"))
        chunks.append(render_plan(plan))
        if kw.get("SCRIPT"):
            with open(kw["SCRIPT"], "w") as fh:
                fh.write(render_script(plan))
            chunks.append("script written: %s" % kw["SCRIPT"])
    text = "\n\n".join(chunks)
    out = kw.get("OUT")
    if out:
        with open(out, "w") as fh:
            fh.write(text + "\n")
        print("written: %s" % out)
    else:
        print(text)
    return C.EXIT_OK


_MYSQL_RAW_COLUMNS = ("_page", "_origin", "_heap_no", "_deleted",
                      "_format", "_length", "_text", "_hex")


def _myscan_output(path):
    if not path:
        return None
    return open(path, "x", newline="", encoding="utf-8")


def _myscan_pages(kw):
    if not kw.get("PAGES"):
        return None
    try:
        pages = [int(item) for item in _split_list(kw["PAGES"])]
        if not pages or any(not 0 <= page < 2**32 for page in pages):
            raise ValueError
    except ValueError:
        raise C.ArgError("Error: PAGES must contain nonnegative 32-bit page numbers") from None
    return list(dict.fromkeys(pages))


def _myscan_raw(args, kw, index_id=None) -> int:
    """No SDI, no COLS: emit raw InnoDB record bytes as evidence.

    Record boundaries come from the on-page heap chain (adjacent origins);
    the last record of a page uses a bounded window because the chain ends
    there.  Nothing is decoded into SQL types and no value is guessed.
    """
    import csv
    import re
    from mysqlrec.innodb import F_FIRST_USER, F_TRAILER, InnoDBError, InnodbScanner
    from mysqlrec.rowfmt import PH_HEAP_TOP, PH_N_DIR_SLOTS, PH_N_RECS

    pages = _myscan_pages(kw)
    try:
        scanner = InnodbScanner(
            args.file, page_size=int(kw.get("PAGESIZE", "16384")))
    except Exception as e:
        print("Error: %s" % e)
        return C.EXIT_IO
    try:
        include_deleted = (str(kw.get("ALL", "0")).lower()
                           in ("1", "yes", "true"))
        limit = int(kw.get("LIMIT", "0") or 0)
        hex_limit = max(32, int(kw.get("HEXBYTES", "512") or 512))
    except (TypeError, ValueError) as e:
        print("Error: invalid RAW option: %s" % e)
        return C.EXIT_ARG
    out = kw.get("OUT")
    try:
        fh = _myscan_output(out)
    except OSError as exc:
        print("Error: cannot create recovery output: %s" % exc, file=sys.stderr)
        return C.EXIT_IO
    aout = fh if fh is not None else sys.stdout
    n = 0
    rejected = False
    try:
        w = csv.writer(aout)
        if str(kw.get("CSV", "1")).lower() not in ("0", "no", "off"):
            w.writerow(list(_MYSQL_RAW_COLUMNS))
        for pn in (pages if pages is not None else scanner.index_pages()):
            try:
                pg = scanner.view_scan_page(pn, skip_corrupt=False, index_id=index_id)
                if pg is None:
                    continue
                recs = scanner._records_on_page(pg)
                slots, = struct.unpack_from(">H", pg, PH_N_DIR_SLOTS)
                heap_top, = struct.unpack_from(">H", pg, PH_HEAP_TOP)
                directory_start = len(pg) - F_TRAILER - 2 * slots
                if not F_FIRST_USER <= directory_start <= len(pg)-F_TRAILER:
                    raise InnoDBError("invalid page directory boundary")
                page_end = heap_top if F_FIRST_USER <= heap_top <= directory_start else directory_start
                recs = [rec for rec in recs if rec["origin"] < page_end]
                declared, = struct.unpack_from(">H", pg, PH_N_RECS)
                if len(recs) != declared:
                    rejected = True
                    print("Incomplete InnoDB page %d: record chain yielded %d of %d declared records"
                          % (pn, len(recs), declared), file=sys.stderr)
            except InnoDBError as exc:
                rejected = True
                print("Rejected InnoDB page %d: %s" % (pn, exc), file=sys.stderr)
                continue
            # The linked list is in key order, while record extents are
            # bounded by adjacent physical origins.
            origins = sorted({rec["origin"] for rec in recs})
            neighbors = dict(zip(origins, origins[1:]))
            for rec in recs:
                if rec["deleted"] and not include_deleted:
                    continue
                start = rec["origin"]
                hdr = 6 if rec["format"] == "redundant" else 5
                end = neighbors[start] - hdr if start in neighbors else start + 512
                end = max(start, min(end, page_end))
                raw = pg[start:end]
                text = "|".join(
                    m.group().decode("utf-8", "replace") for m in
                    re.finditer(rb"[\x20-\x7e\x80-\xff]{3,}", raw))[:512]
                hx = raw[:hex_limit].hex()
                if len(raw) > hex_limit:
                    hx += "...(%d bytes total)" % len(raw)
                w.writerow([pn, start, rec["heap_no"], rec["deleted"],
                            rec["format"], len(raw), text, hx])
                n += 1
                if limit and n >= limit:
                    break
            if limit and n >= limit:
                break
    finally:
        if fh is not None:
            fh.close()
    print("index pages: %d, raw records: %d"
          % (len(scanner.index_pages()), n), file=sys.stdout if out else sys.stderr)
    print("note: no column decoding; _hex is evidence, _text is a finding "
          "aid; the last physical record uses a bounded window",
          file=sys.stdout if out else sys.stderr)
    if out:
        print("written: %s" % out)
    from core.audit import record as _ar
    _ar(action="myscan-raw", source="cli", user=_cli_user(),
        target=args.file, ok=not rejected, detail={"records": n, "out": out or ""})
    return C.EXIT_IO if rejected else C.EXIT_OK


def cmd_myscan(args) -> int:
    """Salvage rows straight from InnoDB pages (no dictionary, no backup)."""
    import csv
    import json
    from mysqlrec.innodb import InnodbScanner, parse_columns

    kw = parse_kwargs(getattr(args, "kwargs", None),
                      ("COLS", "PK", "PAGESIZE", "LIMIT", "OUT", "ALL", "UNIQ",
                       "PAGES", "CSV", "DICT", "RAW", "HEXBYTES", "INDEX_ID"))
    index_id = _parse_int_arg(kw["INDEX_ID"], "INDEX_ID") if "INDEX_ID" in kw else None
    if index_id is not None and not 0 < index_id < 2**64:
        raise C.ArgError("INDEX_ID must be a positive 64-bit index id")
    dict_pk = int(kw.get("PK", "1") or 1)
    cols = None
    if kw.get("DICT", "0").lower() in ("1", "yes", "true") and not kw.get("COLS"):
        # DICT=1: take the column layout straight from the embedded SDI -
        # no hand-written COLS spec, so type-mismatch drift is impossible
        try:
            from mysqlrec.recover import SdiExtractor
            sd = SdiExtractor(
                args.file,
                page_size=int(kw.get("PAGESIZE", "0") or 0) or 16384)
            cols, dict_pk = sd.columns_for()
            print("dictionary: %d column(s), pk=%d (from embedded SDI)"
                  % (len(cols), dict_pk), file=sys.stdout if kw.get("OUT") else sys.stderr)
        except Exception as e:
            print("Error: cannot read in-file dictionary: %s "
                  "(5.x .ibd? provide COLS=)" % e)
            return C.EXIT_ARG
    if cols is None:
        try:
            cols = parse_columns(kw.get("COLS", ""))
        except ValueError as e:
            print("Error: %s" % e)
            return C.EXIT_ARG
    if not cols:
        if str(kw.get("RAW", "0")).lower() in ("1", "yes", "true"):
            return _myscan_raw(args, kw, index_id)
        print("Error: COLS=<name:type,...> is required, e.g. "
              "COLS=id:int4!,name:varchar(20) (or DICT=1 to use the "
              "embedded dictionary, or RAW=1 when neither is available)")
        return C.EXIT_ARG
    try:
        scanner = InnodbScanner(args.file,
                                page_size=int(kw.get("PAGESIZE", "16384")))
    except Exception as e:
        print("Error: %s" % e)
        return C.EXIT_IO
    pages = _myscan_pages(kw)
    include_deleted = str(kw.get("ALL", "0")).lower() in ("1", "yes", "true")
    uniq = str(kw.get("UNIQ", "0")).lower() in ("1", "yes", "true")
    limit = int(kw.get("LIMIT", "0") or 0)
    if limit < 0:
        raise C.ArgError("Error: LIMIT must be nonnegative")
    user_names = [c.name for c in cols]
    if len(set(user_names)) != len(user_names) or set(user_names) & {
            "_page", "_deleted", "_null_columns"}:
        print("Error: duplicate or reserved recovery column name", file=sys.stderr)
        return C.EXIT_ARG
    names = user_names + ["_page"]
    if include_deleted:
        names.append("_deleted")
    # Stream rows into the output: joining 1M rows x wide payload into one
    # string peaked GBs of RAM and died with MemoryError on the 723MB
    # big-table salvage test (the scan itself had already succeeded).
    write_header = str(kw.get("CSV", "1")).lower() not in ("0", "no", "off")

    out = kw.get("OUT")
    n_recs = 0
    rejected = 0
    seen = set()

    def reject_row(page, offset, reason):
        nonlocal rejected
        rejected += 1
        if offset is None:
            print("Rejected InnoDB page %d: %s" % (page, reason), file=sys.stderr)
        else:
            print("Rejected InnoDB row at page %d offset %d: %s" % (page, offset, reason),
                  file=sys.stderr)
    try:
        fh = _myscan_output(out)
    except OSError as exc:
        print("Error: cannot create recovery output: %s" % exc, file=sys.stderr)
        return C.EXIT_IO
    aout = fh if fh is not None else sys.stdout
    try:
        writer = csv.writer(aout, lineterminator="\r\n")
        if write_header:
            writer.writerow(names + ["_null_columns"])
        pk_n = int(kw["PK"]) if kw.get("PK") else max(1, dict_pk)
        for r in scanner.iter_rows(cols, pk_count=pk_n,
                                   include_deleted=include_deleted,
                                   limit=0, pages=pages,
                                   skip_corrupt=True, on_rejected=reject_row, index_id=index_id):
            if uniq:
                key = tuple(r.get(c.name) for c in cols[:max(1, pk_n)])
                if key in seen:
                    continue
                seen.add(key)
            values = [r.get(n) for n in names]
            nulls = [i for i, value in enumerate(values[:len(user_names)], 1) if value is None]
            writer.writerow([("0x" + value.hex()) if isinstance(value, (bytes, bytearray, memoryview))
                             else value for value in values] + [json.dumps(nulls)])
            n_recs += 1
            if limit and n_recs >= limit:
                break
    finally:
        if fh is not None:
            fh.close()
    print("index pages: %d, rows salvaged: %d"
          % (len(scanner.index_pages()), n_recs), file=sys.stdout if out else sys.stderr)
    if out:
        print("written: %s" % out)
    return C.EXIT_IO if rejected else C.EXIT_OK


def _targets(path: str) -> List[str]:
    """A directory is expanded to every *.ibd / ibdata* inside it."""
    if os.path.isdir(path):
        found = []
        for name in sorted(os.listdir(path)):
            full = os.path.join(path, name)
            if os.path.isfile(full) and (name.endswith(".ibd")
                                         or name.startswith("ibdata")):
                found.append(full)
        for name in sorted(os.listdir(path)):        # per-database dirs
            sub = os.path.join(path, name)
            if os.path.isdir(sub):
                for f in sorted(os.listdir(sub)):
                    if f.endswith(".ibd"):
                        found.append(os.path.join(sub, f))
        return found
    return [path]


def cmd_mycheck(args) -> int:
    """Page level health check of a tablespace / whole datadir."""
    from mysqlrec.innodb import InnodbScanner

    kw = parse_kwargs(getattr(args, "kwargs", None),
                      ("PAGESIZE", "OUT", "VERBOSE"))
    files = _targets(args.file)
    if not files:
        print("Error: no .ibd / ibdata file found under %s" % args.file)
        return C.EXIT_ARG
    verbose = str(kw.get("VERBOSE", "0")).lower() in ("1", "yes", "true")
    out_lines: List[str] = []
    total_bad = 0
    for path in files:
        try:
            sc = InnodbScanner(path,
                               page_size=int(kw.get("PAGESIZE", "16384")))
        except Exception as e:
            out_lines.append("%-40s SKIP (%s)" % (path, e))
            continue
        rep = sc.check()
        bad = rep["bad_pages"]
        total_bad += len(bad)
        types = ", ".join("%s=%d" % (k, v)
                          for k, v in sorted(rep["types"].items()))
        out_lines.append("%-40s pages=%d used=%d bad=%d  [%s]"
                         % (os.path.basename(path), rep["pages_total"],
                            rep["pages_used"], len(bad), types))
        for b in bad[:20 if not verbose else len(bad)]:
            out_lines.append("    page %-6d type=%-8s %s (stored=%08x "
                             "calc=%08x)"
                             % (b["page"], b["type_name"], b["reason"],
                                b["stored"], b["calc"]))
    out_lines.append("")
    if total_bad:
        out_lines.append("DAMAGED: %d page(s) failed the checksum test."
                         % total_bad)
        out_lines.extend([
            "Emergency procedure:",
            "  1) stop mysqld and cold-copy the whole datadir first",
            "  2) start with innodb_force_recovery=1 in my.cnf; if it still",
            "     fails, raise it step by step to 2,3,4,5,6",
            "  3) once it comes up, mysqldump every database immediately",
            "  4) rebuild the instance and reload the dumps",
            "  5) if it never comes up, use 'myscan' / 'mycarve' to pull the",
            "     rows straight out of the surviving pages",
        ])
    else:
        out_lines.append("OK: every allocated page passed the CRC32C check.")
    text = "\n".join(out_lines)
    out = kw.get("OUT")
    if out:
        with open(out, "w") as fh:
            fh.write(text + "\n")
        print("written: %s" % out)
    else:
        print(text)
    return C.EXIT_OK


def cmd_mycarve(args) -> int:
    """Carve InnoDB pages out of a raw image / device / deleted-but-open file."""
    import csv
    import io
    from mysqlrec.carve import carve, describe, recover_rows
    from mysqlrec.innodb import parse_columns

    kw = parse_kwargs(getattr(args, "kwargs", None),
                      ("PAGESIZE", "STEP", "OFFSET", "END", "LIMIT", "COLS",
                       "PK", "INDEX", "ALL", "OUT", "CSV", "DEEP"))
    ps = int(kw.get("PAGESIZE", "16384"))
    if ps not in (1024, 2048, 4096, 8192, 16384, 32768, 65536):
        raise C.ArgError("unsupported carving page size")
    deep = str(kw.get("DEEP", "0")).lower() in ("1", "yes", "true")
    res = carve(args.file, page_size=ps,
                step=int(kw.get("STEP", "512")),
                start=int(kw.get("OFFSET", "0") or 0),
                end=(int(kw["END"]) if kw.get("END") else None),
                limit=int(kw.get("LIMIT", "0") or 0), deep=deep)
    report = io.StringIO(newline="")
    print(describe(res), file=report)
    rejected = 0

    def reject_row(offset, origin, reason):
        nonlocal rejected
        rejected += 1
        location = "page at byte %d" % offset if origin is None else (
            "row at byte %d offset %d" % (offset, origin))
        print("Rejected InnoDB %s: %s" % (location, reason), file=sys.stderr)

    cols = parse_columns(kw.get("COLS", "")) if kw.get("COLS") else []
    if cols:
        idx = int(kw["INDEX"]) if kw.get("INDEX") else None
        rows = recover_rows(
            res, cols, pk_count=int(kw.get("PK", "1") or 1), index_id=idx,
            include_deleted=str(kw.get("ALL", "0")).lower() in ("1", "yes",
                                                                "true"),
            deep=deep, on_rejected=reject_row)
        print("rows recovered: %d" % len(rows), file=report)
        names = [c.name for c in cols] + ["_offset"]
        writer = csv.writer(report)
        if str(kw.get("CSV", "1")).lower() not in ("0", "no", "off"):
            writer.writerow(names)
        for r in rows:
            values = [r.get(n) for n in names]
            writer.writerow(["0x"+value.hex() if isinstance(value, bytes) else value
                             for value in values])
    text = report.getvalue()
    out = kw.get("OUT")
    if out:
        try:
            with _myscan_output(out) as fh:
                fh.write(text)
        except OSError as exc:
            print("Error: cannot create recovery output: %s" % exc, file=sys.stderr)
            return C.EXIT_IO
        print("written: %s" % out)
    else:
        print(text, end="")
    return C.EXIT_IO if rejected else C.EXIT_OK


def cmd_myfix(args) -> int:
    """Recompute and rewrite the checksum of damaged page(s).

    Only the 4-byte FIL checksum (header + trailer) is touched; the payload is
    left untouched, so this cannot repair a page whose *contents* were lost -
    it only clears a checksum that became stale (torn write, copied page,
    hand-edited page).
    """
    from mysqlrec.innodb import InnodbScanner

    kw = parse_kwargs(getattr(args, "kwargs", None), ("PAGE", "PAGESIZE"))
    if not kw.get("PAGE"):
        print("Error: PAGE=<n[,n...]|n-m> is required")
        return C.EXIT_ARG
    pages: List[int] = []
    for part in kw["PAGE"].split(","):
        part = part.strip()
        if "-" in part:
            a, b = part.split("-", 1)
            pages.extend(range(int(a), int(b) + 1))
        else:
            pages.append(int(part))
    ps = int(kw.get("PAGESIZE", "16384"))
    if not getattr(args, "force", False):
        print("Error: myfix writes to the file - re-run with --force "
              "(a .bak-<ts> copy of every touched page is kept anyway)")
        return C.EXIT_PROTECT
    sc = InnodbScanner(args.file, page_size=ps)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    bak = "%s.bak-%s" % (args.file, stamp)
    with open(args.file, "rb") as src, open(bak, "wb") as dst:
        dst.write(src.read())
    print("backup: %s" % bak)
    fixed = 0
    with open(args.file, "r+b") as fh:
        for n in pages:
            rep = sc.page_report(n)
            if rep.get("empty"):
                print("  page %-6d skipped (empty)" % n)
                continue
            fh.seek(n * ps)
            fh.write(sc.fix_page(n))
            fixed += 1
            print("  page %-6d checksum %08x -> %08x  (%s)"
                  % (n, rep["stored"], rep["calc"], rep["type_name"]))
    print("fixed %d page(s)" % fixed)
    return C.EXIT_OK


def cmd_mysqlverify(args) -> int:
    """Compare source and recovered MySQL JSONL exports by primary key and row digest."""
    import json
    from mysqlrec.verify import verify_jsonl

    kw = parse_kwargs(getattr(args, "kwargs", None), ("PK", "OUT", "SAMPLE"))
    keys = _split_list(kw.get("PK", ""))
    if not keys:
        print("Error: PK=id[,column...] is required")
        return C.EXIT_ARG
    try:
        sample_limit = int(kw.get("SAMPLE", "100") or 100)
        report = verify_jsonl(args.source, args.target, keys,
                              max_samples=sample_limit)
        rendered = json.dumps(report, ensure_ascii=False, indent=2,
                              sort_keys=True)
        if kw.get("OUT"):
            with open(kw["OUT"], "x", encoding="utf-8") as output:
                output.write(rendered + "\n")
            print("verification report written: %s" % kw["OUT"])
            print("equal=%s source_rows=%d target_rows=%d mismatches=%d" %
                  (report["equal"], report["source"]["rows"],
                   report["target"]["rows"], report["missing_in_target"] +
                   report["extra_in_target"] + report["row_mismatch"]))
        else:
            print(rendered)
        return C.EXIT_OK if report["equal"] else C.EXIT_IO
    except (OSError, ValueError, TypeError) as exc:
        print("Error: %s" % exc)
        return C.EXIT_ARG


def _unique_manifest_keys(pairs):
    manifest = {}
    for key, value in pairs:
        if key in manifest:
            raise ValueError("duplicate manifest key: %s" % key)
        manifest[key] = value
    return manifest


def _mysql_file_recovery_status(result):
    failures = result.get("issue_count", 0)
    for issue in result.get("issues", ()):
        origin = "" if issue["origin"] is None else " offset %d" % issue["origin"]
        print("  page %d%s: %s" % (issue["page"], origin, issue["reason"]))
    if failures:
        print("recovery incomplete: %d page or row errors" % failures)
        return C.EXIT_IO
    return C.EXIT_OK


def cmd_myrecover(args) -> int:
    """MySQL/Percona/MariaDB .ibd salvage, FGMDU-style (unload/scan/desc/recover).

    Usage:  mysql-recover <mode> <file.ibd> [KEY=VALUE ...]
      unload  OUT=... FORMAT=sql|dmp COLS=id:int4!,name:varchar(50) PK=1 \\
              DB=... TABLE=... DICTDIR=... SDIDIR=... PAGESIZE=16384 \\
              INCLUDE_DELETED=0|1 STRUCT=0|1 ROWS_PER_TXN=1000
      scan    PAGESIZE=...  (structural report / damage assessment)
      desc    (recovered DDL, from embedded SDI on 8.0+)
      recover OUT=... RECOVER_DELETED=1 RECOVER_CORRUPT=1 BLOB=1 \\
              INDEX_ID=... COLS=... PK=...  (disaster recovery)
    """
    import json
    from mysqlrec.innodb import parse_columns, InnoDBError

    mode = getattr(args, "mode", None) or "unload"
    path = getattr(args, "file", None)
    if not path:
        print("Error: FILE is required (mysql-recover %s <file.ibd>)" % mode)
        return C.EXIT_ARG
    kw = parse_kwargs(getattr(args, "kwargs", None),
                      ("COLS", "PK", "PAGESIZE", "DB", "TABLE", "OUT", "FORMAT",
                       "DICTDIR", "SDIDIR", "INCLUDE_DELETED", "RECOVER_DELETED",
                       "RECOVER_CORRUPT", "BLOB", "INDEX_ID", "ROWS_PER_TXN",
                       "CHARSET", "VERSION", "STRUCT", "PAGEZIP", "SPACE_ID", "START_PAGE", "STOP_PAGE", "LEAF_MANIFEST", "LOB_DIR"))
    try:
        ps = int(kw.get("PAGESIZE", "0") or 0)
        lob_dir = kw.get("LOB_DIR")
        if "LOB_DIR" in kw and (not lob_dir or kw.get("PAGEZIP") != "1" or kw.get("BLOB") != "1"):
            raise ValueError("LOB_DIR requires PAGEZIP=1 BLOB=1 and a new directory")
        if ("START_PAGE" in kw or "STOP_PAGE" in kw or "LEAF_MANIFEST" in kw) and "PAGEZIP" not in kw:
            raise ValueError("page intervals require PAGEZIP=1")
        if "PAGEZIP" in kw:
            import mmap
            from contextlib import ExitStack
            from mysqlrec.innodb import InnodbScanner
            if (kw["PAGEZIP"] != "1" or mode != "recover" or "OUT" in kw
                    or not all(kw.get(k) for k in ("PAGESIZE", "COLS", "INDEX_ID", "SPACE_ID"))):
                print("Error: PAGEZIP=1 requires recover with PAGESIZE COLS INDEX_ID SPACE_ID and stdout")
                return C.EXIT_ARG
            codec = kw.get("CHARSET", "utf-8").lower()
            codec = {"utf8mb4":"utf-8", "utf8":"utf-8"}.get(codec, codec)
            if codec not in ("utf-8","gbk","gb18030","latin1","ascii","binary"):
                raise ValueError("unsupported Page-Zip charset")
            manifest = None
            if "LEAF_MANIFEST" in kw:
                with open(kw["LEAF_MANIFEST"], encoding="utf-8") as mf:
                    manifest = json.load(mf, object_pairs_hook=_unique_manifest_keys)
                if not isinstance(manifest, dict):
                    raise ValueError("invalid leaf manifest")
            good = bad = 0
            stats = {}
            with ExitStack() as stack:
                fh = stack.enter_context(open(path, "rb"))
                image = b""
                if os.fstat(fh.fileno()).st_size:
                    image = stack.enter_context(mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ))
                scanner = InnodbScanner.from_bytes(image, ps)
                for item in scanner.iter_zip_evidence(
                        int(kw["INDEX_ID"]), int(kw["SPACE_ID"]), parse_columns(kw["COLS"]),
                        int(kw.get("PK", "1")), kw.get("RECOVER_DELETED") == "1",
                        kw.get("BLOB") == "1", start_page=int(kw.get("START_PAGE", 0)),
                        stop_page=int(kw["STOP_PAGE"]) if "STOP_PAGE" in kw else None, stats=stats,
                        manifest=manifest, text_codec=codec, lob_dir=lob_dir):
                    print(json.dumps(item, default=lambda x: x.hex() if isinstance(x, bytes) else str(x)))
                    if "error" in item:
                        bad += 1
                        ranges = stats["failed_ranges"]
                        page = item["page"]
                        if ranges and page <= ranges[-1][1]:
                            ranges[-1][1] = page + 1
                        else:
                            ranges.append([page, page+1])
                    else:
                        good += 1
            if not good:
                stats["reason"] = ("errors" if bad else "no_candidate_rows" if stats["matched"]
                                   else "no_matching_leaf")
            print(json.dumps(dict(candidates=good, errors=bad, **stats)))
            return C.EXIT_OK if good and not bad else C.EXIT_IO
        from mysqlrec.recover import MysqlRecovery, MysqlVersion
        ver = MysqlVersion.parse(kw["VERSION"]) if kw.get("VERSION") else None
        rec = MysqlRecovery(path, ps, ver)
        cols = parse_columns(kw["COLS"]) if kw.get("COLS") else None
        pk = int(kw.get("PK", "1") or 1)
        db = kw.get("DB", "")
        table = kw.get("TABLE", "")
        rows_per_txn = int(kw.get("ROWS_PER_TXN", "1000"))
        struct_out = kw.get("STRUCT") == "1"

        if mode == "scan":
            rep = rec.scan()
            rep.pop("index_pages_sample", None)
            print(json.dumps(rep, indent=2, default=str)[:4000])
            return C.EXIT_OK

        if mode == "desc":
            print(rec.desc())
            return C.EXIT_OK

        out = kw.get("OUT") or (path + "." + mode + ".sql")
        if struct_out and kw.get("OUT"):
            out = os.path.join(kw["OUT"], db or "db",
                               (table or "table") + ".sql")

        if mode == "unload":
            r = rec.unload(out, fmt=kw.get("FORMAT", "sql"), columns=cols,
                           pk=pk, db_name=db, table_name=table,
                           dict_dir=kw.get("DICTDIR", ""),
                           sdi_dir=kw.get("SDIDIR", ""),
                           rows_per_txn=rows_per_txn,
                           include_deleted=(kw.get("INCLUDE_DELETED") == "1"),
                           blob_recovery=(kw.get("BLOB", "1") == "1"),
                           target_index_id=(int(kw["INDEX_ID"]) if kw.get("INDEX_ID") else None))
            print("unload %s.%s: %d rows (%d live, %d deleted) -> %s"
                  % (r["db"], r["table"], r["rows"], r["live"], r["deleted"], r["out"]))
            if r.get("deleted_out"):
                print("deleted rows -> %s (stale copies dropped: %d)"
                      % (r["deleted_out"], r.get("stale_dropped", 0)))
            return _mysql_file_recovery_status(r)

        if mode == "recover":
            r = rec.recover(out, columns=cols, pk=pk, db_name=db,
                            table_name=table, dict_dir=kw.get("DICTDIR", ""),
                            sdi_dir=kw.get("SDIDIR", ""),
                            rows_per_txn=rows_per_txn,
                            recover_deleted=(kw.get("RECOVER_DELETED", "1") == "1"),
                            recover_corrupt=(kw.get("RECOVER_CORRUPT", "1") == "1"),
                            blob_recovery=(kw.get("BLOB", "1") == "1"),
                            target_index_id=(int(kw["INDEX_ID"])
                                             if kw.get("INDEX_ID") else None))
            print("recover %s.%s: %d rows (conf 100/50/30 = %d/%d/%d) -> %s"
                  % (r["db"], r["table"], r["rows"], r["confidence"][100],
                     r["confidence"][50], r["confidence"][30], r["out"]))
            if r.get("deleted_out"):
                print("deleted rows -> %s (stale copies dropped: %d)"
                      % (r["deleted_out"], r.get("stale_dropped", 0)))
            from core.audit import record as _ar
            status = _mysql_file_recovery_status(r)
            _ar(action="mysql-recover", source="cli", user=_cli_user(),
                target=path, ok=status == C.EXIT_OK,
                detail={"db": r.get("db"), "table": r.get("table"),
                        "rows": r.get("rows"),
                        "conf100": r["confidence"][100],
                        "conf50": r["confidence"][50],
                        "conf30": r["confidence"][30],
                        "output": r.get("out"),
                        "recover_deleted":
                            kw.get("RECOVER_DELETED", "1") == "1"})
            return status

        if mode == "droptab":
            # metadata-guided dropped-table recovery (ibd2sql --scan-device
            # parity): SDI pages in the image give the table name + column
            # layout, surviving PRIMARY-index pages give the rows.
            from mysqlrec.metarecover import recover_dropped
            outdir = kw.get("OUT") or "droptab_out"
            include_deleted = (kw.get("RECOVER_DELETED", "1") == "1")
            ps = kw.get("PAGESIZE", "")
            res = recover_dropped(path, outdir, page_size=int(ps) if ps else 16384,
                                  include_deleted=include_deleted)
            print("droptab: index map %d table(s)" % res["index_map_size"])
            for r in res["recovered"]:
                print("  %-30s index_id=%-6d rows=%d (live %d, deleted %d) -> %s"
                      % (r["table"], r["index_id"], r["rows"], r["live"],
                         r["deleted"], r["out"]))
            for u in res["unknown"]:
                print("  unknown index_id=%d (%d page(s)): %s"
                      % (u["index_id"], len(u["pages"]), u["reason"]))
            if not res["recovered"] and not res["unknown"]:
                print("  no surviving index pages found")
            return C.EXIT_OK

        print("Error: unknown mode %s (unload|scan|desc|recover|droptab)" % mode)
        return C.EXIT_ARG
    except (InnoDBError, FileNotFoundError, OSError, ValueError) as e:
        print("Error: %s" % e)
        return C.EXIT_IO


# ---------------------------------------------------------------------------
# linux filesystem-level recovery (accidental rm on ext4)
# ---------------------------------------------------------------------------
def _lr_emit(lines, report: str = "") -> None:
    text = "\n".join(lines)
    if report:
        with open(report, "w") as fh:
            fh.write(text + "\n")
        print("written: %s" % report)
    else:
        print(text)


def _lr_dedup(outdir: str, results) -> list:
    """Drop outputs whose bytes we already have (scan + carve can overlap)."""
    import hashlib

    seen = {}
    keep = []
    for r in results:
        out = r.get("output")
        if not out or not os.path.exists(out):
            keep.append(r)
            continue
        with open(out, "rb") as fh:
            digest = hashlib.md5(fh.read()).hexdigest()
        if digest in seen:
            try:
                os.unlink(out)
            except OSError:
                pass
            continue
        seen[digest] = out
        keep.append(r)
    return keep


def _lr_table(results, title: str) -> list:
    lines = [title]
    if not results:
        lines.append("  (nothing found - the data may already be overwritten)")
        return lines
    lines.append("  %-8s %-8s %12s  %-6s %-4s %-5s %s"
                 % ("TYPE", "SOURCE", "SIZE", "CONF", "SEGS", "FRAG",
                    "OUTPUT"))
    nfrag = 0
    for r in results:
        segs = r.get("segments")
        frag = r.get("fragmented")
        if frag:
            nfrag += 1
        # a fragmented file is rebuilt from its extents; when a piece could not
        # be found the output is truncated, so say so rather than imply success
        note = " [partial]" if r.get("complete") is False else ""
        lines.append("  %-8s %-8s %12d  %-6s %-4s %-5s %s%s"
                     % (r.get("type", "?"), r.get("source", "?"),
                        r.get("size", 0),
                        r.get("confidence", "-"),
                        segs if segs is not None else "-",
                        ("yes" if frag else "no") if frag is not None else "-",
                        r.get("output") or "(%s)" % (r.get("error") or "failed"),
                        note))
    ok = sum(1 for r in results if r.get("recovered"))
    lines.append("  recovered %d/%d%s"
                 % (ok, len(results),
                    " (%d fragmented, rebuilt from multiple extents)" % nfrag
                    if nfrag else ""))
    return lines


def _parse_recovery_target(s: str):
    """Parse a target string into a DBConn / FileTarget / RemoteTarget.

    * ``oracle://user:pwd@host:1521/sid``   -> DBConn(oracle)
    * ``mysql://user:pwd@host:3306/db``     -> DBConn(mysql)
    * ``ssh://user@host:22:/path/to/file``  -> RemoteTarget(FileTarget)
    * anything else                         -> FileTarget(local path)
    """
    from recovery.orchestrator import DBConn, FileTarget, RemoteTarget
    from recovery.orchestrator import KIND_ORACLE, KIND_MYSQL
    if s.startswith("oracle://"):
        rest = s[len("oracle://"):]
        # passwords may legally contain '@' (e.g. Oracle@123): split at the
        # LAST '@' - the host part never carries one.  partition() broke
        # "sys:Oracle@123@host" into pwd="Oracle" host="123@host" and the
        # probe then died with a misleading ORA-12154.
        creds, _, hostpart = rest.rpartition("@")
        user, _, pwd = creds.partition(":")
        if pwd == "" and "/" in creds:
            # tolerate user/pwd (slash) - the documented form is user:pwd,
            # but a slash makes the probe fall back to "/ as sysdba" and fail
            # with a misleading ORA-01017
            user, pwd = creds.split("/", 1)
        host, _, sid = hostpart.rpartition("/")
        port = 1521
        if ":" in host:
            host, p = host.rsplit(":", 1)
            port = int(p) if p.isdigit() else 1521
        return DBConn(KIND_ORACLE, user or "sys", pwd, host or "127.0.0.1",
                      port, sid or "orcl")
    if s.startswith("mysql://"):
        rest = s[len("mysql://"):]
        # same as oracle://: passwords may contain '@' - split at the last one
        creds, _, hostpart = rest.rpartition("@")
        user, _, pwd = creds.partition(":")
        host, _, schema = hostpart.partition("/")
        port = 3306
        if ":" in host:
            host, p = host.rsplit(":", 1)
            port = int(p) if p.isdigit() else 3306
        return DBConn(KIND_MYSQL, user, pwd, host or "127.0.0.1",
                      port, schema=schema)
    if s.startswith("ssh://"):
        rest = s[len("ssh://"):]
        creds, _, path = rest.partition(":/")
        user, _, host = creds.partition("@")
        port = 22
        if ":" in host:
            host, p = host.rsplit(":", 1)
            port = int(p) if p.isdigit() else 22
        return RemoteTarget(host or "127.0.0.1", user or "root", port,
                            FileTarget("/" + path))
    return FileTarget(s)


def cmd_kb(args) -> int:
    """Knowledge base: online-updatable file-signature / recovery-rule packs.

    The recovery engine is offline-first.  ``kb update`` fetches a signature
    pack (JSON) from a URL when a connection is available and caches it under
    ``~/.ore/kb/``; the carver then merges builtin + cached packs at runtime,
    so newly learnt file types are carved without a code change or redeploy.

    Modes::

        kb update [--url URL]   pull a pack from a URL (default: project source)
        kb export [--out FILE]  dump builtin signatures as a sample pack JSON
        kb list                 list all loaded signatures (builtin + packs)
        kb info                 show cache dir, packs, counts, current URL
    """
    from recovery.knowledge_base import (update_from_url, list_signatures,
                                         kb_status, make_sample_pack)
    mode = getattr(args, "kbmode", None) or "info"

    if mode == "update":
        url = getattr(args, "url", "") or ""
        try:
            path = update_from_url(url)
            print("kb: updated -> %s" % path)
            st = kb_status()
            print("  signatures: %d  rules: %d" % (st["total_signatures"],
                                                   st["total_rules"]))
            return 0
        except Exception as e:
            print("kb: update failed: %s" % e, file=__import__("sys").stderr)
            print("  (offline / unreachable URL is fine - builtin baseline "
                  "still works)", file=__import__("sys").stderr)
            return 1

    if mode == "export":
        out = getattr(args, "out", "ore-kb-pack.json")
        path = make_sample_pack(out)
        print("kb: exported builtin signatures -> %s" % path)
        return 0

    if mode == "list":
        sigs = list_signatures()
        print("%-12s %-6s %-18s %-6s %-6s %s" %
              ("name", "ext", "magic", "off", "str", "source"))
        for s in sigs:
            print("%-12s %-6s %-18s %-6d %-6.2f %s" %
                  (s["name"], s["ext"], s["magic"], s["offset"],
                   s["strength"], s["source"]))
        print("\n%d signatures (builtin + cached packs)" % len(sigs))
        return 0

    # info (default)
    st = kb_status()
    print("=== knowledge base status ===")
    print("cache dir    : %s" % st["cache_dir"])
    print("current URL  : %s" % st["current_url"])
    print("default URL  : %s" % st["default_url"])
    print("signatures   : %d (builtin + packs)" % st["total_signatures"])
    print("rules        : %d" % st["total_rules"])
    if st["packs"]:
        print("cached packs :")
        for p in st["packs"]:
            print("  %s  source=%s  sigs=%d  rules=%d  updated=%s" %
                  (p["path"], p["source"], p["signatures"], p["rules"],
                   p["updated"]))
    else:
        print("cached packs : (none - run 'kb update' to learn new types)")
    return 0


def cmd_recoverany(args) -> int:
    """Unified recovery dispatcher: probe a target (live DB / cold file /
    remote host over SSH), plan the best recovery path, and execute it.

    This is the single entry point that works whether the database is online
    (logical path: SQL export / binlog flashback / PITR) or offline (physical
    path: block unload / dict scan / content carve / ext4 undelete).  For a
    remote target it freezes the source and pulls an image over SSH before
    running physical recovery locally.

    Target forms::

        oracle://sys:pwd@host:1521/sid
        mysql://root:pwd@host:3306/db
        ssh://root@host:22:/u01/app/oracle/oradata/X/users01.dbf
        /local/path/t.ibd            (cold file - auto-detects oracle/mysql/ext4)
    """
    from recovery.orchestrator import probe, plan, execute

    target = _parse_recovery_target(getattr(args, "target", ""))
    scenario = getattr(args, "scenario", "delete")
    outdir = getattr(args, "outdir", "recovered")
    cols = getattr(args, "cols", "")
    probe_only = getattr(args, "probe_only", False)
    types = getattr(args, "types", "")

    pr = probe(target)
    print("=== probe ===")
    if pr.recovery_evidence:
        import json
        print("=== Oracle historical recovery evidence (read-only) ===")
        ev = pr.recovery_evidence.get("evidence", {})
        print("evidence    : %s" % json.dumps(ev, ensure_ascii=False, sort_keys=True))
        undo = pr.recovery_evidence.get("undo", {})
        print("UNDO        : configured=%ss tuned=%ss max_query=%ss" % (
            undo.get("configured_retention_seconds", 0),
            undo.get("tuned_retention_seconds", 0),
            undo.get("max_query_length_seconds", 0)))
        for warning in pr.recovery_evidence.get("warnings", []):
            print("  evidence warning: %s" % warning)
    print("target      : %s" % getattr(args, "target", ""))
    print("reachable   : %s" % pr.reachable)
    print("db_online   : %s  (%s %s)" % (pr.db_online, pr.db_kind, pr.db_version))
    if pr.file_exists:
        print("file        : %d bytes  (%s)" % (pr.file_size, pr.file_type))
    if pr.detail:
        print("detail      : %s" % pr.detail)
    if pr.errors:
        print("errors      : %s" % "; ".join(pr.errors))

    pl = plan(target, scenario, pr)
    print("=== plan (strategy=%s) ===" % pl.strategy)
    print("rationale   : %s" % pl.rationale)
    for i, step in enumerate(pl.steps, 1):
        print("  %d. %s" % (i, step))
    for w in pl.warnings:
        print("  WARN: %s" % w)
    if pl.fallback:
        print("fallback    : %s" % pl.fallback.strategy)

    if probe_only:
        return 0
    print("=== execute ===")
    kw = {"types": [t.strip() for t in types.split(",") if t.strip()]} if types else {}
    kw["table"] = getattr(args, "table", "")
    kw["minutes"] = getattr(args, "minutes", 5)
    kw["pgdata"] = getattr(args, "pgdata", "")
    kw["db"] = getattr(args, "db", "")
    res = execute(target, scenario, outdir, cols, **kw)
    print("executed    : %s" % res.get("executed"))
    print("outdir      : %s" % res.get("outdir"))
    if res.get("fallback_error"):
        print("fallback    : %s" % res["fallback_error"])
    if res.get("fallback_used"):
        print("fallback    : physical salvage was used")
    r = res.get("result")
    if isinstance(r, dict):
        for k, v in r.items():
            print("  %s: %s" % (k, v))
    else:
        print("result      : %s" % r)
    from core.audit import record as _ar
    detail = {"scenario": scenario, "strategy": pl.strategy,
              "db_online": pr.db_online, "db_kind": pr.db_kind,
              "db_version": pr.db_version,
              "target": getattr(args, "target", ""),
              "executed": res.get("executed"),
              "fallback_used": res.get("fallback_used", False),
              "outdir": res.get("outdir")}
    if isinstance(r, dict):
        detail.update({k: r.get(k) for k in
                       ("rows", "type", "path", "undo_rows", "undo_sql",
                        "as_of", "error") if k in r})
        if "columns" in r:
            detail["columns"] = r["columns"]
    _ar(action="recover-any", source="cli", user=_cli_user(),
        target=getattr(args, "target", ""),
        ok=not (isinstance(r, dict) and r.get("error"))
        and not res.get("fallback_error"),
        detail=detail, message="probe_only" if probe_only else "")
    return 0


def cmd_linuxrecover(args) -> int:
    """Linux filesystem-level recovery after an accidental delete.

    Modes
    -----
    scan   inode scan - directory entry gone, inode block map still intact
    carve  content carving - the kernel already truncated the inode (the normal
           case after a real `rm`); works on any image, not only ext4
    lsof   recover files that are deleted but still held open by a process
    image  read-only dd image of a device/file (stop the bleeding)
    ro     remount a mount point (or set a block device) read-only
    types  list the file types carving recognises

    Options (KEY=VALUE): OUT=<dir> TYPES=a,b MINCONF=0.5 ALL=1 NAME=<substr>
                         BS=4M REPORT=<file> OFFSET=<bytes> LENGTH=<bytes>
    """
    import tempfile

    mode = getattr(args, "mode", None) or "carve"
    path = getattr(args, "file", None)

    try:
        kw = parse_kwargs(getattr(args, "kwargs", None),
                          ("OUT", "TYPES", "MINCONF", "ALL", "NAME", "BS",
                           "REPORT", "OFFSET", "LENGTH"))
        report = kw.get("REPORT", "")
        if mode != "scan" and ("OFFSET" in kw or "LENGTH" in kw):
            raise C.ArgError("Error: OFFSET/LENGTH apply to scan mode only")

        if mode == "types":
            from linux_recovery.carve import SIGNATURES

            lines = ["carve types: %d" % len(SIGNATURES),
                     "  %-10s %-8s %-26s %s"
                     % ("NAME", "EXT", "MAGIC", "SIZE BY")]
            for s in SIGNATURES:
                by = "header" if s.sizer else ("footer" if s.footer else "run")
                lines.append("  %-10s %-8s %-26s %s"
                             % (s.name, s.ext, s.magic.hex(), by))
            _lr_emit(lines, report)
            return C.EXIT_OK

        if mode == "lsof":
            from linux_recovery.lsof_recover import list_deleted, recover_all

            name = kw.get("NAME", "")
            recs = list_deleted()
            if name:
                recs = [r for r in recs if name in str(r.get("name", ""))]
            if not kw.get("OUT"):
                lines = ["deleted-but-open files: %d" % len(recs)]
                for r in recs:
                    lines.append("  pid=%-7s fd=%-4s size=%-12s %s"
                                 % (r.get("pid"), r.get("fd"),
                                    r.get("size", "?"), r.get("name", "")))
                _lr_emit(lines, report)
                return C.EXIT_OK
            pred = (lambda r: name in str(r.get("name", ""))) if name else None
            done = recover_all(kw["OUT"], predicate=pred)
            _lr_emit(_lr_table(done, "lsof -> %s" % kw["OUT"]), report)
            return C.EXIT_OK

        if not path:
            raise C.ArgError("Error: %s needs a file argument" % mode)

        if mode == "image":
            from linux_recovery.safety import dd_image

            dst = kw.get("OUT")
            if not dst:
                raise C.ArgError("Error: image needs OUT=<destination image>")
            n = dd_image(path, dst, block_size=kw.get("BS", "4M"))
            print("imaged %s -> %s (%d bytes)" % (path, dst, n))
            return C.EXIT_OK

        if mode == "ro":
            from linux_recovery.safety import (remount_readonly,
                                               set_block_readonly)

            ok = (remount_readonly(path) if os.path.ismount(path)
                  else set_block_readonly(path, True))
            if not ok:
                print("Error: cannot set %s read-only (root required)" % path)
                return C.EXIT_IO
            print("read-only: %s" % path)
            return C.EXIT_OK

        if mode == "scan":
            offset = int(kw.get("OFFSET", "0"), 10)
            length = int(kw["LENGTH"], 10) if "LENGTH" in kw else None
            if offset != 0 and length is None:
                raise C.ArgError("Error: OFFSET requires LENGTH=<partition bytes>")
            if offset < 0 or (length is not None and length <= 0):
                raise C.ArgError("Error: OFFSET must be nonnegative and LENGTH positive")
            outdir = kw.get("OUT") or tempfile.mkdtemp(prefix="lxscan_")
            # filesystem autodetect: XFS superblock magic "XFSB" at 0,
            # ext magic 0xEF53 at offset 1024+56
            from linux_recovery.partition_view import PartitionView
            source = PartitionView(path, offset, length) if length is not None else open(path, "rb")
            with source as fh:
                head = fh.read(1082)
            is_xfs = head[:4] == b"XFSB"
            is_ext = len(head) >= 1082 \
                and struct.unpack_from("<H", head, 1024 + 56)[0] == 0xEF53
            if is_xfs:
                from linux_recovery.xfs_undelete import XfsUndelete

                with XfsUndelete(path, offset=offset, length=length) as u:
                    res = u.scan(outdir)
                _lr_emit(_lr_table(
                    res, "xfs scan %s -> %s" % (path, outdir)), report)
                return C.EXIT_OK
            if not is_ext:
                print("Error: not an ext2/3/4 or XFS filesystem image "
                      "(no XFSB / ext magic)")
                return C.EXIT_ARG
            from linux_recovery.ext4_undelete import Ext4Undelete

            with Ext4Undelete(path, offset=offset, length=length) as u:
                res = u.scan(outdir)
                res += u.scan_journal(outdir)
            res = _lr_dedup(outdir, res)
            _lr_emit(_lr_table(res, "inode scan %s -> %s" % (path, outdir)),
                     report)
            return C.EXIT_OK

        if mode == "carve":
            from linux_recovery.carve import carve_source

            outdir = kw.get("OUT") or tempfile.mkdtemp(prefix="lxcarve_")
            types = [t.strip() for t in kw.get("TYPES", "").split(",")
                     if t.strip()] or None
            res = carve_source(
                path, outdir, types=types,
                min_confidence=float(kw.get("MINCONF", "0") or 0),
                include_used=str(kw.get("ALL", "0")).lower()
                in ("1", "yes", "true"))
            _lr_emit(_lr_table(res, "carve %s -> %s" % (path, outdir)), report)
            return C.EXIT_OK

        print("Error: unknown mode %s "
              "(scan|carve|lsof|image|ro|types)" % mode)
        return C.EXIT_ARG
    except C.ArgError as e:
        print(e.message)
        return C.EXIT_ARG
    except (OSError, ValueError, ImportError) as e:
        print("Error: %s" % e)
        return C.EXIT_IO


# ---------------------------------------------------------------------------
# licensing group (machine binding + RSA offline verification)
# ---------------------------------------------------------------------------
def cmd_machineid(args) -> int:
    """Print this machine's code (what the vendor needs to issue a key)."""
    from licensing.machine import fingerprint_sources, machine_code
    print("machine code : %s" % machine_code())
    if getattr(args, "verbose_sources", False) or getattr(args, "debug", False):
        print("fingerprint sources:")
        for i, s in enumerate(fingerprint_sources()):
            print("  [%d] %s" % (i, s[:64] if s else "(empty)"))
    return C.EXIT_OK


def cmd_lickeygen(args) -> int:
    """Generate a vendor RSA keypair (signing stays off the product)."""
    from licensing.rsa_min import export_key, generate_keypair
    bits = int(getattr(args, "bits", 0) or 2048)
    if bits < 1024:
        print("Error: key size below 1024 bits is not allowed")
        return C.EXIT_ARG
    pub, priv = generate_keypair(bits)
    pub_path = getattr(args, "pub", None) or "vendor_public.pem"
    priv_path = getattr(args, "priv", None) or "vendor_private.pem"
    with open(pub_path, "w", encoding="utf-8") as fh:
        fh.write(export_key(pub) + "\n")
    with open(priv_path, "w", encoding="utf-8") as fh:
        fh.write(export_key(priv, private=True) + "\n")
    try:
        os.chmod(priv_path, 0o600)
    except OSError:
        pass
    print("public  key (%d-bit): %s  -> embed in licensing/keys.py"
          % (bits, pub_path))
    print("private key         : %s  -> keep SECRET, used by licgen"
          % priv_path)
    print("reminder: replace the _VENDOR_PUBLIC block in licensing/keys.py "
          "with the new public key, then rebuild")
    return C.EXIT_OK


def cmd_licgen(args) -> int:
    """Issue a license key (vendor side, needs the private key file)."""
    from licensing import license as lic
    from licensing.rsa_min import parse_key
    priv_path = getattr(args, "private", "")
    if not priv_path:
        print("Error: --private <vendor_private.pem> is required")
        return C.EXIT_ARG
    try:
        with open(priv_path, "r", encoding="utf-8") as fh:
            private = parse_key(fh.read())
    except OSError as e:
        print("Error: cannot read private key: %s" % e)
        return C.EXIT_IO
    machine = getattr(args, "machine", "")
    if not machine:
        from licensing.machine import machine_code
        machine = machine_code()
        print("(no --machine given: binding to THIS machine %s)" % machine)
    features = [f.strip() for f in (getattr(args, "features", "") or "").split(",")
                if f.strip()]
    key = lic.issue(private,
                    product=getattr(args, "product", "") or lic.PRODUCT,
                    licensee=getattr(args, "licensee", "") or "unnamed",
                    machine=machine,
                    days=int(getattr(args, "days", 0) or 0),
                    expiry=getattr(args, "expiry", "") or "",
                    features=features)
    out = getattr(args, "out", "")
    if out:
        with open(out, "w", encoding="utf-8") as fh:
            fh.write(key + "\n")
        try:
            os.chmod(out, 0o600)
        except OSError:
            pass
        print("license key written to %s" % out)
    else:
        print(key)
    return C.EXIT_OK


def cmd_licverify(args) -> int:
    """Verify a license key (offline) - default: the activated license."""
    from licensing import license as lic
    from licensing.guard import status
    key_file = getattr(args, "file", "")
    if key_file:
        try:
            with open(key_file, "r", encoding="utf-8") as fh:
                key_text = fh.read()
        except OSError as e:
            print("Error: cannot read license: %s" % e)
            return C.EXIT_IO
    else:
        key_text = lic.load_stored() or ""
        if not key_text:
            st = status()
            print("not activated. machine code: %s" % st["machine_code"])
            print("reason: %s" % st["reason"])
            return C.EXIT_ARG
    try:
        payload = lic.verify(key_text, _machine_of(args))
    except lic.LicenseError as e:
        print("INVALID: %s" % e)
        return C.EXIT_PROTECT if hasattr(C, "EXIT_PROTECT") else C.EXIT_IO
    print("VALID")
    print("  product : %s" % payload.get("product"))
    print("  licensee: %s" % payload.get("licensee"))
    print("  machine : %s" % payload.get("machine"))
    print("  expiry  : %s" % (payload.get("expiry") or "perpetual"))
    print("  features: %s" % (",".join(payload.get("features", [])) or "-"))
    return C.EXIT_OK


def _machine_of(args):
    from licensing.machine import machine_code
    return machine_code()


def _cli_user() -> str:
    return os.environ.get("USER") or os.environ.get("LOGNAME") or "cli"


# ---------------------------------------------------------------------------
# postgresql recovery group (pgrec)
# ---------------------------------------------------------------------------
def _parse_ssh_target(s: str) -> tuple:
    """``[user@]host[:port]:/path`` (or ``ssh://`` prefix) ->
    (RemoteTarget, remote_path)."""
    from recovery.orchestrator import RemoteTarget, FileTarget
    s = (s or "").strip()
    if s.startswith("ssh://"):
        s = s[len("ssh://"):]
    creds, _, path = s.partition(":/")
    if not path:
        raise C.ArgError("Error: remote target must be "
                         "[user@]host[:port]:/path - got %r" % (s or ""))
    if "@" in creds:
        user, _, hostport = creds.partition("@")
    else:
        user, hostport = "", creds
    host, _, port = hostport.partition(":")
    t = RemoteTarget(host or "127.0.0.1", user or "root",
                     int(port) if port.isdigit() else 22,
                     FileTarget("/" + path))
    return t, "/" + path


def remote_stage_pg(target: str, key: str = "", maxmb: int = 0,
                    table: str = "", db: str = "",
                    need_heap: bool = False) -> tuple:
    """SSH-stage a remote PGDATA for offline analysis.

    Pulls the catalog mirror (filenode maps + catalog relations) and, when
    ``need_heap`` and a table is named, that table's heap + TOAST files.
    Returns (local_pgdata, notes); already-staged files are reused."""
    from recovery import remote as R
    from pgrec.catalog import Catalog
    t, rpath = _parse_ssh_target(target)
    if key and os.path.exists(key):
        t.key = key
    cap = maxmb << 20 if maxmb else 0
    pgdata, notes = R.stage_remote_pg_catalog(t, rpath, max_bytes=cap)
    if need_heap and table:
        dbs = Catalog.list_databases(pgdata)
        dboid = int(db) if str(db).isdigit() else 0
        if not dboid and db:
            m = [d for d in dbs if d["name"] == db]
            if m:
                dboid = m[0]["oid"]
        cands = ([d for d in dbs if d["oid"] == dboid] if dboid else
                 [d for d in dbs if not d["name"].startswith("template")])
        tab = cat = None
        used_db = 0
        for d in cands:
            c = Catalog(pgdata, d["oid"])
            c.bootstrap()
            # a dropped+recreated table leaves multiple pg_class
            # generations in the mirror - prefer the one whose heap file
            # actually exists on the remote host (real fixture case:
            # t3 oid 16386 dropped, 16395 live)
            hit = _pg_pick_live(
                c, table,
                lambda rfn: R.remote_stat(
                    t, os.path.join(rpath, "base", str(d["oid"]),
                                    str(rfn)))[0])
            if hit is not None:
                cat, used_db, tab = c, d["oid"], hit
                break
        if tab is None:
            notes.append("table not found in remote catalog: %s" % table)
            return pgdata, notes
        rfns = [tab.relfilenode]
        tt = cat.tables.get(tab.toast_oid) if cat else None
        if tt:
            rfns.append(tt.relfilenode)
        pgdata, n2 = R.stage_remote_table_files(
            t, rpath, used_db, rfns, local_pgdata=pgdata, max_bytes=cap)
        notes += n2
    return pgdata, notes


def cmd_pgtables(args) -> int:
    """List databases and user tables of a PGDATA directory."""
    from pgrec.catalog import Catalog
    from pgrec.kingbase import detect_kingbase, kb_version
    pgdata = getattr(args, "pgdata", "")
    if getattr(args, "remote", ""):
        pgdata, notes = remote_stage_pg(
            args.remote, key=str(getattr(args, "sshkey", "") or ""),
            maxmb=int(getattr(args, "maxmb", "0") or 0))
        for n in notes:
            print(n)
    if not os.path.isdir(pgdata):
        print("Error: not a directory: %s" % pgdata)
        return C.EXIT_IO
    # KingBase ES is PG-kernel derived: same engine, different packaging.
    # Surface the identification so operators see which engine is in use.
    if detect_kingbase(pgdata):
        print("engine        : KingBase (%s)" %
              (kb_version(pgdata) or "unknown version"))
        print("recovery path : PG-compatible engine (pgrecover/pgwal)")
    dbs = Catalog.list_databases(pgdata)
    print("databases:")
    for d in dbs:
        print("  oid=%-8d %s" % (d["oid"], d["name"]))
    from core.audit import record as _ar
    _ar(action="pgtables", source="cli", user=_cli_user(),
        target=pgdata, ok=True,
        detail={"databases": [d["name"] for d in dbs]})
    dbspec = str(getattr(args, "db", "") or "")
    if dbspec:
        if dbspec.isdigit():
            dboid = int(dbspec)
        else:
            match = [d for d in dbs if d["name"] == dbspec]
            if not match:
                print("Error: database not found: %s" % dbspec)
                return C.EXIT_ARG
            dboid = match[0]["oid"]
    elif dbs:
        dboid = dbs[0]["oid"]
    if not dbs:
        print("Error: no databases found under %s (catalog unreadable)" % pgdata)
        return C.EXIT_IO
    cat = Catalog(pgdata, dboid)
    cat.bootstrap()
    print("tables (oid schema.name relfilenode kind cols):")
    for t in sorted(cat.tables.values(), key=lambda x: (x.schema, x.name)):
        if t.schema in ("pg_catalog", "information_schema"):
            continue
        print("  %-10d %s.%-30s filenode=%-8s %s %d"
              % (t.oid, t.schema, t.name, t.relfilenode, t.relkind,
                 len(t.columns)))
        for c in t.columns:
            print("      %-24s %s" % (c.name, c.sql_type()))
    return C.EXIT_OK


def _pg_columns_from_spec(spec: str, kes: bool = False):
    """COLS=id:int4,name:varchar(50),salary:numeric(8,2) -> Column list.

    ``kes=True`` means the heap comes from a KingBaseES cluster: there the SQL
    ``date`` keyword is oid 8020 (8 B, align d, µs since 2000-01-01), not PG's
    1082 (4 B, align i), so a plain ``date`` in the spec must be widened or
    every datum after it is cut at the wrong offset.
    """
    from pgrec.catalog import Column
    from pgrec.types import (KES_TYPE_NAMES, KES_TYPE_PHYS, T_KES_DATE,
                             TYPE_NAMES)
    name2oid = {v: k for k, v in TYPE_NAMES.items()}
    name2oid.update({v: k for k, v in KES_TYPE_NAMES.items()})
    cols = []

    def _split_cols(spec: str):
        """Split a COLS spec on commas that are *outside* parentheses, so
        numeric(10,2) survives (regression: naive split broke the type)."""
        out, buf, depth = [], [], 0
        for ch in spec or "":
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth = max(0, depth - 1)
            if ch == "," and depth == 0:
                out.append("".join(buf))
                buf = []
            else:
                buf.append(ch)
        if buf:
            out.append("".join(buf))
        return out

    for part in _split_cols(spec):
        part = part.strip()
        if not part or ":" not in part:
            continue
        cname, ctype = part.split(":", 1)
        typmod = 0
        if "(" in ctype:
            base, rest = ctype.split("(", 1)
            args = rest.rstrip(")").split(",")
            ctype = base
            if ctype in ("varchar", "bpchar", "char"):
                typmod = int(args[0]) + 4
            elif ctype in ("bit", "varbit"):
                if len(args) != 1 or not args[0].isdigit() or not 1 <= int(args[0]) <= 83886080:
                    raise C.ArgError("invalid bit width")
                typmod = int(args[0])
            elif ctype == "numeric":
                p, s = int(args[0]), int(args[1]) if len(args) > 1 else 0
                typmod = ((p << 16) | s) + 4
        tname = ctype.strip()
        if kes and tname == "date":
            tname = KES_TYPE_NAMES[T_KES_DATE]      # 8020: 8 B, align d
        oid = name2oid.get(tname)
        if oid is None:
            raise C.ArgError("Error: unknown PG type: %s" % ctype)
        if oid in KES_TYPE_PHYS:
            typlen, align = KES_TYPE_PHYS[oid]
        else:
            typlen = {"int2": 2, "int4": 4, "int8": 8, "float4": 4, "float8": 8,
                      "bool": 1, "date": 4, "time": 8, "timetz": 12, "timestamp": 8,
                      "timestamptz": 8, "char": 1, "name": 64, "uuid": 16,
                      "xid": 4, "cid": 4, "pg_lsn": 8, "macaddr8": 8,
                      "oid": 4, "tid": 6, "interval": 16, "macaddr": 6}.get(tname, -1)
            align = {"bool": "c", "char": "c", "uuid": "c", "name": "c",
                     "int2": "s", "int8": "d", "float8": "d", "time": "d",
                     "pg_lsn": "d", "tid": "s", "interval": "d", "timetz": "d", "timestamp": "d", "timestamptz": "d"}.get(tname, "i")
        cols.append(Column(cname.strip(), oid, typlen, len(cols) + 1,
                           typmod, align))
    return cols


def _pg_match_table(cat, table: str):
    """Find a table by name, schema.name or oid (pgder-style target pick)."""
    spec = str(table or "").strip()
    if not spec:
        return None
    if spec.isdigit():
        return cat.tables.get(int(spec))
    hit = next((t for t in cat.tables.values() if t.qname == spec), None)
    if hit is None:
        hit = next((t for t in cat.tables.values() if t.name == spec), None)
    return hit


def _pg_layout_from_pgdata(pgdata: str, db: str, table: str):
    """Column layout from an offline PGDATA, including dropped tables.

    Returns ``(columns, dropped)``; ``dropped`` means the definition came
    from dead catalog tuples.  Lets ``pgcarve`` produce importable CSV from
    a raw residual image without any hand-written COLS= or a live instance.
    """
    if not (pgdata and table):
        return None, False
    from pgrec.catalog import Catalog, recover_table_layout
    dbs = Catalog.list_databases(pgdata)
    spec = str(db or "").strip()
    if spec:
        cands = ([{"oid": int(spec)}] if spec.isdigit() else
                 [d for d in dbs if d["name"] == spec])
    else:
        cands = [d for d in dbs if not d["name"].startswith("template")]
    for d in cands:
        t, dropped = recover_table_layout(pgdata, d["oid"], table)
        if t is not None:
            return t.columns, dropped
    return None, False


def _pg_pick_live(cat, table: str, exists) -> Optional[object]:
    """``_pg_match_table`` with dropped-generation awareness: a
    dropped+recreated table leaves several same-name pg_class rows in the
    catalog mirror; prefer the first whose heap file (``exists(relfilenode)``)
    is really there, fall back to the plain first match."""
    spec = str(table or "").strip()
    if not spec:
        return None
    if spec.isdigit():
        return cat.tables.get(int(spec))
    cands = [t for t in cat.tables.values()
             if t.qname == spec or t.name == spec]
    if not cands:
        return None
    for t in cands:
        rfn = t.relfilenode or t.oid
        try:
            if exists(rfn):
                return t
        except Exception:
            pass
    return cands[0]


def cmd_ogrecover(args) -> int:
    import json
    import sys
    from pgrec.astore import page_manifest, scan

    if ((args.page is not None and args.page < 0) or
            (args.slot is not None and args.slot < 1)):
        raise C.ArgError("page starts at 0, slot starts at 1")
    hashes = None
    if (args.mirror or args.slice or args.page_image or args.export_pages) and not args.page_hashes:
        raise C.ArgError("capture sources and page export require --page-hashes")
    if len(args.mirror) + len(args.slice) + len(args.page_image) > 16:
        raise C.ArgError("at most 16 additional capture sources")
    slices = []
    for offset, path in args.slice:
        if (not offset.isascii() or not offset.isdecimal() or len(offset) > 14
                or int(offset) >= 8192 * 2**32):
            raise C.ArgError("invalid capture slice offset")
        slices.append((int(offset), path))
    if getattr(args, "page_hashes", None):
        if len(args.files) != 1:
            raise C.ArgError("--page-hashes requires exactly one segment")
        try:
            hashes = page_manifest(args.page_hashes)
        except (ValueError, OSError) as exc:
            raise C.ArgError("invalid page hashes: %s" % exc) from exc
    columns = None
    if args.cols is not None:
        import re
        supported = {"int2", "int4", "int8", "text", "varchar", "bytea",
                     "bool", "uuid", "date", "timestamp", "numeric", "inet",
                     "time", "timetz", "timestamptz", "interval", "macaddr",
                     "cidr", "bit", "varbit", "tid", "point", "line", "lseg",
                     "box", "circle", "path", "polygon"}
        # Inline arrays use the shared descriptor and element checks.
        supported.update(f"{kind}[]" for kind in (
            "bool", "int2", "int4", "int8", "oid", "float4", "float8", "uuid",
            "text", "varchar", "bytea", "numeric", "inet", "cidr", "bit", "varbit"))
        specs = []
        for part in args.cols.split(","):
            name, _, kind = part.partition(":")
            name, kind = name.strip(), kind.strip()
            # Only these two types accept a physical bit count. Let the
            # shared parser bound it and pass the typmod to RowDecoder.
            sized = re.fullmatch(r"(?:bit|varbit)\([1-9][0-9]{0,7}\)", kind)
            if (not name or "(" in name or ")" in name or
                    (kind not in supported and not sized)):
                raise C.ArgError("expected name:type with " + ", ".join(sorted(supported))
                                 + " (optional width for bit(N), varbit(N))")
            specs.append(name + ":" + kind)
        columns = _pg_columns_from_spec(",".join(specs))
        if len({c.name for c in columns}) != len(columns):
            raise C.ArgError("duplicate column name")
    elif args.partial_columns or args.encoding != "utf-8":
        raise C.ArgError("column options require --cols")
    export = Path(args.export_pages) if args.export_pages else None
    if export is not None:
        try:
            export.mkdir(mode=0o700)
        except OSError as exc:
            raise C.ArgError("cannot create page export directory: %s" % exc) from exc
    code = C.EXIT_OK
    for path in args.files:
        for event in scan(path, columns, args.dead, args.page, args.slot,
                          partial=args.partial_columns, encoding=args.encoding, hashes=hashes,
                          mirrors=args.mirror, slices=slices, images=args.page_image, export=export):
            issue = "error" in event
            if issue:
                code = C.EXIT_IO
            print(json.dumps(event), file=sys.stderr if issue else sys.stdout)
    return code


def cmd_pgrecover(args) -> int:
    """Offline recovery of one PG heap file (dictionary or COLS driven)."""
    from pgrec.catalog import Catalog, toast_file, recover_table_layout
    from pgrec.recover import decode_file, write_csv, write_sql, write_json
    from pgrec.kingbase import (detect_kingbase, kb_encryption, kb_page_probe,
                                kb_version)
    pgdata = getattr(args, "pgdata", "") or ""
    if getattr(args, "remote", ""):
        pgdata, notes = remote_stage_pg(
            args.remote, key=str(getattr(args, "sshkey", "") or ""),
            maxmb=int(getattr(args, "maxmb", "0") or 0),
            table=str(getattr(args, "table", "") or ""),
            db=str(getattr(args, "db", "") or ""),
            need_heap=not str(getattr(args, "file", "") or ""))
        for n in notes:
            print(n)
    if pgdata and detect_kingbase(pgdata):
        print("engine        : KingBase (%s) -> PG-compatible engine" %
              (kb_version(pgdata) or "unknown version"))
        enc = kb_encryption(pgdata)
        if enc:
            # The initdb flag alone is not proof (V9R3C011 @171 declares sm4
            # but serves plain pages) - probe one real page before refusing.
            probe = kb_page_probe(pgdata)
            if probe == "plaintext":
                print("TDE           : %s declared in initdb.conf, but a page "
                      "probe decodes plaintext" % enc)
                print("                -> readable heap samples found")
            elif not getattr(args, "force", False):
                print("No readable heap sample. Damage or encryption possible. "
                      "Use --force for a manual scan.")
                return C.EXIT_IO
    dbspec = str(getattr(args, "db", "") or "")
    dboid = 0
    if dbspec:
        if dbspec.isdigit():
            dboid = int(dbspec)
        elif pgdata:
            match = [d for d in Catalog.list_databases(pgdata)
                     if d["name"] == dbspec]
            if not match:
                print("Error: database not found: %s" % dbspec)
                return C.EXIT_ARG
            dboid = match[0]["oid"]
        else:
            print("Error: --db needs a database oid (no --pgdata given)")
            return C.EXIT_ARG
    table = getattr(args, "table", "")
    fmt = getattr(args, "format", "csv")
    out = getattr(args, "out", "") or "pgrecovered"
    spec = getattr(args, "cols", "")
    deleted = str(getattr(args, "deleted", "1") or "1") in ("1", "yes", "true")
    # KES 的 date 是 8020（8B/align d），与 PG 的 1082（4B/align i）不同：
    # 显式 --cols 声明必须按目标引擎的类型规格解析，否则定长列全错位。
    is_kb = getattr(args, "cmd", "") == "kbrecover" or (bool(pgdata) and detect_kingbase(pgdata))
    columns = _pg_columns_from_spec(spec, kes=is_kb)
    tab = None
    cat = None
    dropped_def = False
    if pgdata and table and not columns:
        dbs = Catalog.list_databases(pgdata)
        if dboid:
            candidates = [d for d in dbs if d["oid"] == dboid]
        else:
            candidates = [d for d in dbs
                          if not d["name"].startswith("template")]
        for d in candidates:
            c = Catalog(pgdata, d["oid"])
            c.bootstrap()
            hit = _pg_match_table(c, table)
            if hit is not None:
                cat, dboid, tab = c, d["oid"], hit
                break
        if tab is None:
            # DROP TABLE removes the live pg_class/pg_attribute rows but the
            # dead tuples stay on the catalog pages until VACUUM.  Rebuild
            # the layout from them - without WAL, backup or an instance.
            for d in candidates:
                t, was_dropped = recover_table_layout(pgdata, d["oid"], table)
                if t is not None:
                    tab, dboid, dropped_def = t, d["oid"], was_dropped
                    break
        if tab is None:
            print("Error: table not found in dictionary: %s" % table)
            return C.EXIT_ARG
        columns = tab.columns
        if dropped_def:
            print("note: table %s is DROPPED - rebuilt %d column(s) from "
                  "dead catalog tuples (no WAL / no backup)" %
                  (table, len(columns)))
    if not columns:
        print("Error: need COLS= or --pgdata with --table")
        return C.EXIT_ARG
    if len({c.name for c in columns}) != len(columns):
        print("Error: duplicate recovery column names")
        return C.EXIT_ARG
    path = getattr(args, "file", "")
    if not path and tab is not None:
        path = tab.file(pgdata, dboid) or ""
    carve_src = str(getattr(args, "carve", "") or "")
    explicit_toast = getattr(args, "toast_file", "") or ""
    explicit_toast_oid = getattr(args, "toast_oid", None)
    if bool(explicit_toast) != (explicit_toast_oid is not None) or (
            explicit_toast_oid is not None and not 0 < explicit_toast_oid < 2**32):
        print("Error: --toast-file requires a matching --toast-oid")
        return C.EXIT_ARG
    if (not path or not os.path.exists(path)) and carve_src:
        if explicit_toast:
            print("Error: --toast-file requires a heap copy as input")
            return C.EXIT_ARG
        # TRUNCATE/DROP unlink the heap file.  The only surviving rows are
        # residual 8K pages on the device / recovered image / tablespace.
        from pgrec.carve import carve
        if getattr(args, "stream", ""):
            print("Error: --carve requires --out for CSV or JSON export")
            return C.EXIT_ARG
        try:
            res = carve(carve_src, columns, out,
                        align=int(getattr(args, "align", 512) or 512),
                        include_deleted=deleted, output_format=fmt)
        except ValueError as exc:
            print("Error: %s" % exc)
            return C.EXIT_ARG
        except OSError as exc:
            print("Error: %s" % exc)
            return C.EXIT_IO
        incomplete = _pg_carve_incomplete(res)
        print("carved: pages_hit=%(pages_hit)d rows=%(rows)d -> %(out)s"
              % res)
        from core.audit import record as _ar
        _ar(action="pgrecover", source="cli", user=_cli_user(),
            target=carve_src, ok=not incomplete,
            detail={"db": dboid or None, "table": table or None,
                    "mode": "carve", "dropped_def": dropped_def,
                    "rows_total": res["rows"]})
        return C.EXIT_IO if incomplete else C.EXIT_OK
    if not path or not os.path.exists(path):
        if dropped_def:
            print("Error: heap file was unlinked by DROP/TRUNCATE: %s" % path)
            print("       rows can only come from residual pages - pass "
                  "--carve <raw-device|image|tablespace-dir>")
        else:
            print("Error: heap file not found: %s" % path)
        return C.EXIT_IO
    tf = explicit_toast or (toast_file(cat, pgdata, dboid, tab)
                           if cat is not None and tab is not None and pgdata else None)
    toast_relation = explicit_toast_oid if explicit_toast else (tab.toast_oid if tab else None)
    if explicit_toast and not os.path.isfile(explicit_toast):
        print("Error: TOAST heap file not found: %s" % explicit_toast)
        return C.EXIT_IO
    stream = str(getattr(args, "stream", "") or "")
    if stream:
        # pgder-style real-time export: flat memory, rows land on disk
        # while the scan progresses (multi-GB tables never materialise)
        from pgrec.recover import stream_export
        sfmt = {"csv": "csv", ".csv": "csv", ".sql": "sql", ".jsonl": "jsonl",
                ".ndjson": "jsonl"}.get(
            os.path.splitext(stream)[1].lower(),
            "sql" if fmt == "sql" else "csv")
        qname = tab.qname if tab else "recovered_table"
        import sys as _sys
        last = [0]

        def _prog(pages, rows):
            if pages - last[0] >= 4096 or rows - last[1] >= 100000:
                last[0], last[1] = pages, rows
                print("[stream] pages=%d rows=%d" % (pages, rows))
                _sys.stdout.flush()

        try:
            res = stream_export(path, columns, stream, fmt=sfmt,
                                include_deleted=deleted, toast_path=tf,
                                table_qname=qname, progress=_prog, table=tab,
                                toast_relation=toast_relation, exclusive=True)
        except KeyboardInterrupt:
            # mid-scan Ctrl+C: whatever rows already reached the file stay
            print("[STOP] interrupted; partial output kept: %s" % stream)
            from core.audit import record as _ar
            _ar(action="pgrecover", source="cli", user=_cli_user(), target=path,
                ok=True, detail={"db": dboid or None, "table": table or None,
                                 "pgdata": pgdata or None, "stream": stream,
                                 "interrupted": True})
            return C.EXIT_OK
        except (OSError, ValueError) as exc:
            print("Error: %s" % exc)
            return C.EXIT_IO
        if res.get("interrupted"):
            print("[STOP] stopped after %d page(s); partial output kept: %s"
                  % (res["pages"], stream))
        print("pages=%(pages)d live=%(live)d deleted=%(dead)d "
              "residual=%(residual)d" % res)
        print("streamed %d row(s), rejected %d -> %s" %
              (res["written"], res["rejected"], stream))
        import json
        for issue in res["issues"]:
            print(json.dumps(issue, ensure_ascii=False))
        if res["issue_count"] > len(res["issues"]):
            print("Additional recovery issues: %d" % (res["issue_count"] - len(res["issues"])))
        if res["bad_pages"]:
            print("bad_pages=%d" % res["bad_pages"])
        if res["review"]:
            print("SQL review only: %s" % res["review"])
        incomplete = bool(res["interrupted"] or res["issue_count"] or res["bad_pages"] or res["review"])
        from core.audit import record as _ar
        _ar(action="pgrecover", source="cli", user=_cli_user(), target=path,
            ok=not incomplete,
            detail={"db": dboid or None, "table": table or None,
                             "pgdata": pgdata or None, "stream": stream,
                             "live": res["live"], "dead": res["dead"],
                             "residual": res["residual"],
                             "rows_total": res["written"]})
        if "error" in res:
            print("Error: %s" % res["error"])
        return C.EXIT_IO if incomplete else C.EXIT_OK
    if os.path.lexists(out):
        print("Refusing to overwrite existing output: %s" % out)
        return C.EXIT_IO
    res = decode_file(path, columns, include_deleted=deleted, toast_path=tf,
                      toast_relation=toast_relation)
    print("pages=%(pages)d live=%(live)d deleted=%(dead)d residual=%(residual)d"
          % res)
    import json
    incomplete = bool(res["issues"] or res["bad_pages"])
    for issue in res["issues"]:
        print(json.dumps(issue, ensure_ascii=False))
    if res["bad_pages"]:
        print("bad_pages=%d" % res["bad_pages"])
    rows = res["rows"]
    if fmt == "sql":
        target = tab or type("T", (), {"qname": "recovered_table"})()
        review = {}
        try:
            write_sql(out, target, columns, rows, exclusive=True, review=review)
        except (OSError, ValueError) as exc:
            print("Error: cannot create recovery SQL: %s" % exc)
            return C.EXIT_IO
        if review:
            print("SQL review only: %s" % review)
            incomplete = True
        print("written: %s" % out)
    elif fmt == "json":
        write_json(out, columns, rows, exclusive=True)
        print("written: %s" % out)
    else:
        write_csv(out, columns, rows, exclusive=True)
        print("written: %s" % out)
    from core.audit import record as _ar
    _ar(action="pgrecover", source="cli", user=_cli_user(), target=path,
        ok=not incomplete, detail={"db": dboid or None, "table": table or None,
                         "pgdata": pgdata or None,
                         "live": res["live"], "dead": res["dead"],
                         "residual": res["residual"],
                         "rows_total": len(rows)})
    return C.EXIT_IO if incomplete else C.EXIT_OK


def cmd_pgwal(args) -> int:
    """Parse a WAL segment: operation stats + row extraction + transaction
    redo SQL / COPY bundle / record JSON dump (pg_walex capability set)."""
    from pgrec.wal import WalReader, extract_rows
    from pgrec.redo import (TableSpec, dump_records_json, incomplete_redo_xids, parse_lsn,
                            table_map_from_catalog, write_copy_bundle,
                            write_sql_redo)
    from pgrec.wal_transactions import collect_committed_ops
    path = getattr(args, "file", "")
    if getattr(args, "remote", ""):
        from recovery import remote as R
        t, rpath = _parse_ssh_target(args.remote)
        key = str(getattr(args, "sshkey", "") or "")
        if key and os.path.exists(key):
            t.key = key
        wdir, notes = R.stage_remote_wal(
            t, rpath, segments=[os.path.basename(path)] if path else None,
            max_bytes=int(getattr(args, "maxmb", "0") or 0) << 20)
        for n in notes:
            print(n)
        if path:
            local = os.path.join(wdir, os.path.basename(path))
            if not os.path.exists(local) and notes:
                cand = [f for f in os.listdir(wdir)
                        if f[0] in "0123456789ABCDEF" and len(f) == 24]
                local = os.path.join(wdir, cand[0]) if cand else local
            path = local
    r = WalReader(path)
    requested_out = getattr(args, "out", "") or ""
    requested_fmt = getattr(args, "format", "csv")
    if requested_out and requested_fmt in ("sql", "copy"):
        try:
            # Executable redo requires a complete, ordered, identified segment.
            stats = r.parse_segments([path], verify_records=False,
                                     verify_filenames=True)
            if not getattr(r, "kes", False):
                stats = r.parse_segments([path], verify_records=True,
                                         verify_filenames=True)
            else:
                print("WARNING: Kingbase WAL record CRC verification is not validated; manual validation is required.")
        except Exception as exc:
            print("Error: executable WAL redo requires a complete verified segment: %s" % exc)
            return C.EXIT_IO
    else:
        stats = r.parse()
    print("records: %(records)d" % stats)
    for k in ("insert", "delete", "update", "hot_update", "truncate",
              "multi_insert", "xact"):
        if k in stats:
            print("  %-12s %d" % (k, stats[k]))
    if r.warnings:
        print("warnings: %d (first: %s)" % (len(r.warnings),
                                            r.warnings[0]))
    spec = getattr(args, "cols", "")
    table = getattr(args, "table", "")
    out = getattr(args, "out", "")
    fmt = getattr(args, "format", "csv")
    start_lsn = parse_lsn(getattr(args, "start_lsn", "") or "") or 0
    end_lsn = parse_lsn(getattr(args, "end_lsn", "") or "") or 0
    xid_f = int(getattr(args, "xid", 0) or 0)
    rnode_filter = str(getattr(args, "rnode", "") or "").strip()
    want_rnode = None
    if rnode_filter:
        try:
            want_rnode = tuple(int(x) for x in rnode_filter.split(","))
        except ValueError:
            want_rnode = ()
        if len(want_rnode) != 3 or any(not 0 <= oid < 2**32 for oid in want_rnode):
            print("Error: --rnode expects spc,db,rel")
            return C.EXIT_ARG
    aliases = {want_rnode} if want_rnode is not None else set()
    if want_rnode is not None and want_rnode[0] in (0, 1663):
        aliases.add((1663 if want_rnode[0] == 0 else 0, *want_rnode[1:]))
    if out:
        if (not 0 <= start_lsn < 2**64 or not 0 <= end_lsn < 2**64
                or (end_lsn and end_lsn < start_lsn)
                or any(value and parse_lsn(value) is None for value in
                       (getattr(args, "start_lsn", ""), getattr(args, "end_lsn", "")))):
            print("Error: invalid WAL LSN range")
            return C.EXIT_ARG
    from core.audit import record as _ar
    _ar(action="pgwal", source="cli", user=_cli_user(), target=path,
        ok=True, detail={"records": stats.get("records"),
                         "insert": stats.get("insert"),
                         "delete": stats.get("delete"),
                         "update": stats.get("update"),
                         "truncate": stats.get("truncate"),
                         "warnings": len(r.warnings)})
    if out and fmt == "json":
        records = (rec for rec in r.records
                   if start_lsn <= rec.lsn and (not end_lsn or rec.lsn <= end_lsn)
                   and (not xid_f or xid_f == rec.xid)
                   and (not aliases or any(b.get("rnode") in aliases for b in rec.blocks)))
        try:
            dump_records_json(out, records, exclusive=True)
        except OSError as exc:
            print("Error: cannot create WAL JSON output: %s" % exc)
            return C.EXIT_IO
        print("written: %s" % out)
        return C.EXIT_OK
    pgdata = getattr(args, "pgdata", "") or ""
    dbspec = getattr(args, "db", "") or ""

    def scoped_tables(tables):
        return {key: spec for key, spec in tables.items() if key in aliases} if aliases else tables

    def committed_redo(tables, *, manual_layout=False):
        ops, report = collect_committed_ops(
            r.records, tables, kes=r.kes, start_lsn=start_lsn,
            end_lsn=end_lsn, xid=xid_f)
        if manual_layout:
            for op in ops:
                if op["op"] != "INSERT":
                    op.setdefault("quarantine_reason", "manual layout has no verified key for UPDATE or DELETE")
        print("redo ops    : %d (committed XIDs only)" % len(ops))
        print("transaction outcomes: committed=%d aborted=%d prepared=%d excluded_records=%d"
              % (len(report["committed_xids"]), len(report["aborted_xids"]),
                 len(report["prepared_xids"]), report["excluded_record_count"]))
        suspect_outcomes = bool(report["conflicting_xids"] or report["malformed_xact_lsns"])
        if suspect_outcomes:
            print("WARNING: excluded conflicting XIDs=%d; malformed XACT records=%d"
                  % (len(report["conflicting_xids"]), len(report["malformed_xact_lsns"])))
        incomplete = incomplete_redo_xids(ops)
        if incomplete:
            print("WARNING: quarantined %d transaction(s): incomplete row images or inconsistent WAL scope"
                  % len(incomplete))
        return ops, bool(incomplete) or suspect_outcomes

    # ---- catalog mode: resolve tables + columns from the data dictionary
    tables = {}
    dbname = ""
    manual_layout = False
    if pgdata and dbspec:
        from pgrec.catalog import Catalog
        dboid = 0
        if dbspec.isdigit():
            dboid = int(dbspec)
        else:
            match = [d for d in Catalog.list_databases(pgdata)
                     if d["name"] == dbspec]
            if not match:
                print("Error: database not found: %s" % dbspec)
                return C.EXIT_ARG
            dboid, dbname = match[0]["oid"], dbspec
        tables = table_map_from_catalog(pgdata, dboid, dbname, table)
        if not tables:
            print("Error: no user tables resolved%s"
                  % (" for %s" % table if table else ""))
            return C.EXIT_ARG
        tables = scoped_tables(tables)
        if not tables:
            print("Error: --rnode does not match any table in the selected catalog")
            return C.EXIT_ARG
        print("catalog mode : %d table(s)%s" % (
            len(tables), " (filtered: %s)" % table if table else ""))
    elif spec and out and fmt in ("sql", "copy"):
        import re
        identifier = r"[a-z_][a-z0-9_]*"
        if want_rnode is None or not re.fullmatch(rf"{identifier}(?:\.{identifier})?", table):
            print("Error: manual WAL redo requires --rnode and a lower-case --table [schema.]name")
            return C.EXIT_ARG
        columns = _pg_columns_from_spec(spec, kes=r.kes)
        names = [c.name for c in columns]
        if (not names or len(set(names)) != len(names)
                or not all(re.fullmatch(identifier, name) for name in names)):
            print("Error: manual WAL redo requires distinct lower-case column identifiers")
            return C.EXIT_ARG
        qualified = ".".join('"%s"' % part for part in table.split("."))
        for column in columns:
            column.name = '"%s"' % column.name
        tables = {want_rnode: TableSpec(want_rnode, qualified, columns)}
        manual_layout = True
    if tables and out:
        ops, incomplete = (committed_redo(tables, manual_layout=manual_layout)
                           if fmt in ("sql", "copy") else ([], False))
        if fmt == "sql":
            try:
                n = write_sql_redo(out, ops, dbname=dbname, tables=tables, exclusive=True)
            except OSError as exc:
                print("Error: cannot create WAL SQL output: %s" % exc)
                return C.EXIT_IO
            print("redo stmts  : %d -> %s" % (n, out))
        elif fmt == "copy":
            try:
                d = write_copy_bundle(out, ops, tables, dbname=dbname, exclusive=True)
            except OSError as exc:
                print("Error: cannot create WAL COPY bundle: %s" % exc)
                return C.EXIT_IO
            print("copy bundle : manifest.txt in %s" % d)
        else:
            print("Error: catalog mode supports --format sql|copy|json")
            return C.EXIT_ARG
        _ar(action="pgwal-redo", source="cli", user=_cli_user(),
            target=path, ok=not incomplete,
            detail={"ops": len(ops), "fmt": fmt, "out": out})
        return C.EXIT_IO if incomplete else C.EXIT_OK

    # ---- auto-catalog mode (pgder/pg_walex capability): no external
    # dictionary at all - the table structures are mined from the WAL's
    # own catalog changes (pg_class/pg_attribute/pg_type tuples + FPIs)
    if not spec and not (pgdata and dbspec) and out:
        from pgrec.walcat import WalCatalog
        cat = WalCatalog()
        for rec in r.records:
            cat.feed(rec, kes=getattr(r, "kes", False))
        tables = {}
        for rnode, qname, cols in cat.table_specs():
            tables[rnode] = TableSpec(rnode, qname, cols)
        if not tables:
            print("auto-catalog : no user tables registered in this WAL "
                  "window (need the CREATE TABLE + DML in-window)")
            return C.EXIT_ARG
        tables = scoped_tables(tables)
        if not tables:
            print("Error: --rnode does not match any table mined from WAL")
            return C.EXIT_ARG
        summ = cat.summary()
        print("auto-catalog : %d table(s) mined from WAL "
              "(rels=%d attrs=%d types=%d)" % (
                  len(tables), summ["rels"], summ["attrs"], summ["types"]))
        for ev in cat.events[:8]:
            print("  [%s]" % ev)
        if fmt == "sql":
            ops, incomplete = committed_redo(tables)
            try:
                n = write_sql_redo(out, ops, tables=tables, exclusive=True)
            except OSError as exc:
                print("Error: cannot create WAL SQL output: %s" % exc)
                return C.EXIT_IO
            print("redo stmts  : %d -> %s" % (n, out))
        else:
            print("Error: auto-catalog mode supports --format sql "
                  "(use --cols for copy/json)")
            return C.EXIT_ARG
        _ar(action="pgwal-redo", source="cli", user=_cli_user(),
            target=path, ok=not incomplete,
            detail={"ops": len(ops), "fmt": fmt, "out": out,
                    "auto_catalog": summ})
        return C.EXIT_IO if incomplete else C.EXIT_OK

    if spec and out:
        kes = r.kes
        columns = _pg_columns_from_spec(spec, kes=kes)
        rows = []
        for rec in r.records:
            if (xid_f and rec.xid != xid_f) or rec.lsn < start_lsn or (end_lsn and rec.lsn > end_lsn):
                continue
            if aliases and not any(b.get("rnode") in aliases for b in rec.blocks):
                continue
            for wr in extract_rows(rec, columns, kes=kes):
                # WAL rows carry op/xid/lsn, not page/state: adapt them to
                # the write_csv shape (regression: this path crashed with
                # KeyError before it ever produced output)
                vals = wr.get("values")
                rows.append({
                    "values": vals if vals is not None else
                              [""] * len(columns),
                    "page": wr.get("blkno", ""),
                    "state": "%s/xid=%s" % (wr.get("op", ""),
                                            wr.get("xid", "")),
                })
        from pgrec.recover import write_csv
        try:
            write_csv(out, columns, rows, exclusive=True)
        except OSError as exc:
            print("Error: cannot create WAL CSV output: %s" % exc)
            return C.EXIT_IO
        print("rows: %d -> %s" % (len(rows), out))
        _ar(action="pgwal-extract", source="cli", user=_cli_user(),
            target=path, ok=True, detail={"rows": len(rows), "out": out})
    return C.EXIT_OK


def _pg_carve_incomplete(result):
    if result["slot_conflicts"]:
        print("Recovery incomplete: %d slot conflicts" % result["slot_conflicts"])
    if result["invalid_slots"]:
        print("Recovery incomplete: %d invalid slots" % result["invalid_slots"])
    if result["undecodable_rows"]:
        print("Recovery incomplete: %d undecodable rows" % result["undecodable_rows"])
    for error in result["source_errors"]:
        print("Error reading recovery source: %s" % error)
    if not result["rows"]:
        print("Recovery incomplete: no recoverable rows")
    return bool(result["slot_conflicts"] or result["invalid_slots"] or
                result["undecodable_rows"] or result["source_errors"] or not result["rows"])


def cmd_pgcarve(args) -> int:
    """Carve PG heap pages from a raw device / orphaned file.

    With ``--cols`` the tuples are decoded against a hand-written layout.
    Without it the tool emits raw tuple evidence: the last-resort path when
    the catalog, the backup and the WAL are all gone.
    """
    from pgrec.carve import carve
    path = getattr(args, "file", "")
    out = getattr(args, "out", "pgcarved.csv")
    spec = getattr(args, "cols", "")
    cols = _pg_columns_from_spec(spec)
    if spec and not cols:
        print("Error: invalid COLS= (e.g. COLS=id:int4,name:varchar(50))")
        return C.EXIT_ARG
    if not cols:
        cols, dropped = _pg_layout_from_pgdata(
            str(getattr(args, "pgdata", "") or ""),
            str(getattr(args, "db", "") or ""),
            str(getattr(args, "table", "") or ""))
        if cols:
            print("note: column layout rebuilt from offline catalog%s "
                  "(%d columns, no WAL / no instance)" %
                  (" (table is DROPPED, dead tuples used)" if dropped else "",
                   len(cols)))
    if not cols:
        print("note: no COLS supplied -> raw tuple evidence mode "
              "(no catalog, no type inference)")
    align = 512
    if getattr(args, "align", None):
        try:
            align = int(args.align)
        except (TypeError, ValueError):
            align = 512
    try:
        res = carve(path, cols, out, align=align)
    except OSError as e:
        print("Error: %s" % e)
        return C.EXIT_IO
    print("pages_seen=%(pages_seen)d pages_hit=%(pages_hit)d rows=%(rows)d"
          % res)
    print("written: %s" % res["out"])
    if res.get("raw"):
        print("note: _hex holds the tuple body; decode with --cols once the "
              "column layout is known. No values were guessed.")
    return C.EXIT_IO if _pg_carve_incomplete(res) else C.EXIT_OK


# ---------------------------------------------------------------------------
# dameng / kingbase group
# ---------------------------------------------------------------------------
def _dm_cols(spec: str) -> List[dict]:
    """COLS=id:int4,name:varchar,salary:float8,addr:char(20) -> dmrec spec."""
    import re
    cols = []
    if not spec:
        return cols
    pattern = r"\s*([^:,]+?)\s*:\s*([A-Za-z][A-Za-z0-9_]*(?::[A-Za-z0-9_-]+)?)(?:\(([0-9]{1,5})\))?\s*"
    for part in spec.split(","):
        match = re.fullmatch(pattern, part)
        if match is None or not match[1].strip() or (match[3] is not None and not int(match[3])):
            raise ValueError("invalid DM column definition: %s" % part.strip())
        cols.append(dict(name=match[1].strip(), type=match[2], size=int(match[3] or 0)))
    return cols


def cmd_dmscan(args) -> int:
    """Diagnose a DM data file: page size probe, page kinds, row counts."""
    from dmrec.carve import probe_page_size
    from dmrec.pages import PAGE_KIND_NAMES, parse_page
    path = getattr(args, "file", "")
    try:
        with open(path, "rb") as fh:
            data = fh.read()
    except OSError as e:
        print("Error: %s" % e)
        return C.EXIT_IO
    ps = probe_page_size(data)
    if ps is None:
        print("not a DM data file (no valid pages): %s" % path)
        return C.EXIT_IO
    kinds: Dict[str, int] = {}
    total_rows = 0
    deleted = 0
    protected = ps in (16384, 32768)
    for i in range(len(data) // ps):
        p = parse_page(data, i * ps, ps, protected)
        if p is None:
            continue
        name = PAGE_KIND_NAMES.get(p.page_kind, "0x%x" % p.page_kind)
        kinds[name] = kinds.get(name, 0) + 1
        total_rows += len(p.rows)
        deleted += sum(1 for r in p.rows if r["deleted"])
    print("file          : %s" % path)
    print("page size     : %d (%d pages)" % (ps, len(data) // ps))
    print("page kinds    : %s" % ", ".join("%s=%d" % kv
                                           for kv in sorted(kinds.items())))
    print("rows          : %d (deleted %d)" % (total_rows, deleted))
    from core.audit import record as _ar
    _ar(action="dmscan", source="cli", user=_cli_user(), target=path,
        ok=True, detail={"page_size": ps, "rows": total_rows,
                         "deleted": deleted, "kinds": kinds})
    return C.EXIT_OK


# KEY=VALUE arguments accepted after the positional file (Go-style CLI).
_DM_KW = ("COLS", "DICT", "TABLE", "FORMAT", "OUT", "OUTPUT", "LAYOUT",
          "CHARSET", "AUTO")


def cmd_dmtables(args) -> int:
    """Browse the table catalogue rebuilt from an offline DM SYSTEM.DBF."""
    import json
    from dmrec.dict import (load_dictionary, spec_columns,
                            table_layout_suspect)
    path = getattr(args, "file", "")
    try:
        dic = load_dictionary(path)
    except (OSError, ValueError) as e:
        print("Error: %s" % e)
        return C.EXIT_IO
    print("file      : %s" % path)
    print("objects   : %d" % len(dic.objects))
    print("tables    : %d" % len(dic.tables))
    for t in dic.tables:
        names = [c["name"] for c in spec_columns(t)]
        suspect = table_layout_suspect(t)
        shown = ",".join(names)
        if len(shown) > 160:
            shown = shown[:157] + "..."
        print("  %-28s id=%-6s confidence=%-16s cols=%d %s%s"
              % (t["name"], t.get("id"), t.get("confidence", "?"),
                 len(names), shown,
                 ("  SUSPECT=%s" % suspect) if suspect else ""))
    for w in dic.warnings:
        print("warning   : %s" % w)
    if getattr(args, "json", False):
        print(json.dumps(dic.to_json(), ensure_ascii=False, indent=2))
    from core.audit import record as _ar
    _ar(action="dmtables", source="cli", user=_cli_user(), target=path,
        ok=True, detail={"tables": len(dic.tables),
                         "objects": len(dic.objects)})
    return C.EXIT_OK


def _dm_segment_samples(path: str, samples: int = 8, *, segment=None):
    """Sample raw row bodies per page-header storage id.

    Only the bodies are needed to score dictionary candidates; no column
    layout is applied here, so this works before any dictionary is known.
    """
    import mmap
    from dmrec import carve as _carve_mod
    from dmrec.carve import PROBE_WINDOW, parse_stream, probe_page_size
    out: Dict[int, list] = {}
    # The Cython build declares parse_page/parse_stream's data parameter as
    # bytes and rejects mmap; the pure-Python build accepts it.  scan_file
    # already switches on this, so the sampler must use the same rule or
    # AUTO=1 crashes only in the packaged binary (171 DM8 regression).
    is_cython = ("cyfunction" in repr(_carve_mod.parse_stream)
                 or "built-in" in repr(_carve_mod.parse_stream))
    with open(path, "rb") as fh:
        if is_cython:
            data = fh.read()
        else:
            try:
                data = mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ)
            except ValueError:
                return out
        try:
            ps = probe_page_size(data[:PROBE_WINDOW])
            if ps is None:
                raise ValueError("not a DM data file (no valid pages): %s"
                                 % path)
            for _i, pg in parse_stream(data, ps, ps in (16384, 32768)):
                if (not pg.is_data_page or not pg.rows
                        or (segment is not None and pg.storage_id != segment)):
                    continue
                bucket = out.setdefault(pg.storage_id, [])
                for r in pg.rows:
                    if len(bucket) >= samples:
                        break
                    bucket.append(bytes(r["body"]))
        finally:
            if hasattr(data, "close"):
                data.close()
    return out


def _dm_incomplete_input(res, *, strict_values=False):
    diagnostics = {
        "trailing_bytes": res["trailing_bytes"],
        "row_count_shortfall_pages": res["row_count_shortfalls"],
        "rejected_data_pages": res["rejected_data_pages"],
    }
    if strict_values:
        diagnostics["uncertain_rows"] = res["uncertain_rows"]
    flags = ["%s=%d" % (key, count) for key, count in diagnostics.items() if count]
    if flags:
        print("Incomplete DM input: " + " ".join(flags))
    return bool(flags)


def _dmrecover_auto(path: str, dic, out: str, fmt: str,
                    layout: str, charset: str, *, segment=None,
                    deleted_only=False) -> int:
    """Offline dictionary join with automatic per-segment table attribution.

    The attribution is a heuristic (row decoding scores), so every result
    carries its confidence and a low-confidence warning; nothing is silently
    relabelled as a known table.
    """
    from dmrec.auto import attribute_file
    from dmrec.carve import scan_file, write_csv, write_sql
    from dmrec.dict import spec_columns, table_layout_suspect
    candidates = []
    skipped = 0
    for t in dic.tables:
        spec = spec_columns(t)
        if not spec or table_layout_suspect(t):
            skipped += 1
            continue
        candidates.append({"name": t["name"], "id": t.get("id"),
                           "spec": spec, "cols": t.get("cols") or []})
    if skipped:
        print("note: %d dictionary table(s) skipped as unreliable heuristic "
              "layouts (browse with: aidbm dmtables <SYSTEM.DBF>)" % skipped)
    if not candidates:
        print("Error: no reliable dictionary table to attribute "
              "(all %d candidate(s) look like joined column noise)"
              % len(dic.tables))
        return C.EXIT_ARG
    try:
        samples = _dm_segment_samples(path, segment=segment)
    except (OSError, ValueError) as e:
        print("Error: %s" % e)
        return C.EXIT_IO
    if not samples:
        print("Error: no data rows available for attribution" +
              ("" if segment is None else " in segment %d" % segment))
        return C.EXIT_IO
    ambiguities = {}
    attributed = attribute_file(samples, candidates, charset, layout=layout,
                                ambiguities=ambiguities)
    for seg in sorted(samples.keys() - attributed.keys()):
        matches = ambiguities.get(seg)
        reason = ("ambiguous dictionary matches: " + ", ".join(matches)
                  if matches else "no dictionary match")
        print("segment %-6s -> (%s; rows skipped)" % (seg, reason))
    if not attributed:
        print("Error: no segment could be attributed to a dictionary table")
        return C.EXIT_IO
    specs = {seg: a["spec"] for seg, a in attributed.items()}
    try:
        res = scan_file(path, [], layout=layout, charset=charset,
                        cols_by_seg=specs, segment=segment,
                        deleted_only=deleted_only)
    except (OSError, ValueError) as e:
        print("Error: %s" % e)
        return C.EXIT_IO
    groups: Dict[int, list] = {}
    for r in res["rows"]:
        groups.setdefault(r.get("seg", 0), []).append(r)
    print("page_size=%(page_size)d pages=%(pages_seen)d rows=%(live)d "
          "deleted=%(deleted)d bad=%(bad_rows)d" % res)
    print("note: confidence measures row/layout fit only, not whether the "
          "table name is correct; a table may be reused for several segments")
    ext = "sql" if fmt == "sql" else "csv"
    review = {}
    written = []
    for seg, rows in sorted(groups.items()):
        att = attributed[seg]
        name = att["name"]
        safe = "".join(ch if ch.isalnum() or ch in "_-$" else "_"
                       for ch in name)
        # several segments can be attributed to the same dictionary table;
        # the storage id MUST be in the filename or the later segment
        # silently overwrites the earlier one (171 DM8 regression)
        fname = "%s.seg%s.%s.%s" % (out, seg, safe, ext)
        try:
            if fmt == "sql":
                write_sql(fname, name, specs[seg], rows, review=review, inferred_table=True)
            else:
                write_csv(fname, specs[seg], rows)
        except (OSError, ValueError) as exc:
            print("Error: cannot create DM output: %s" % exc)
            return C.EXIT_IO
        written.append(fname)
        print("segment %-6s -> %-24s confidence=%3d%% rows=%d -> %s"
              % (seg, name, att["confidence"], len(rows), fname))
        if att["confidence"] < 60:
            print("  warning: low-confidence heuristic attribution; "
                  "verify the column layout before importing")
    for w in dic.warnings:
        print("dictionary warning: %s" % w)
    if review:
        print("SQL review only (not inserted): %s" % review)
    incomplete_input = _dm_incomplete_input(res)
    incomplete = bool(review or res["bad_rows"] or not res["rows"] or res["skipped_segs"]
                      or incomplete_input)
    if incomplete:
        print("Recovery incomplete; inspect the segment and row diagnostics")
    from core.audit import record as _ar
    _ar(action="dmrecover-auto", source="cli", user=_cli_user(),
        target=path, ok=not incomplete,
        detail={"rows": len(res["rows"]), "segments": len(written),
                "files": written, "dict_tables": len(dic.tables)})
    return C.EXIT_IO if incomplete else C.EXIT_OK


def cmd_dmrecover(args) -> int:
    """Recover rows from a DM data file (incl. deleted), fully offline.

    Column layout sources, in priority order: hand-written ``COLS=``, an
    offline ``SYSTEM.DBF`` dictionary joined by ``TABLE=``, or automatic
    per-segment attribution from that dictionary (``AUTO=1``).  No running
    instance, no backup and no redo log are needed.
    """
    from dmrec.carve import scan_file, validate_csv_columns, write_csv_grouped, write_sql
    from dmrec.dict import (load_dictionary, spec_columns,
                            table_layout_suspect)
    kw = parse_kwargs(getattr(args, "kwargs", None), _DM_KW)
    path = getattr(args, "file", "")
    cols_spec = kw.get("COLS") or getattr(args, "cols", "") or ""
    dict_file = kw.get("DICT") or getattr(args, "dict_file", "") or ""
    table = kw.get("TABLE") or getattr(args, "table", "") or ""
    out = (kw.get("OUTPUT") or kw.get("OUT") or getattr(args, "out", "")
           or "dm_recovered")
    fmt = kw.get("FORMAT") or getattr(args, "format", "csv") or "csv"
    layout = kw.get("LAYOUT") or getattr(args, "layout", "real") or "real"
    charset = kw.get("CHARSET") or getattr(args, "charset", "gbk") or "gbk"
    auto = (str(kw.get("AUTO", "")).lower() in ("1", "yes", "true")
            or bool(getattr(args, "auto", False)))
    if fmt not in ("csv", "sql"):
        print("Error: FORMAT must be csv|sql")
        return C.EXIT_ARG
    if layout not in ("real", "dmdul"):
        print("Error: LAYOUT must be real|dmdul")
        return C.EXIT_ARG
    try:
        cols = _dm_cols(cols_spec)
    except ValueError as exc:
        print("Error: %s" % exc)
        return C.EXIT_ARG
    salvage = getattr(args, "salvage", False)
    size = getattr(args, "page_size", None)
    options = {key: getattr(args, key, None) for key in
               ("base_offset", "pages", "logical_page", "segment", "deleted_only", "raw_rows", "page_hashes", "mirror", "page_map")}
    strict = getattr(args, "strict", False)
    if not salvage:
        segment = options.pop("segment")
        deleted_only = options.pop("deleted_only")
        if segment is not None and not 0 <= segment <= 0xffffffff:
            print("Error: invalid storage id")
            return C.EXIT_ARG
    if not salvage and (size or any(v is not None and v is not False for v in options.values())):
        print("Error: physical selection and evidence options require --salvage")
        return C.EXIT_ARG
    if salvage:
        if (not cols or auto or dict_file or fmt != "csv" or kw.get("OUT")
                or kw.get("OUTPUT") or getattr(args, "out", "") not in ("", "dm_recovered")):
            print("Error: --salvage requires COLS and emits JSON evidence on stdout only")
            return C.EXIT_ARG
        import json
        try:
            evidence = scan_file(path, cols, layout=layout, charset=charset,
                                 salvage=True, page_size=size, **options)
            print(json.dumps(evidence, default=lambda x: {"hex": x.hex()}
                             if isinstance(x, (bytes, bytearray)) else str(x)))
        except (OSError, ValueError) as e:
            print("Error: %s" % e)
            return C.EXIT_IO
        return C.EXIT_IO if strict and evidence["incomplete"] else C.EXIT_OK

    if not cols and dict_file:
        try:
            dic = load_dictionary(dict_file)
        except (OSError, ValueError) as e:
            print("Error: cannot read offline dictionary: %s" % e)
            return C.EXIT_IO
        print("offline dictionary: %s (%d tables)"
              % (dict_file, len(dic.tables)))
        if auto:
            if strict:
                print("Error: strict export requires one explicit column layout or dictionary table")
                return C.EXIT_ARG
            return _dmrecover_auto(path, dic, out, fmt, layout, charset,
                                   segment=segment, deleted_only=deleted_only)
        if table:
            rec = next((t for t in dic.tables if t["name"].casefold() == table.casefold()), None)
            if rec is None:
                print("Error: table not found in dictionary: %s" % table)
                print("available tables: %s"
                      % ", ".join(dic.table_names()[:40]))
                return C.EXIT_ARG
            if fmt == "sql" and segment is None:
                print("Error: DICT and TABLE SQL export requires an explicit --segment")
                return C.EXIT_ARG
            cols = spec_columns(rec)
            print("table: %s (id=%s confidence=%s) cols=%s"
                  % (rec["name"], rec.get("id"),
                     rec.get("confidence", "?"),
                     ",".join(c["name"] for c in cols)))
            suspect = table_layout_suspect(rec)
            if suspect:
                print("warning: dictionary layout for %s looks unreliable "
                      "(%s); decoded rows need manual verification"
                      % (rec["name"], suspect))
        if not cols:
            print("Error: no column layout. Use TABLE=<name>, AUTO=1, or "
                  "COLS=... (browse with: aidbm dmtables %s)" % dict_file)
            return C.EXIT_ARG
    if not cols:
        print("Error: COLS= is required "
              "(e.g. COLS=id:int4,name:varchar,salary:float8), or "
              "DICT=<SYSTEM.DBF> TABLE=<name> / AUTO=1 works without COLS")
        return C.EXIT_ARG
    if fmt == "csv":
        try:
            validate_csv_columns(cols)
        except ValueError as exc:
            print("Error: %s" % exc)
            return C.EXIT_ARG
    try:
        res = scan_file(path, cols, layout=layout, charset=charset,
                        segment=segment, deleted_only=deleted_only)
    except (OSError, ValueError) as e:
        print("Error: %s" % e)
        return C.EXIT_IO
    print("page_size=%(page_size)d pages=%(pages_seen)d rows=%(live)d "
          "deleted=%(deleted)d bad=%(bad_rows)d" % res)
    if segment is not None and not res["matching_pages"]:
        print("Error: requested storage segment was not found")
        return C.EXIT_IO
    segs = res.get("segs") or {}
    if len(segs) > 1:
        print("segments: " + ", ".join("%s=%d" % ("0x%x" % k if isinstance(
            k, int) else k, v) for k, v in sorted(segs.items())))
        print("note: multiple segments = rows from different tables (D1); "
              "split by page-header storage id (@0x3A)")
    review = {}
    if fmt == "sql":
        try:
            p = write_sql(out, table or "recovered_table", cols, res["rows"], review=review,
                          encountered_segments=res["encountered_segments"])
        except ValueError as exc:
            print("Error: %s" % exc)
            return C.EXIT_ARG
        except OSError as exc:
            print("Error: cannot create DM output: %s" % exc)
            return C.EXIT_IO
    else:
        try:
            _rt = write_csv_grouped(out, cols, res["rows"])
        except OSError as exc:
            print("Error: cannot create DM output: %s" % exc)
            return C.EXIT_IO
        p = _rt[0]
        if len(_rt) > 1:
            print("per-segment files:")
            for f in _rt[1:]:
                print("  %s" % f)
    print("written: %s" % p)
    if review:
        print("SQL review only (not inserted): %s" % review)
    incomplete_input = False
    if fmt == "sql" or strict:
        incomplete_input = _dm_incomplete_input(res, strict_values=strict)
    incomplete = (fmt == "sql" or strict) and bool(
        review or res["bad_rows"] or not res["rows"] or res.get("skipped_segs") or incomplete_input)
    from core.audit import record as _ar
    _ar(action="dmrecover", source="cli", user=_cli_user(), target=path,
        ok=not incomplete, detail={"live": res["live"], "deleted": res["deleted"],
                         "bad_rows": res["bad_rows"], "out": p,
                         "page_size": res["page_size"]})
    return C.EXIT_IO if incomplete else C.EXIT_OK


def cmd_dmfixredo(args) -> int:
    """Diagnose (default) or repair a DM rlog header running ahead of the
    physical tail - the -723 PWR-collect failure shape."""
    from dmrec.rlog import analyze, repair
    path = getattr(args, "file", "")
    if not os.path.exists(path):
        print("Error: no such file: %s" % path)
        return C.EXIT_IO
    try:
        rep = analyze(path)
    except ValueError as e:
        print("Error: %s" % e)
        return C.EXIT_IO
    h = rep["header"]
    print("file          : %s" % path)
    print("version       : %s  db_magic: 0x%08X" % (h["version"],
                                                    h["db_magic"]))
    print("clsn          : %d @ %d" % (h["clsn"], h["clsn_off"]))
    print("header        : free=%d next_seq=%d c_seqno=%d c_lsn=%d"
          % (h["free"], h["next_seq"], h["c_seqno"], h["c_lsn"]))
    print("physical      : packages=%d last_seq=%s last_lsn=%s"
          % (rep["packages"], rep["last_seq"], rep["last_lsn"]))
    for d in rep["diag"]:
        print("issue         : %s" % d)
    fix = rep.get("repair")
    if not fix:
        if not rep["diag"]:
            print("verdict       : header consistent with the physical tail")
        from core.audit import record as _ar
        _ar(action="dmfixredo", source="cli", user=_cli_user(), target=path,
            ok=True, detail={"packages": rep["packages"]})
        return C.EXIT_OK
    print("lost          : %d package(s), %d LSN(s) never flushed"
          % (rep["lost"]["packages"], rep["lost"]["lsns"]))
    print("repair        : free=%d next_seq=%d g_next_seq=%d "
          "c_seqno=%d c_lsn=%d"
          % (fix["free"], fix["next_seq"], fix["g_next_seq"],
             fix["c_seqno"], fix["c_lsn"]))
    if not getattr(args, "apply", False):
        print("mode          : analyze only (add --apply to patch; work on "
              "a BACKUP copy)")
        from core.audit import record as _ar
        _ar(action="dmfixredo", source="cli", user=_cli_user(), target=path,
            ok=True, detail={"packages": rep["packages"], "apply": False})
        return C.EXIT_OK
    res = repair(path, dmmdf=getattr(args, "dmmdf",
                                     "/dm/dbms/bin/dmmdf"), apply=True)
    print("patched       : %s" % res["patched"])
    print("checksum      : %s" %
          ("recomputed via dmmdf" if res.get("chksum_ok")
           else "NOT recomputed - the instance will refuse this header "
                "(run dmmdf type=2 on the file to fix field 15)"))
    from core.audit import record as _ar
    _ar(action="dmfixredo", source="cli", user=_cli_user(), target=path,
        ok=bool(res.get("chksum_ok")),
        detail={"apply": True, "patched": res["patched"],
                "chksum_ok": res.get("chksum_ok", False),
                "lost_lsns": rep["lost"]["lsns"]})
    return C.EXIT_OK


def cmd_kbdiagnose(args) -> int:
    """Diagnose a KingBase (or PG) data directory, FGKDU-style."""
    from pgrec.kingbase import diagnose
    res = diagnose(getattr(args, "pgdata", ""))
    if not res["exists"]:
        print("Error: not a directory: %s" % res["pgdata"])
        return C.EXIT_IO
    print("engine        : %s" % res["engine"])
    if res.get("kb_version"):
        print("version       : %s" % res["kb_version"])
    if res.get("pg_version"):
        print("version       : %s" % res["pg_version"])
    # KES V9 renames pg_wal -> sys_wal; report the directory that exists
    wal = res.get("wal_dir") or "pg_wal"
    for sub in ("base", "global", wal, "pg_tblspc"):
        print("  %-10s: %s" % (sub, "OK" if res.get(sub) else "MISSING"))
    print("pg_control    : %s" %
          ("OK (%d bytes)" % res["pg_control_size"] if res.get("pg_control")
           else "MISSING"))
    pages = res.get("pages") or ""
    if res.get("encryption"):
        if pages == "plaintext":
            print("TDE           : %s declared in initdb.conf, but a page "
                  "probe decodes plaintext" % res["encryption"])
            print("                -> encryption NOT active; physical row "
                  "recovery IS possible")
        elif pages == "ciphertext":
            print("TDE           : %s - data pages are ciphertext, physical "
                  "row recovery is NOT possible" % res["encryption"])
        else:
            print("TDE           : %s declared, page probe inconclusive "
                  "(empty base/?) - verify one heap file before relying on it"
                  % res["encryption"])
    print("recovery      : use pgtables/pgrecover/pgwal (PG-compatible engine)")
    from core.audit import record as _ar
    _ar(action="kbdiagnose", source="cli", user=_cli_user(),
        target=res["pgdata"], ok=True,
        detail={"engine": res["engine"],
                "version": res.get("kb_version") or res.get("pg_version")})
    return C.EXIT_OK


# ---------------------------------------------------------------------------
# dual entry bridge (v2.2k): every capability is reachable from CLI *and* Web
# ---------------------------------------------------------------------------
def _kv_tokens(tokens) -> Dict[str, str]:
    """Parse KEY=VALUE tokens; a bare leading token is the FILE positional."""
    out: Dict[str, str] = {}
    for t in tokens or []:
        if "=" in t:
            k, v = t.split("=", 1)
            out[k.upper()] = v
        elif not out.get("FILE"):
            out["FILE"] = t
        else:
            raise C.ArgError("Error: unexpected argument: %s" % t)
    return out


def cmd_dual(args) -> int:
    """``aidbm dual <name> [FILE=... KEY=VALUE ...]`` - the CLI half of the
    Web/CLI parity bridge.  ``aidbm dual list`` prints the parity table."""
    from core import dual as D

    name = (getattr(args, "name", "") or "").strip()
    if getattr(args, "list", False) or name in ("", "list"):
        rep = D.parity_report()
        print("AIDBM dual-entry capabilities: %d "
              "(dedicated Web endpoints=%d, generic bridge=%d)"
              % (rep["total"], rep["web_dedicated"], rep["web_bridge"]))
        print("parity: %s" % ("OK" if rep["ok"] else "INCOMPLETE"))
        for m in rep["missing"]:
            print("  MISSING: %s" % m)
        print("%-26s %-10s %-28s %s"
              % ("id", "engine", "cli", "web"))
        for row in D.describe():
            print("%-26s %-10s %-28s %s"
                  % (row["id"], row["engine"], row["cli"], row["web"]))
        return C.EXIT_OK if rep["ok"] else C.EXIT_IO
    params = _kv_tokens(getattr(args, "kwargs", []))
    if getattr(args, "file", ""):
        params["FILE"] = args.file
    res = D.invoke(name, params)
    print(res["output"], end="")
    if res["code"] not in (C.EXIT_OK, 0, None):
        print("Error: %s exited with code %s" % (name, res["code"]),
              file=sys.stderr)
    return int(res["code"] or 0)


def cmd_admin(args) -> int:
    """CLI mirror of the Web-only management capabilities.

    Reads the very same shared modules the Web handlers use (core.audit,
    licensing.guard, web.auth.REGISTRY, web.jobs.MANAGER), so a CLI query
    and a Web query cannot report different state.
    """
    import json

    mode = (getattr(args, "mode", "") or "audit").lower()
    kw = _kv_tokens(getattr(args, "kwargs", []))
    if mode in ("parity", "dual"):
        from core import dual as D
        result: Dict[str, object] = D.parity_report()
    elif mode in ("audit", "logs"):
        from core.audit import tail
        try:
            n = max(1, min(int(kw.get("LIMIT", "100")), 500))
        except ValueError:
            n = 100
        okv = kw.get("OK", "")
        ok = None if okv == "" else okv.lower() in ("1", "true", "yes")
        result = {"entries": tail(n, action=kw.get("ACTION", ""), ok=ok)}
    elif mode in ("license", "licence"):
        from licensing.guard import status
        result = status()
    elif mode in ("instances", "instance"):
        from web.auth import REGISTRY as INSTANCES
        action = kw.get("ACTION", "list").lower()
        if action == "test":
            result = INSTANCES.test(kw.get("ID", ""))
        elif action == "del":
            result = {"instances": [],
                      "removed": INSTANCES.remove(kw.get("ID", ""))}
            if result["removed"]:
                result["instances"] = INSTANCES.list()
        elif action == "add":
            host = kw.get("HOST", "")
            if not host:
                raise C.ArgError("Error: instances add requires HOST=")
            try:
                port = int(kw.get("PORT", "0"))
            except ValueError:
                raise C.ArgError("Error: invalid PORT")
            inst = INSTANCES.add(kw.get("NAME", "") or
                                 "%s@%s:%d" % (kw.get("ENGINE", "mysql"),
                                               host, port),
                                 kw.get("ENGINE", "mysql"), host, port,
                                 kw.get("SERVICE", ""), kw.get("USER", ""),
                                 kw.get("PASSWORD", ""),
                                 datadir=kw.get("DATADIR", ""),
                                 binlogdir=kw.get("BINLOGDIR", ""),
                                 oradata=kw.get("ORADATA", ""))
            result = {"instance": inst, "instances": INSTANCES.list()}
        else:
            result = {"instances": INSTANCES.list()}
    elif mode in ("jobs", "job"):
        from web.jobs import MANAGER as JOBS
        try:
            n = int(kw.get("LIMIT", "30"))
        except ValueError:
            n = 30
        result = {"jobs": [j.to_dict(with_log=False)
                           for j in JOBS.list(n)]}
    elif mode == "web":
        # reverse bridge: exercise the Web API from the CLI (same process,
        # same JSON envelope) - useful for parity checks on headless hosts
        from core import dual as D
        from web.api import ApiHandler
        path = kw.get("PATH", "")
        if not path.startswith("/api/"):
            raise C.ArgError("Error: admin web requires PATH=/api/... ")
        form = {k: [v] for k, v in
                D.parse_args_text(kw.get("ARGS", "")).items()}
        result = ApiHandler().handle(path, form)
    else:
        raise C.ArgError("Error: unknown admin mode: %s "
                         "(use audit|license|instances|jobs|parity|web)" % mode)
    print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
    return C.EXIT_OK


def cmd_workflow(args) -> int:
    """Oracle no-SYSTEM workflow, shared verbatim with /api/oracle/workflow."""
    import json
    from recovery.workflow import run_workflow

    params = _kv_tokens(getattr(args, "kwargs", []))
    f = getattr(args, "file", "") or ""
    if f:
        if "=" in f:                 # argparse took FILE=x.dbf as positional
            k, v = f.split("=", 1)
            params[k.upper()] = v
        else:
            params["FILE"] = f
    res = run_workflow(params)
    print("workflow  : %s / %s" % (res["mode"], res.get("format", "-")))
    print("file      : %s" % res["file"])
    if res["mode"] != "inspect":
        print("rows      : %d (blocks %s/%s, deleted skipped %s)"
              % (res["rows"], res["blocks_hit"], res["blocks_scanned"],
                 res["deleted_skipped"]))
        if res.get("layout_mismatch"):
            print("WARNING   : %d row(s) have a column count different from "
                  "the supplied layout" % res["layout_mismatch"])
        print("header    : %s" % ",".join(res["header"]))
    for w in res.get("warnings", []):
        print("warning   : %s" % w)
    if res.get("segments"):
        print("segments  : %d" % len(res["segments"]))
        for s in res["segments"]:
            print("  dataobj# %-8s blocks=%-6s rows=%-8s cols=%-4s %s"
                  % (s["objd"], s["blocks"], s["rows"], s["cols"],
                     s["status"]))
    if res.get("inferred_layout"):
        from recovery.layout_infer import format_layout
        print("inferred layout (%d segment(s) inspected; byte shapes only, "
              "not a dictionary):" % res.get("inferred_segments", 0))
        print(format_layout(res["inferred_layout"]))
    if res.get("matches"):
        print("ddl matches (column count is a suggestion, not a proof):")
        for m in res["matches"]:
            label = m["table"] or ",".join(m["candidates"]) or "-"
            extra = ""
            if m.get("type_agreement"):
                extra = " type_agree=%.2f" % float(m["type_agreement"])
            if m.get("preferred"):
                extra += " [best byte-shape match]"
            print("  dataobj# %-8s cols=%-4s %-9s %-16s %s%s"
                  % (m["objd"], m["cols"], m["status"], label,
                     m.get("reason", ""), extra))
    if res.get("preview") is not None:
        print("preview   : %d row(s) (PREVIEW=1, nothing written)%s"
              % (len(res["preview"]),
                 " [truncated at %d]" % res["preview_limit"]
                 if res.get("preview_truncated") else ""))
        for row in res["preview"][:20]:
            print("  " + json.dumps(row, ensure_ascii=False))
    if res.get("written"):
        print("output    : %s" % res["output"])
        if res.get("ctl"):
            print("control   : %s" % res["ctl"])
    elif res["mode"] != "inspect":
        print("output    : (none - PREVIEW=1)")
    return C.EXIT_OK



def cmd_mcp(args) -> int:
    """Start the MCP server: every capability becomes one MCP tool.

    ``aidbm mcp`` (stdio, for desktop clients) or
    ``aidbm mcp --transport http --port 8765`` (streamable HTTP + SSE, for
    hosted connectors).  The catalogue is derived from ``core.dual`` so the
    CLI / Web / MCP surfaces can never drift apart.
    """
    from mcp.cli import main as mcp_main
    argv = ["--transport", getattr(args, "transport", "stdio") or "stdio"]
    host = getattr(args, "host", "") or ""
    if host:
        argv += ["--host", host]
    port = getattr(args, "port", 0)
    if port:
        argv += ["--port", str(int(port))]
    path = getattr(args, "path", "") or ""
    if path:
        argv += ["--path", path]
    token = getattr(args, "token", "") or ""
    if token:
        argv += ["--token", token]
    if getattr(args, "list_tools", False):
        argv.append("--list-tools")
    if getattr(args, "selftest", False):
        argv.append("--selftest")
    if getattr(args, "verbose", False):
        argv.append("--verbose")
    return mcp_main(argv)


def cmd_diskrecover(args) -> int:
    """Unified partition discovery, preview, recovery and report verification."""
    import json
    from disk_recovery.workflow import execute
    keys = ("OUT", "PARTITION", "SECTOR", "IDS", "NAME", "DB_ONLY", "ALL",
            "BACKUP_BOOT", "MFT_MIRROR", "MAX_RECORDS")
    try:
        params = parse_kwargs(getattr(args, "kwargs", None), keys)
        params["file"] = args.file
        result = execute(args.mode, params)
        print(json.dumps(result, ensure_ascii=True, indent=2))
        if result.get("status") == "cancelled":
            return 130
        return C.EXIT_IO if result.get("status") in ("error", "partial", "unverified") else C.EXIT_OK
    except (ValueError, OSError) as exc:
        print(json.dumps({"status": "error", "error": str(exc)}))
        return C.EXIT_IO
