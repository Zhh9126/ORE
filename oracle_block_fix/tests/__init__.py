"""Test package: shared programmatic sample-datafile builders.

All sample files are constructed in memory (4K/8K big-endian and little-endian
blocks + a valid kcvfh block 1 header), so tests never need a real Oracle file.
Offsets are read from core.constants.KCVFH_OFFSETS to stay consistent with the
implementation.
"""
from __future__ import annotations

import os
import struct
import sys
import tempfile
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

# CLI / Web / job hooks persist a recovery-ledger entry for every successful
# run.  A full regression exercises hundreds of them on synthetic fixtures,
# so redirect the ledger to a throwaway directory unless the caller explicitly
# chose one - otherwise the operator's real ~/aidbm/recovery/ledger.jsonl
# fills up with fake "recovered data" records.
if "AIDBM_RECOVERY_LEDGER" not in os.environ:
    _TEST_LEDGER_ROOT = tempfile.mkdtemp(prefix="aidbm-test-recovery-")
    os.environ["AIDBM_RECOVERY_DIR"] = os.path.join(_TEST_LEDGER_ROOT,
                                                    "recovery")
    os.environ["AIDBM_RECOVERY_LEDGER"] = os.path.join(
        os.environ["AIDBM_RECOVERY_DIR"], "ledger.jsonl")

from core import constants as C  # noqa: E402
from core.oracle import OracleBlock  # noqa: E402


def _off(name: str) -> int:
    return C.KCVFH_OFFSETS[name][0]


def make_datafile(path, blocksize: int = 8192, nblocks: int = 8,
                  dbname: str = "ORCL", tsname: str = "SYSTEM",
                  fno: int = 1, rfn: int = 1, tsn: int = 0,
                  dbi: int = 0x12345678, csc: int = 0x1234,
                  endian: str = ">") -> Path:
    """Create a synthetic datafile with valid block 1 + valid data blocks."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = bytearray(blocksize * nblocks)

    # block 0: OS header placeholder (zero-filled 36-byte area)
    b0 = bytearray(blocksize)
    struct.pack_into(">I", b0, 0, 0)
    struct.pack_into(">I", b0, 4, blocksize)
    data[0:blocksize] = b0

    # block 1: kcvfh datafile header (kcbh.h: type@0, frmt@1)
    b1 = bytearray(blocksize)
    b1[0] = 0x0B                               # type (datafile header block)
    b1[1] = 2                                  # frmt (KCBH_FRMT8)
    struct.pack_into(endian + "I", b1, C.KCBH_OFFSETS["rdba"], ((rfn & 0x3FF) << 22) | 1)
    struct.pack_into(endian + "I", b1, C.KCBH_OFFSETS["bas"], 1)
    b1[C.KCBH_OFFSETS["seq"]] = 1
    # kcvfh fields
    struct.pack_into(endian + "I", b1, _off("acid"), 1)
    struct.pack_into(endian + "I", b1, _off("bsz"), blocksize)
    struct.pack_into(endian + "I", b1, _off("csq"), 1)
    struct.pack_into(endian + "H", b1, _off("typ"), 0x06)
    struct.pack_into(endian + "H", b1, _off("fno"), fno & 0xFFFF)
    struct.pack_into(endian + "I", b1, _off("cvn"), 0x0C000000)
    struct.pack_into(endian + "I", b1, _off("dbi"), dbi & 0xFFFFFFFF)
    struct.pack_into(endian + "I", b1, _off("swv"), 0)
    b1[_off("dbnx"):_off("dbnx") + 8] = dbname.encode("latin-1", "replace")[:8].ljust(8, b"\x00")
    struct.pack_into(endian + "I", b1, _off("rdb"), 0)
    struct.pack_into(endian + "I", b1, _off("fsz"), nblocks - 1)
    struct.pack_into(endian + "H", b1, _off("rfn"), rfn & 0xFFFF)
    struct.pack_into(endian + "H", b1, _off("tsn"), tsn & 0xFFFF)
    b1[_off("tnm"):_off("tnm") + 30] = tsname.encode("latin-1", "replace")[:30].ljust(30, b"\x00")
    struct.pack_into(endian + "Q", b1, _off("crs"), 1)
    struct.pack_into(endian + "Q", b1, _off("csc"), csc & 0xFFFFFFFFFFFFFFFF)
    struct.pack_into(endian + "I", b1, _off("cpc_time"), 100)
    ob1 = OracleBlock(bytes(b1), blocksize, endian)
    ob1.fix_tailchk()
    ob1.fix_checksum()
    data[blocksize:2 * blocksize] = ob1.data

    # data blocks 2..n-1
    for i in range(2, nblocks):
        blk = bytearray(blocksize)
        blk[0] = 2
        blk[1] = 0x02
        struct.pack_into(endian + "I", blk, C.KCBH_OFFSETS["rdba"], ((rfn & 0x3FF) << 22) | i)
        struct.pack_into(endian + "I", blk, C.KCBH_OFFSETS["bas"], csc & 0xFFFFFFFF)
        blk[C.KCBH_OFFSETS["seq"]] = 1
        struct.pack_into(endian + "I", blk, 20, 0x11111111 + i)
        ob = OracleBlock(bytes(blk), blocksize, endian)
        ob.fix_tailchk()
        ob.fix_checksum()
        data[i * blocksize:(i + 1) * blocksize] = ob.data

    path.write_bytes(bytes(data))
    return path


def make_temp_dir(prefix: str = "obf_test_") -> Path:
    return Path(tempfile.mkdtemp(prefix=prefix))


def write_block_bytes(path, block_no: int, data: bytes, blocksize: int = 8192) -> None:
    """Overwrite one block of an existing file."""
    path = Path(path)
    with open(str(path), "r+b") as f:
        f.seek(block_no * blocksize)
        f.write(data)


def read_block_bytes(path, block_no: int, blocksize: int = 8192) -> bytes:
    path = Path(path)
    with open(str(path), "rb") as f:
        f.seek(block_no * blocksize)
        return f.read(blocksize)


def add_row(path, block_no: int, obj: int, name: str, flag: int = 0x2C,
            lock: int = 0, blocksize: int = 8192, endian: str = ">",
            offset: int = 512) -> int:
    """Insert a TAB$-style row at a fixed offset of a block.

    Row layout used by DictRecovery._find_rows:
        [flag 1B][lock 1B][cols u16][obj id u32][name bytes .. NUL]
    """
    path = Path(path)
    data = bytearray(read_block_bytes(path, block_no, blocksize))
    cols = 2
    name_b = name.encode("latin-1", "replace") + b"\x00"
    payload = struct.pack(endian + "I", obj) + name_b
    row = bytes([flag, lock]) + struct.pack(endian + "H", cols) + payload
    data[offset:offset + len(row)] = row
    write_block_bytes(path, block_no, bytes(data), blocksize)
    return offset
