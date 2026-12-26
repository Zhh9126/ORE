"""ModifyEngine: field modification, SCN commands, initfake and fitsize."""
from __future__ import annotations

import struct
from typing import Dict

from core import constants as C
from core.blockio import BlockIO
from core.header import DatafileHeader
from core.oracle import OracleBlock


class ModifyEngine:
    """Modifies block/header fields with FORCE + backup protection."""

    FIELDS = C.MODIFY_FIELDS

    def __init__(self, io: BlockIO):
        self.io = io
        # kcvfh layout follows the file: real datafiles use the byte-calibrated
        # "oracle" table, synthetic/OS-header files keep the legacy one.
        self.layout = getattr(io, "layout", "") or "legacy"
        self.table = C.kcvfh_offsets(self.layout)

    # ----------------------------------------------------------------- helper
    def _resolve(self, field: str):
        resolved = C.resolve_modify_field(field, self.layout)
        if resolved is None:
            # Some fields are byte-calibrated only for synthetic ("legacy")
            # headers.  Never guess an offset for a real Oracle file: say so
            # explicitly instead of reporting a generic "unknown field".
            other = "legacy" if self.layout == "oracle" else "oracle"
            if field.lower() in C.modify_fields(other):
                raise C.ArgError(
                    "Error: field %s is byte-calibrated only in the %s layout; "
                    "refusing an unverified write in the %s layout"
                    % (field, other, self.layout))
            known = ", ".join(sorted(C.modify_fields(self.layout)))
            raise C.ArgError("Error: unknown field: %s (available in %s layout: %s)"
                             % (field, self.layout, known))
        return resolved

    def _off(self, name: str) -> int:
        """Offset of a kcvfh field in the current layout."""
        try:
            return self.table[name][0]
        except KeyError:
            raise C.ArgError("Error: field %s is not available in the %s "
                             "kcvfh layout (not byte-calibrated)"
                             % (name, self.layout))

    def _commit(self, block_no: int, original: bytes, new_data: bytes) -> str:
        """Shared write path: FORCE check, backup ORIGINAL, write new bytes."""
        self.io.check_write_permission()
        bak = self.io.backup_block(block_no, original)
        self.io.write_block(block_no, new_data, backup=False)
        return bak

    # --------------------------------------------------------------- modify
    def modify(self, block_no: int, field: str, value) -> Dict[str, object]:
        """Modify one field of a block (kcbh or kcvfh)."""
        canon, off, size, kind = self._resolve(field)
        if canon == "dbname" and len(str(value)) > 8:
            raise C.ArgError("Error: dbname must be at most 8 characters")
        if canon == "tsname" and len(str(value)) > 30:
            raise C.ArgError("Error: tsname must be at most 30 characters")

        ob = self.io.read_block(block_no)
        original = ob.data

        if kind == "str":
            ob.set_str(off, str(value), size)
        else:
            fmt = {"u8": "B", "u16": "H", "u32": "I", "u64": "Q"}[kind]
            raw = struct.pack(self.io.endian + fmt, C.parse_int(value))
            ob.data = ob.data[:off] + raw + ob.data[off + size:]

        # block1 modifications always recompute the checksum; for kcbh-only
        # edits (e.g. seq/rdba/bas_kcbh) the caller still gets a valid block.
        ob.fix_checksum()
        bak = self._commit(block_no, original, ob.data)
        return {"block": block_no, "field": canon, "value": value,
                "backup": bak, "kind": kind}

    # ------------------------------------------------------------------- scn
    def set_scn(self, kind: str, scn: int) -> Dict[str, object]:
        """Set a file header SCN (ckpscn -> KCVCPSCN, crsscn -> kcvfhcrs,
        rlsscn -> KCVFHRLS).  SCN is split into bas/wrp automatically."""
        if kind not in C.SCN_FIELDS:
            raise C.ArgError("Error: unknown scn kind: %s" % kind)
        field = C.SCN_FIELDS[kind]
        scn_val = C.parse_int(scn)
        ob = self.io.read_block(1)
        original = ob.data
        hdr = DatafileHeader(ob)
        hdr.set_u64_field(field, scn_val)
        bak = self._commit(1, original, hdr.block.data)
        return {"kind": kind, "field": field, "scn": scn_val, "backup": bak}

    def copy_scn(self, src_io: BlockIO) -> Dict[str, object]:
        """Copy checkpoint SCN + checkpoint time from src file header to dst."""
        src_hdr = DatafileHeader(src_io.read_block(1))
        if not src_hdr.is_valid_header():
            raise C.ObfIOError("Error: source block 1 is not a datafile header")
        ob = self.io.read_block(1)
        original = ob.data
        hdr = DatafileHeader(ob)
        hdr.set_u64_field("csc", src_hdr.csc)
        cpc_time = getattr(src_hdr, "cpc_time", 0)
        if "cpc_time" in self.table:
            hdr.block.set_u32(self._off("cpc_time"), cpc_time)
        hdr.block.fix_checksum()
        bak = self._commit(1, original, hdr.block.data)
        return {"csc": src_hdr.csc, "cpc_time": cpc_time,
                "fuzz": 0x2000, "backup": bak}

    # ------------------------------------------------- real (oracle) header
    def _write_oracle_header(self, hdr: DatafileHeader, dbname: str,
                             tsname: str, fno: int, rfn: int, tsn: int,
                             dbi: int, csc: int, crs: int, rls: int,
                             crt: int = 0, sta: int = 0) -> None:
        """Write a *real* Oracle datafile header (byte-calibrated layout).

        Only fields verified against a live 11.2.0.4 datafile are written;
        everything else stays zero rather than guessing an offset.
        Order matters: tailchk is fixed before the checksum because the
        checksum covers the whole block.
        """
        endian = self.io.endian
        bs = self.io.block_size
        data = bytearray(b"\x00" * bs)
        data[0] = C.KCBH_TYPE_FILE_HEADER
        data[1] = C.frmt_for_block_size(bs)
        struct.pack_into(endian + "I", data, 4, ((rfn & 0x3FF) << 22) | 1)
        struct.pack_into(endian + "I", data, 8, csc & 0xFFFFFFFF)
        struct.pack_into(endian + "H", data, 12, (csc >> 32) & 0xFFFF)
        data[14] = 1                            # seq
        data[15] = C.KCBHF_CKV                  # flg: checksum stored
        hdr.block.data = bytes(data)

        o = self._off
        hdr.block.set_u32(o("dbi"), dbi & 0xFFFFFFFF)
        hdr.block.set_str(o("dbnx"), dbname[:8], 8)
        hdr.block.set_u32(o("fsz"), self.io.num_blocks())
        hdr.block.set_u32(o("bsz"), bs)
        hdr.block.set_u16(o("rfn"), rfn & 0xFFFF)
        hdr.block.set_u32(o("tsn"), tsn & 0xFFFFFFFF)
        tnm_size = self.table["tnm"][1]
        hdr.block.set_str(o("tnm"), tsname[:tnm_size], tnm_size)
        hdr.block.set_u64(o("crs"), crs & 0xFFFFFFFFFFFFFFFF)
        hdr.block.set_u64(o("rls"), rls & 0xFFFFFFFFFFFFFFFF)
        hdr.block.set_u64(o("csc"), csc & 0xFFFFFFFFFFFFFFFF)
        hdr.block.fix_tailchk()
        hdr.block.fix_checksum()

    # -------------------------------------------------------------- initfake
    def initfake(self, params: Dict[str, object]) -> Dict[str, object]:
        """Write a fake datafile header (block 1) - ransomware recovery aid."""
        ob = self.io.read_block(1)
        original = ob.data
        hdr = DatafileHeader(ob)

        data = bytearray(b"\x00" * self.io.block_size)
        hdr.block.data = bytes(data)

        dbi = C.parse_int(params.get("dbi", 0))
        dbname = str(params.get("dbname", "FAKE"))
        tsname = str(params.get("tsname", "SYSTEM"))
        fno = C.parse_int(params.get("fno", 1))
        rfn = C.parse_int(params.get("rfn", fno))
        tsn = C.parse_int(params.get("tsn", 0))
        # version adaptation: cvn/swv come from the VERS= profile (default 12c,
        # matching the v1.0/v1.1 hard-coded behaviour)
        vers_text = str(params.get("vers", "") or "").strip()
        profile = C.resolve_version_profile(
            vers_text or C.DEFAULT_VERSION_PROFILE)
        cvn_raw = str(params.get("cvn", "") or "").strip()
        swv_raw = str(params.get("swv", "") or "").strip()
        cvn = C.parse_int(cvn_raw) if cvn_raw else profile["cvn"]
        swv = C.parse_int(swv_raw) if swv_raw else profile["swv"]

        if self.layout == "oracle":
            self._write_oracle_header(hdr, dbname=dbname, tsname=tsname,
                                      fno=fno, rfn=rfn, tsn=tsn, dbi=dbi,
                                      csc=0, crs=0, rls=0)
        else:
            o = self._off
            hdr.block.set_u32(o("acid"), 1)
            hdr.block.set_u32(o("bsz"), self.io.block_size)
            hdr.block.set_u32(o("csq"), 0)
            hdr.block.set_u32(o("cvn"), cvn)
            hdr.block.set_u32(o("swv"), swv)
            hdr.block.set_u32(o("dbi"), dbi)
            hdr.block.set_str(o("dbnx"), dbname, 8)
            hdr.block.set_u16(o("fno"), fno)
            hdr.block.set_u32(o("fsz"), self.io.num_blocks() - 1)
            hdr.block.set_u16(o("rfn"), rfn)
            hdr.block.set_u16(o("tsn"), tsn)
            hdr.block.set_str(o("tnm"), tsname, 30)
            # order matters: tailchk first, then checksum covers the whole block
            hdr.block.fix_tailchk()
            hdr.block.fix_checksum()

        bak = self._commit(1, original, hdr.block.data)
        hdr.parse()
        return {"block": 1, "backup": bak,
                "dbi": dbi, "dbname": dbname, "tsname": tsname,
                "fno": fno, "rfn": rfn, "tsn": tsn,
                "cvn": cvn, "swv": swv, "vers": str(params.get("vers", "")),
                "fsz": hdr.fsz, "bsz": hdr.bsz}

    # -------------------------------------------------------------- fitsize
    def rebuildhdr(self, params: Dict[str, object]) -> Dict[str, object]:
        """Rebuild a complete, version-correct datafile header (block 1).

        OraFHR-style ransomware recovery aid: goes far beyond initfake by
        writing the full kcvfh structure (SCN set, times, status, kcbh
        channel) derived from a VERS= profile, and optionally harvesting
        fno/rfn from the surviving data blocks (AUTO=yes).

        Params: vers, dbname, tsname, fno, rfn, tsn, dbid, csc, crs, rls,
        rlc, crt, sta, auto.
        """
        import os
        from core.rowdata import TableDataBlock

        vers_text = str(params.get("vers", "") or "").strip()
        profile = C.resolve_version_profile(
            vers_text or C.DEFAULT_VERSION_PROFILE)

        def opt_int(key: str, default: int = 0) -> int:
            raw = str(params.get(key, "") or "").strip()
            return C.parse_int(raw) if raw else default

        fno = opt_int("fno", 0)
        rfn = opt_int("rfn", 0)
        auto = str(params.get("auto", "")).strip().lower() in ("1", "yes", "true")
        guessed_blocks = 0
        if auto and (fno == 0 or rfn == 0):
            votes: Dict[int, int] = {}
            n_probe = min(self.io.num_blocks(), 2000)
            for bno in range(2, n_probe):
                try:
                    odb = TableDataBlock(self.io.read_raw(bno),
                                         self.io.block_size, self.io.endian)
                except C.ObfError:
                    continue
                if odb.valid:
                    rf = odb.rdba >> 22
                    votes[rf] = votes.get(rf, 0) + 1
                    guessed_blocks += 1
            if votes:
                best = max(votes, key=lambda k: votes[k])
                if fno == 0:
                    fno = best
                if rfn == 0:
                    rfn = best
        fno = fno or 1
        rfn = rfn or fno

        dbi = opt_int("dbid", 0)
        dbname = str(params.get("dbname", "") or "").strip() or "FAKE"
        tsname = str(params.get("tsname", "") or "").strip() or "SYSTEM"
        tsn = opt_int("tsn", 0)
        csc = opt_int("csc", 1)
        crs = opt_int("crs", 1)
        rls = opt_int("rls", 1)
        rlc = opt_int("rlc", 1)
        crt = opt_int("crt", 1)
        sta = opt_int("sta", 0)

        ob = self.io.read_block(1)
        original = ob.data
        hdr = DatafileHeader(ob)
        data = bytearray(b"\x00" * self.io.block_size)

        # ---- kcbh channel (block 1: type 0x0B, rdba = (rfn<<22)|1)
        endian = self.io.endian
        data[0] = 0x0B                                # kcbh type: file header
        data[1] = C.frmt_for_block_size(self.io.block_size)
        struct.pack_into(endian + "I", data, 4, ((rfn & 0x3FF) << 22) | 1)
        struct.pack_into(endian + "I", data, 8, csc & 0xFFFFFFFF)
        struct.pack_into(endian + "H", data, 12, (csc >> 32) & 0xFFFF)
        data[14] = 1                                  # seq
        hdr.block.data = bytes(data)

        if self.layout == "oracle":
            self._write_oracle_header(hdr, dbname=dbname, tsname=tsname,
                                      fno=fno, rfn=rfn, tsn=tsn, dbi=dbi,
                                      csc=csc, crs=crs, rls=rls, crt=crt,
                                      sta=sta)
            bak = self._commit(1, original, hdr.block.data)
            hdr.parse()
            return {
                "block": 1, "backup": bak, "auto": auto,
                "guessed_blocks": guessed_blocks,
                "dbi": dbi, "dbname": dbname, "tsname": tsname,
                "fno": fno, "rfn": rfn, "tsn": tsn,
                "cvn": profile["cvn"], "swv": profile["swv"],
                "csc": csc, "crs": crs, "rls": rls, "rlc": rlc, "crt": crt,
                "sta": sta, "fsz": hdr.fsz, "bsz": hdr.bsz,
                "valid": hdr.is_valid_header(),
            }

        # ---- kcvfh fields (legacy layout)
        def off(name: str) -> int:
            return self._off(name)

        def u32(name: str, val: int) -> None:
            hdr.block.set_u32(off(name), val & 0xFFFFFFFF)

        u32("acid", 1)
        u32("bsz", self.io.block_size)
        u32("csq", 1)
        hdr.block.set_u16(off("typ"), 0x06)
        hdr.block.set_u16(off("fno"), fno & 0xFFFF)
        u32("cvn", profile["cvn"])
        u32("dbi", dbi)
        u32("swv", profile["swv"])
        hdr.block.set_str(off("dbnx"), dbname[:8], 8)
        u32("rdb", 0)
        u32("fsz", max(0, self.io.num_blocks() - 1))
        hdr.block.set_u16(off("rfn"), rfn & 0xFFFF)
        hdr.block.set_u16(off("tsn"), tsn & 0xFFFF)
        hdr.block.set_str(off("tnm"), tsname[:30], 30)
        u32("ccc", 0)
        u32("cpc", 0)
        u32("rts", 0)
        u32("crt", crt)
        u32("prc", 0)
        u32("rlc", rlc)
        hdr.block.set_u64(off("rls"), rls & 0xFFFFFFFFFFFFFFFF)
        u32("sta", sta)
        hdr.block.set_u64(off("crs"), crs & 0xFFFFFFFFFFFFFFFF)
        hdr.block.set_u64(off("csc"), csc & 0xFFFFFFFFFFFFFFFF)
        u32("thr", 1)
        u32("cpc_time", crt)

        # order matters: fix tailchk first, then checksum (see initfake)
        hdr.block.fix_tailchk()
        hdr.block.fix_checksum()
        bak = self._commit(1, original, hdr.block.data)
        hdr.parse()
        return {
            "block": 1, "backup": bak, "auto": auto,
            "guessed_blocks": guessed_blocks,
            "dbi": dbi, "dbname": dbname, "tsname": tsname,
            "fno": fno, "rfn": rfn, "tsn": tsn,
            "cvn": profile["cvn"], "swv": profile["swv"],
            "csc": csc, "crs": crs, "rls": rls, "rlc": rlc, "crt": crt,
            "sta": sta, "fsz": hdr.fsz, "bsz": hdr.bsz,
            "valid": hdr.is_valid_header(),
        }

    def fitsize(self) -> Dict[str, object]:
        """Fix kccfhfsz and recompute checksum.

        legacy layout: offset 44 holds blocks-1.  Real ("oracle") datafiles
        store the plain block count at offset 44 (verified: a 640-block file
        stores 640), so the same "number of blocks" value is written.
        """
        ob = self.io.read_block(1)
        original = ob.data
        hdr = DatafileHeader(ob)
        fsz = self.io.num_blocks() - 1 if self.layout != "oracle" \
            else self.io.num_blocks()
        hdr.block.set_u32(self._off("fsz"), fsz)
        hdr.block.fix_checksum()
        bak = self._commit(1, original, hdr.block.data)
        return {"block": 1, "fsz": fsz, "backup": bak}
