"""recovery.orchestrator - unified recovery dispatcher (online + offline).

This is the layer that delivers the project's headline design goal:

    "Works whether the database is online or not."

Given a recovery target (a database connection, a data file, a block device,
or a remote host reachable over SSH), the orchestrator **probes** the target,
**plans** the best recovery path, and **executes** it - automatically falling
back from the fast logical path (live SQL export / binlog flashback / archive
PITR) to the slower but always-available physical path (block unload / dict
scan / content carve / ext4 undelete) when the database is down, dropped, or
the file is all that survives.

Path selection matrix
---------------------
+--------------+-------------------+------------------------+---------------------+
| scenario     | online (DB up)    | offline (file only)    | remote (over SSH)   |
+--------------+-------------------+------------------------+---------------------+
| DELETE rows  | binlog flashback  | unload DELETED=yes     | ssh + either path   |
| TRUNCATE     | PITR from backup  | extent scan + unload   | ssh + file salvage  |
| DROP         | flashback-to-before| dict scan + unload     | ssh + file salvage  |
| corrupt blk  | RMAN blockrecover | dbv + repair block     | ssh + repair        |
| whole DB     | expdp / mysqldump | scandev + recoverdev   | ssh dd image + ...  |
| rm on FS     | N/A               | ext4 undelete / carve  | ssh + image         |
| drop table   | recyclebin        | carve by obj id        | ssh + file salvage  |
+--------------+-------------------+------------------------+---------------------+

The orchestrator never starts mysqld / oracle - it may *connect* to a live
instance (read-only) for the logical path, but every physical path works on a
cold file / image.  Zero third-party dependency; SSH uses the system ``ssh``
binary via subprocess so air-gapped hosts keep working.
"""
from __future__ import annotations

import collections
import os
import shlex
import shutil
import subprocess
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from core.constants import LOG


# ---------------------------------------------------------------------------
# target model
# ---------------------------------------------------------------------------
KIND_ORACLE = "oracle"
KIND_MYSQL = "mysql"
KIND_FILE = "file"
KIND_DEVICE = "device"
KIND_FSIMAGE = "fsimage"


@dataclass
class DBConn:
    """A live database connection target."""
    kind: str                       # KIND_ORACLE | KIND_MYSQL
    user: str = ""
    password: str = ""
    host: str = "127.0.0.1"
    port: int = 0
    sid: str = ""                   # Oracle SID
    schema: str = ""                # MySQL db / Oracle schema
    table: str = ""

    @property
    def oracle_dsn(self) -> str:
        return "%s:%d/%s" % (self.host, self.port or 1521, self.sid)

    @property
    def mysql_socket(self) -> str:
        return ""                   # TCP by default

    def display(self) -> str:
        if self.kind == KIND_ORACLE:
            return "oracle://%s@%s" % (self.user or "sys", self.oracle_dsn)
        return "mysql://%s@%s:%d/%s" % (self.user, self.host,
                                        self.port or 3306, self.schema)


@dataclass
class FileTarget:
    """A cold file / device / filesystem image target."""
    path: str
    kind: str = KIND_FILE           # KIND_FILE | KIND_DEVICE | KIND_FSIMAGE
    page_size: int = 0              # hint for MySQL/Oracle
    db_kind: str = ""               # oracle / mysql (auto-detected if empty)


@dataclass
class RemoteTarget:
    """A target on a remote host, reached over SSH.

    ``inner`` is a DBConn or FileTarget on the remote host.  The orchestrator
    pulls a frozen image (dd over ssh) for physical paths, or connects
    directly for logical paths when the DB port is reachable."""
    host: str
    user: str = "root"
    port: int = 22
    inner: Any = None               # DBConn | FileTarget
    key: str = ""                   # ssh key path (else agent/default)


@dataclass
class ProbeResult:
    """What the probe learned about a target."""
    reachable: bool = False
    db_online: bool = False
    db_kind: str = ""               # oracle / mysql / ""
    db_version: str = ""
    file_exists: bool = False
    file_size: int = 0
    file_type: str = ""             # oracle-datafile / mysql-ibd / ext4 / unknown
    detail: str = ""
    errors: List[str] = field(default_factory=list)
    recovery_evidence: Dict[str, Any] = field(default_factory=dict)


# ---------------------------------------------------------------------------
# probe
# ---------------------------------------------------------------------------
def probe(target) -> ProbeResult:
    """Probe any target type and return its state."""
    if isinstance(target, DBConn):
        return _probe_db(target)
    if isinstance(target, FileTarget):
        return _probe_file(target)
    if isinstance(target, RemoteTarget):
        return _probe_remote(target)
    raise ValueError("unknown target type: %r" % type(target))


def _probe_db(t: DBConn) -> ProbeResult:
    r = ProbeResult(db_kind=t.kind)
    if t.kind == KIND_MYSQL:
        return _probe_mysql(t, r)
    if t.kind == KIND_ORACLE:
        return _probe_oracle(t, r)
    r.errors.append("unknown db kind: %s" % t.kind)
    return r


def _mysql_client() -> str:
    return shutil.which("mysql") or ""


def _probe_mysql(t: DBConn, r: ProbeResult) -> ProbeResult:
    cli = _mysql_client()
    if not cli:
        r.errors.append("mysql client not found")
        return r
    args = [cli, "-h", t.host, "-P", str(t.port or 3306),
            "-u", t.user, "-N", "-B", "-e", "select version()"]
    if t.password:
        args[1:1] = ["-p" + t.password]
    try:
        out = subprocess.run(args, capture_output=True, timeout=10)
        if out.returncode == 0:
            r.reachable = True
            r.db_online = True
            r.db_version = out.stdout.decode("utf-8", "replace").strip()
            r.detail = "mysql online: %s" % r.db_version
        else:
            r.errors.append(out.stderr.decode("utf-8", "replace").strip())
    except (subprocess.TimeoutExpired, FileNotFoundError) as e:
        r.errors.append("mysql probe failed: %s" % e)
    return r


def _sqlplus() -> str:
    for p in (os.environ.get("ORACLE_HOME", "") + "/bin/sqlplus",
              shutil.which("sqlplus") or ""):
        if p and os.path.exists(p):
            return p
    # zero-config: discover ORACLE_HOME from /etc/oratab so a single
    # `recover-any oracle://...` works on a stock DB server without exports
    try:
        with open("/etc/oratab", "r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                parts = line.split(":")
                if len(parts) >= 2 and parts[1]:
                    p = parts[1].rstrip("/") + "/bin/sqlplus"
                    if os.path.exists(p):
                        return p
    except OSError:
        pass
    return ""


def _probe_oracle(t: DBConn, r: ProbeResult) -> ProbeResult:
    cli = _sqlplus()
    if not cli:
        r.errors.append("sqlplus not found (set ORACLE_HOME)")
        return r
    env = dict(os.environ)
    env.setdefault("ORACLE_SID", t.sid or "orcl")
    # when the home was discovered from /etc/oratab (not exported), pass it
    # down - sqlplus refuses to start without ORACLE_HOME in its environment
    oh = cli[:cli.rfind("/bin/")]
    # an EMPTY-but-present ORACLE_HOME in the caller's env would defeat
    # setdefault - the discovered home is authoritative
    env["ORACLE_HOME"] = env.get("ORACLE_HOME") or oh
    # EZ-connect identifier resolution needs the home's network admin dir on
    # TNS_ADMIN when running as a user without an Oracle login profile
    env["TNS_ADMIN"] = env.get("TNS_ADMIN") or os.path.join(
        oh, "network", "admin")
    lib = os.path.join(oh, "lib")
    cur = env.get("LD_LIBRARY_PATH", "")
    if lib not in cur.split(":"):
        env["LD_LIBRARY_PATH"] = lib + (":" + cur if cur else "")
    # liveness probe: dual works for every user/privilege level; the version
    # is best-effort (v$version needs catalog access)
    sql = ("select 'OBF_OK' from dual;\n"
           "select banner from v$version where rownum = 1;\n"
           "exit;")
    try:
        # /nolog + CONNECT: the only form that reliably handles passwords
        # containing @ / " (argv logon aborts with SP2-0306 on 11g)
        if t.password:
            pw = t.password
            if any(c in pw for c in '@/()"'):
                pw = '"%s"' % pw
            # SYS (and internal accounts) must connect AS SYSDBA - a plain
            # connect aborts with ORA-28009
            suffix = " as sysdba" if t.user.upper() in ("SYS", "/") else ""
            logon = "connect %s/%s@//%s%s\n" % (t.user, pw, t.oracle_dsn,
                                                suffix)
            argv = [cli, "-S", "/nolog"]
        else:
            logon = ""
            argv = [cli, "-S", "/ as sysdba"]
        out = subprocess.run(argv, input=(logon + sql).encode(),
                             capture_output=True, env=env, timeout=15)
        txt = (out.stdout + out.stderr).decode("utf-8", "replace")
        if "ORA-" not in txt and out.returncode == 0 and "OBF_OK" in txt:
            r.reachable = True
            r.db_online = True
            for line in txt.splitlines():
                line = line.strip()
                if line.startswith("Oracle Database"):
                    r.db_version = line[:60]
                    break
            r.detail = "oracle online: %s" % (r.db_version or "unknown")
            try:
                from recovery.ora_online import probe_oracle_recovery_evidence
                r.recovery_evidence = probe_oracle_recovery_evidence(
                    t.user, t.password, t.oracle_dsn,
                    as_sysdba=(not t.password or t.user.upper() in ("SYS", "/")), timeout=45)
                if r.recovery_evidence.get("warnings"):
                    r.errors.extend("Oracle evidence: " + x
                                    for x in r.recovery_evidence["warnings"][:3])
            except Exception as exc:
                r.errors.append("Oracle recovery evidence probe failed: %s" % str(exc)[:240])
        else:
            r.errors.append(txt.strip()[:200])
    except (subprocess.TimeoutExpired, FileNotFoundError) as e:
        r.errors.append("oracle probe failed: %s" % e)
    return r


def _probe_file(t: FileTarget) -> ProbeResult:
    r = ProbeResult(file_exists=os.path.exists(t.path))
    if not r.file_exists:
        r.errors.append("file not found: %s" % t.path)
        return r
    r.file_size = os.path.getsize(t.path)
    r.file_type = detect_file_type(t.path, t.db_kind)
    r.db_kind = t.db_kind or {
        "oracle-datafile": "oracle", "mysql-ibd": "mysql",
        "pg-heap": "pg", "kes-heap": "kes",
        "dm-datafile": "dm"}.get(r.file_type, "")
    r.detail = "%s (%d bytes, %s)" % (t.path, r.file_size, r.file_type)
    return r


def detect_file_type(path: str, hint: str = "") -> str:
    """Sniff the first bytes of a file to classify it.

    Oracle data files carry the kcvfh header at **block 1** (offset =
    block_size), not block 0 - block 0 is the OS header.  MySQL .ibd puts the
    FSP_HDR at page 0 (offset 0).  PG/KES heap pages start with an 8K
    PageHeaderData, DM data files with their own page header.  One 64 KiB
    window covers all of these offsets (never the whole file)."""
    try:
        with open(path, "rb") as fh:
            head = fh.read(65536)
    except OSError:
        return "unknown"
    blk1_8k = head[8192:8256]
    blk1_16k = head[16384:16448]
    if hint == "oracle" or _is_oracle_datafile(blk1_8k) or _is_oracle_datafile(blk1_16k):
        return "oracle-datafile"
    if hint == "mysql" or _is_mysql_ibd(head):
        return "mysql-ibd"
    pg = _pg_heap_kind(head)
    if pg:
        return pg
    if len(head) > 1082 and head[1080:1082] == b"\x53\xEF":   # ext magic @1080
        return "ext4"
    if head[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if len(head) >= 65536 and _is_dm_datafile(path):
        return "dm-datafile"
    # residual images / dd captures: the first surviving heap page may sit
    # at a 4K or sector offset, behind unrelated bytes
    if len(head) >= 8192:
        pg = _pg_heap_kind(head, scan_offsets=True)
        if pg:
            return pg
    return "unknown"


def _pg_heap_kind(head: bytes, scan_offsets: bool = False) -> str:
    """Return 'pg-heap' / 'kes-heap' / '' from an 8K page header.

    ``scan_offsets`` walks the 64 KiB window on a 512-byte grid; it runs
    only after every other format has been ruled out, so a filesystem image
    is never misrouted to the PG engine by a chance byte pattern.
    """
    import struct

    def at(off: int) -> str:
        if off + 24 > len(head):
            return ""
        try:
            lower, upper, special, pv = struct.unpack_from(
                "<H H H H", head, off + 12)
        except struct.error:
            return ""
        if (pv & 0xFF) == 4 and 24 <= lower <= upper <= special <= 8192 \
                and (upper - lower) >= 4:
            return "pg-heap"
        try:
            from pgrec.pages import detect_kes_shift
            if detect_kes_shift(head[off:off + 8192]):
                return "kes-heap"
        except Exception:
            pass
        return ""

    hit = at(0)
    if hit or not scan_offsets:
        return hit
    for off in range(512, min(len(head), 65536) - 8192 + 1, 512):
        hit = at(off)
        if hit:
            return hit
    return ""


def _is_dm_datafile(path: str) -> bool:
    """DM8 uses 32K pages, so a 64 KiB sniff window holds at most two pages -
    too little for probe_page_size's monotonicity check.  Read a bounded 1 MiB
    window, pre-filter on the known page_kind field at +0x14, then let the
    real page parser arbitrate the page size (never guess from one header)."""
    import struct
    try:
        from dmrec.carve import probe_page_size
        with open(path, "rb") as fh:
            win = fh.read(1 << 20)
    except OSError:
        return False
    if len(win) < 65536:
        return False
    kinds = {0x14, 0x15, 0x16, 0x20, 0x22}
    for ps in (4096, 8192, 16384, 32768):
        hit = 0
        for off in range(ps, len(win) - 24, ps):
            if struct.unpack_from("<I", win, off + 0x14)[0] in kinds:
                hit += 1
                if hit >= 3:
                    break
        if hit >= 3:
            break
    else:
        return False
    try:
        return probe_page_size(win) is not None
    except Exception:
        return False


def _is_oracle_datafile(head: bytes) -> bool:
    # kcvfh block 1: type 0x0B at offset 0, frmt at offset 1 in {0x62..0xE2}
    return (len(head) > 2 and head[0] == 0x0B and
            head[1] in (0x62, 0x82, 0xA2, 0xC2, 0xE2))


def _is_mysql_ibd(head: bytes) -> bool:
    # FSP_HDR page: FIL header checksum + page_type 0x0008 at offset 24/25
    if len(head) < 26:
        return False
    return head[24] == 0x00 and head[25] == 0x08


def _probe_remote(t: RemoteTarget) -> ProbeResult:
    r = ProbeResult()
    ssh = shutil.which("ssh")
    if not ssh:
        r.errors.append("ssh client not found")
        return r
    base = [ssh, "-p", str(t.port), "-o", "ConnectTimeout=8", "-o",
            "StrictHostKeyChecking=no"]
    if t.key:
        base += ["-i", t.key]
    target = "%s@%s" % (t.user, t.host)
    try:
        out = subprocess.run(base + [target, "uname -a"], capture_output=True,
                             timeout=15)
        if out.returncode == 0:
            r.reachable = True
            r.detail = "ssh online: %s" % out.stdout.decode("utf-8", "replace").strip()
            if isinstance(t.inner, DBConn):
                # the DB lives on the remote host - probe via ssh if the port
                # is not directly reachable from here
                inner = _probe_db(t.inner)
                r.db_online = inner.db_online
                r.db_kind = inner.db_kind
                r.db_version = inner.db_version
            elif isinstance(t.inner, FileTarget):
                # stat the remote file
                st = subprocess.run(base + [target, "stat -c %s %s" %
                                    (shlex.quote("s"), shlex.quote(t.inner.path))],
                                    capture_output=True, timeout=15)
                if st.returncode == 0:
                    r.file_exists = True
                    r.file_size = int(st.stdout.decode().strip() or 0)
                    r.file_type = ""  # unknown until the image is pulled
        else:
            r.errors.append(out.stderr.decode("utf-8", "replace").strip()[:200])
    except (subprocess.TimeoutExpired, FileNotFoundError) as e:
        r.errors.append("ssh probe failed: %s" % e)
    return r


# ---------------------------------------------------------------------------
# plan
# ---------------------------------------------------------------------------
SCENARIO_DELETE = "delete"
SCENARIO_TRUNCATE = "truncate"
SCENARIO_DROP = "drop"
SCENARIO_CORRUPT = "corrupt"
SCENARIO_WHOLE_DB = "whole_db"
SCENARIO_FS_UNDELETE = "fs_undelete"
SCENARIO_RAW_CARVE = "raw_carve"


@dataclass
class RecoveryPlan:
    strategy: str                    # 'logical' | 'physical' | 'remote-image'
    steps: List[str] = field(default_factory=list)
    fallback: Optional["RecoveryPlan"] = None
    rationale: str = ""
    warnings: List[str] = field(default_factory=list)


def plan(target, scenario: str, probe_result: ProbeResult = None) -> RecoveryPlan:
    """Pick the best recovery strategy for a target + scenario."""
    pr = probe_result or probe(target)
    if isinstance(target, RemoteTarget):
        return _plan_remote(target, scenario, pr)
    if isinstance(target, DBConn) and pr.db_online:
        return _plan_logical(target, scenario, pr)
    # FileTarget, or DB that is offline -> physical
    return _plan_physical(target, scenario, pr)


def _plan_logical(t: DBConn, s: str, pr: ProbeResult) -> RecoveryPlan:
    p = RecoveryPlan(strategy="logical", rationale="%s online -> logical path" % pr.db_kind)
    if s == SCENARIO_DELETE:
        if t.kind == KIND_MYSQL:
            p.steps = ["myflash (committed ROW transactions only; full row images required)"]
        else:
            ev = (pr.recovery_evidence or {}).get("evidence", {})
            undo = (pr.recovery_evidence or {}).get("undo", {})
            if ev.get("undo_activity_observed"):
                p.steps = ["Flashback Query: probe requested target SCN against measured UNDO window",
                           "extract deleted rowids and pre-delete images",
                           "generate isolated-target INSERT SQL and verify rows"]
            else:
                p.steps = ["probe UNDO_RETENTION / V$UNDOSTAT and test the requested SCN",
                           "do not generate inverse SQL until historical row versions are queryable"]
                p.warnings.append("No positive recent UNDO activity evidence; Flashback Query may be unavailable for the requested time.")
            if undo.get("tuned_retention_seconds"):
                p.warnings.append("V$UNDOSTAT tuned retention is an estimate, not a guarantee for the requested SCN.")
        p.fallback = _plan_physical(t, s, pr)
    elif s in (SCENARIO_TRUNCATE, SCENARIO_DROP):
        p.steps = ["PITR: restore last full backup + replay archive/binlog to before-DML"]
        p.fallback = _plan_physical(t, s, pr)
        p.warnings.append("TRUNCATE/DROP are DDL - binlog has no row image; need full backup")
    elif s == SCENARIO_CORRUPT:
        p.steps = ["RMAN BLOCKRECOVER / mysql-inplace ALTER TABLE ... REPAIR"]
    elif s == SCENARIO_WHOLE_DB:
        p.steps = ["expdp / mysqldump logical export"]
    else:
        p.steps = ["logical export of the affected table"]
    return p


def _plan_physical(t, s: str, pr: ProbeResult) -> RecoveryPlan:
    p = RecoveryPlan(strategy="physical")
    kind = getattr(t, "db_kind", "") or pr.db_kind
    if not kind:
        kind = {"oracle-datafile": "oracle", "mysql-ibd": "mysql",
                "pg-heap": "pg", "kes-heap": "kes",
                "dm-datafile": "dm"}.get(pr.file_type, "")
    if kind == "oracle":
        if s == SCENARIO_DELETE:
            p.steps = ["unload block DELETED=yes", "dict scan (if SYS dictionary)"]
        elif s in (SCENARIO_TRUNCATE, SCENARIO_DROP):
            p.steps = ["extent scan (locate segment header)",
                       "unload segment (rebuild rows from old blocks)",
                       "dict scan (recover obj$/tab$/col$ if dictionary lost)"]
        elif s == SCENARIO_CORRUPT:
            p.steps = ["dbv (health check)", "repair block (rdba+tailchk+checksum)"]
        elif s == SCENARIO_WHOLE_DB:
            p.steps = ["scandev (scan disk for Oracle blocks)",
                       "recoverdev (rebuild datafile)", "rebuildhdr (if header lost)"]
        else:
            p.steps = ["unload block"]
        p.rationale = "oracle offline -> block-level salvage"
    elif kind == "mysql":
        if s == SCENARIO_DELETE:
            p.steps = ["mysql-recover RECOVER_DELETED=1", "myflash (if binlog)"]
        elif s in (SCENARIO_TRUNCATE, SCENARIO_DROP):
            p.steps = ["myscan / mycarve (page salvage by index_id)",
                       "mysql-recover (8.0 SDI / 5.7 .frm dictionary)"]
        elif s == SCENARIO_CORRUPT:
            p.steps = ["mycheck (page health)", "myfix (checksum repair)"]
        elif s == SCENARIO_WHOLE_DB:
            p.steps = ["mycarve (raw page carving)", "mysql-recover per .ibd"]
        else:
            p.steps = ["mysql-recover unload"]
        p.rationale = "mysql offline -> .ibd page-level salvage"
    elif kind in ("pg", "kes"):
        if s in (SCENARIO_TRUNCATE, SCENARIO_DROP, SCENARIO_WHOLE_DB):
            p.steps = ["pgcarve (residual 8K heap pages, no WAL / no backup)",
                       "rebuild column layout from dead catalog tuples",
                       "decode to importable CSV (pgrecover --carve if the "
                       "heap file was unlinked)"]
        elif s == SCENARIO_DELETE:
            p.steps = ["pgrecover (live + dead + residual tuples)"]
        else:
            p.steps = ["pgcarve (byte-level heap page salvage)"]
        p.rationale = "%s offline -> heap page salvage (WAL not required)" % kind
    elif kind == "dm":
        p.steps = ["dmscan (offline page/row survey)",
                   "dmrecover (row decode from data pages)"]
        p.rationale = "DM offline -> data page salvage (rlog not required)"
    else:
        # filesystem / raw device
        if s in (SCENARIO_FS_UNDELETE, SCENARIO_RAW_CARVE, SCENARIO_WHOLE_DB):
            p.steps = ["safety: remount ro / dd image (freeze the source)",
                       "ext4 undelete (unlinked inode scan) OR content carve",
                       "carve (17+ signatures: oracle/zip/png/pdf/sqlite...)"]
        else:
            p.steps = ["carve (content-signature scan)"]
        p.rationale = "filesystem/raw -> undelete + carve"
    p.warnings.append("physical path recovers what is still on disk; "
                      "overwritten blocks are gone forever")
    return p


def _plan_remote(t: RemoteTarget, s: str, pr: ProbeResult) -> RecoveryPlan:
    p = RecoveryPlan(strategy="remote-image", rationale="remote target -> pull image, then physical")
    p.steps = ["ssh: freeze source (remount ro / LVM snapshot)",
               "ssh dd image -> local temp (streamed over ssh)",
               "local physical recovery on the image"]
    if pr.db_online and isinstance(t.inner, DBConn):
        p.fallback = _plan_logical(t.inner, s, pr)
        p.warnings.append("DB is online remotely - logical path may also work "
                          "if the port is reachable from here")
    p.warnings.append("never write output back to the frozen source disk")
    return p


# ---------------------------------------------------------------------------
# execute (thin - delegates to existing domain commands)
# ---------------------------------------------------------------------------
def execute(target, scenario: str, outdir: str = "recovered",
            columns: str = "", **kw) -> Dict[str, Any]:
    """Probe, plan and execute in one call.  Returns a summary dict.

    This is a thin orchestrator: the heavy lifting stays in the existing
    domain modules (mysqlrec / oracle core / linux_recovery).  Here we only
    route to the right entry point so the caller gets one uniform API
    regardless of online/offline/remote."""
    pr = probe(target)
    pl = plan(target, scenario, pr)
    os.makedirs(outdir, exist_ok=True)
    summary: Dict[str, Any] = {
        "target": _display(target), "scenario": scenario,
        "probe": _probe_dict(pr), "plan": _plan_dict(pl),
        "outdir": outdir, "executed": False, "result": None,
    }
    if pl.strategy == "logical" and isinstance(target, DBConn):
        r = _exec_logical(target, scenario, outdir, columns, kw)
        summary["result"] = r
        summary["executed"] = True
        # A logical path that returns {"error": ...} or 0 rows (no binlog,
        # UNDO expired, no backup) is a FAILURE, not a success: fall back to
        # physical salvage instead of silently reporting "recovered".
        failed = r is None or (isinstance(r, dict) and
                               bool(r.get("error") or r.get("rows") == 0))
        if failed and pl.fallback:
            ft = _to_file(target)
            if ft is None:
                summary["fallback_error"] = (
                    "logical path unavailable and no datafile path derivable "
                    "from a connection string; pass the .dbf/.ibd/heap file "
                    "as the target for physical salvage")
            else:
                summary["fallback_used"] = True
                summary["result"] = _exec_physical(
                    ft, scenario, outdir, columns, kw)
    elif pl.strategy == "physical":
        ft = target if isinstance(target, FileTarget) else _to_file(target)
        if ft is None:
            summary["result"] = {"error":
                                 "physical salvage needs the datafile path; "
                                 "a DB connection string is not a file"}
        else:
            summary["result"] = _exec_physical(
                ft, scenario, outdir, columns, kw)
        summary["executed"] = True
    elif pl.strategy == "remote-image":
        summary["result"] = _exec_remote(target, scenario, outdir, columns, kw)
        summary["executed"] = True
    return summary


def _to_file(t) -> Optional[FileTarget]:
    """A DB connection string does NOT contain a datafile path.

    Inventing ``<db-down>`` used to make the physical fallback fail in a
    confusing way (and the caller still logged ok=True).  Return None so the
    orchestrator can say exactly what the operator must supply.
    """
    if isinstance(t, FileTarget):
        return t
    return None


def _exec_logical(t: DBConn, s: str, out: str, cols: str, kw) -> Optional[Dict]:
    try:
        if t.kind == KIND_MYSQL and _mysql_client():
            if s == SCENARIO_DELETE:
                # one-shot: auto-fetch the current binlog from the target
                # when the caller supplies none (recover-any 族命令的
                # "连接库直接恢复" 能力).  Works when this tool runs ON the
                # database host (log_bin_basename locally readable) or with
                # an explicit binlog path; otherwise raises so the plan's
                # physical fallback still applies.
                cut = int(time.time()) - 60 * int(kw.get("minutes", 5))
                tab = kw.get("table") or t.table
                bl = kw.get("binlog")
                if not bl:
                    bll: List[str] = _mysql_autobinlogs(t, out, since=cut)
                elif isinstance(bl, (list, tuple)):
                    bll = list(bl)
                else:
                    bll = [bl]
                if bll:
                    from mysqlrec.binlog import BinlogReader
                    from mysqlrec.binlog_transactions import build_committed_undo
                    # Preserve GTID/BEGIN/XID/COMMIT/ROLLBACK and integrity
                    # markers. A row-only DELETE list is not transaction safe.
                    # Bound memory; oversized windows fail closed rather than
                    # silently falling back to partial or uncommitted images.
                    events = []
                    n_events = 0
                    max_events = 50000
                    for one in bll:
                        rd = BinlogReader(one)
                        try:
                            rd.open()
                            for event in rd.events():
                                events.append(event)
                                n_events += 1
                                if n_events > max_events:
                                    return {"error": ("binlog window exceeds the safe in-memory limit of %d events; use the dedicated myflash workflow with smaller time/file ranges" % max_events),
                                            "files": len(bll), "events": n_events,
                                            "recovery_started": False}
                        finally:
                            rd.close()
                    report = build_committed_undo(
                        events, table=tab, schema=t.schema,
                        since_timestamp=cut)
                    if not report["executable_transactions"]:
                        reasons = [x.get("reason", "") for x in report["rejected_transactions"][:5]]
                        return {"error": ("no safely recoverable committed row transaction for table %r in the requested window" % tab),
                                "files": len(bll), "events": n_events,
                                "transaction_report": report["summary"],
                                "rejected_reasons": reasons,
                                "stream_warnings": report.get("stream_warnings", []),
                                "recovery_started": False}
                    sql = "\\n".join(report["sql"])
                    p = os.path.join(out, "undo.sql")
                    with open(p, "w", encoding="utf-8") as fh:
                        fh.write(sql + ("\\n" if sql else ""))
                    dml_rows = sum(1 for line in report["sql"]
                                   if line.startswith(("INSERT INTO", "UPDATE ", "DELETE FROM")))
                    return {"path": p, "rows": dml_rows,
                            "binlog": ", ".join(os.path.basename(x) for x in bll[-3:]),
                            "files": len(bll), "events": n_events,
                            "transaction_report": report["summary"],
                            "rejected_reasons": [x.get("reason", "") for x in report["rejected_transactions"][:10]],
                            "stream_warnings": report.get("stream_warnings", []),
                            "source_mutation": False, "isolated_target_required": True,
                            "requires_post_restore_row_validation": True}
            if s == SCENARIO_WHOLE_DB:
                dump = os.path.join(out, "%s.sql" % (t.schema or "db"))
                args = ["mysqldump", "-h", t.host, "-P", str(t.port or 3306),
                        "-u", t.user, t.schema]
                if t.password:
                    args[1:1] = ["-p" + t.password]
                with open(dump, "wb") as fh:
                    r = subprocess.run(args, stdout=fh, capture_output=True, timeout=300)
                    if r.returncode == 0:
                        return {"path": dump}
        # Oracle: flashback query logical path (9i..23ai) via local sqlplus
        if t.kind == KIND_ORACLE and _sqlplus():
            # (use the same discovery as the probe: ORACLE_HOME or PATH;
            # shutil.which alone skips a valid ORACLE_HOME install and makes
            # the logical path silently fall back to physical)
            try:
                from recovery.ora_online import flashback_undelete
                res = flashback_undelete(
                    t, out, minutes=int(kw.get("minutes", 5)),
                    table=kw.get("table", "") or t.table,
                    user=kw.get("user", ""), password=kw.get("password", ""),
                    dsn=kw.get("dsn", ""),
                    as_sysdba=str(kw.get("as_sysdba", "")).lower()
                    in ("1", "yes", "true"))
                return {"type": "oracle-flashback-query", **res}
            except Exception as e:
                LOG.warning("oracle flashback query failed: %s", e,
                 exc_info=True)
                return None          # caller falls back to the physical path
        # Oracle logical without sqlplus: left to the DBA - the physical
        # fallback works on a datafile copy instead
    except Exception as e:
        LOG.warning("logical path failed: %s", e)
    return None


def _mysql_run(t: DBConn, sql: str) -> str:
    """Run one SQL statement with the mysql CLI; return stripped stdout."""
    args = [_mysql_client(), "-h", t.host, "-P", str(t.port or 3306),
            "-u", t.user, "-N", "-s", "-e", sql]
    env = os.environ.copy()
    if t.password:
        env["MYSQL_PWD"] = t.password
    r = subprocess.run(args, env=env, capture_output=True, timeout=30)
    if r.returncode != 0:
        return ""
    return r.stdout.decode("utf-8", "replace").strip()


def _mysql_autobinlogs(t: DBConn, out: str,
                       since: Optional[float] = None) -> List[str]:
    """Copy every binlog file reachable on this host, oldest first.

    Only the *current* binlog used to be scanned, so a DELETE that happened
    before the last FLUSH LOGS (or any rotation) was silently missing from
    the undo SQL - verified end-to-end: 3 rows deleted, only 2 restored and
    no warning at all.  The window is bounded to the newest 16 files.
    """
    txt = _mysql_run(t, "SHOW BINARY LOGS")
    base = _mysql_run(t, "SELECT @@log_bin_basename")
    if not txt or not base:
        return []
    bdir = os.path.dirname(base.strip())
    names: List[str] = []
    for line in txt.splitlines():
        f = [x.strip() for x in line.replace("|", "\t").split("\t")
             if x.strip()]
        if not f or "LOG_NAME" in f[0].upper() or f[0].startswith("+"):
            continue
        names.append(f[0])
    paths: List[str] = []
    for name in names[-8:]:
        src = os.path.join(bdir, name)
        if not os.path.exists(src):
            LOG.warning("mysql autobinlogs: %s not readable on this host",
                        src)
            continue
        if since is not None:
            try:
                if os.path.getmtime(src) < since - 300:
                    LOG.info("mysql autobinlogs: skip %s (older than window)",
                             name)
                    continue
            except OSError:
                pass
        dst = os.path.join(out, name)
        try:
            shutil.copyfile(src, dst)
        except OSError as e:
            LOG.warning("mysql autobinlogs: copy %s failed: %s", src, e)
            continue
        paths.append(dst)
    LOG.info("mysql autobinlogs: pulled %d file(s) from %s", len(paths), bdir)
    return paths


def _mysql_autobinlog(t: DBConn, out: str) -> Optional[str]:
    """Discover and copy the latest binlog of the target (same-host case).

    Returns the local path of the binlog file, or None when the binlog is
    not reachable from this machine (then the caller explains why)."""
    last_err = []
    txt = ""
    for stmt in ("SHOW BINARY LOG STATUS", "SHOW MASTER STATUS",
                 "SHOW BINARY LOGS"):
        txt = _mysql_run(t, stmt)
        if txt:
            break
    if not txt:
        LOG.warning("mysql autobinlog: no master status (binlog off?)")
        return None
    base = _mysql_run(t, "SELECT @@log_bin_basename")
    if not base:
        LOG.warning("mysql autobinlog: no log_bin_basename")
        return None
    bdir = os.path.dirname(base.strip())
    # newest log file: last line's first field (SHOW BINARY LOGS) or first
    # column of the status (file)
    name = ""
    lines = [l for l in txt.splitlines() if l.strip()]
    if "SHOW BINARY LOGS" in txt:
        pass
    if lines:
        name = lines[-1].split("\t")[0].split()[0]
    if not name:
        return None
    src = os.path.join(bdir, name)
    if not os.path.exists(src):
        LOG.warning("mysql autobinlog: %s not readable on this host - "
                    "pass --binlog for a copy", src)
        return None
    dst = os.path.join(out, name)
    shutil.copyfile(src, dst)
    LOG.info("mysql autobinlog: pulled %s -> %s", src, dst)
    return dst


def _exec_physical(ft: FileTarget, s: str, out: str, cols: str, kw) -> Optional[Dict]:
    if not ft.path or not os.path.exists(ft.path):
        return {"error": "physical salvage needs a datafile copy "
                         "(pass the .dbf path as target); the logical path "
                         "was unavailable - see the warning above for the "
                         "sqlplus/ORA- reason"}
    ftype = detect_file_type(ft.path, ft.db_kind)
    try:
        if "oracle" in ftype:
            return _exec_oracle(ft, s, out, cols, kw)
        if "mysql" in ftype:
            return _exec_mysql(ft, s, out, cols, kw)
        if ftype in ("pg-heap", "kes-heap") or \
                str(ft.db_kind) in ("pg", "kes"):
            return _exec_pg(ft, s, out, cols, kw)
        if ftype == "dm-datafile" or str(ft.db_kind) == "dm":
            return _exec_dm(ft, s, out, cols, kw)
        return _exec_carve(ft, s, out, kw)
    except Exception as e:
        return {"error": str(e)}


def _exec_oracle(ft: FileTarget, s: str, out: str, cols: str, kw) -> Dict:
    from core.blockio import BlockIO
    from recovery.unloader import Unloader
    io = BlockIO(ft.path).open()
    try:
        u = Unloader(io)
        include_del = s in (SCENARIO_DELETE, SCENARIO_TRUNCATE, SCENARIO_DROP)
        p = os.path.join(out, "oracle_rows.csv")
        res = u.unload_blocks(2, io.num_blocks() - 1, output=p,
                              include_deleted=include_del)
        return {"path": res.get("output", p),
                "rows": res.get("rows", 0),
                "blocks_hit": res.get("blocks_hit", 0),
                "deleted": res.get("deleted_skipped", 0),
                "type": "oracle-unload"}
    finally:
        io.close()


def _exec_mysql(ft: FileTarget, s: str, out: str, cols: str, kw) -> Dict:
    from mysqlrec.recover import MysqlRecovery
    mr = MysqlRecovery(ft.path, page_size=ft.page_size)
    mode = "recover" if s in (SCENARIO_DELETE, SCENARIO_TRUNCATE, SCENARIO_DROP) else "unload"
    p = os.path.join(out, "mysql_rows.sql")
    if mode == "recover":
        mr.recover(p, recover_deleted=True, recover_corrupt=True,
                   cols_spec=cols or "")
    else:
        mr.unload(p, cols_spec=cols or "")
    return {"path": p, "type": "mysql-%s" % mode}


def _exec_pg(ft: FileTarget, s: str, out: str, cols: str, kw) -> Dict:
    """Offline PG/KES heap salvage - never consults WAL, UNDO or an instance."""
    from pgrec.carve import carve
    columns = []
    layout = ""
    if cols:
        try:
            from cli.handlers import _pg_columns_from_spec
            columns = _pg_columns_from_spec(cols) or []
            layout = "COLS"
        except Exception:
            columns = []
    if not columns and kw.get("pgdata"):
        try:
            from pgrec.catalog import Catalog, recover_table_layout
            pgdata = str(kw["pgdata"])
            table = str(kw.get("table") or "")
            db = str(kw.get("db") or "")
            dbs = Catalog.list_databases(pgdata)
            if db.isdigit():
                cands = [{"oid": int(db)}]
            elif db:
                cands = [d for d in dbs if d["name"] == db]
            else:
                cands = [d for d in dbs
                         if not d["name"].startswith("template")]
            for d in cands:
                t, dropped = recover_table_layout(pgdata, d["oid"], table)
                if t is not None:
                    columns = t.columns
                    layout = "dead-catalog-tuples" if dropped else "catalog"
                    break
        except Exception:
            pass
    p = os.path.join(out, "pg_rows.csv")
    align = 1 if s in (SCENARIO_WHOLE_DB, SCENARIO_RAW_CARVE) else 512
    res = carve(ft.path, columns, p, align=align)
    return {"path": p, "rows": res["rows"],
            "pages_hit": res["pages_hit"],
            "type": "pg-carve" if columns else "pg-raw-evidence",
            "columns": len(columns), "layout": layout or "none",
            "raw": res["raw"],
            "note": ("no column layout supplied - raw byte evidence only; "
                     "pass --pgdata/--table or --cols for importable CSV"
                     if not columns else "")}


def _exec_dm(ft: FileTarget, s: str, out: str, cols: str, kw) -> Dict:
    """Offline DM8 page salvage (no rlog / no instance)."""
    from dmrec.carve import scan_file, write_csv
    specs = []
    if cols:
        try:
            from cli.handlers import _dm_cols
            specs = _dm_cols(cols)
        except Exception:
            specs = []
    if not specs:
        return {"type": "dm-needs-layout", "rows": 0,
                "note": "DM row decoding needs --cols or an offline "
                        "SYSTEM.DBF dictionary (dmrecover DICT=); no rows "
                        "were invented"}
    res = scan_file(ft.path, specs, layout="real",
                    charset=str(kw.get("charset") or "gbk"))
    p = os.path.join(out, "dm_rows.csv")
    write_csv(p, specs, res["rows"])
    return {"path": p, "rows": len(res["rows"]), "type": "dm-recover"}


def _exec_carve(ft: FileTarget, s: str, out: str, kw) -> Dict:
    from linux_recovery.carve import carve_source
    from linux_recovery.ext4_undelete import Ext4Undelete
    results = []
    # try filesystem undelete first (gives file names + inode metadata)
    try:
        u = Ext4Undelete(ft.path)
        results = u.scan(out)
        if not results:
            results = u.scan_journal(out)
    except Exception:
        pass
    if not results or s == SCENARIO_RAW_CARVE:
        results = carve_source(ft.path, out, types=kw.get("types"))
    return {"outdir": out, "files": len(results), "type": "carve"}


def _exec_remote(t: RemoteTarget, s: str, out: str, cols: str, kw) -> Dict:
    from recovery.remote import pull_image, remote_freeze
    if isinstance(t.inner, FileTarget):
        remote_freeze(t, t.inner.path)
        local_img = os.path.join(out, os.path.basename(t.inner.path) + ".img")
        pull_image(t, t.inner.path, local_img)
        ft = FileTarget(local_img, kind=KIND_DEVICE,
                        db_kind=t.inner.db_kind, page_size=t.inner.page_size)
        return _exec_physical(ft, s, out, cols, kw) or {"error": "physical failed on pulled image"}
    return {"error": "remote DB target - use logical path or supply file path"}


# ---------------------------------------------------------------------------
# display helpers
# ---------------------------------------------------------------------------
def _display(t) -> str:
    if isinstance(t, DBConn):
        return t.display()
    if isinstance(t, FileTarget):
        return t.path
    if isinstance(t, RemoteTarget):
        return "ssh://%s@%s:%d -> %s" % (t.user, t.host, t.port,
                                         _display(t.inner) if t.inner else "?")
    return str(t)


def _probe_dict(r: ProbeResult) -> Dict[str, Any]:
    return {"reachable": r.reachable, "db_online": r.db_online,
            "db_kind": r.db_kind, "db_version": r.db_version,
            "file_exists": r.file_exists, "file_size": r.file_size,
            "file_type": r.file_type, "detail": r.detail, "errors": r.errors,
            "recovery_evidence": r.recovery_evidence}


def _plan_dict(p: RecoveryPlan) -> Dict[str, Any]:
    return {"strategy": p.strategy, "steps": p.steps,
            "rationale": p.rationale, "warnings": p.warnings,
            "fallback": _plan_dict(p.fallback) if p.fallback else None}


__all__ = [
    "DBConn", "FileTarget", "RemoteTarget", "ProbeResult", "RecoveryPlan",
    "KIND_ORACLE", "KIND_MYSQL", "KIND_FILE", "KIND_DEVICE", "KIND_FSIMAGE",
    "SCENARIO_DELETE", "SCENARIO_TRUNCATE", "SCENARIO_DROP", "SCENARIO_CORRUPT",
    "SCENARIO_WHOLE_DB", "SCENARIO_FS_UNDELETE", "SCENARIO_RAW_CARVE",
    "probe", "plan", "execute", "detect_file_type",
]
