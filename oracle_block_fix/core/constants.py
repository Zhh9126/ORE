"""Shared constants, offsets, exceptions and pure helpers for oracle_block_fix.

This module is intentionally dependency-free (only stdlib) so that every other
layer can import it without risk of circular imports.
"""
from __future__ import annotations

import datetime
import logging
import sys
from typing import Dict, List, Optional, Tuple

PROG = "oracle_block_fix"
VERSION = "1.9.0"
COPYRIGHT = "ORACLE BLOCK FIX (by HUANGLINJIE) - Python rewrite"

# ---------------------------------------------------------------------------
# Logging (v1.3): diagnostics go to stderr; stdout stays the output contract.
# Default level WARNING keeps stdout/stderr identical to v1.2 behaviour;
# --verbose raises to INFO/DEBUG.
# ---------------------------------------------------------------------------
LOG = logging.getLogger("obf")


def setup_logging(verbose: bool = False) -> None:
    """Configure the 'obf' logger once (stderr handler, WARNING by default)."""
    root = logging.getLogger("obf")
    root.setLevel(logging.DEBUG if verbose else logging.WARNING)
    if not root.handlers:
        h = logging.StreamHandler(sys.stderr)
        h.setFormatter(logging.Formatter(
            "%(asctime)s %(levelname)s %(name)s: %(message)s", "%H:%M:%S"))
        root.addHandler(h)

# ---------------------------------------------------------------------------
# Exit codes (shared CLI/Web convention)
# ---------------------------------------------------------------------------
EXIT_OK = 0        # success
EXIT_IO = 1        # runtime / IO error
EXIT_ARG = 2       # argument error
EXIT_PROTECT = 3   # protection refusal (original file without FORCE, cancelled confirm)

# ---------------------------------------------------------------------------
# Oracle block sizes
# ---------------------------------------------------------------------------
BLOCK_SIZES: Tuple[int, ...] = (4096, 8192, 16384, 32768)

# Oracle time epoch: seconds since 1988-01-01
ORACLE_EPOCH = datetime.datetime(1988, 1, 1, tzinfo=datetime.timezone.utc)


def tail_low(block_size: int) -> int:
    """Deprecated v1.4 tail component (kept for reference).  The real tail is
    (lower 2 bytes of SCN base, block type, seq) per DSI401 - see
    OracleBlock.tailchk_value()."""
    return block_size // 2 - 1


# ---------------------------------------------------------------------------
# kcbh (data block header, 20 bytes) offsets
#
# Byte order per kcbh.h (verified against DSI401 "Dumps, Crashes, and
# Corruptions" ch.4):
#   struct kcbh {
#     ub1 type_kcbh;     /* 0: block type */
#     ub1 frmt_kcbh;     /* 1: block format (KCBH_FRMT8 = 2) */
#     ub1 spare1_kcbh;   /* 2 */
#     ub1 spare2_kcbh;   /* 3 */
#     krdba rdba_kcbh;   /* 4: relative DBA */
#     ub4 bas_kcbh;      /* 8: base of SCN */
#     ub2 wrp_kcbh;      /* 12: wrap of SCN */
#     ub1 seq_kcbh;      /* 14: seq# of changes at same SCN (0xFF = corrupt) */
#     ub1 flg_kcbh;      /* 15: KCBHF* flags */
#     ub2 chkval_kcbh;   /* 16: optional checksum (valid iff flg & KCBHFCKV) */
#     ub2 spare2;        /* 18 */
#   }
# ---------------------------------------------------------------------------
KCBH_OFFSETS: Dict[str, int] = {
    "type": 0,
    "frmt": 1,
    "filler": 2,
    "rdba": 4,
    "bas": 8,
    "wrp": 12,
    "seq": 14,
    "flg": 15,
    "chkval": 16,
    "spare": 18,
}

# kcbh flags (kcbh.h, per DSI401)
KCBHF_NEW = 0x01   # new block - zeroed data area
KCBHF_DLC = 0x02   # delayed logging change (advance SCN/seq)
KCBHF_CKV = 0x04   # check value saved - block xor's to zero
KCBHF_TMP = 0x08   # temporary block

# Oracle tail: lower 2 bytes of SCN base + block type + seq, stored big-endian
# as a 32-bit value (DSI401: "tail 0xee3f0601" for scn 0x0000.ee3f, type 0x06,
# seq 0x01).  A seq of 0xFF marks a corrupt block; 254 changes at the same SCN
# force a new SCN allocation.
# struct format suffix (endian prepended): B B H I I H B B H H = 20 bytes
KCBH_FMT = "BBHIIHBBHH"
KCBH_SIZE = 20

# kcbh type of the datafile header block (block 1 of every real datafile).
# Used by the block-size probe to recognise real Oracle files.
KCBH_TYPE_FILE_HEADER = 0x0B

# ---------------------------------------------------------------------------
# kcvfh (datafile header block 1) field offsets (absolute within block 1)
#
# Coordinate system (pinned by the system design):
#   KCCFHACID @ 0, KCCFHBSZ @ 4, ... KCCFHFSZ @ 44.
#   kind: u8 / u16 / u32 / u64 / str
# ---------------------------------------------------------------------------
KCVFH_OFFSETS: Dict[str, Tuple[int, int, str]] = {
    "acid":     (0,   4, "u32"),   # KCCFHACID magic 0x0001
    "bsz":      (4,   4, "u32"),   # KCCFHBSZ block size
    "csq":      (8,   4, "u32"),   # KCCFHCSQ
    "typ":      (12,  2, "u16"),   # KCCFHTYP
    "fno":      (14,  2, "u16"),   # KCCFHFNO file number
    "cks":      (16,  4, "u32"),   # KCCFHCKS
    "cvn":      (20,  4, "u32"),   # KCCFHCVN compatibility version
    "dbi":      (24,  4, "u32"),   # KCCFHDBI database id
    "swv":      (28,  4, "u32"),   # KCCFHSWV software version
    "dbnx":     (32,  8, "str"),   # KCCFHDBNX db name (8 bytes)
    "rdb":      (40,  4, "u32"),   # KCVFHRDB
    "fsz":      (44,  4, "u32"),   # KCCFHFSZ file size in blocks
    "rfn":      (48,  2, "u16"),   # KCVFHRFN relative file number
    "tsn":      (50,  2, "u16"),   # KCVFHTSN tablespace number
    "tnm":      (52, 30, "str"),   # KCVFHTNM tablespace name (30 bytes)
    "ccc":      (82,  4, "u32"),   # KCVFHCCC
    "cpc":      (86,  4, "u32"),   # KCVFHCPC
    "rts":      (90,  4, "u32"),   # KCVFHRTS
    "crt":      (94,  4, "u32"),   # KCVFHCRT creation time (oracle seconds)
    "prc":      (98,  4, "u32"),   # KCVFHPRC
    "rlc":      (102, 4, "u32"),   # KCVFHRLC
    "rls":      (106, 8, "u64"),   # KCVFHRLS resetlogs SCN
    "sta":      (114, 4, "u32"),   # KCVFHSTA status
    "crs":      (118, 8, "u64"),   # kcvfhcrs creation SCN
    "csc":      (126, 8, "u64"),   # KCVCPSCN checkpoint SCN
    "thr":      (134, 4, "u32"),   # KCVCPThr
    "cpc_time": (138, 4, "u32"),   # KCVCPTime checkpoint time (oracle seconds)
}

# ---------------------------------------------------------------------------
# kcvfh layout variants (v1.6)
#
# Two coordinate systems exist for "block 1":
#
# "legacy"  - the v1.x synthetic / OS-header system: block 1 begins with a
#             4-byte acid magic (0x0001) and the whole kcvfh is laid out as
#             KCCFHACID@0, KCCFHBSZ@4, ...  Kept for ODU-style dumps and the
#             synthetic unit-test fixtures.
#
# "oracle"  - the *real* Oracle datafile header, byte-calibrated against a
#             live 11.2.0.4 datafile (little-endian, 8K):
#                0 type_kcbh=0x0B   1 frmt_kcbh=0xA2    4 rdba_kcbh
#                8 bas_kcbh        12 wrp_kcbh         14 seq   15 flg
#               16 chkval_kcbh     28 kccfhdbi (DBID)  32 kccfhdbnx (8)
#               44 kccfhfsz(blocks) 48 kccfhbsz       52 kcvfhrfn
#              100 kcvfhcrs (creation SCN, u64)
#              116 kcvfhrls (resetlogs SCN, u64)
#              332 ts#             336 tsname length   338 kcvfhtnm
#              484 checkpoint SCN (u64)
#             Verified against v$database / v$datafile / v$datafile_header.
# ---------------------------------------------------------------------------
KCVFH_ORACLE: Dict[str, Tuple[int, int, str]] = {
    "typ":   (0,   1, "u8"),    # kcbh type: 0x0B == file header
    "frmt":  (1,   1, "u8"),    # kcbh format (0xA2 == 8K)
    "rdba":  (4,   4, "u32"),
    "bas":   (8,   4, "u32"),
    "wrp":   (12,  2, "u16"),
    "seq":   (14,  1, "u8"),
    "flg":   (15,  1, "u8"),
    "cks":   (16,  2, "u16"),
    "dbi":   (28,  4, "u32"),   # kccfhdbi
    "dbnx":  (32,  8, "str"),   # kccfhdbnx
    "fsz":   (44,  4, "u32"),   # kccfhfsz (number of blocks)
    "bsz":   (48,  4, "u32"),   # kccfhbsz
    "rfn":   (52,  2, "u16"),   # kcvfhrfn
    "crs":   (100, 8, "u64"),   # kcvfhcrs
    "rls":   (116, 8, "u64"),   # kcvfhrls
    "tsn":   (332, 4, "u32"),   # tablespace number
    "tnm":   (338, 30, "str"),  # kcvfhtnm
    "csc":   (484, 8, "u64"),   # kcvfhckp checkpoint SCN
}

KCVFH_LAYOUTS: Dict[str, Dict[str, Tuple[int, int, str]]] = {
    "legacy": KCVFH_OFFSETS,
    "oracle": KCVFH_ORACLE,
}

# ---------------------------------------------------------------------------
# modify field table: canonical name -> (offset, size, kind, aliases)
# ---------------------------------------------------------------------------
MODIFY_FIELDS: Dict[str, Tuple[int, int, str, Tuple[str, ...]]] = {
    "chk_bas":  (126, 4, "u32", ("chkbas",)),          # KCVCPSCN bas
    "chk_wrp":  (130, 4, "u32", ("chkwrp",)),          # KCVCPSCN wrp
    "ccc":      (82,  4, "u32", ()),
    "cpc":      (86,  4, "u32", ()),
    "sta":      (114, 4, "u32", ("fuzzy",)),           # KCVFHSTA
    "cptime":   (138, 4, "u32", ()),                   # KCVCPTime
    "seq":      (14,  1, "u8",  ("seqkcbh",)),         # kcbh seq
    "rdba":     (4,   4, "u32", ("rdbakcbh",)),        # kcbh rdba
    "bas_kcbh": (8,   4, "u32", ()),
    "wrp_kcbh": (12,  2, "u16", ()),
    "rlc":      (102, 4, "u32", ()),
    "rls_bas":  (106, 4, "u32", ("rlsbas",)),          # KCVFHRLS bas
    "rls_wrp":  (110, 4, "u32", ("rlswrp",)),          # KCVFHRLS wrp
    "crs_bas":  (118, 4, "u32", ()),                   # kcvfhcrs bas
    "crs_wrp":  (122, 4, "u32", ()),                   # kcvfhcrs wrp
    "dbname":   (32,  8, "str", ()),
    "tsname":   (52, 30, "str", ()),
    "dbi":      (24,  4, "u32", ()),
    "rdb":      (40,  4, "u32", ()),
    "fsz":      (44,  4, "u32", ()),
    "fno":      (14,  2, "u16", ()),
    "rfn":      (48,  2, "u16", ()),
    "tsn":      (50,  2, "u16", ()),
    "crt":      (94,  4, "u32", ()),
    "cvn":      (20,  4, "u32", ()),
    "csq":      (8,   4, "u32", ()),
}

# SCN command kind -> kcvfh u64 field name
SCN_FIELDS: Dict[str, str] = {
    "ckpscn": "csc",
    "crsscn": "crs",
    "rlsscn": "rls",
}

# ---------------------------------------------------------------------------
# modify fields for the real ("oracle") kcvfh layout.  Only byte-calibrated
# fields are exposed - asking for an uncalibrated one is reported as an error
# instead of silently writing to the wrong offset.
# ---------------------------------------------------------------------------
MODIFY_FIELDS_ORACLE: Dict[str, Tuple[int, int, str, Tuple[str, ...]]] = {
    "seq":      (14,  1, "u8",  ("seqkcbh",)),
    "rdba":     (4,   4, "u32", ("rdbakcbh",)),
    "bas_kcbh": (8,   4, "u32", ()),
    "wrp_kcbh": (12,  2, "u16", ()),
    "dbname":   (32,  8, "str", ()),
    "tsname":   (338, 30, "str", ()),
    "dbi":      (28,  4, "u32", ()),
    "fsz":      (44,  4, "u32", ()),
    "rfn":      (52,  2, "u16", ()),
    "tsn":      (332, 4, "u32", ()),
    "crs_bas":  (100, 4, "u32", ()),
    "crs_wrp":  (104, 4, "u32", ()),
    "rls_bas":  (116, 4, "u32", ("rlsbas",)),
    "rls_wrp":  (120, 4, "u32", ("rlswrp",)),
    "chk_bas":  (484, 4, "u32", ("chkbas",)),
    "chk_wrp":  (488, 4, "u32", ("chkwrp",)),
}

MODIFY_LAYOUTS: Dict[str, Dict[str, Tuple[int, int, str, Tuple[str, ...]]]] = {
    "legacy": MODIFY_FIELDS,
    "oracle": MODIFY_FIELDS_ORACLE,
}


def frmt_for_block_size(block_size: int) -> int:
    """kcbh.frmt byte for a block size (2K=0x62, 4K=0x82, 8K=0xA2, 16K=0xC2,
    32K=0xE2) - verified against a live 11.2.0.4 8K datafile (frmt=0xA2)."""
    try:
        shift = int(block_size).bit_length() - 12      # 2048 -> 0
    except (ValueError, AttributeError):
        return 0xA2
    if shift < 0 or shift > 4:
        return 0xA2
    return ((shift * 0x20) + 0x62) & 0xFF


def block_size_from_frmt(frmt: int) -> int:
    """Inverse of frmt_for_block_size(); 0 when the byte is not recognised."""
    if frmt < 0x62:
        return 0
    shift = (frmt - 0x62) >> 5
    if 0 <= shift <= 4:
        return 2048 << shift
    return 0


def kcvfh_offsets(layout: str = "legacy") -> Dict[str, Tuple[int, int, str]]:
    """Field table for a kcvfh layout ('legacy' or 'oracle')."""
    return KCVFH_LAYOUTS.get(layout, KCVFH_OFFSETS)


def modify_fields(layout: str = "legacy") -> Dict[str, Tuple[int, int, str, Tuple[str, ...]]]:
    """Modify-field table for a kcvfh layout ('legacy' or 'oracle')."""
    return MODIFY_LAYOUTS.get(layout, MODIFY_FIELDS)

# ---------------------------------------------------------------------------
# Version adaptation layer (v1.2)
#
# KCCFHCVN stores the compatibility version as 0xMMmmss00 (major/minor/segment).
# 18c/19c/21c/23ai keep a default compatibility of 12.2 (0x0C200000), so the
# profile name is not recoverable from cvn alone - we report the cvn version
# range instead.  initfake picks cvn/swv from these profiles via VERS=.
# ---------------------------------------------------------------------------
VERSION_PROFILES: Dict[str, Dict[str, int]] = {
    "9i":  {"cvn": 0x09000000, "swv": 0x09000000},
    "10g": {"cvn": 0x0A000000, "swv": 0x0A000000},
    "11g": {"cvn": 0x0B000000, "swv": 0x0B000000},
    "12c": {"cvn": 0x0C000000, "swv": 0x0C100000},
    "18c": {"cvn": 0x0C200000, "swv": 0x0C200000},
    "19c": {"cvn": 0x0C200000, "swv": 0x0C200000},
    "21c": {"cvn": 0x0C200000, "swv": 0x0E000000},
    "23ai": {"cvn": 0x0C200000, "swv": 0x17000000},
}
DEFAULT_VERSION_PROFILE = "12c"


def resolve_version_profile(name: str) -> Dict[str, int]:
    """Resolve a VERS= profile name (case-insensitive) -> {cvn, swv}."""
    key = str(name).strip().lower().replace(".", "")
    if key in VERSION_PROFILES:
        return VERSION_PROFILES[key]
    raise ArgError("Error: unknown version profile: %s (use one of: %s)"
                   % (name, ", ".join(VERSION_PROFILES)))


def version_from_cvn(cvn: int) -> str:
    """Best-effort version string from a KCCFHCVN value (0xMMmmss00)."""
    major = (cvn >> 24) & 0xFF
    minor = (cvn >> 16) & 0xFF
    segment = (cvn >> 8) & 0xFF
    if major == 0:
        return "unknown"
    names = {9: "9i", 10: "10g", 11: "11g", 12: "12c+", 13: "13c",
             14: "18c+", 23: "23ai"}
    base = names.get(major, "%d" % major)
    if major == 12 and minor == 0x20:
        return "12.2+ (18c/19c/21c/23ai default compat)"
    return "%s.%d.%d" % (base, minor, segment) if minor or segment else base

# ---------------------------------------------------------------------------
# Block types (TypeKCBH)
# ---------------------------------------------------------------------------
# Block types (type_kcbh).  0x06 and 0x20 verified against DSI dumps; the
# rollback/bitmap/segment entries follow the community-accepted table.
BLOCK_TYPES: Dict[int, str] = {
    0x00: "invalid",
    0x01: "undo segment header",
    0x02: "undo segment block",
    0x03: "deferred rollback header",
    0x04: "segment header",
    0x05: "uncontrolled segment header",
    0x06: "trans data",
    0x10: "table/index cluster segment header",
    0x11: "table/index cluster block",
    0x15: "table segment header",
    0x17: "ASSM segment header",
    0x1b: "ASSM segment block",
    0x1e: "3rd level bitmap",
    0x1f: "2nd level bitmap",
    0x20: "1st level bitmap",
    0x23: "pagetable segment header",
    0x26: "?",
    0x28: "lob",
    0x29: "lob header",
    0x2a: "lob data",
    0x0b: "file header",
    # --- observed on a live 11.2.0.4 datafile (block-type census) ---------
    0x0e: "unlimited undo segment header",
    0x1d: "file space header (KTFB)",
    0x21: "file space bitmap block",
    0x3a: "unused / free block",
}

# ---------------------------------------------------------------------------
# Exceptions (exit-code aware)
# ---------------------------------------------------------------------------
class ObfError(Exception):
    """Base class for all tool errors. Carries an exit code."""

    def __init__(self, message: str = "", code: int = EXIT_IO) -> None:
        super().__init__(message)
        self.message = str(message)
        self.code = code


class ObfIOError(ObfError):
    """IO / runtime error."""

    def __init__(self, message: str = "") -> None:
        super().__init__(message, EXIT_IO)


class ArgError(ObfError):
    """Argument / parameter error."""

    def __init__(self, message: str = "") -> None:
        super().__init__(message, EXIT_ARG)


class ProtectionError(ObfError):
    """Protection refusal (original file without FORCE / cancelled confirm)."""

    def __init__(self, message: str = "") -> None:
        super().__init__(message, EXIT_PROTECT)


# ---------------------------------------------------------------------------
# Pure helpers
# ---------------------------------------------------------------------------
def resolve_modify_field(name: str,
                         layout: str = "legacy") -> Optional[Tuple[str, int, int, str]]:
    """Resolve a modify field name (canonical or alias) -> (canonical, off, size, kind)."""
    name = name.lower()
    for canon, (off, size, kind, aliases) in modify_fields(layout).items():
        if name == canon or name in aliases:
            return canon, off, size, kind
    return None


def parse_int(value) -> int:
    """Parse an integer that may be given in decimal or 0x hex form."""
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        return value
    text = str(value).strip()
    try:
        if text.lower().startswith("0x"):
            return int(text, 16)
        return int(text, 10)
    except ValueError:
        raise ArgError("Error: invalid integer: %r" % (value,))


def format_hexdump(data: bytes, base_offset: int = 0) -> List[str]:
    """Format a byte string as hexdump lines: '%07x  %s  %s' (offset / hex / ascii)."""
    lines: List[str] = []
    for i in range(0, len(data), 16):
        chunk = data[i:i + 16]
        hex_part = " ".join("%02x" % b for b in chunk)
        hex_part = hex_part.ljust(47)
        ascii_part = "".join(chr(b) if 32 <= b < 127 else "." for b in chunk)
        lines.append("%07x  %s  %s" % (base_offset + i, hex_part, ascii_part))
    return lines


def oracle_time_str(value) -> str:
    """Convert an Oracle timestamp (seconds since 1988-01-01) to a UTC string."""
    try:
        dt = ORACLE_EPOCH + datetime.timedelta(seconds=int(value))
        return dt.strftime("%Y-%m-%d %H:%M:%S UTC")
    except (TypeError, ValueError, OverflowError):
        return str(value)


def decode_oracle_number(raw: bytes) -> float:
    """Decode an Oracle NUMBER (DSI402e "Number Format").

    Layout: one exponent byte followed by 100-base digit bytes.
      positive: exponent byte = 0xC1 + exp, digit byte = digit + 1,
                terminated by 0x80.
      negative: exponent group = 0x3E - first_byte, digit byte = 101 - digit,
                terminated by 0x66.
      value = sign * sum(digit_i * 100 ** (exp - i)), i starting at 0.

    Calibrated against a live 11.2.0.4 block dump: c2 4a 46 -> 7369 (the
    previous implementation returned 74.7: it forgot the digit+1 encoding and
    started the exponent index at 1).
    """
    if not raw:
        return 0.0
    b0 = raw[0]
    if b0 == 0x80:
        return 0.0
    if b0 & 0x80:                       # positive
        sign = 1.0
        exp = b0 - 0xC1
        end_marker = 0x80
        digits = []
        for d in raw[1:]:
            if d == end_marker:
                break
            if not 1 <= d <= 100:       # not a digit byte (digit+1 encoding)
                break
            digits.append(d - 1)
    else:                               # negative
        sign = -1.0
        exp = 0x3E - b0
        digits = []
        for d in raw[1:]:
            if d == 0x66:
                break
            if not 2 <= d <= 101:       # complemented digit byte
                break
            digits.append(101 - d)
    if not digits or any(d < 0 or d > 99 for d in digits):
        return 0.0
    total = 0.0
    for i, d in enumerate(digits):
        total += d * (100 ** (exp - i))
    return sign * total


def parse_size(text: str) -> int:
    """Parse a size string supporting K/M/G/T suffixes (powers of 1024)."""
    t = str(text).strip().upper()
    if not t:
        raise ArgError("Error: empty size value")
    mult = {"K": 1024, "M": 1024 ** 2, "G": 1024 ** 3, "T": 1024 ** 4}
    if t[-1] in mult:
        return int(float(t[:-1]) * mult[t[-1]])
    return int(t)


def scn_split(scn: int) -> Tuple[int, int]:
    """Split a 64-bit SCN into (bas, wrp)."""
    scn = int(scn) & 0xFFFFFFFFFFFFFFFF
    bas = scn & 0xFFFFFFFF
    wrp = (scn >> 32) & 0xFFFFFFFF
    return bas, wrp


def scn_join(bas: int, wrp: int) -> int:
    """Join (bas, wrp) into a 64-bit SCN."""
    return ((int(wrp) & 0xFFFFFFFF) << 32) | (int(bas) & 0xFFFFFFFF)
