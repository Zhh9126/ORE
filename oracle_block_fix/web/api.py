"""web.api: ApiHandler - JSON thin shell over core/repair/recovery engines.

Each endpoint receives a parsed form dict and returns a plain dict that the
HTTP layer serializes as JSON: {"ok": bool, "code": int, "data": ..., "message": str}.
"""
from __future__ import annotations

import contextlib
import io
import os
import shutil
import struct as _struct
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List, Optional

from core import constants as C
from core.constants import LOG
from core.blockio import BlockIO
from core.header import DatafileHeader
from core.oracle import OracleBlock
from repair.engine import RepairEngine
from repair.modify import ModifyEngine
from recovery.recoverdev import RecoverDev
from recovery.scandev import BlockScanner
from recovery.unloader import Unloader
from web.jobs import MANAGER as JOBS
from web.auth import REGISTRY as INSTANCES

# KEY=VALUE whitelists forwarded by the "dedicated endpoint -> CLI handler"
# bridges.  Module constants (not inline tuples) so
# core.dual.parameter_report() can diff them against the handler whitelists
# and turn a silent CLI/Web parameter drift into a failing self-check.
UNLOAD_FORWARD_KEYS = (
    "OBJ", "NAME", "SYSTEM", "SCN", "LIMIT", "FORMAT", "OUTPUT",
    "DELETED", "TYPES", "COLS", "DDL", "CHARSET", "NCHARSET",
    "BLOBMAX", "SEGMENTS", "ALL", "DIR", "OWNER", "BLOCKS", "SEGHD",
)
DM_FORWARD_KEYS = (
    "COLS", "DICT", "TABLE", "AUTO", "LAYOUT", "CHARSET",
    "FORMAT", "OUT", "OUTPUT",
)


class ApiHandler:
    """Route table + per-endpoint handlers for /api/* ."""

    ROUTES: Dict[str, str] = {
        "/api/version": "handle_version",
        "/api/listdir": "handle_listdir",
        "/api/load": "handle_load",
        "/api/copy": "handle_copy",
        "/api/repair": "handle_repair",
        "/api/tailchk": "handle_tailchk",
        "/api/checksum": "handle_checksum",
        "/api/modify": "handle_modify",
        "/api/backup": "handle_backup",
        "/api/scandev": "handle_scandev",
        "/api/recoverdev": "handle_recoverdev",
        "/api/fixblock0": "handle_fixblock0",
        "/api/unload": "handle_unload",
        "/api/dict": "handle_dict",
        "/api/ctl": "handle_ctl",
        "/api/extent": "handle_extent",
        "/api/asm": "handle_asm",
        "/api/rebuildhdr": "handle_rebuildhdr",
        # linux filesystem-level recovery
        "/api/disk/partitions": "handle_disk_partitions",
        "/api/disk/preview": "handle_disk_preview",
        "/api/disk/verify": "handle_disk_verify",
        "/api/linux/types": "handle_linux_types",
        "/api/linux/scan": "handle_linux_scan",
        "/api/linux/carve": "handle_linux_carve",
        "/api/linux/lsof": "handle_linux_lsof",
        "/api/linux/image": "handle_linux_image",
        "/api/linux/ro": "handle_linux_ro",
        # mysql / innodb recovery
        "/api/mysql/tables": "handle_mysql_tables",
        "/api/mysql/binlog": "handle_mysql_binlog",
        "/api/mysql/flash": "handle_mysql_flash",
        "/api/mysql/pitr": "handle_mysql_pitr",
        "/api/mysql/check": "handle_mysql_check",
        "/api/mysql/scan": "handle_mysql_scan",
        "/api/mysql/carve": "handle_mysql_carve",
        "/api/mysql/fix": "handle_mysql_fix",
        "/api/mysql/recover": "handle_mysql_recover",
        # background jobs (long-running tasks, polled by the UI)
        "/api/job/submit": "handle_job_submit",
        "/api/job/status": "handle_job_status",
        "/api/job/list": "handle_job_list",
        "/api/job/cancel": "handle_job_cancel",
        # online instance registry ("在线纳管")
        "/api/instances": "handle_instances",
        "/api/instances/add": "handle_instances_add",
        "/api/instances/del": "handle_instances_del",
        "/api/instances/test": "handle_instances_test",
        # online recovery from a managed instance
        "/api/online/mysql/logs": "handle_online_mysql_logs",
        "/api/online/mysql/flash": "handle_online_mysql_flash",
        "/api/online/mysql/apply": "handle_online_mysql_apply",
        "/api/online/mysql/ibds": "handle_online_mysql_ibds",
        "/api/online/mysql/recover": "handle_online_mysql_recover",
        "/api/online/oracle/files": "handle_online_oracle_files",
        "/api/online/oracle/unload": "handle_online_oracle_unload",
        # licensing (activation needs a session, not a license)
        "/api/capabilities": "handle_capabilities",
        "/api/license/activate": "handle_license_activate",
        "/api/license/deactivate": "handle_license_deactivate",
        # operation audit trail + detailed recovery ledger
        "/api/audit": "handle_audit",
        "/api/recoveries": "handle_recoveries",
        # postgresql recovery (pgrec)
        "/api/pg/tables": "handle_pg_tables",
        "/api/pg/recover": "handle_pg_recover",
        "/api/pg/wal": "handle_pg_wal",
        "/api/pg/carve": "handle_pg_carve",
        # dameng (dmrec) + kingbase
        "/api/dm/scan": "handle_dm_scan",
        "/api/dm/tables": "handle_dm_tables",
        "/api/dm/recover": "handle_dm_recover",
        "/api/kb/diagnose": "handle_kb_diagnose",
        # kingbase recovery = PG-compatible engine (sys_ naming adapted)
        "/api/kb/tables": "handle_pg_tables",
        "/api/kb/recover": "handle_pg_recover",
        "/api/kb/wal": "handle_pg_wal",
        # v2.2k: Web/CLI dual entry - the same registry drives both sides
        "/api/dual": "handle_dual",
        "/api/dual/list": "handle_dual_list",
        "/api/dual/parity": "handle_dual_parity",
        "/api/info": "handle_info",
        "/api/recover-any": "handle_recoverany",
        "/api/recovery/plan": "handle_recovery_plan",
        "/api/recovery/probe": "handle_recovery_probe",
        "/api/oracle/workflow": "handle_oracle_workflow",
        "/api/dm/fixredo": "handle_dm_fixredo",
    }

    # Endpoints whose *successful* result is recovered data.  Diagnostics,
    # licensing, job polling and the ledger query itself are deliberately not
    # here: the ledger records recovered rows/artifacts, not every HTTP call.
    LEDGER_ROUTES: Dict[str, str] = {
        "/api/unload": "oracle",
        "/api/scandev": "oracle", "/api/recoverdev": "oracle",
        "/api/oracle/workflow": "oracle",
        "/api/online/oracle/unload": "oracle",
        "/api/dm/scan": "dm", "/api/dm/recover": "dm",
        "/api/pg/recover": "pg", "/api/pg/carve": "pg",
        "/api/kb/recover": "kingbase", "/api/kb/wal": "kingbase",
        "/api/mysql/scan": "mysql", "/api/mysql/carve": "mysql",
        "/api/mysql/recover": "mysql", "/api/mysql/flash": "mysql",
        "/api/mysql/pitr": "mysql",
        "/api/online/mysql/flash": "mysql",
        "/api/online/mysql/apply": "mysql",
        "/api/online/mysql/recover": "mysql",
        "/api/linux/scan": "fs", "/api/linux/carve": "fs",
        "/api/linux/image": "fs", "/api/linux/lsof": "fs",
        "/api/recover-any": "mixed", "/api/dual": "mixed",
    }

    def __init__(self) -> None:
        self.last_error: str = ""

    # ---------------------------------------------------------------- entry
    def handle(self, path: str, form: Dict[str, List[str]]) -> Dict[str, Any]:
        method = self.ROUTES.get(path)
        if method is None:
            return {"ok": False, "code": C.EXIT_ARG,
                    "message": "unknown api: %s" % path, "data": None}
        t0 = time.time()
        try:
            handler = getattr(self, method)
            data = handler(form)
        except C.ObfError as e:
            return {"ok": False, "code": e.code, "message": e.message, "data": None}
        except Exception as e:  # never leak a traceback to the browser
            return {"ok": False, "code": C.EXIT_IO,
                    "message": "Error: %s" % e, "data": None}
        # one central hook covers every recovery endpoint (including the ones
        # that bridge to a CLI handler), so no endpoint can silently ship
        # recovered data without a detailed record.
        rec = self._record_recovery(path, form, data, t0)
        if rec and isinstance(data, dict):
            data = dict(data)
            data["recovery_id"] = rec["id"]
            data["manifest"] = rec.get("manifest", "")
        return {"ok": True, "code": C.EXIT_OK, "data": data, "message": ""}

    def _record_recovery(self, path: str, form: Dict[str, List[str]],
                         data: Any, t0: float) -> Optional[Dict[str, Any]]:
        engine = self.LEDGER_ROUTES.get(path)
        if not engine:
            return None
        try:
            from core import recovery_store as RS
            params = {k: (v[0] if isinstance(v, (list, tuple)) and v else v)
                      for k, v in (form or {}).items()}
            src = []
            for k in ("file", "TARGET", "path", "paths", "binlog",
                      "pgdata", "source"):
                src.extend(RS.as_paths(params.get(k)))
            outputs = RS.outputs_from_result(data, params)
            if isinstance(data, dict) and data.get("run_dir"):
                outputs = RS.unique_paths(outputs +
                                          RS.as_paths(data["run_dir"]))
            preview = any(str(params.get(k, "")).lower()
                          in ("1", "true", "yes", "on")
                          for k in ("PREVIEW", "PROBE_ONLY"))
            action = path
            if path == "/api/dual":
                action = "dual:" + str(params.get("cmd")
                                       or params.get("name") or "?")
            return RS.record_recovery(
                engine, action, origin="web",
                db=str(params.get("DB") or params.get("db") or ""),
                table=str(params.get("TABLE") or params.get("table")
                          or params.get("NAME") or ""),
                source_files=src, outputs=outputs,
                rows=RS.rows_from_result(data), params=params,
                detail=RS.result_stats(data),
                run_dir=(data.get("run_dir") if isinstance(data, dict)
                         else "") or "",
                status="preview" if preview else "success", started=t0)
        except Exception:                     # ledger never breaks a recovery
            return None

    # ------------------------------------------------------ recovery ledger
    def handle_recoveries(self, form) -> Dict[str, Any]:
        """Query the detailed recovery ledger (or one full record by ID)."""
        from core import recovery_store as RS
        rid = self._one(form, "ID")
        if rid:
            rec = RS.get_record(rid)
            if rec is None:
                raise C.ArgError("Error: unknown recovery id: %s" % rid)
            return {"record": rec, "manifest": RS.manifest_text(rec)}
        try:
            limit = min(max(int(self._one(form, "LIMIT", "100")), 1), 500)
        except ValueError:
            limit = 100
        all_records = RS.list_records(500)
        s = RS.summary(all_records)
        if self._one(form, "SUMMARY", "") in ("1", "true", "yes"):
            return {"summary": s}
        records = RS.list_records(
            limit, engine=self._one(form, "ENGINE", ""),
            action=self._one(form, "ACTION", ""),
            status=self._one(form, "STATUS", ""))
        return {"records": records, "count": len(records), "summary": s,
                "ledger": RS.ledger_path()}

    # ---------------------------------------------------------------- helpers
    @staticmethod
    def _one(form: Dict[str, List[str]], key: str, default: str = "") -> str:
        vals = form.get(key)
        if not vals:
            return default
        return vals[0]

    @staticmethod
    def _open(path: str, force: bool = False, block_size: int = 0) -> BlockIO:
        io = BlockIO(path, block_size=block_size, force=force)
        io.open()
        return io

    # ------------------------------------------------------------- endpoints
    def handle_version(self, form) -> Dict[str, Any]:
        return {"version": "%s v%s" % (C.PROG, C.VERSION),
                "copyright": C.COPYRIGHT}

    def handle_listdir(self, form) -> Dict[str, Any]:
        path = Path(self._one(form, "path", "/"))
        if not path.is_absolute():
            path = Path("/") / path
        if not path.exists():
            raise C.ObfIOError("Error: path not found: %s" % path)
        entries: List[str] = []
        for p in sorted(path.iterdir()):
            try:
                if p.is_dir():
                    entries.append(p.name + "/")
                elif p.is_file():
                    entries.append(p.name)
                # broken symlinks / special files are skipped silently
            except OSError:
                continue                                 # unreadable entry
        return {"path": str(path), "entries": entries}

    def handle_upload(self, body: bytes, content_type: str) -> Dict[str, Any]:
        """Store an uploaded local file (multipart/form-data) under
        ~/aidbm/uploads/ and return the server-side path."""
        import re as _re
        m = _re.search(r'boundary=(?:"([^"]+)"|([^;]+))', content_type)
        if not m:
            raise C.ObfError("Error: not a multipart upload")
        boundary = ("--" + (m.group(1) or m.group(2))).encode()
        # locate the first file part
        idx = body.find(boundary)
        filename, payload = None, None
        while idx != -1 and filename is None:
            head_end = body.find(b"\r\n\r\n", idx)
            if head_end == -1:
                break
            headers = body[idx:head_end].decode("utf-8", "replace")
            fm = _re.search(r'filename="([^"]*)"', headers)
            if fm and 'name="file"' in headers:
                filename = os.path.basename(fm.group(1)) or "upload.bin"
                nxt = body.find(boundary, head_end)
                if nxt == -1:
                    nxt = len(body)
                payload = body[head_end + 4:nxt - 2]   # strip trailing CRLF
                break
            idx = body.find(boundary, head_end)
        if filename is None or payload is None:
            raise C.ObfError("Error: no file part in upload")
        updir = os.path.expanduser("~/aidbm/uploads")
        os.makedirs(updir, exist_ok=True)
        dest = os.path.join(updir, filename)
        with open(dest, "wb") as fh:
            fh.write(payload)
        return {"path": dest, "name": filename, "size": len(payload)}

    def handle_load(self, form) -> Dict[str, Any]:
        file = self._one(form, "file")
        if not file:
            raise C.ArgError("Error: file parameter required")
        io = self._open(file)
        try:
            block_no = int(self._one(form, "block", "1"))
            hdr = DatafileHeader(io.read_block(1))
            hint = None
            if not hdr.is_valid_header():
                hint = ("Hint: run 'fix block0 FILE=%s BLKSIZE=%d' to write the "
                        "OS header (block 0)." % (io.path, io.block_size))
            block_info = None
            hex_lines: List[str] = []
            if block_no >= 0:
                data = io.read_raw(block_no)
                if self._one(form, "hex", ""):
                    hex_lines = C.format_hexdump(data,
                                                 base_offset=block_no * io.block_size)
                try:
                    ob = OracleBlock(data, io.block_size, io.endian)
                    block_info = {
                        "block": block_no,
                        "frmt": ob.frmt, "type": ob.type,
                        "type_name": C.BLOCK_TYPES.get(ob.type, "unknown"),
                        "rdba": ob.rdba, "scn": ob.scn(), "seq": ob.seq,
                        "flg": ob.flg, "chkval": ob.chkval,
                        "tailchk": ob.tailchk_actual(),
                        "tailchk_ok": ob.check_tailchk(),
                        "checksum_ok": ob.check_checksum(),
                    }
                except Exception as e:
                    block_info = {"block": block_no, "error": str(e)}
            return {
                "file": str(io.path),
                "bsz": io.block_size,
                "endian": "big" if io.endian == ">" else "little",
                "blocks": io.num_blocks(),
                "header": hdr.to_dict(),
                "header_valid": hdr.is_valid_header(),
                "hint": hint,
                "block": block_info,
                "hex": hex_lines,
            }
        finally:
            io.close()

    def handle_copy(self, form) -> Dict[str, Any]:
        src = self._open(self._one(form, "src"))
        try:
            dst = self._open(self._one(form, "dst"),
                             force=bool(self._one(form, "force", "")),
                             block_size=src.block_size)
            try:
                src_blk = int(self._one(form, "src_blk"))
                dst_blk = int(self._one(form, "dst_blk"))
                data = src.read_raw(src_blk)
                dst.check_write_permission()
                dst.backup_block(dst_blk, dst.read_raw(dst_blk))
                dst.write_block(dst_blk, data, backup=False)
                return {"src": str(src.path), "src_blk": src_blk,
                        "dst": str(dst.path), "dst_blk": dst_blk}
            finally:
                dst.close()
        finally:
            src.close()

    def handle_repair(self, form) -> Dict[str, Any]:
        file = self._one(form, "file")
        action = self._one(form, "action", "analyze")
        force = bool(self._one(form, "force", ""))
        blocks_text = self._one(form, "blocks", "")
        io = self._open(file, force=force)
        try:
            eng = RepairEngine(io, interactive=False)
            blocks: List[int] = []
            if blocks_text.strip():
                try:
                    blocks = [int(x) for x
                              in blocks_text.replace(",", " ").split() if x]
                except ValueError:
                    raise C.ArgError(
                        "Error: invalid block list: %r" % blocks_text)
            if action == "analyze":
                if blocks:
                    results = [eng.analyze_block(b) for b in blocks]
                else:
                    results = eng.analyze_file()
                return {"results": results}
            if action == "fix":
                if not blocks:
                    raise C.ArgError("Error: fix requires block list")
                results = [eng.fix_block(b, auto_confirm=True) for b in blocks]
                return {"results": results}
            if action == "scanall":
                stats = eng.scan_all()
                summary = ("tailchk error: %d, checksum error: %d, rdba error: %d, "
                           "soft corrupted: %d"
                           % (stats["tailchk"], stats["checksum"], stats["rdba"],
                              stats["soft"]))
                return {"stats": stats, "summary": summary}
            raise C.ArgError("Error: unknown repair action: %s" % action)
        finally:
            io.close()

    def handle_tailchk(self, form) -> Dict[str, Any]:
        io = self._open(self._one(form, "file"),
                        force=bool(self._one(form, "force", "")))
        try:
            block = int(self._one(form, "block"))
            ob = io.read_block(block)
            old = ob.tailchk_actual()
            ob.fix_tailchk()
            io.check_write_permission()
            bak = io.backup_block(block, io.read_raw(block))
            io.write_block(block, ob.data, backup=False)
            return {"block": block, "old": old, "new": ob.tailchk_value(),
                    "backup": bak}
        finally:
            io.close()

    def handle_checksum(self, form) -> Dict[str, Any]:
        io = self._open(self._one(form, "file"),
                        force=bool(self._one(form, "force", "")))
        try:
            block = int(self._one(form, "block"))
            ob = io.read_block(block)
            old = ob.chkval
            ob.fix_checksum()
            io.check_write_permission()
            bak = io.backup_block(block, io.read_raw(block))
            io.write_block(block, ob.data, backup=False)
            return {"block": block, "old": old, "new": ob.chkval, "backup": bak}
        finally:
            io.close()

    def handle_modify(self, form) -> Dict[str, Any]:
        io = self._open(self._one(form, "file"),
                        force=bool(self._one(form, "force", "")))
        try:
            eng = ModifyEngine(io)
            res = eng.modify(int(self._one(form, "block")),
                             self._one(form, "field"),
                             self._one(form, "value"))
            return res
        finally:
            io.close()

    def handle_backup(self, form) -> Dict[str, Any]:
        io = self._open(self._one(form, "file"))
        try:
            block = int(self._one(form, "block"))
            data = io.read_raw(block)
            path = io.backup_block(block, data)
            return {"block": block, "backup": path}
        finally:
            io.close()

    # ------------------------------------------------- linux fs recovery

    def _disk_params(self, form):
        allowed = ("file", "OUT", "PARTITION", "SECTOR", "IDS", "NAME", "DB_ONLY",
                   "ALL", "BACKUP_BOOT", "MFT_MIRROR", "MAX_RECORDS")
        return {key: self._one(form, key) for key in allowed if self._one(form, key)}

    def handle_disk_partitions(self, form):
        from disk_recovery.workflow import execute
        return execute("partitions", self._disk_params(form))

    def handle_disk_preview(self, form):
        from disk_recovery.workflow import execute
        return execute("preview", self._disk_params(form))

    def handle_disk_verify(self, form):
        from disk_recovery.workflow import execute
        return execute("verify", self._disk_params(form))

    def handle_linux_types(self, form) -> Dict[str, Any]:
        """File types the carver recognises (for the UI type picker)."""
        from linux_recovery.carve import SIGNATURES

        return {"types": [{"name": s.name, "ext": s.ext,
                           "size_by": "header" if s.sizer else (
                               "footer" if s.footer else "run")}
                          for s in SIGNATURES]}

    def _linux_out(self, form, default_prefix: str) -> str:
        return self._one(form, "OUT") or tempfile.mkdtemp(
            prefix="web_%s_" % default_prefix)

    def handle_linux_carve(self, form) -> Dict[str, Any]:
        """Carve deleted files out of an image / device by content."""
        from linux_recovery.carve import carve_source

        path = self._one(form, "file")
        if not path:
            raise C.ArgError("Error: file parameter required")
        types = [t for t in self._one(form, "TYPES", "").replace(" ", "")
                 .split(",") if t] or None
        out = self._linux_out(form, "carve")
        res = carve_source(
            path, out, types=types,
            min_confidence=float(self._one(form, "MINCONF", "0") or 0),
            include_used=self._one(form, "ALL", "0") in ("1", "yes", "true"))
        nfrag = sum(1 for r in res if r.get("fragmented"))
        return {"outdir": out, "count": len(res), "fragmented": nfrag,
                "results": res,
                "message": "carved %d file(s) into %s%s"
                           % (len(res), out,
                              " (%d fragmented, rebuilt from extents)" % nfrag
                              if nfrag else "")}

    def handle_linux_scan(self, form) -> Dict[str, Any]:
        """Inode-level undelete scan of an ext2/3/4 image."""
        from linux_recovery.ext4_undelete import Ext4Undelete

        path = self._one(form, "file")
        if not path:
            raise C.ArgError("Error: file parameter required")
        out = self._linux_out(form, "scan")
        with Ext4Undelete(path) as u:
            res = u.scan(out)
            res += u.scan_journal(out)
        return {"outdir": out, "count": len(res), "results": res,
                "message": "recovered %d file(s) into %s" % (len(res), out)}

    def handle_linux_lsof(self, form) -> Dict[str, Any]:
        """List (or recover) files that are deleted but still held open."""
        from linux_recovery.lsof_recover import list_deleted, recover_all

        name = self._one(form, "NAME", "")
        recs = list_deleted()
        if name:
            recs = [r for r in recs if name in str(r.get("name", ""))]
        out = self._one(form, "OUT")
        if not out:
            return {"count": len(recs), "results": recs,
                    "message": "%d deleted-but-open file(s)" % len(recs)}
        pred = (lambda r: name in str(r.get("name", ""))) if name else None
        done = recover_all(out, predicate=pred)
        return {"outdir": out, "count": len(done), "results": done,
                "message": "recovered %d file(s) into %s" % (len(done), out)}

    def handle_linux_image(self, form) -> Dict[str, Any]:
        """Read-only dd image of a device/file (freeze the evidence first)."""
        from linux_recovery.safety import dd_image

        src = self._one(form, "file")
        dst = self._one(form, "OUT")
        if not src or not dst:
            raise C.ArgError("Error: file and OUT parameters required")
        n = dd_image(src, dst, block_size=self._one(form, "BS", "4M"))
        return {"source": src, "image": dst, "bytes": n,
                "message": "imaged %s -> %s (%d bytes)" % (src, dst, n)}

    def handle_linux_ro(self, form) -> Dict[str, Any]:
        """Stop the bleeding: remount read-only (or set the block device ro)."""
        import os

        from linux_recovery.safety import remount_readonly, set_block_readonly

        path = self._one(form, "file")
        if not path:
            raise C.ArgError("Error: file parameter required")
        ok = (remount_readonly(path) if os.path.ismount(path)
              else set_block_readonly(path, True))
        if not ok:
            raise C.ObfIOError("Error: cannot set %s read-only (root required)"
                               % path)
        return {"path": path, "read_only": True,
                "message": "read-only: %s" % path}

    def handle_scandev(self, form) -> Dict[str, Any]:
        paths = [p for p in self._one(form, "paths", "").replace(",", " ").split() if p]
        if not paths:
            raise C.ArgError("Error: paths parameter required")
        endian_text = self._one(form, "ENDIAN", "BIG").upper()
        endian = ">" if endian_text.startswith("B") else "<"
        scanner = BlockScanner(
            endian=endian,
            blksize=int(self._one(form, "BLKSIZE", "8192")),
            maxblk=int(self._one(form, "MAXBLK", "0")),
            minblks=int(self._one(form, "MINBLKS", "0")),
            ausize=int(self._one(form, "AUSIZE", "0")),
            tail=True,
        )
        stats = scanner.scan(paths, output=self._one(form, "OUTPUT", "scan.json"))
        stats["message"] = ("scan complete: blocks_scanned=%d classified=%d "
                            "dup_blocks=%d copies=%d rejected=%d contentdiff=%d"
                            % (stats["blocks_scanned"], stats["classified"],
                               stats["dup_blocks"], stats["copies"],
                               stats["rejected"], stats["contentdiff"]))
        return stats

    def handle_recoverdev(self, form) -> Dict[str, Any]:
        id_text = self._one(form, "ID", "")
        skip_enc = bool(self._one(form, "SKIPENCRYPTED", ""))
        rec = RecoverDev(
            self._one(form, "scan_json"),
            id=int(id_text) if id_text else None,
            dbname=self._one(form, "DBNAME", ""),
            output=self._one(form, "OUTPUT", ""),
            skip_encrypted=skip_enc,
            entropy_limit=float(self._one(form, "ENTROPY", "7.8")),
        )
        return rec.rebuild()

    def handle_fixblock0(self, form) -> Dict[str, Any]:
        file = self._one(form, "file")
        blksize = int(self._one(form, "BLKSIZE", "8192"))
        io = self._open(file, force=bool(self._one(form, "force", "")),
                        block_size=blksize)
        try:
            data = bytearray(b"\x00" * io.block_size)
            _struct.pack_into(">I", data, 0, 1)
            _struct.pack_into(">I", data, 4, blksize)
            ob = OracleBlock(bytes(data), io.block_size, io.endian)
            ob.fix_checksum()
            io.check_write_permission()
            bak = io.backup_block(0, io.read_raw(0))
            io.write_block(0, ob.data, backup=False)
            return {"block": 0, "backup": bak, "checksum": ob.chkval,
                    "blksize": blksize}
        finally:
            io.close()

    def handle_unload(self, form) -> Dict[str, Any]:
        file = self._one(form, "file")
        mode = self._one(form, "mode", "block")
        fmt = self._one(form, "FORMAT", "csv")
        # standardised output: ~/aidbm/recovery/<ts>_oracle_.../ unless given
        if not self._one(form, "OUTPUT", ""):
            from core.recovery_store import new_run_dir
            run = new_run_dir("oracle", self._one(form, "OWNER", "") or "db",
                              os.path.basename(file), "unload_" + mode)
            form = dict(form)
            form["OUTPUT"] = [os.path.join(run, "rows." + fmt)]
        # no-SYSTEM options: reuse the CLI handler verbatim so the Web side
        # honours DDL=/COLS=/CHARSET=/NCHARSET=/BLOBMAX=/SEGMENTS=/ALL=.
        new_kw = ("DDL", "COLS", "CHARSET", "NCHARSET", "BLOBMAX",
                  "SEGMENTS", "ALL")
        if any(self._one(form, k, "") for k in new_kw):
            from cli import handlers as H
            keys = UNLOAD_FORWARD_KEYS
            kwlist = ["%s=%s" % (k, self._one(form, k))
                      for k in keys if self._one(form, k, "") != ""]
            if mode == "block":
                ns = SimpleNamespace(file=file, kwargs=kwlist,
                                     start=int(self._one(form, "start", "2")),
                                     end=int(self._one(form, "end", "0") or 0))
                return self._run_cli(H.cmd_unload_block, ns)
            return self._run_cli(H.cmd_unload_table,
                                 SimpleNamespace(file=file, kwargs=kwlist))
        io = self._open(file)
        try:
            u = Unloader(io)
            types_text = self._one(form, "TYPES", "")
            types = None
            if types_text.strip():
                try:
                    types = [int(x) for x in types_text.replace(",", " ").split() if x]
                except ValueError:
                    raise C.ArgError("Error: invalid TYPES list: %r" % types_text)
            include_deleted = bool(self._one(form, "deleted", ""))
            if mode == "table":
                obj_text = self._one(form, "OBJ", "")
                name = self._one(form, "NAME", "")
                if obj_text:
                    try:
                        objd = int(obj_text)
                    except ValueError:
                        raise C.ArgError("Error: invalid OBJ: %r" % obj_text)
                elif name:
                    _, objd, _cols = u.find_object(name)
                else:
                    raise C.ArgError("Error: OBJ= or NAME= required")
                return u.unload_blocks(2, 0, objd=objd,
                                       output=self._one(form, "OUTPUT", ""),
                                       fmt=fmt, types=types,
                                       include_deleted=include_deleted)
            if mode == "segment":
                seghd_text = self._one(form, "SEGHD", "")
                if not seghd_text:
                    raise C.ArgError("Error: SEGHD required for segment mode")
                from recovery.extent import ExtentScanner
                sh = ExtentScanner(io).parse_segment(int(seghd_text))
                if not sh.valid:
                    raise C.ObfIOError("Error: %s" % sh.summary())
                return u.unload_block_list(
                    sh.extent_blocks(),
                    objd=int(self._one(form, "OBJ", "0")) or None,
                    output=self._one(form, "OUTPUT", ""),
                    fmt=fmt, types=types, include_deleted=include_deleted)
            if mode == "user":
                owner_text = self._one(form, "OWNER", "")
                if not owner_text:
                    raise C.ArgError("Error: OWNER required for user mode")
                owner = int(owner_text)
                tables = u.find_user_tables(owner)
                _, obj_to_dataobj, obj_to_cols = u.dict_maps()
                out_dir = self._one(form, "DIR", ".")
                results = []
                for name, obj, dataobj in tables[:100]:
                    r = u.unload_blocks(
                        2, 0, objd=obj_to_dataobj.get(obj, dataobj),
                        output=str(Path(out_dir) / ("%d_%s.csv"
                                                    % (owner, name))),
                        fmt=fmt, types=types,
                        colnames=obj_to_cols.get(obj),
                        include_deleted=include_deleted, table_label=name)
                    results.append({"name": name, "obj": obj,
                                    "rows": r["rows"],
                                    "output": r["output"]})
                return {"owner": owner, "tables": results,
                        "count": len(results)}
            start = int(self._one(form, "start", "2"))
            end_text = self._one(form, "end", "0")
            end = int(end_text) if end_text.strip() else 0
            return u.unload_blocks(start, end,
                                   output=self._one(form, "OUTPUT", ""),
                                   fmt=fmt, types=types,
                                   include_deleted=include_deleted)
        finally:
            io.close()

    def handle_extent(self, form) -> Dict[str, Any]:
        file = self._one(form, "file")
        action = self._one(form, "action", "scan")
        io = self._open(file)
        try:
            from recovery.extent import ExtentScanner
            esc = ExtentScanner(io)
            if action == "list":
                seghd_text = self._one(form, "SEGHD", "")
                if not seghd_text:
                    raise C.ArgError("Error: SEGHD required for list action")
                sh = esc.parse_segment(int(seghd_text))
                if not sh.valid:
                    raise C.ObfIOError("Error: %s" % sh.summary())
                return {"summary": sh.summary(),
                        "extents": sh.extents,
                        "blocks": sh.extent_blocks()}
            res = esc.scan(output=self._one(form, "OUTPUT", ""))
            return {"count": res["count"],
                    "segments": [{k: v for k, v in s.items() if k != "blocks"}
                                 for s in res["segments"][:200]]}
        finally:
            io.close()

    def handle_asm(self, form) -> Dict[str, Any]:
        from recovery.asm import AsmScanner
        action = self._one(form, "action", "disk")
        path = self._one(form, "path")
        if action == "disk":
            disk, f = AsmScanner.read_disk(path)
            try:
                return disk.to_dict()
            finally:
                f.close()
        if action == "scan":
            scanner = AsmScanner(maxau=int(self._one(form, "MAXAU", "0") or 0))
            return scanner.scan(path, output=self._one(form, "OUTPUT", ""))
        if action == "extract":
            return AsmScanner.extract(
                path,
                int(self._one(form, "AUSTART", "0")),
                int(self._one(form, "AUCOUNT", "1")),
                self._one(form, "OUTPUT", "carved.au"))
        raise C.ArgError("Error: unknown asm action: %s" % action)

    def handle_rebuildhdr(self, form) -> Dict[str, Any]:
        io = self._open(self._one(form, "file"),
                        force=bool(self._one(form, "force", "")))
        try:
            eng = ModifyEngine(io)
            keys = ("vers", "dbname", "tsname", "fno", "rfn", "tsn", "dbid",
                    "csc", "crs", "rls", "rlc", "crt", "sta", "auto")
            params = {k: self._one(form, k.upper(), "") for k in keys}
            return eng.rebuildhdr(params)
        finally:
            io.close()

    def handle_dict(self, form) -> Dict[str, Any]:
        file = self._one(form, "file")
        action = self._one(form, "action", "scan")
        if action == "tables":
            # offline SYSTEM-dictionary table listing (oracle.dicttables)
            from recovery.oradict import OracleDict
            od = OracleDict(file)
            try:
                od.load()
                info = od.info()
                include_system = self._one(form, "ALL", "") in ("1", "yes", "true")
                tables = od.table_list(include_system=include_system,
                                       include_recyclebin=True)
                return {
                    "action": "tables",
                    "charset": info["charset"],
                    "info": info,
                    "tables": tables[:500],
                }
            finally:
                od.close()
        io = self._open(file)
        try:
            u = Unloader(io)
            if action == "bootstrap":
                blocks_text = self._one(form, "BLOCKS", "2,3,4,5")
                blocks = [int(x) for x in blocks_text.replace(",", " ").split() if x]
                rows = u.dict_bootstrap(blocks)
                return {"action": action, "rows": rows, "count": len(rows)}
            scan = u.dict_scan(output=self._one(form, "OUTPUT", ""))
            return {
                "action": "scan",
                "counts": scan["counts"],
                "objs": scan["objs"][:200],
                "tabs": scan["tabs"][:200],
            }
        finally:
            io.close()

    # ------------------------------------------------------- mysql / innodb
    def handle_ctl(self, form) -> Dict[str, Any]:
        """Control file parse (oracle.ctlparse)."""
        from recovery.ctlfile import ControlFile
        cf = ControlFile(self._one(form, "file"))
        info = cf.info()
        info["datafiles"] = info["datafiles"][:200]
        info["logfiles"] = info["logfiles"][:100]
        info["tempfiles"] = info["tempfiles"][:50]
        info["tablespaces"] = info["tablespaces"][:200]
        dir_path = self._one(form, "DIR", "")
        if dir_path:
            from core import dual as D
            res = D.invoke("oracle.ctl.parse",
                           {"FILE": self._one(form, "file"), "DIR": dir_path})
            info["dir"] = dir_path
            info["diff"] = res["output"]
        return info

    # --------------------------------------------- Web/CLI dual entry (v2.2k)
    def handle_dual(self, form) -> Dict[str, Any]:
        """Generic bridge: run any registered capability from the Web side.

        The very same ``core.dual.invoke`` backs ``aidbm dual``, so a Web
        request and a CLI invocation cannot decode differently.
        """
        from core import dual as D
        name = self._one(form, "cmd") or self._one(form, "name")
        if not name:
            raise C.ArgError("Error: cmd=<capability id> is required "
                             "(see /api/dual/list)")
        params = {}
        for k, vals in form.items():
            if k in ("cmd", "name", "args") or not vals:
                continue
            v = vals[0] if isinstance(vals, list) else vals
            if v != "":
                params[k] = v
        # free-form "KEY=VALUE" or JSON box on the Web command console
        params.update(D.parse_args_text(self._one(form, "args", "")))
        return D.invoke(name, params)

    def handle_dual_list(self, form) -> Dict[str, Any]:
        from core import dual as D
        return {"capabilities": D.describe(), "parity": D.parity_report()}

    def handle_dual_parity(self, form) -> Dict[str, Any]:
        from core import dual as D
        return D.parity_report()

    def handle_info(self, form) -> Dict[str, Any]:
        """CLI ``info <目录>`` mirror: inventory by file header, not suffix."""
        import os
        from core import dual as D
        path = self._one(form, "file") or self._one(form, "path")
        if not path:
            raise C.ArgError("Error: file=<path> is required")
        if not os.path.exists(path):
            raise C.ObfIOError("Error: path not found: %s" % path)
        if os.path.isdir(path):
            res = D.invoke("oracle.info", {"FILE": path})
            return {"path": path, "is_dir": True, "code": res["code"],
                    "inventory": res["output"]}
        f = dict(form)
        f["file"] = [path]
        return self.handle_load(f)

    def handle_recoverany(self, form) -> Dict[str, Any]:
        from core import dual as D
        keys = ("TARGET", "SCENARIO", "OUTDIR", "COLS", "TYPES", "TABLE",
                "MINUTES", "PROBE_ONLY", "CONFIRM")
        params = {k: self._one(form, k) for k in keys
                  if self._one(form, k, "") != ""}
        if not params.get("TARGET"):
            raise C.ArgError("Error: TARGET=... is required")
        return D.invoke("recovery.any", params)

    def handle_oracle_workflow(self, form) -> Dict[str, Any]:
        from recovery.workflow import run_workflow
        params = {}
        for k, vals in form.items():
            if not vals or k.lower() in ("cmd", "task", "id", "action"):
                continue
            params[str(k).upper()] = vals[0] if isinstance(vals, list) else vals
        return run_workflow(params)

    def handle_dm_fixredo(self, form) -> Dict[str, Any]:
        from core import dual as D
        params = {"FILE": self._one(form, "file")}
        for k in ("APPLY", "DMMDF", "CONFIRM"):
            v = self._one(form, k, "")
            if v:
                params[k] = v
        return D.invoke("dm.dmfixredo", params)

    def _kwlist(self, form: Dict[str, List[str]], keys) -> List[str]:
        """Collect non-empty KEY=VALUE pairs the cli handlers understand."""
        out = []
        for k in keys:
            v = self._one(form, k, "")
            if v != "":
                out.append("%s=%s" % (k, v))
        return out

    def _run_cli(self, func, ns) -> Dict[str, Any]:
        """Run a cli handler and return its exit code + captured stdout."""
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = func(ns)
        return {"code": code, "output": buf.getvalue()}

    def _mysql(self, form, name: str, keys) -> Dict[str, Any]:
        from cli import handlers as H

        func = getattr(H, "cmd_" + name)
        ns = SimpleNamespace(file=self._one(form, "file"),
                             kwargs=self._kwlist(form, keys),
                             force=bool(self._one(form, "force", "")),
                             mode=self._one(form, "mode", ""),
                             debug=False)
        return self._run_cli(func, ns)

    def handle_mysql_binlog(self, form) -> Dict[str, Any]:
        return self._mysql(form, "mybinlog",
                           ("TYPE", "TABLE", "SCHEMA", "LIMIT", "POS", "END",
                            "ROWS", "OUT"))

    def handle_mysql_flash(self, form) -> Dict[str, Any]:
        return self._mysql(form, "myflash",
                           ("TABLE", "SCHEMA", "COLS", "PK", "OUT", "LIMIT"))

    def handle_mysql_pitr(self, form) -> Dict[str, Any]:
        return self._mysql(form, "mypitr",
                           ("TABLE", "SCHEMA", "ACTION", "BACKUP", "START",
                            "END", "OUT", "SCRIPT"))

    def handle_mysql_check(self, form) -> Dict[str, Any]:
        return self._mysql(form, "mycheck", ("PAGESIZE", "OUT", "VERBOSE"))

    def handle_mysql_tables(self, form) -> Dict[str, Any]:
        """SDI dictionary browse: tables embedded in an .ibd (MySQL 8.0+)."""
        from mysqlrec.sdi import SdiExtractor, _schema_name
        path = self._one(form, "file")
        ps = int(self._one(form, "PAGESIZE", "16384") or 16384)
        ex = SdiExtractor(path, page_size=ps)
        out = []
        for t in ex.tables():
            cols = []
            for c in t.get("columns", []):
                hidden = c.get("hidden") or 0
                if hidden >= 2:                 # DB_* system columns
                    continue
                cols.append({"name": c.get("name", ""),
                             "type": (c.get("column_type_utf8")
                                      or c.get("column_type") or "")})
            out.append({"schema": _schema_name(t), "name": t.get("name", ""),
                        "engine": t.get("engine", "InnoDB"),
                        "cols": cols, "ddl": ex.ddl(t)})
        return {"tables": out, "count": len(out), "sdi": bool(out),
                "note": ("" if out else
                         "本文件未发现内嵌 SDI（5.6/5.7 无字典），"
                         "请改用「列定义」手工描述后挖掘")}

    def handle_mysql_scan(self, form) -> Dict[str, Any]:
        return self._mysql(form, "myscan",
                           ("COLS", "PK", "INDEX", "ALL", "PAGESIZE", "OFFSET",
                            "END", "LIMIT", "OUT", "CSV", "DICT", "RAW"))

    def handle_mysql_carve(self, form) -> Dict[str, Any]:
        return self._mysql(form, "mycarve",
                           ("PAGESIZE", "STEP", "OFFSET", "END", "LIMIT",
                            "COLS", "PK", "INDEX", "ALL", "OUT", "CSV"))

    def handle_mysql_fix(self, form) -> Dict[str, Any]:
        return self._mysql(form, "myfix", ("PAGE", "PAGESIZE"))

    def handle_mysql_recover(self, form) -> Dict[str, Any]:
        """mysql-recover: mode = scan | desc | unload | recover."""
        return self._mysql(form, "myrecover",
                           ("DB", "TABLE", "COLS", "PK", "OUT", "FORMAT",
                            "RECOVER_DELETED", "RECOVER_CORRUPT", "BLOB",
                            "INDEX_ID", "PAGESIZE", "DICTDIR", "SDIDIR",
                            "INCLUDE_DELETED", "ROWS_PER_TXN"))

    # ------------------------------------------------------------ job queue
    # ------------------------------------------------------- postgresql (pgrec)
    def handle_pg_tables(self, form) -> Dict[str, Any]:
        from pgrec.catalog import Catalog
        pgdata = self._one(form, "pgdata")
        notes: List[str] = []
        if self._one(form, "remote", ""):
            # remote mining: SSH-stage the remote catalog for offline browse
            from cli.handlers import remote_stage_pg
            try:
                pgdata, notes = remote_stage_pg(
                    self._one(form, "remote"),
                    key=self._one(form, "SSHKEY", ""),
                    maxmb=int(self._one(form, "MAXMB", "0") or 0))
            except C.ArgError as e:
                raise C.ObfError(str(e))
        dbs = Catalog.list_databases(pgdata) if pgdata else []
        dbspec = self._one(form, "db", str(dbs[0]["oid"] if dbs else "")) \
            if dbs else self._one(form, "db", "0")
        # db accepts a name or an oid (pgder-style target pick)
        if str(dbspec).isdigit():
            dboid = int(dbspec)
        else:
            match = [d for d in dbs if d["name"] == dbspec]
            if not match:
                raise C.ObfError("Error: database not found: %s" % dbspec)
            dboid = match[0]["oid"]
        tables = []
        if dboid:
            cat = Catalog(pgdata, dboid)
            cat.bootstrap()
            for t in sorted(cat.tables.values(),
                            key=lambda x: (x.schema, x.name)):
                if t.schema in ("pg_catalog", "information_schema"):
                    continue
                tables.append({
                    "oid": t.oid, "name": t.name, "schema": t.schema,
                    "relfilenode": t.relfilenode, "kind": t.relkind,
                    "cols": [{"name": c.name, "type": c.sql_type()}
                             for c in t.columns]})
        return {"databases": dbs, "db": dboid, "tables": tables,
                "notes": notes}

    def _pg_recover_ctx(self, get) -> Dict[str, Any]:
        """Shared resolution for /api/pg/recover and the pg.stream job.

        ``get(key, default)`` reads params (form values or a job dict).
        """
        from pgrec.catalog import Catalog, toast_file
        from cli.handlers import _pg_columns_from_spec, _pg_match_table
        pgdata = get("pgdata", "")
        notes: List[str] = []
        if str(get("remote", "") or ""):
            # remote mining: SSH-stage catalog + table heap/TOAST, then run
            # the exact same offline engines against the local mirror
            from cli.handlers import remote_stage_pg
            try:
                pgdata, notes = remote_stage_pg(
                    str(get("remote")),
                    key=str(get("SSHKEY", "") or ""),
                    maxmb=int(str(get("MAXMB", "0") or 0) or 0),
                    table=str(get("table", "") or ""),
                    db=str(get("db", "") or ""),
                    need_heap=not str(get("file", "") or ""))
            except C.ArgError as e:
                raise C.ObfError(str(e))
        dbspec = get("db", "0")
        table = get("table", "")
        deleted = str(get("deleted", "1")).lower() in ("1", "yes", "true")
        columns = _pg_columns_from_spec(get("cols", ""))
        tab = None
        cat = None
        dboid = 0
        if pgdata and table and not columns:
            dbs = Catalog.list_databases(pgdata)
            if str(dbspec).isdigit():
                dboid = int(dbspec)
            elif dbspec:
                match = [d for d in dbs if d["name"] == dbspec]
                if not match:
                    raise C.ObfError("Error: database not found: %s" % dbspec)
                dboid = match[0]["oid"]
            if not dboid and dbs:
                dboid = dbs[0]["oid"]
            cat = Catalog(pgdata, dboid)
            cat.bootstrap()
            tab = _pg_match_table(cat, table)
            if tab is None:
                raise C.ObfError("Error: table not found: %s" % table)
            # dropped+recreated tables leave several same-name generations
            # in the mirror - prefer one whose heap file is really there
            if tab.file(pgdata, dboid) is None:
                from cli.handlers import _pg_pick_live
                live = _pg_pick_live(
                    cat, table,
                    lambda rfn: os.path.exists(
                        os.path.join(pgdata, "base", str(dboid), str(rfn))))
                if live is not None:
                    tab = live
            columns = tab.columns
        if not columns:
            raise C.ObfError("Error: need COLS= or pgdata+table")
        path = get("file", "")
        if not path and tab is not None and pgdata:
            path = tab.file(pgdata, dboid) or ""
        if not path or not os.path.exists(path):
            raise C.ObfError("Error: heap file not found: %s" % path)
        tf = toast_file(cat, pgdata, dboid, tab) if (tab is not None
                                                     and pgdata) else None
        return {"path": path, "columns": columns, "tab": tab, "cat": cat,
                "pgdata": pgdata, "dboid": dboid, "toast": tf,
                "deleted": deleted, "notes": notes}

    def handle_pg_recover(self, form) -> Dict[str, Any]:
        from pgrec.recover import decode_file
        ctx = self._pg_recover_ctx(lambda k, d="": self._one(form, k, d))
        path = ctx["path"]
        columns = ctx["columns"]
        tab = ctx["tab"]
        cat = ctx["cat"]
        pgdata = ctx["pgdata"]
        dboid = ctx["dboid"]
        tf = ctx["toast"]
        deleted = ctx["deleted"]
        notes = ctx["notes"]
        table = self._one(form, "table")
        stream = self._one(form, "STREAM")
        if stream:
            # large-table path: rows stream to a server-side file, the
            # browser only gets the summary (flat memory both sides)
            from pgrec.recover import stream_export
            sfmt = {"csv": "csv", ".csv": "csv", ".sql": "sql",
                    ".jsonl": "jsonl", ".ndjson": "jsonl"}.get(
                os.path.splitext(stream)[1].lower(), "csv")
            qname = tab.qname if tab else "recovered_table"
            res = stream_export(path, columns, stream, fmt=sfmt,
                                include_deleted=deleted, toast_path=tf,
                                table_qname=qname)
            if "error" in res:
                raise C.ObfError("Error: %s" % res["error"])
            return {"streamed": True, "file": stream, "written": res["written"],
                    "pages": res["pages"], "live": res["live"],
                    "deleted": res["dead"], "residual": res["residual"],
                    "table": table, "format": sfmt, "notes": notes}
        res = decode_file(path, columns, include_deleted=deleted, toast_path=tf)
        names = [c.name for c in columns]
        res["rows"] = [dict(zip(names, r["values"]),
                            **{"_page": r["page"], "_state": r["state"]})
                       for r in res["rows"]]
        res["notes"] = notes
        return res

    def handle_pg_wal(self, form) -> Dict[str, Any]:
        from pgrec.wal import WalReader, extract_rows
        from cli.handlers import _pg_columns_from_spec
        path = self._one(form, "file")
        notes: List[str] = []
        if self._one(form, "remote", ""):
            # remote WAL: pull the named segment (or latest) over SSH
            from recovery import remote as R
            from cli.handlers import _parse_ssh_target
            try:
                t, rpath = _parse_ssh_target(self._one(form, "remote"))
            except C.ArgError as e:
                raise C.ObfError(str(e))
            key = self._one(form, "SSHKEY", "")
            if key and os.path.exists(key):
                t.key = key
            wdir, notes = R.stage_remote_wal(
                t, rpath,
                segments=[os.path.basename(path)] if path else None,
                max_bytes=int(self._one(form, "MAXMB", "0") or 0) << 20)
            if path:
                local = os.path.join(wdir, os.path.basename(path))
                if not os.path.exists(local):
                    cands = sorted(f for f in os.listdir(wdir)
                                   if len(f) == 24 and f[0] in "0123456789ABCDEF")
                    if cands:
                        local = os.path.join(wdir, cands[-1])
                path = local
        r = WalReader(path)
        stats = r.parse()
        out: Dict[str, Any] = {"stats": stats, "warnings": r.warnings[:5],
                               "notes": notes}
        spec = self._one(form, "cols")
        if spec:
            columns = _pg_columns_from_spec(spec)
            rows = []
            for rec in r.records:
                if rec.rmid in (5, 10):
                    rows += extract_rows(rec, columns)
            names = [c.name for c in columns]
            out["rows"] = [dict(zip(names, x["values"]),
                                **{"_op": x["op"], "_xid": x["xid"]})
                           for x in rows if x["values"]]
        return out

    def handle_pg_carve(self, form) -> Dict[str, Any]:
        from pgrec.carve import carve
        from cli.handlers import _pg_columns_from_spec
        path = self._one(form, "file")
        out = self._one(form, "out", "/tmp/pgcarved.csv")
        cols = _pg_columns_from_spec(self._one(form, "cols"))
        try:
            align = int(self._one(form, "align", "512") or 512)
        except ValueError:
            raise C.ArgError("Error: invalid align value")
        if not cols:
            # CLI parity: omitting COLS is the raw tuple evidence mode
            from core import dual as D
            return D.invoke("pg.pgcarve",
                            {"FILE": path, "OUT": out, "ALIGN": str(align)})
        return carve(path, cols, out, align=align)

    # ------------------------------------------- dameng / kingbase (pgrec+)
    def handle_dm_scan(self, form) -> Dict[str, Any]:
        from dmrec.carve import probe_page_size
        from dmrec.pages import PAGE_KIND_NAMES, parse_page
        path = self._one(form, "file")
        with open(path, "rb") as fh:
            data = fh.read()
        ps = probe_page_size(data)
        if ps is None:
            raise C.ObfError("Error: not a DM data file: %s" % path)
        kinds: Dict[str, int] = {}
        total_rows = deleted = 0
        protected = ps in (16384, 32768)
        for i in range(len(data) // ps):
            p = parse_page(data, i * ps, ps, protected)
            if p is None:
                continue
            name = PAGE_KIND_NAMES.get(p.page_kind, "0x%x" % p.page_kind)
            kinds[name] = kinds.get(name, 0) + 1
            total_rows += len(p.rows)
            deleted += sum(1 for r in p.rows if r["deleted"])
        return {"path": path, "page_size": ps, "pages": len(data) // ps,
                "kinds": kinds, "rows": total_rows, "deleted": deleted}

    def handle_dm_tables(self, form) -> Dict[str, Any]:
        """Offline DM dictionary browse from the SYSTEM tablespace file."""
        from dmrec.dict import load_dictionary
        path = self._one(form, "file")
        try:
            dic = load_dictionary(path)
        except ValueError as e:
            raise C.ObfError("Error: %s" % e)
        j = dic.to_json()
        j["tables"] = j["tables"][:500]
        return j

    def handle_dm_recover(self, form) -> Dict[str, Any]:
        from dmrec.carve import scan_file, write_csv, write_sql
        from cli.handlers import _dm_cols
        path = self._one(form, "file")
        # AUTO=1 / DICT= route through the CLI handler; LAYOUT= / CHARSET=
        # are honoured by BOTH branches.  The direct scan used to call
        # scan_file(path, cols) with its own defaults (dmdul + no charset),
        # which disagreed with the CLI defaults (real + gbk).
        bridge_keys = ("AUTO", "DICT")
        if any(self._one(form, k, "") for k in bridge_keys):
            from core import dual as D
            params = {"FILE": path}
            for k in DM_FORWARD_KEYS:
                v = self._one(form, k, "")
                if v:
                    params[k] = v
            if self._one(form, "dict_file", ""):
                params["DICT"] = self._one(form, "dict_file")
            return D.invoke("dm.dmrecover", params)
        table = self._one(form, "table")
        cols = _dm_cols(self._one(form, "cols"))
        dict_file = self._one(form, "dict_file")
        if not cols and dict_file and table:
            # offline dictionary join: SYSTEM.DBF gives the column layout
            from dmrec.dict import load_dictionary, spec_columns
            try:
                dic = load_dictionary(dict_file)
            except ValueError as e:
                raise C.ObfError("Error: %s" % e)
            rec = dic.find_table(table)
            if rec is None:
                raise C.ObfError("Error: table not found in dictionary: %s"
                                 % table)
            cols = spec_columns(rec)
        if not cols:
            raise C.ObfError("Error: need COLS= or 字典(SYSTEM.DBF)+表名")
        try:
            res = scan_file(path, cols,
                            layout=self._one(form, "LAYOUT", "") or "real",
                            charset=self._one(form, "CHARSET", "") or "gbk")
        except ValueError as e:
            raise C.ObfError("Error: %s" % e)
        from core.recovery_store import new_run_dir
        run = new_run_dir("dm", "dm", self._one(form, "table") or "tbl",
                          "recover")
        out = os.path.join(run, "rows")
        if self._one(form, "format", "csv") == "sql":
            p = write_sql(out + ".sql", self._one(form, "table")
                          or "recovered_table", cols, res["rows"])
        else:
            p = write_csv(out + ".csv", cols, res["rows"])
        res["written"] = p
        names = [c["name"] for c in cols]
        res["preview"] = [dict(zip(names, r["values"]),
                               **{"_deleted": r["deleted"]})
                          for r in res["rows"][:20]]
        res["rows"] = len(res["rows"])
        return res

    def handle_kb_diagnose(self, form) -> Dict[str, Any]:
        from pgrec.kingbase import diagnose
        res = diagnose(self._one(form, "pgdata"))
        if not res["exists"]:
            raise C.ObfError("Error: not a directory: %s" % res["pgdata"])
        return res

    # ---------------------------------------------------------------- audit
    def handle_audit(self, form) -> Dict[str, Any]:
        from core.audit import tail
        try:
            n = int(self._one(form, "LIMIT", "100"))
        except ValueError:
            n = 100
        action = self._one(form, "ACTION")
        okv = self._one(form, "OK")
        ok = None if okv == "" else (okv in ("1", "true", "yes"))
        return {"entries": tail(min(max(n, 1), 500), action=action, ok=ok)}

    # ------------------------------------- online recovery (managed instances)
    def _instance(self, form) -> Dict[str, Any]:
        from web.auth import REGISTRY
        from web.auth import InstanceRegistry as IR
        inst_id = self._one(form, "id")
        for i in REGISTRY._load():
            if i.get("id") == inst_id:
                return i
        raise C.ObfError("Error: instance not found")

    def handle_online_mysql_logs(self, form) -> Dict[str, Any]:
        """List binlog files of a managed MySQL instance."""
        inst = self._instance(form)
        base = self._one(form, "binlogdir") or inst.get("binlogdir") \
            or inst.get("datadir") or ""
        if not base or not os.path.isdir(base):
            raise C.ObfError("Error: binlog 目录无效: %s "
                             "（登记实例时填写 datadir/binlogdir）" % base)
        logs = sorted(f for f in os.listdir(base)
                      if f.startswith("mysql-bin.0")
                      and f[-1].isdigit())
        return {"binlogdir": base, "logs": logs}

    def _managed_log(self, inst, log):
        base = inst.get("binlogdir") or inst.get("datadir")
        if (not base or not log or "/" in log or chr(92) in log or ":" in log
                or os.path.basename(log) != log):
            raise C.ObfError("请选择登记目录中的 binlog 文件")
        path = os.path.join(base, log)
        if os.path.islink(path) or not os.path.isfile(path):
            raise C.ObfError("binlog 文件不存在或为链接")
        return path

    def handle_online_mysql_flash(self, form) -> Dict[str, Any]:
        """Generate flashback SQL for a managed instance's binlog."""
        import re
        from mysqlrec.binlog import BinlogReader
        from mysqlrec.flashback import stats
        from mysqlrec.binlog_transactions import build_committed_undo
        from mysqlrec.gtid_export import digest
        inst = self._instance(form)
        log = self._one(form, "log")
        path = self._managed_log(inst, log)
        override = self._one(form, "binlogdir")
        if override and not os.path.samefile(override, os.path.dirname(path)):
            raise C.ObfError("请在实例登记中修改 binlog 目录")
        before = os.stat(path)
        table = self._one(form, "table")
        schema = self._one(form, "schema")
        reader = BinlogReader(path,
                              charset=self._one(form, "charset", "") or "utf-8")
        reader.open()
        try:
            # Keep transaction markers and decoder errors, as in myflash.
            events = list(reader.events())
            if reader.framing_error:
                raise C.ObfError("Binlog 事件不完整，未生成闪回 SQL")
        finally:
            reader.close()
        report = build_committed_undo(events, table=table, schema=schema)
        if not report["executable_transactions"]:
            raise C.ObfError("没有可安全回放的已提交事务，请检查表范围、列元数据和完整行镜像")
        gtids = [] if table or schema else [
            tx["token"] for tx in report["executable_transactions"]
            if re.fullmatch(r"[0-9a-fA-F]{32}:[1-9][0-9]*", tx["token"])]
        fingerprint = digest(path) if gtids else ""
        after = os.stat(path)
        if (not os.path.samestat(before, after) or before.st_size != after.st_size
                or before.st_mtime_ns != after.st_mtime_ns):
            raise C.ObfError("binlog 正在变化，请使用静态副本")
        st = stats(events, table, schema)
        stmts = report["sql"]
        dml_count = sum(line.startswith(("INSERT ", "DELETE ", "UPDATE ")) for line in stmts)
        from core.recovery_store import new_run_dir, write_text
        run = new_run_dir("mysql", schema or "db", table or "all",
                          "flashback_" + log)
        out = write_text(os.path.join(run, "flashback.sql"),
                         "\n".join(stmts) + "\n")
        with open(os.path.join(run, "report.txt"), "w", encoding="utf-8") as fh:
            fh.write("binlog: %s\ntable: %s\nobserved row events (including rejected):\ninsert: %d\nupdate: %d\n"
                     "delete: %d\nexecutable DML: %d\n"
                     % (log, table or "*", st["insert"], st["update"],
                        st["delete"], dml_count))
            fh.write("transaction summary: %s\n" % report["summary"])
            for item in report["rejected_transactions"]:
                fh.write("excluded: %s\n" % item["reason"])
        return {"summary": report["summary"], "gtids": gtids,
                "binlog_sha256": fingerprint,
                "rejected_transactions": report["rejected_transactions"],
                "stream_warnings": report["stream_warnings"],
                "isolated_target_required": True,
                "stats": st, "out": out, "run_dir": run, "sql": stmts[:50],
                "total": dml_count}

    def handle_online_mysql_apply(self, form) -> Dict[str, Any]:
        """Reconstruct a complete transaction on a registered isolated copy."""
        import uuid
        from core.recovery_store import new_run_dir
        from mysqlrec.binlog import BinlogError
        from mysqlrec.gtid_export import export_snapshot
        from mysqlrec.gtid_stage import Conflict

        if "sql_file" in form or "limit" in form:
            raise C.ObfError("已停用按条写库，请重新预览并选择完整 GTID")
        source = self._instance(form)
        target = self._instance({"id": [self._one(form, "target_id")]})
        if (source["engine"] != "mysql" or target["engine"] != "mysql"
                or source["id"] == target["id"]
                or (source["host"].lower() == target["host"].lower()
                    and int(source["port"]) == int(target["port"]))):
            raise C.ObfError("请选择不同地址的 MySQL 隔离副本")
        if not all(target.get(k) for k in ("host", "user", "service")):
            raise C.ObfError("请登记隔离副本主机、用户和默认库")
        path = self._managed_log(source, self._one(form, "log"))
        gtid = self._one(form, "gtid")
        expected = self._one(form, "binlog_sha256")
        if not gtid or len(expected) != 64:
            raise C.ObfError("请先预览并选择 GTID")

        def connect():
            try:
                import pymysql
            except ImportError:
                raise C.ObfError("隔离重建需要安装 PyMySQL")
            return pymysql.connect(host=target["host"], port=int(target["port"]),
                                   user=target["user"], password=target.get("password", ""),
                                   database=target["service"], charset="utf8mb4",
                                   cursorclass=pymysql.cursors.SSCursor,
                                   connect_timeout=10, autocommit=False)

        run = new_run_dir("mysql", suffix="gtid_" + uuid.uuid4().hex)
        try:
            return export_snapshot(path, expected, gtid, connect, run)
        except (Conflict, BinlogError) as exc:
            raise C.ObfError(str(exc)) from exc
        except C.ObfError:
            raise
        except Exception:
            raise C.ObfError("隔离重建失败，请检查副本连接、权限和输出空间") from None

    def handle_online_mysql_ibds(self, form) -> Dict[str, Any]:
        """List .ibd files of a database in a managed instance's datadir."""
        inst = self._instance(form)
        db = self._one(form, "db")
        base = self._one(form, "datadir") or inst.get("datadir") or ""
        if not base or not os.path.isdir(base):
            raise C.ObfError("Error: datadir 无效: %s "
                             "（登记实例时填写 datadir）" % base)
        dbdir = os.path.join(base, db) if db else base
        if not os.path.isdir(dbdir):
            raise C.ObfError("Error: 数据库目录不存在: %s" % dbdir)
        ibds = sorted(f[:-4] for f in os.listdir(dbdir) if f.endswith(".ibd"))
        return {"dbdir": dbdir, "ibds": ibds}

    def handle_online_mysql_recover(self, form) -> Dict[str, Any]:
        """Offline-recover one .ibd of a managed instance."""
        from mysqlrec.recover import MysqlRecovery
        inst = self._instance(form)
        db = self._one(form, "db")
        table = self._one(form, "table")
        base = self._one(form, "datadir") or inst.get("datadir") or ""
        path = os.path.join(base, db, table + ".ibd") if (base and db) else ""
        if not path or not os.path.exists(path):
            raise C.ObfError("Error: .ibd 不存在: %s" % path)
        from core.recovery_store import new_run_dir
        run = new_run_dir("mysql", db or "db", table or "tbl", "ibd_recover")
        out = os.path.join(run, "recovered.sql")
        rec = MysqlRecovery(path, page_size=16384)
        res = rec.recover(out, db_name=db, table_name=table,
                          cols_spec=self._one(form, "cols"),
                          recover_deleted=self._one(form, "deleted", "1")
                          in ("1", "yes", "true"))
        preview = []
        try:
            with open(res.get("out") or out, encoding="utf-8") as fh:
                preview = [l.rstrip("\n") for l in fh.readlines()[:20]]
        except OSError:
            pass
        res["preview"] = preview
        res["file"] = path
        res["run_dir"] = run
        return res

    # ------------------------------- online recovery (Oracle managed instances)
    def handle_online_oracle_files(self, form) -> Dict[str, Any]:
        """List Oracle data files (*.dbf) under a managed instance's oradata."""
        inst = self._instance(form)
        base = self._one(form, "oradata") or inst.get("oradata") \
            or inst.get("datadir") or ""
        if not base or not os.path.isdir(base):
            raise C.ObfError("Error: oradata 无效: %s "
                             "（登记实例时填写 oradata）" % base)
        files: List[Dict[str, Any]] = []
        for root, _dirs, names in os.walk(base):
            for f in names:
                # ".dbf" anywhere in the name also catches backup copies
                # (recovertest01.dbf.copy) and DM-style SYSTEM.DBF artifacts
                if ".dbf" in f.lower() or f.lower().endswith(".ora"):
                    p = os.path.join(root, f)
                    try:
                        sz = os.path.getsize(p)
                    except OSError:
                        sz = 0
                    files.append({"path": p, "size": sz,
                                  "rel": os.path.relpath(p, base)})
        files.sort(key=lambda x: x["rel"])
        return {"oradata": base, "files": files}

    def handle_online_oracle_unload(self, form) -> Dict[str, Any]:
        """Full-file row unload of one Oracle data file (rows incl. deleted)."""
        from core.blockio import BlockIO
        from recovery.unloader import Unloader
        inst = self._instance(form)
        path = self._one(form, "file")
        if not path or not os.path.exists(path):
            raise C.ObfError("Error: data file not found: %s" % path)
        include_deleted = self._one(form, "deleted", "1") in ("1", "yes",
                                                              "true")
        fmt = self._one(form, "format", "csv")
        from core.recovery_store import new_run_dir
        run = new_run_dir("oracle", inst.get("service") or "orcl",
                          os.path.basename(path), "unload")
        out = os.path.join(run, "rows." + fmt)
        io = BlockIO(path)
        io.open()
        try:
            u = Unloader(io)
            res = u.unload_blocks(2, 0, output=out, fmt=fmt,
                                  include_deleted=include_deleted)
        finally:
            io.close()
        res["run_dir"] = run
        preview = []
        try:
            with open(res.get("output") or out, encoding="utf-8") as fh:
                preview = [l.rstrip("\n") for l in fh.readlines()[:20]]
        except OSError:
            pass
        res["preview"] = preview
        res["file"] = path
        return res

    # ------------------------------------------------------------- licensing
    def handle_capabilities(self, form) -> Dict[str, Any]:
        """Standardized capability matrix for the portal."""
        from core.capabilities import capability_matrix
        return {"ok": True, "data": capability_matrix()}

    def handle_recovery_plan(self, form) -> Dict[str, Any]:
        """Return a read-only incident recovery plan from explicit evidence."""
        from recovery.scenario_planner import EVIDENCE_KEYS, plan_recovery

        engine = self._one(form, "engine")
        scenario = self._one(form, "scenario")
        evidence = {}
        for raw_key, raw_value in (form or {}).items():
            key = str(raw_key).strip().lower()
            if key in ("engine", "scenario"):
                continue
            value = raw_value[0] if isinstance(raw_value, (list, tuple)) and raw_value else raw_value
            if type(value) is bool:
                evidence[key] = value
                continue
            normalized = str(value).strip().lower()
            if normalized not in ("true", "false"):
                raise C.ArgError("Error: %s must be true or false" % key)
            evidence[key] = normalized == "true"
        try:
            return plan_recovery(engine, scenario, evidence)
        except (TypeError, ValueError) as exc:
            raise C.ArgError("Error: %s" % exc)

    def handle_recovery_probe(self, form) -> Dict[str, Any]:
        """Discover local evidence artifacts; no DB connection or writes."""
        from recovery.evidence_probe import probe_evidence

        engine = self._one(form, "engine")
        root = self._one(form, "root")
        try:
            return probe_evidence(engine, root)
        except (OSError, TypeError, ValueError, RuntimeError) as exc:
            raise C.ArgError("Error: %s" % exc)

    def handle_license_activate(self, form) -> Dict[str, Any]:
        from licensing.guard import activate
        from licensing.license import LicenseError
        key = self._one(form, "key")
        try:
            return activate(key)
        except LicenseError as e:
            raise C.ObfError("Error: %s" % e)

    def handle_license_deactivate(self, form) -> Dict[str, Any]:
        from licensing.guard import deactivate
        deactivate()
        return {"deactivated": True}

    # -------------------------------------------------- online instance mgmt
    def handle_instances(self, form) -> Dict[str, Any]:
        return {"instances": INSTANCES.list()}

    def handle_instances_add(self, form) -> Dict[str, Any]:
        name = self._one(form, "name")
        engine = self._one(form, "engine", "mysql")
        host = self._one(form, "host").strip()
        service = self._one(form, "service")
        user = self._one(form, "user")
        password = self._one(form, "password")
        if not host:
            raise C.ObfError("Error: host is required")
        try:
            port = int(self._one(form, "port", "0"))
        except ValueError:
            raise C.ObfError("Error: invalid port")
        if port <= 0 or port > 65535:
            raise C.ObfError("Error: port out of range")
        if not name:
            name = "%s@%s:%d" % (engine, host, port)
        inst = INSTANCES.add(name, engine, host, port, service, user, password,
                             datadir=self._one(form, "datadir"),
                             binlogdir=self._one(form, "binlogdir"),
                             oradata=self._one(form, "oradata"))
        LOG.info("instance registered: %s %s@%s:%d", inst["engine"],
                 inst["name"], host, port)
        return {"instance": inst, "instances": INSTANCES.list()}

    def handle_instances_del(self, form) -> Dict[str, Any]:
        if not INSTANCES.remove(self._one(form, "id")):
            raise C.ObfError("Error: instance not found")
        return {"instances": INSTANCES.list()}

    def handle_instances_test(self, form) -> Dict[str, Any]:
        return INSTANCES.test(self._one(form, "id"))

    def handle_job_submit(self, form) -> Dict[str, Any]:
        """Start a long-running task in the background; poll /api/job/status."""
        task = self._one(form, "task")
        params = {k: (v[0] if isinstance(v, list) and v else "")
                  for k, v in form.items() if k != "task"}
        func = self._task_factory(task, params)
        if func is None:
            raise C.ArgError("Error: unknown task: %s" % task)
        job = JOBS.submit(task, params, func)
        JOBS.prune()
        return {"id": job.id, "status": job.status}

    def handle_job_status(self, form) -> Dict[str, Any]:
        job = JOBS.get(self._one(form, "id"))
        if job is None:
            raise C.ArgError("Error: unknown job id")
        return job.to_dict()

    def handle_job_list(self, form) -> Dict[str, Any]:
        return {"jobs": [j.to_dict(with_log=False)
                         for j in JOBS.list(int(self._one(form, "limit", "30")))]}

    def handle_job_cancel(self, form) -> Dict[str, Any]:
        ok = JOBS.cancel(self._one(form, "id"))
        if not ok:
            raise C.ArgError("Error: unknown job id")
        return {"id": self._one(form, "id"), "cancelled": True}

    # ------------------------------------------------------- task factories
    def _task_factory(self, task: str, params: Dict[str, Any]):
        """Return callable(job) for `task`, or None when unknown."""
        pfile = params.get("file", "")
        pout = params.get("OUT", "")

        if task == "disk.recover":
            def run(job):
                from disk_recovery.workflow import execute
                from web.jobs import StopRequested
                job.resumable = False
                job.checkpoint_path = ""
                result = execute("recover", params,
                                 progress=lambda value, message: job.set_progress(value, message),
                                 cancelled=job.should_stop)
                with job._lock:
                    job.result = result
                job.note("recovery report: %s" % result.get("report_path", ""))
                if result["status"] == "cancelled":
                    raise StopRequested()
                if result["status"] in ("error", "partial"):
                    raise RuntimeError(result.get("error") or "partial recovery; inspect result/report")
                return result
            return run

        if task == "linux.carve":
            def run(job):
                from linux_recovery.carve import carve_source
                out = pout or tempfile.mkdtemp(prefix="web_carve_")
                types = [t for t in params.get("TYPES", "").replace(" ", "")
                         .split(",") if t] or None
                job.set_progress(-1.0, "carving %s" % pfile)
                job.note("carve %s -> %s" % (pfile, out))
                res = carve_source(
                    pfile, out, types=types,
                    min_confidence=float(params.get("MINCONF", "0") or 0),
                    include_used=params.get("ALL", "0") in ("1", "yes", "true"))
                job.note("carved %d file(s)" % len(res))
                return {"outdir": out, "count": len(res), "results": res}
            return run

        if task == "linux.scan":
            def run(job):
                from linux_recovery.ext4_undelete import Ext4Undelete
                out = pout or tempfile.mkdtemp(prefix="web_scan_")
                job.set_progress(-1.0, "scanning inodes")
                job.note("inode scan %s -> %s" % (pfile, out))
                with Ext4Undelete(pfile) as u:
                    res = u.scan(out)
                    job.note("inode pass: %d" % len(res))
                    res += u.scan_journal(out)
                    job.note("journal pass: %d total" % len(res))
                return {"outdir": out, "count": len(res), "results": res}
            return run

        if task == "linux.image":
            def run(job):
                from linux_recovery.safety import dd_image
                job.set_progress(-1.0, "imaging %s" % pfile)
                job.note("image %s -> %s" % (pfile, pout))
                n = dd_image(pfile, pout, block_size=params.get("BS", "4M"))
                job.note("imaged %d bytes" % n)
                return {"source": pfile, "image": pout, "bytes": n}
            return run

        if task == "scandev":
            def run(job):
                paths = [x for x in params.get("paths", "")
                         .replace(",", " ").split() if x]
                endian = ">" if params.get("ENDIAN", "BIG").upper().startswith("B") else "<"
                scanner = BlockScanner(
                    endian=endian,
                    blksize=int(params.get("BLKSIZE", "8192")),
                    maxblk=int(params.get("MAXBLK", "0")),
                    minblks=int(params.get("MINBLKS", "0")),
                    ausize=int(params.get("AUSIZE", "0")), tail=True)
                job.set_progress(-1.0, "scanning devices")
                job.note("scandev %s" % " ".join(paths))
                st = scanner.scan(paths, output=params.get("OUTPUT", "scan.json"))
                job.note("classified=%d" % st.get("classified", 0))
                return st
            return run

        if task == "recoverdev":
            def run(job):
                id_text = params.get("ID", "")
                rec = RecoverDev(
                    params.get("scan_json", ""),
                    id=int(id_text) if id_text else None,
                    dbname=params.get("DBNAME", ""),
                    output=params.get("OUTPUT", ""),
                    skip_encrypted=params.get("SKIPENCRYPTED", "") in
                    ("1", "yes", "true"),
                    entropy_limit=float(params.get("ENTROPY", "7.8")))
                job.set_progress(-1.0, "rebuilding datafile")
                job.note("recoverdev %s" % params.get("scan_json", ""))
                return rec.rebuild()
            return run

        if task == "repair.scanall":
            def run(job):
                io_ = self._open(pfile, force=bool(params.get("force")))
                try:
                    eng = RepairEngine(io_, interactive=False)
                    job.set_progress(-1.0, "checking every block")
                    job.note("dbv %s" % pfile)
                    return {"stats": eng.scan_all()}
                finally:
                    io_.close()
            return run

        if task == "unload":
            def run(job):
                io_ = self._open(pfile)
                try:
                    u = Unloader(io_)
                    start = int(params.get("start", "2"))
                    end = int(params.get("end", "0") or 0)
                    inc = params.get("deleted", "") in ("1", "yes", "true")
                    job.set_progress(-1.0, "unloading rows")
                    job.note("unload %d..%d" % (start, end))
                    return u.unload_blocks(
                        start, end, output=params.get("OUTPUT", ""),
                        fmt=params.get("FORMAT", "csv"), include_deleted=inc)
                finally:
                    io_.close()
            return run

        if task == "oracle.unload":
            # pgder-style "挖掘数据": NAME=/OBJ=/SYSTEM=/SCN= via cmd_unload_table
            def run(job):
                from cli.handlers import cmd_unload_table
                keys = ("SYSTEM", "SCN", "NAME", "OBJ", "LIMIT", "FORMAT",
                        "OUTPUT", "DELETED", "TYPES")
                kwlist = ["%s=%s" % (k, str(params.get(k)).strip())
                          for k in keys if str(params.get(k, "") or "").strip()]
                label = str(params.get("NAME") or params.get("OBJ") or pfile)
                job.set_progress(-1.0, "unloading %s" % label)
                job.note("oracle.unload %s %s" % (pfile, " ".join(kwlist)))
                ns = SimpleNamespace(file=pfile, kwargs=kwlist, force=False,
                                     mode="", debug=False)
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    code = cmd_unload_table(ns)
                return {"code": code, "output": buf.getvalue()}
            return run

        if task == "pg.stream":
            # large-table stream export as a cancellable background job
            def run(job):
                from pgrec.recover import stream_export, BLOCKSZ
                get = lambda k, d="": str(params.get(k, d) or d)
                ctx = self._pg_recover_ctx(get)
                stream = get("STREAM", "") or get("OUTPUT", "")
                if not stream:
                    raise C.ObfError("Error: need STREAM=<output file>")
                sfmt = {"csv": "csv", ".csv": "csv", ".sql": "sql",
                        ".jsonl": "jsonl", ".ndjson": "jsonl"}.get(
                    os.path.splitext(stream)[1].lower(), "csv")
                total, seg, si = 0, ctx["path"], 0
                while si < 10000:
                    p = seg if not si else "%s.%d" % (seg, si)
                    try:
                        total += os.path.getsize(p) // BLOCKSZ
                    except OSError:
                        break
                    si += 1

                def _prog(pages, rows):
                    if total:
                        job.set_progress(min(1.0, pages / total),
                                         "pages=%d rows=%d" % (pages, rows))
                    else:
                        job.note("pages=%d rows=%d" % (pages, rows))

                job.set_progress(0.0 if total else -1.0,
                                 "streaming %s" % ctx["path"])
                job.note("stream export %s -> %s" % (ctx["path"], stream))
                res = stream_export(
                    ctx["path"], ctx["columns"], stream, fmt=sfmt,
                    include_deleted=ctx["deleted"], toast_path=ctx["toast"],
                    table_qname=(ctx["tab"].qname if ctx["tab"]
                                 else "recovered_table"),
                    progress=_prog, stop=job.should_stop)
                if "error" in res:
                    raise C.ObfError("Error: %s" % res["error"])
                if res.get("interrupted"):
                    job.note("stopped by user after %d page(s); %d row(s) "
                             "already written to %s"
                             % (res["pages"], res["written"], stream))
                    from web.jobs import StopRequested
                    raise StopRequested()
                return {"streamed": True, "file": stream,
                        "written": res["written"], "pages": res["pages"],
                        "live": res["live"], "deleted": res["dead"],
                        "residual": res["residual"],
                        "interrupted": bool(res.get("interrupted")),
                        "format": sfmt}
            return run

        if task == "extent.scan":
            def run(job):
                from recovery.extent import ExtentScanner
                io_ = self._open(pfile)
                try:
                    esc = ExtentScanner(io_)
                    job.set_progress(-1.0, "scanning segment headers")
                    job.note("extent scan %s" % pfile)
                    return esc.scan(output=params.get("OUTPUT", ""))
                finally:
                    io_.close()
            return run

        if task == "dict.scan":
            def run(job):
                io_ = self._open(pfile)
                try:
                    u = Unloader(io_)
                    job.set_progress(-1.0, "scanning dictionary")
                    job.note("dict scan %s" % pfile)
                    return u.dict_scan(output=params.get("OUTPUT", ""))
                finally:
                    io_.close()
            return run

        if task == "asm.scan":
            def run(job):
                from recovery.asm import AsmScanner
                scanner = AsmScanner(maxau=int(params.get("MAXAU", "0") or 0))
                job.set_progress(-1.0, "classifying allocation units")
                job.note("asm scan %s" % pfile)
                return scanner.scan(pfile, output=params.get("OUTPUT", ""))
            return run

        if task == "mysql.recover":
            def run(job):
                from cli import handlers as H
                keys = ("DB", "TABLE", "COLS", "PK", "OUT", "FORMAT",
                        "RECOVER_DELETED", "RECOVER_CORRUPT", "BLOB",
                        "INDEX_ID", "PAGESIZE", "INCLUDE_DELETED",
                        "ROWS_PER_TXN")
                ns = SimpleNamespace(
                    file=pfile, mode=params.get("mode", "recover"),
                    kwargs=self._kwlist({k: [v] for k, v in params.items()}, keys),
                    force=False, debug=False)
                job.set_progress(-1.0, "salvaging innodb pages")
                job.note("mysql-recover %s %s" % (params.get("mode",
                                                             "recover"), pfile))
                return self._run_cli(H.cmd_myrecover, ns)
            return run

        if task in ("mysql.scan", "mysql.carve", "mysql.check", "mysql.flash",
                    "mysql.binlog"):
            def run(job):
                from cli import handlers as H
                name = task.split(".", 1)[1]
                groups = {
                    "scan": ("COLS", "PK", "INDEX", "ALL", "PAGESIZE", "OUT"),
                    "carve": ("COLS", "PK", "INDEX", "ALL", "PAGESIZE", "STEP",
                              "OUT"),
                    "check": ("PAGESIZE", "OUT", "VERBOSE"),
                    "flash": ("TABLE", "SCHEMA", "COLS", "PK", "OUT", "LIMIT"),
                    "binlog": ("TYPE", "TABLE", "SCHEMA", "LIMIT", "POS",
                               "END", "ROWS", "OUT"),
                }[name]
                ns = SimpleNamespace(
                    file=pfile,
                    kwargs=self._kwlist({k: [v] for k, v in params.items()},
                                        groups),
                    force=False, mode="", debug=False)
                job.set_progress(-1.0, "running %s" % name)
                job.note("%s %s" % (name, pfile))
                return self._run_cli(getattr(H, "cmd_my" + name), ns)
            return run

        return None
