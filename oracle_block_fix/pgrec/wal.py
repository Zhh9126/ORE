"""pgrec.wal: WAL segment parsing -> INSERT/DELETE/UPDATE row extraction.

Fixes vs the PDU.py reference engine:
* XLogLongPageHeaderData on segment page 0 (40 B) handled
* cross-page continuation via XLP_FIRST_IS_CONTRECORD + xlp_rem_len with
  MAXALIGN progression (records spanning pages are joined, not dropped)
* block references decoded per the full BKPBLOCK_* flag protocol
  (SAME_REL / HAS_DATA / HAS_IMAGE / WILL_INIT, fork byte)
* RM_HEAP and RM_HEAP2 payload extraction: xl_heap_header + tuple body ->
  real INSERT/UPDATE SQL; DELETE positions the row for data-page recovery
* FPI (full page images) with hole handling and pglz decompression

Not implemented (honestly): zstd/lz4 FPI compression (hint raised), xl_crc
verification (reference C implementation skips it too; checksums are on-page
anyway for recovery use).
"""
from __future__ import annotations

import os
import struct
from typing import Any, Dict, List, Optional

from pgrec import types as T
from pgrec.pages import BLOCKSZ

XLOG_PAGE_MAGIC_V = {0xD087, 0xD10D, 0xD113,   # PG<=14 / PG15 / PG16+
                     0xD101}   # KingBase V9 (PG12 kernel, own magic)
XLP_FIRST_IS_CONTRECORD = 0x0001
XLP_LONG_HEADER = 0x0002
XLP_FIRST_IS_OVERWRITE_CONTRECORD = 0x0008

XLR_BLOCK_ID_DATA_SHORT = 255
XLR_BLOCK_ID_DATA_LONG = 254
XLR_BLOCK_ID_ORIGIN = 253

BKPBLOCK_FORK_MASK = 0x0F
BKPBLOCK_HAS_IMAGE = 0x10
BKPBLOCK_HAS_DATA = 0x20
BKPBLOCK_WILL_INIT = 0x40
BKPBLOCK_SAME_REL = 0x80

BKPIMAGE_HAS_HOLE = 0x01
BKPIMAGE_IS_COMPRESSED = 0x02
BKPIMAGE_APPLY = 0x04
BKPIMAGE_PGLZ = 0x04
BKPIMAGE_LZ4 = 0x08
BKPIMAGE_ZSTD = 0x10

RM_XACT_ID = 1
RM_HEAP2_ID = 9          # 5 is TABLESPACE - heap2 is 9 (regression fix)
RM_HEAP_ID = 10

XLOG_HEAP_INSERT = 0x00
XLOG_HEAP_DELETE = 0x10
XLOG_HEAP_UPDATE = 0x20
XLOG_HEAP_HOT_UPDATE = 0x30
XLOG_HEAP_TRUNCATE = 0x40
XLOG_HEAP2_MULTI_INSERT = 0x00        # within RM_HEAP2
XLOG_HEAP2_LOGICAL_MSG = 0x10

SIZEOF_XLOG_RECORD = 24


class WalError(Exception):
    pass


class WalRecord:
    __slots__ = ("lsn", "xid", "rmid", "info", "op", "blocks", "main_data")

    def __init__(self, lsn: int, xid: int, rmid: int, info: int):
        self.lsn = lsn
        self.xid = xid
        self.rmid = rmid
        self.info = info
        self.op = info & 0xF0
        self.blocks: List[Dict[str, Any]] = []
        self.main_data = b""


class WalReader:
    """Stream WAL records from one segment file (24-char hex name, optional
    .lz4 for archived segments with OS-level compression)."""

    def __init__(self, path: str):
        self.path = path
        self.records: List[WalRecord] = []
        self.kes = False
        self.stats: Dict[str, int] = {}
        self.fpis: List[Dict[str, Any]] = []
        self.warnings: List[str] = []

    def parse(self) -> Dict[str, int]:
        with open(self.path, "rb") as fh:
            data = fh.read()
        if os.path.basename(self.path).endswith(".lz4"):
            raise WalError("lz4 archive: decompress first (gzip/lz4 tool)")
        n = len(data)
        pending: bytearray = bytearray()
        pending_lsn = 0
        for pgno in range(n // BLOCKSZ):
            page_start = pgno * BLOCKSZ
            magic, xlp_info, tli, pageaddr, rem_len = struct.unpack_from(
                "<H H I Q I", data, page_start)
            if magic not in XLOG_PAGE_MAGIC_V:
                continue
            if magic == 0xD101:
                self.kes = True          # KingBase V9: heap rmgr renumbered                              # not a WAL page
            long_hdr = bool(xlp_info & XLP_LONG_HEADER)
            phdr_len = 40 if (long_hdr and pgno == 0) else 24
            pos = page_start + phdr_len
            if pending:
                if xlp_info & XLP_FIRST_IS_CONTRECORD:
                    rem = min(rem_len, BLOCKSZ - phdr_len)
                    pending += data[pos:pos + rem]
                    pos += (rem + 7) & ~7
                    if rem < rem_len:
                        continue                       # still spans pages
                    rec = self._finish_record(bytes(pending), pending_lsn)
                    if rec:
                        self.records.append(rec)
                pending = bytearray()                  # torn record: drop
            while pos + SIZEOF_XLOG_RECORD <= page_start + BLOCKSZ:
                tot_len, xid, prev, info_b, rmid = struct.unpack_from(
                    "<I I Q B B", data, pos)
                if tot_len < SIZEOF_XLOG_RECORD or \
                        tot_len > BLOCKSZ * 32:
                    break                              # junk: next page
                end = pos + tot_len
                if end > page_start + BLOCKSZ:
                    pending = bytearray(data[pos:page_start + BLOCKSZ])
                    pending_lsn = pageaddr + (pos - page_start)
                    break                              # continuation
                rec = self._finish_record(data[pos:end],
                                          pageaddr + (pos - page_start))
                if rec:
                    self.records.append(rec)
                pos += (tot_len + 7) & ~7
        return self._summary()

    def _reattach_trailing(self, rec: WalRecord, raw: bytes, pos: int) -> None:
        """Reattach an unmarked trailing section (PG14+/KES heap records
        carry their main data WITHOUT a DATA_SHORT marker, as plain bytes
        behind the last block reference):
        - INSERT (0x00): [tuple tail...][xl_heap_insert {offnum, flags}]
          -> tuple tail goes to the block, last 3 bytes are the main data
        - UPDATE / HOT_UPDATE (0x20 / 0x30 / 0x40): the whole trailing is
          the 14..16-byte xl_heap_(hot_)update main
          {old_xmax u32, old_offnum u16, old_infobits u8, old_flags u8,
           [pad u32], new_offnum u16} (layout verified against pg_waldump
          + pg_walex on a live PG16; PG16 logs HOT_UPDATE as 0x40)
        - DELETE (0x10): 8-byte xl_heap_delete
          {old_xmax u32, offnum u16, infobits u8, flags u8} -> offnum@4
        Without this the tuple continuation is lost and varlena datums
        (numeric etc.) decode truncated (100.50 -> 100.00)."""
        if pos >= len(raw) or raw[pos] in (255, 254, 253):
            return
        trailing = raw[pos:]
        base_op = rec.op & 0x70
        if rec.rmid == RM_HEAP_ID and base_op in (0x20, 0x30, 0x40):
            rec.main_data = trailing
            return
        if len(trailing) > 3 and rec.blocks:
            cont, rec.main_data = trailing[:-3], trailing[-3:]
            blk = rec.blocks[-1]
            if blk.get("has_data"):
                blk["data"] = blk["data"] + cont
            else:
                blk["data"] = cont
                blk["has_data"] = True
        elif rec.main_data in (None, b""):
            rec.main_data = trailing

    def _finish_record(self, raw: bytes, lsn: int) -> Optional[WalRecord]:
        """PG14+/KES record layout (verified byte-exact against a live
        PG16 via pg_waldump + cross-checked with the pg_walex research
        tool): section HEADERS come first (block refs, then main-data
        marker), and the FPI images / block data / main data are PACKED at
        the record tail in block-id order.  The previous single-pass
        "data inline after each ref" model only worked for single-block
        records by alignment luck and silently corrupted multi-block
        records and prefix-compressed UPDATEs."""
        if len(raw) < SIZEOF_XLOG_RECORD:
            self.warnings.append("short record at lsn %d" % lsn)
            return None
        tot_len, xid, prev, info_b, rmid = struct.unpack_from(
            "<I I Q B B", raw, 0)
        # Only HEAP/HEAP2 records carry row tuples - the only thing row
        # recovery consumes.  Feeding other rmgr records (XLOG/XACT/BTREE,
        # e.g. KES info=0xB0 housekeeping records observed on a live V9R3)
        # through the block-ref parser raises "past end" and DROPS the
        # neighbouring heap records' statistics - skip them instead.
        heap_id = 13 if self.kes else RM_HEAP_ID
        heap2_id = 14 if self.kes else RM_HEAP2_ID
        if rmid not in (heap_id, heap2_id):
            rec = WalRecord(lsn, xid, rmid, info_b)
            rec.main_data = raw[SIZEOF_XLOG_RECORD:]
            return rec
        tot_len, xid, prev, info_b, rmid = struct.unpack_from(
            "<I I Q B B", raw, 0)
        rec = WalRecord(lsn, xid, rmid, info_b)
        pos = SIZEOF_XLOG_RECORD
        last_rnode: Optional[tuple] = None
        refs: List[dict] = []                # header metadata, in order
        main_len = 0
        main_long = False
        try:
            while pos < len(raw):
                block_id = raw[pos]
                if block_id == XLR_BLOCK_ID_DATA_SHORT:
                    main_len = raw[pos + 1]
                    main_long = False
                    pos += 2
                    break
                elif block_id == XLR_BLOCK_ID_DATA_LONG:
                    main_len = struct.unpack_from("<I", raw, pos + 1)[0]
                    main_long = True
                    pos += 5
                    break
                elif block_id == XLR_BLOCK_ID_ORIGIN:
                    pos += 5                 # 4-byte origin id
                elif block_id == 252:
                    pos += 5                 # top-level xid (PG16+)
                elif block_id <= 31:
                    if pos + 2 > len(raw):
                        break
                    flags = raw[pos + 1]
                    fork = flags & BKPBLOCK_FORK_MASK
                    p = pos + 2
                    # NOTE (verified against real PG15/16 WAL bytes): the
                    # data_len field is present on EVERY block reference -
                    # even bare refs (no HAS_DATA/HAS_IMAGE) and image-only
                    # refs.  Reading it conditionally desyncs bare refs by
                    # 2 bytes and loses DELETE records entirely.
                    data_len = struct.unpack_from("<H", raw, p)[0]
                    p += 2
                    has_image = bool(flags & BKPBLOCK_HAS_IMAGE)
                    bimg_len = hole_off = 0
                    bimg_info = 0
                    if has_image:
                        bimg_len, hole_off = struct.unpack_from(
                            "<H H", raw, p)
                        p += 4
                        bimg_info = raw[p]
                        p += 1
                        if bimg_info & BKPIMAGE_IS_COMPRESSED and \
                                bimg_info & BKPIMAGE_HAS_HOLE:
                            p += 2                    # hole_length stored
                    if not flags & BKPBLOCK_SAME_REL:
                        if p + 12 > len(raw):
                            if os.environ.get("ORE_WAL_DEBUG"):
                                print("[wal-debug] past-end @lsn %d raw[:96]=%s"
                                      % (lsn, raw[:96].hex()))
                            raise WalError("block ref past end")
                        rnode = struct.unpack_from("<I I I", raw, p)
                        p += 12
                        last_rnode = rnode
                    else:
                        rnode = last_rnode or (0, 0, 0)
                    blkno = struct.unpack_from("<I", raw, p)[0]
                    p += 4
                    refs.append({"id": block_id, "rnode": rnode,
                                 "blkno": blkno, "fork": fork,
                                 "has_data": bool(flags & BKPBLOCK_HAS_DATA),
                                 "has_image": has_image,
                                 "data_len": data_len,
                                 "bimg_len": bimg_len, "hole_off": hole_off,
                                 "bimg_info": bimg_info})
                    pos = p
                else:
                    # unknown section id: stop the header walk; whatever
                    # remains is handled by the length accounting below
                    break
            # ---- packed tail: FPI images, then block data, then main
            datatotal = sum((r["data_len"] if r["has_data"] else 0) +
                            (r["bimg_len"] if r["has_image"] else 0)
                            for r in refs) + main_len
            if pos + datatotal > len(raw):
                # be tolerant: clamp to what the record actually carries
                datatotal = len(raw) - pos
            cur = pos
            data_by_id: Dict[int, dict] = {}
            for r in refs:                       # images first, id order
                if r["has_image"]:
                    img = raw[cur:cur + r["bimg_len"]]
                    cur += r["bimg_len"]
                    r["fpi_raw"] = img
            for r in refs:                       # then block data
                if r["has_data"]:
                    r["data_raw"] = raw[cur:cur + r["data_len"]]
                    cur += r["data_len"]
            rec.main_data = raw[cur:cur + main_len] if main_len else \
                raw[cur:] if cur < len(raw) else b""
            for r in refs:
                block = {"id": r["id"], "rnode": r["rnode"],
                         "blkno": r["blkno"], "fork": r["fork"],
                         "has_data": r["has_data"],
                         "data": r.get("data_raw", b"")}
                if r["has_image"]:
                    img = r.get("fpi_raw", b"")
                    block["fpi"] = self._restore_fpi(img, r["bimg_info"],
                                                     r["hole_off"],
                                                     r["blkno"])
                    self.fpis.append({"rnode": r["rnode"],
                                      "blkno": r["blkno"],
                                      "fork": r["fork"]})
                data_by_id[r["id"]] = block
            rec.blocks = [data_by_id[k] for k in sorted(data_by_id)]
        except (WalError, struct.error) as e:
            self.warnings.append("record at lsn %d: %s" % (lsn, e))
            return rec
        return rec

    def _restore_fpi(self, img: bytes, bimg_info: int, hole_off: int,
                     blkno: int) -> Optional[bytes]:
        try:
            if bimg_info & BKPIMAGE_IS_COMPRESSED:
                method = bimg_info & (BKPIMAGE_PGLZ | BKPIMAGE_LZ4 |
                                      BKPIMAGE_ZSTD)
                if method & BKPIMAGE_LZ4:
                    self.warnings.append("lz4 FPI on blk %d: not supported"
                                         % blkno)
                    return None
                if method & BKPIMAGE_ZSTD:
                    self.warnings.append("zstd FPI on blk %d: not supported"
                                         % blkno)
                    return None
                # NOTE: per PG RestoreBlockImage semantics the hole length
                # is BLCKSZ minus the STORED (decompressed) size - the hole
                # may sit anywhere, it is NOT always the page tail.  The
                # previous "BLOCKSZ - hole_off" only matched tail holes and
                # silently corrupted mid-page-hole FPI restores.
                if img and len(img) >= 4:
                    rawsize = struct.unpack_from("<I", img, 0)[0]
                    plain = T.pglz_decompress(img[4:], rawsize)
                else:
                    return None
                hole_length = BLOCKSZ - rawsize if hole_off else 0
                return plain[:hole_off] + b"\x00" * hole_length + \
                    plain[hole_off:]
            hole_length = BLOCKSZ - len(img) if hole_off else 0
            return img[:hole_off] + b"\x00" * hole_length + \
                img[hole_off:]
        except Exception as e:
            self.warnings.append("FPI restore blk %d: %s" % (blkno, e))
            return None

    def _summary(self) -> Dict[str, int]:
        for r in self.records:
            if r.rmid == RM_HEAP_ID:
                key = {0x00: "insert", 0x10: "delete", 0x20: "update",
                       0x30: "hot_update", 0x40: "truncate"}.get(r.op, "heap")
            elif r.rmid == RM_HEAP2_ID:
                key = {0x00: "multi_insert"}.get(r.op, "heap2")
            elif r.rmid == RM_XACT_ID:
                key = "xact"
            else:
                key = "rmid_%d" % r.rmid
            self.stats[key] = self.stats.get(key, 0) + 1
        self.stats["records"] = len(self.records)
        return self.stats


# ---------------------------------------------------------------------------
# payload -> rows / SQL
# ---------------------------------------------------------------------------
def _rebuild_tuple(leading: int, chunk: bytes, overflow: bytes = b"") -> Optional[bytes]:
    """Rebuild a full tuple image from WAL-logged data.

    PG logs heap tuples *without* the leading ``leading`` bytes of the
    fixed header, so the image is reconstructed with zeroed xmin/xmax/cid
    (visibility must come from the WAL context, not the image).
    ``leading`` is 18 for RM_HEAP insert/update (PG14+ block data starts
    at t_infomask2, i.e. tuple offset 18) and 12 for heap2 multi_insert
    (logged from t_ctid, offset 12)."""
    img = b"\x00" * leading + chunk + overflow
    if len(img) < 24:
        return None
    hoff = img[22]
    if not (23 <= hoff <= len(img)):
        return None
    infomask2 = struct.unpack_from("<H", img, 18)[0]
    if (infomask2 & 0x07FF) == 0:            # HEAP_NATTS_MASK: no attributes
        return None
    return img


def extract_rows(rec: WalRecord, columns: List,
                 kes: bool = False) -> List[Dict[str, Any]]:
    """Decode RM_HEAP / RM_HEAP2 payloads into row dicts against columns.

    ``kes``: KingBase V9 renumbers resource managers (heap 10->13, heap2
    9->14 candidates) while keeping the record payload layout identical -
    verified against a live KES V009R003C011 instance.
    """
    from pgrec.recover import RowDecoder
    out = []
    dec = RowDecoder(columns)
    heap_id = 13 if kes else RM_HEAP_ID
    heap2_id = 14 if kes else RM_HEAP2_ID
    if rec.rmid == heap_id:
        # xl_info carries the op in bits 0x70; XLOG_HEAP_INIT_PAGE (0x80) may
        # be ORed on top for the first tuple of a fresh page (regression: a
        # plain INSERT into a new page was missed entirely).  PG16 logs
        # HOT_UPDATE as 0x40 (verified against pg_waldump + pg_walex).
        base_op = rec.op & 0x70
        if base_op in (0x00, 0x20, 0x30, 0x40):   # insert / update / hot update
            blk = next((b for b in rec.blocks if b.get("has_data")), None)
            # block payload (PG14+ packed layout): xl_heap_header
            # {infomask2 u16, infomask u16, hoff u8} + t_bits + tuple body -
            # the complete tuple from offset 18 on.  Rebuild with 18 zeroed
            # leading bytes (xmin/xmax/cid/ctid are unknown; visibility
            # comes from the WAL context).
            payload = blk["data"] if blk else b""
            img = _rebuild_tuple(18, payload) if payload else None
            if img:
                from pgrec.pages import HeapTuple
                try:
                    tup = HeapTuple(img)
                    out.append({"op": "INSERT" if base_op == 0x00
                                else "UPDATE",
                                "xid": rec.xid, "lsn": rec.lsn,
                                "values": dec.decode(tup)})
                except Exception:
                    pass
        elif base_op == 0x10:                     # delete: no tuple body
            blk = next((b for b in rec.blocks if b["fork"] == 0), None)
            out.append({"op": "DELETE", "xid": rec.xid, "lsn": rec.lsn,
                        "blkno": blk["blkno"] if blk else None,
                        "values": None})
    elif rec.rmid == heap2_id and \
            rec.op in (0x40, 0x50, 0xD0):   # multi_insert (COPY)
        main = rec.main_data or b""
        if len(main) >= 4:
            # main = flags u8, pad u8, ntuples u16 @2, offsets[] @4; block
            # data (pg_walex-verified): per tuple, 2-byte aligned,
            # [datalen u16][im2 u16][infm u16][hoff u8][body]
            ntuples = struct.unpack_from("<H", main, 2)[0]
            blk = next((b for b in rec.blocks if b.get("has_data")), None)
            if blk and ntuples:
                data = blk["data"]
                from pgrec.pages import HeapTuple
                # PG14+/KES: the block payload opens with a 2-byte prefix
                # [0xff][ntuples u8] before the first per-tuple unit
                # (byte-verified on PG16 COPY: ff 04 + 4x{datalen...}).
                # Older layouts start directly at the first datalen.
                ptr = 2 if len(data) > 2 and data[0] == 0xFF else 0
                for i in range(ntuples):
                    ptr = (ptr + 1) & ~1
                    if ptr + 7 > len(data):
                        break
                    datalen = struct.unpack_from("<H", data, ptr)[0]
                    if ptr + 7 + datalen > len(data):
                        break
                    im2, infm = struct.unpack_from("<HH", data, ptr + 2)
                    hoff = data[ptr + 6]
                    body = data[ptr + 7:ptr + 7 + datalen]
                    ptr += 7 + datalen
                    chunk = struct.pack("<HHB", im2, infm, hoff) + body
                    img = _rebuild_tuple(18, chunk)
                    if not img:
                        continue
                    try:
                        tup = HeapTuple(img)
                        out.append({"op": "INSERT", "xid": rec.xid,
                                    "lsn": rec.lsn,
                                    "values": dec.decode(tup)})
                    except Exception:
                        pass
    return out


def find_file_by_rnode(pgdata: str, dboid: int, rnode: tuple) -> Optional[str]:
    spc, rel, fork = rnode
    if spc == 0:
        p = os.path.join(pgdata, "base", str(dboid), str(rel))
    else:
        p = os.path.join(pgdata, str(spc), str(rel))
    return p if os.path.exists(p) else None
