"""dmrec.rlog: DM8 online redo log (rfil) analysis and tail repair.

Reverse-engineered on a live DM8 (03134284368-20250430-272000-20149 Pack1)
during the 2026-10-25 PROD incident, where a crash left the rlog header
claiming three more packages than physically present::

    redo pwr log collect failed, code=-723
    main rfil[...redo01.log]'s grp collect 0 valid pwr record,
    discard 35 invalid pwr record

File layout (verified bytes, little-endian unless noted)::

    4096-byte header page, then log packages aligned to 4096-byte slots.

Header fields (byte offset, size) - all verified against dmmdf output::

    +0   10  sig + version      "DMRLOG" + "7007"
    +10  4   chksum              u32, closed algorithm (DM recompute only)
    +14  2   sta
    +18  4   n_magic
    +22  4   db_magic
    +26  8   clsn                checkpoint LSN
    +34  4   clsn_fil
    +36  4   clsn_off (u32, low word; verified 0x0B810000 = 193052672)
    +44  8   len                 file length
    +52  8   free                write offset (end of written area)
    +103 8   next_seq            next package seqno (u48 range)
    +111 8   g_next_seq          global next seqno (MPP/EP twin)
    +149 8   apply_info_lsn
    +619 8   c_seqno             EP0 current seqno (last written)
    +627 8   c_lsn               EP0 current LSN
    +635 8   c_seqno             EP1 copy
    +643 8   c_lsn               EP1 copy

Package layout (one per 4096-byte slot)::

    +0   4   len                 package length (4096 observed)
    +4   4   (varies)
    +8   4   magic               0x13579BDF
    +12  4   db_magic            must match the header db_magic
    +22  8   next_seq            seqno after this package
    +96  8   seq                 this package's seqno
    +104 8   first LSN
    +128..   redo records, zero padding to the slot end

The incident shape: a crash between the header write and the package
flush leaves ``free``/``next_seq``/``c_seqno`` ahead of the physical
tail.  Crash recovery then fails in PWR collection (-723); patching the
header back to the physical end makes the instance start and replay the
surviving redo.  Transactions whose packages never reached the disk are
lost - that is the physical reality of a torn log tail, reported
honestly by :func:`analyze`.

The header checksum algorithm is closed; the repair recomputes it by
driving the vendor tool ``dmmdf`` through a pty (modify field 15 to its
already-correct value, answer ``y``).  Verified: dmmdf rewrites only the
touched field + checksum and leaves every other byte intact.
"""
from __future__ import annotations

import os
import pty
import select
import struct
import time
from typing import Any, Dict, List, Optional

HEADER_SIZE = 4096
SLOT_SIZE = 4096
PKG_MAGIC = 0x13579BDF
MIN_PKG_SIZE = 128

# header field offsets (see module docstring)
OFF_CHKSUM = 10
OFF_DB_MAGIC = 22
OFF_CLSN = 26
OFF_CLSN_FIL = 34
OFF_CLSN_OFF = 36
OFF_LEN = 44
OFF_FREE = 52
OFF_NEXT_SEQ = 103
OFF_G_NEXT_SEQ = 111
OFF_APPLY_LSN = 149
OFF_C_SEQNO = (619, 635)
OFF_C_LSN = (627, 643)


def parse_header(hdr: bytes) -> Dict[str, Any]:
    """Parse the calibrated fields of a 4096-byte rlog header page."""
    if len(hdr) < HEADER_SIZE or hdr[0:6] != b"DMRLOG":
        raise ValueError("not a DM rlog header (sig %r)" % hdr[:6])
    u32 = lambda o: struct.unpack_from("<I", hdr, o)[0]
    u64 = lambda o: struct.unpack_from("<Q", hdr, o)[0]
    return {
        "version": hdr[6:10].decode("ascii", "replace"),
        "chksum": u32(OFF_CHKSUM),
        "sta": struct.unpack_from("<H", hdr, 14)[0],
        "n_magic": u32(18),
        "db_magic": u32(OFF_DB_MAGIC),
        "clsn": u64(OFF_CLSN),
        "clsn_fil": u32(OFF_CLSN_FIL),
        "clsn_off": u32(OFF_CLSN_OFF),
        "len": u64(OFF_LEN),
        "free": u64(OFF_FREE),
        "next_seq": u64(OFF_NEXT_SEQ),
        "g_next_seq": u64(OFF_G_NEXT_SEQ),
        "apply_info_lsn": u64(OFF_APPLY_LSN),
        "c_seqno": u64(OFF_C_SEQNO[0]),
        "c_lsn": u64(OFF_C_LSN[0]),
    }


class Pkg:
    __slots__ = ("offset", "seq", "next_seq", "lsn_first", "lsn_last",
                 "len", "magic_ok", "db_magic_ok", "zero")

    def __init__(self, **kw):
        for k, v in kw.items():
            setattr(self, k, v)


def walk_packages(data: bytes, clsn_off: int, db_magic: int,
                  limit: Optional[int] = None) -> List[Pkg]:
    """Walk 4096-byte package slots from ``clsn_off`` while they stay valid.

    Stops at the first zero slot (normal end of log) or the first invalid
    package.  ``limit`` caps the walk (defaults to file end).
    """
    end = min(len(data), limit) if limit else len(data)
    pkgs: List[Pkg] = []
    off = clsn_off
    while off + SLOT_SIZE <= end:
        slot = data[off:off + SLOT_SIZE]
        ln, = struct.unpack_from("<I", slot, 0)
        magic, dbm = struct.unpack_from("<II", slot, 8)
        if not any(slot):
            break                                  # normal end of log
        seq = struct.unpack_from("<Q", slot, 96)[0]
        nxt = struct.unpack_from("<Q", slot, 22)[0]
        lsn_first = struct.unpack_from("<Q", slot, 104)[0]
        lsn_last = struct.unpack_from("<Q", slot, 46)[0]
        pkgs.append(Pkg(offset=off, seq=seq, next_seq=nxt,
                        lsn_first=lsn_first, lsn_last=lsn_last, len=ln,
                        magic_ok=magic == PKG_MAGIC,
                        db_magic_ok=dbm == db_magic,
                        zero=False))
        if not (magic == PKG_MAGIC and dbm == db_magic
                and MIN_PKG_SIZE <= ln <= SLOT_SIZE):
            break
        off += SLOT_SIZE
    return pkgs


def analyze(path: str) -> Dict[str, Any]:
    """Diagnose a DM rlog file: parse the header, walk the physical
    packages and report header-vs-physical consistency.

    Returns a report dict; ``repair`` is None when the header already
    matches the physical tail, otherwise it carries the fields to patch.
    """
    size = os.path.getsize(path)
    with open(path, "rb") as fh:
        hdr = fh.read(HEADER_SIZE)
        data = fh.read()
    data = hdr + data
    h = parse_header(hdr)
    pkgs = walk_packages(data, h["clsn_off"], h["db_magic"])
    report: Dict[str, Any] = {
        "file": path, "header": h, "packages": len(pkgs),
        "first_seq": pkgs[0].seq if pkgs else None,
        "last_seq": pkgs[-1].seq if pkgs else None,
        "last_lsn": pkgs[-1].lsn_last if pkgs else None,
        "diag": [], "repair": None,
    }
    if not pkgs:
        report["diag"].append("no packages after clsn_off %d"
                              % h["clsn_off"])
        return report
    if not (pkgs[-1].magic_ok and pkgs[-1].db_magic_ok):
        report["diag"].append("physical package corruption at offset %d "
                              "(magic/db_magic mismatch) - manual analysis "
                              "required, no automatic repair"
                              % pkgs[-1].offset)
        return report
    phys_end = pkgs[-1].offset + SLOT_SIZE
    phys_next = pkgs[-1].seq + 1
    issues = []
    if h["free"] != phys_end:
        issues.append("free %d != physical end %d" % (h["free"], phys_end))
    if h["next_seq"] != phys_next:
        issues.append("next_seq %d != physical %d"
                      % (h["next_seq"], phys_next))
    if h["g_next_seq"] != phys_next:
        issues.append("g_next_seq %d != physical %d"
                      % (h["g_next_seq"], phys_next))
    if h["c_seqno"] != pkgs[-1].seq:
        issues.append("c_seqno %d != last physical seq %d"
                      % (h["c_seqno"], pkgs[-1].seq))
    if h["c_lsn"] != pkgs[-1].lsn_last:
        issues.append("c_lsn %d != last physical lsn %d"
                      % (h["c_lsn"], pkgs[-1].lsn_last))
    if issues:
        lost = h["c_lsn"] - pkgs[-1].lsn_last
        lost_pkgs = h["c_seqno"] - pkgs[-1].seq
        report["diag"] = issues
        report["lost"] = {"packages": max(0, lost_pkgs),
                          "lsns": max(0, lost)}
        report["repair"] = {
            "free": phys_end,
            "next_seq": phys_next,
            "g_next_seq": phys_next,
            "c_seqno": pkgs[-1].seq,
            "c_lsn": pkgs[-1].lsn_last,
        }
    return report


def _patch_u64(fh, off: int, value: int) -> None:
    fh.seek(off)
    fh.write(struct.pack("<Q", value))


def _dmmdf_rechksum(path: str, dmmdf: str, timeout: float = 60.0) -> bool:
    """Recompute the header checksum via the vendor dmmdf tool.

    Drives a pty: choose field 15 (next_seq), re-enter its current value
    and answer ``y`` at the save prompt.  dmmdf rewrites the touched field
    plus a fresh checksum; every other byte stays untouched (verified by
    byte-diff).  Returns True when the file changed.
    """
    import hashlib
    before = hashlib.md5(open(path, "rb").read(HEADER_SIZE)).hexdigest()
    pid, fd = pty.fork()
    if pid == 0:
        os.execv(dmmdf, [dmmdf, "type=2", "file=" + path])
    out = b""

    def pump(sec: float) -> None:
        nonlocal out
        end = time.time() + sec
        while time.time() < end:
            r, _, _ = select.select([fd], [], [], 0.2)
            if fd in r:
                try:
                    d = os.read(fd, 4096)
                except OSError:
                    return
                if not d:
                    return
                out += d

    def wait(txt: str, sec: float = 10.0) -> bool:
        end = time.time() + sec
        while time.time() < end:
            if txt.encode() in out:
                return True
            pump(0.2)
        return False

    h = parse_header(open(path, "rb").read(HEADER_SIZE))
    try:
        wait("Please input the num")
        os.write(fd, b"15\n")
        wait("Input the new value")
        os.write(fd, ("%d\n" % h["next_seq"]).encode())
        time.sleep(0.5)
        wait("quit and save")
        time.sleep(0.5)
        os.write(fd, b"y\n")
        pump(3.0)
    finally:
        try:
            os.close(fd)
        except OSError:
            pass
        try:
            os.waitpid(pid, 0)
        except ChildProcessError:
            pass
    after = hashlib.md5(open(path, "rb").read(HEADER_SIZE)).hexdigest()
    return before != after


def repair(path: str, dmmdf: str = "/dm/dbms/bin/dmmdf",
           apply: bool = True) -> Dict[str, Any]:
    """Analyze and (optionally) repair an rlog whose header runs ahead of
    the physical tail.

    Steps: analyze -> patch the five field groups to the physical end ->
    recompute the checksum through dmmdf.  Run against a BACKUP of the
    file; the caller is responsible for the copy.
    """
    rep = analyze(path)
    fix = rep.get("repair")
    if not fix:
        rep["patched"] = False
        return rep
    if apply:
        with open(path, "r+b") as fh:
            _patch_u64(fh, OFF_FREE, fix["free"])
            _patch_u64(fh, OFF_NEXT_SEQ, fix["next_seq"])
            _patch_u64(fh, OFF_G_NEXT_SEQ, fix["g_next_seq"])
            for off in OFF_C_SEQNO:
                _patch_u64(fh, off, fix["c_seqno"])
            for off in OFF_C_LSN:
                _patch_u64(fh, off, fix["c_lsn"])
            fh.flush()
            os.fsync(fh.fileno())
        rep["patched"] = True
        if os.path.exists(dmmdf):
            rep["chksum_ok"] = _dmmdf_rechksum(path, dmmdf)
        else:
            rep["chksum_ok"] = False
            rep["diag"].append("dmmdf not found - checksum NOT recomputed; "
                               "the instance will refuse the header until "
                               "it is fixed")
    return rep
