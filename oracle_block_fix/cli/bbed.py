"""BbedSession: BBED-compatible interactive block browser/editor.

Command semantics, messages and check codes mirror Oracle's BBED as
documented in the demo message source (bbedus.msg, shipped for re-linking
bbed since 9i - see $ORACLE_HOME/rdbms/demo):

    SET DBA/FILENAME/FILE/BLOCK/OFFSET/BLOCKSIZE/COUNT/WIDTH/IBASE/OBASE/MODE
    SHOW, MAP[/v], DUMP, PRINT[/x|d|u|o|c|n|t|i], EXAMINE[/Nuf],
    FIND[/x|d|u|o|c] [TOP|CURR], SUM [APPLY], VERIFY, MODIFY[/fmt],
    ASSIGN, COPY .. TO .., CORRUPT, PUSH, POP [ALL], UNDO, REVERT,
    INFO, HELP [cmd|ALL], QUIT

Key differences from BBED (documented, deliberate):
  * writes always go through the core BlockIO safety path (copy/bakblk
    protection + automatic before-image backup) - there is no silent
    in-place editing without a backup;
  * BROWSE is the default mode; SET MODE EDIT requires the classic password
    acknowledgment before any write command is accepted;
  * EXAMINE unit 'r' (Oracle row) and formats n/t/i reuse this tool's own
    kdr/NUMBER/DATE/rowid decoders.
"""
from __future__ import annotations

import os
import struct
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from core import constants as C
from core.blockio import BlockIO
from core.rowdata import (TableDataBlock, decode_column_value,
                          decode_oracle_date, decode_oracle_number_str,
                          ext_rowid)

# ---------------------------------------------------------------------------
# messages lifted from bbedus.msg
# ---------------------------------------------------------------------------
MSG_E_BLOCKSIZE = "illegal BLOCKSIZE (%s) specified"
MSG_E_BROWSE = "editing not allowed in BROWSE mode"
MSG_E_UNKNOWN_SYMBOL = "unknown symbol (%s)"
MSG_E_INVALID_OFFSET = "invalid offset specifier (%s)"
MSG_E_OUT_OF_RANGE_OFFSET = "out of range offset (%s)"
MSG_E_NO_ROW = "no row at this offset"
MSG_E_STACK_EMPTY = "location stack is empty"
MSG_E_SEARCH_NOT_FOUND = "search string not found"
MSG_E_ILLEGAL_DBA = "illegal or out of range DBA (File %s, Block %s)"
MSG_E_OUT_OF_RANGE_BLOCK = "out of range block number (%s)"
MSG_E_INCOMPLETE = "incomplete/malformed command"
MSG_E_INVALID_KEYWORD = "invalid keyword (%s)"
MSG_E_PASSWORD = "Invalid password. Please rerun utility with the correct password."
MSG_PASSWORD_PROMPT = "Password: "

VERIFY_CHECKS = (
    " Version is illegal\n",
    " Type out of range\n",
    " Type is zero\n",
    " Block number mismatch\n",
    " Sequence is zero\n",
    " Checksum is incorrect\n",
)

BBED_SYMBOLS: Dict[str, Tuple[int, int, str]] = {
    # kcbh (same byte offsets in every Oracle block) - per kcbh.h (DSI401):
    # type@0, frmt@1
    "kcbh.type":   (0, 1, "u8"),
    "kcbh.frmt":   (1, 1, "u8"),
    "kcbh.rdba":   (4, 4, "u32"),
    "kcbh.bas":    (8, 4, "u32"),
    "kcbh.wrp":    (12, 2, "u16"),
    "kcbh.seq":    (14, 1, "u8"),
    "kcbh.flg":    (15, 1, "u8"),
    "kcbh.chkval": (16, 2, "u16"),
    "kcbh.spare1": (18, 2, "u16"),
    # ktbbh
    "ktbbh.typ":   (20, 1, "u8"),
    "ktbbh.spare1": (21, 1, "u8"),
    "ktbbh.sid":   (22, 4, "u32"),
}

EDIT_COMMANDS = ("modify", "assign", "corrupt", "sum", "revert", "undo")

HELP_TEXT: Dict[str, str] = {
    "set": "SET DBA [ dba | file#, block# ]\n"
           "SET FILENAME 'filename'\nSET FILE file#\n"
           "SET BLOCK [+/-]block#\nSET OFFSET [ byte offset ]\n"
           "SET BLOCKSIZE bytes\nSET COUNT bytes_to_display\n"
           "SET WIDTH character_count\n"
           "SET IBASE [ HEX | OCT | DEC ]\nSET OBASE [ HEX | OCT | DEC ]\n"
           "SET MODE  [ BROWSE | EDIT ]",
    "show": "SHOW [ <SET parameter> | ALL ]",
    "map": "MAP[/v] [ DBA | FILENAME | FILE | BLOCK ]",
    "dump": "DUMP[/v] [ DBA | FILENAME | FILE | BLOCK | OFFSET | COUNT ]",
    "modify": "MODIFY[/x|d|u|o|c] numeric/character string\n"
              "      [ DBA | FILE | FILENAME | BLOCK | OFFSET ]",
    "assign": "ASSIGN[/x|d|u|o] <target spec>=<source spec>",
    "find": "FIND[/x|d|u|o|c] numeric/character string [ TOP | CURR ]",
    "print": "PRINT[/x|d|u|o|c|n|t|i] [ DBA | FILE | FILENAME | BLOCK | "
             "OFFSET ]",
    "examine": "EXAMINE[/Nuf] [ DBA | FILE | FILENAME | BLOCK | OFFSET ]",
    "push": "PUSH [ DBA | FILE | FILENAME | BLOCK | OFFSET ]",
    "pop": "POP [ALL]",
    "info": "INFO",
    "revert": "REVERT [ DBA | FILE | FILENAME | BLOCK ]",
    "sum": "SUM [ DBA | FILE | FILENAME | BLOCK ] [ APPLY ]",
    "undo": "UNDO",
    "verify": "VERIFY [ DBA | FILE | FILENAME | BLOCK ]",
    "help": "HELP [ <bbed command> | ALL ]",
    "copy": "COPY [ DBA | FILE | FILENAME | BLOCK ] TO "
            "[ DBA | FILE | FILENAME | BLOCK ]",
    "corrupt": "CORRUPT [ DBA | FILE | FILENAME | BLOCK ]",
    "examine_fmt": "u - a letter which specifies a unit size:\n"
                   "  b - b1, ub1 (byte)\n  h - b2, ub2 (half-word)\n"
                   "  w - b4, ub4(word)\n  r - Oracle table/index row\n"
                   "f - a letter which specifies a display format:\n"
                   "  x - hexadecimal\n  d - decimal\n  u - unsigned decimal\n"
                   "  o - octal\n  c - character (native)\n  n - Oracle number\n"
                   "  t - Oracle date\n  i - Oracle rowid",
}


def _parse_num(text: str, ibase: str) -> int:
    """Parse a number honouring the session input base (BBED IBASE)."""
    text = text.strip()
    try:
        if text.lower().startswith("0x"):
            return int(text, 16)
        if ibase == "HEX":
            return int(text, 16)
        if ibase == "OCT":
            return int(text, 8)
        return int(text, 10)
    except ValueError:
        raise C.ArgError("invalid number (%s)" % text)


class BbedSession:
    """One interactive BBED-like session over one or more datafiles."""

    def __init__(self, filenames: List[str], blocksize: int = 0,
                 mode: str = "BROWSE", password: Optional[str] = None):
        self.files: List[BlockIO] = []
        self.cur_file = 0
        self.block = 1
        self.offset = 0
        self.count = 512
        self.width = 79
        self.ibase = "DEC"
        self.obase = "HEX"
        self.mode = mode.upper()
        self.password = password
        self.find_string = b""
        self.find_offset = None
        self.stack: List[Tuple[int, int, int]] = []   # (file#, block, offset)
        self.undo_stack: List[Tuple[int, bytes]] = []  # (file#, before bytes)
        self.spool_path = ""
        for fn in filenames:
            io = BlockIO(fn, block_size=blocksize, force=True)
            io.open(unbuffered=True)   # interactive: always see fresh bytes
            self.files.append(io)
        self.blocksize = self.files[0].block_size if self.files else 8192

    # ------------------------------------------------------------- utilities
    def close(self) -> None:
        for io in self.files:
            io.close()

    @property
    def io(self) -> BlockIO:
        if not self.files:
            raise C.ObfIOError("no datafile specified")
        return self.files[self.cur_file]

    def _out(self, lines: List[str], text: str) -> None:
        lines.append(text)

    def _require_edit(self) -> None:
        if self.mode != "EDIT":
            raise C.ObfIOError(MSG_E_BROWSE)

    def _num_blocks(self) -> int:
        return self.io.num_blocks()

    def _read_block(self) -> bytes:
        return self.io.read_raw(self.block)

    def _odb(self, data: Optional[bytes] = None) -> Optional[TableDataBlock]:
        try:
            odb = TableDataBlock(data if data is not None else self._read_block(),
                                 self.blocksize, self.io.endian)
            return odb if odb.valid else None
        except C.ObfError:
            return None

    # ------------------------------------------------------------------ SET
    def _cmd_set(self, args: List[str], lines: List[str]) -> None:
        if not args:
            raise C.ArgError(MSG_E_INCOMPLETE)
        key = args[0].upper()
        rest = args[1:]
        if key == "DBA":
            if not rest:
                raise C.ArgError(MSG_E_INCOMPLETE)
            if "," in rest[0]:
                parts = rest[0].replace(",", " ").split()
            elif len(rest) >= 2:
                parts = rest[:2]
            else:
                raise C.ArgError(MSG_E_INCOMPLETE)
            fno, bno = int(parts[0]), int(parts[1])
            if not (0 <= fno < len(self.files)) or bno < 0:
                raise C.ArgError(MSG_E_ILLEGAL_DBA % (parts[0], parts[1]))
            self.cur_file, self.block = fno, bno
        elif key == "FILENAME":
            if not rest:
                raise C.ArgError(MSG_E_INCOMPLETE)
            name = rest[0].strip("'\"")
            for i, io in enumerate(self.files):
                if io.path.name == Path(name).name:
                    self.cur_file = i
                    return
            raise C.ObfIOError("unable to open file '%s'" % name)
        elif key == "FILE":
            if not rest:
                raise C.ArgError(MSG_E_INCOMPLETE)
            fno = int(rest[0])
            if not (0 <= fno < len(self.files)):
                raise C.ArgError(MSG_E_ILLEGAL_DBA % (rest[0], "0"))
            self.cur_file = fno
        elif key == "BLOCK":
            if not rest:
                raise C.ArgError(MSG_E_INCOMPLETE)
            bno = int(rest[0])
            if bno < 0 or bno >= self._num_blocks():
                raise C.ArgError(MSG_E_OUT_OF_RANGE_BLOCK % rest[0])
            self.block = bno
        elif key == "OFFSET":
            if not rest:
                raise C.ArgError(MSG_E_INCOMPLETE)
            self.offset = _parse_num(rest[0], self.ibase)
        elif key == "BLOCKSIZE":
            if not rest:
                raise C.ArgError(MSG_E_INCOMPLETE)
            bs = int(rest[0])
            if bs % 512 != 0:
                raise C.ArgError(MSG_E_BLOCKSIZE % rest[0])
            self._out(lines, "note: BLOCKSIZE is fixed per open file "
                             "(current: %d)" % self.blocksize)
        elif key == "COUNT":
            self.count = int(rest[0])
        elif key == "WIDTH":
            self.width = max(60, min(300, int(rest[0])))
        elif key == "IBASE":
            self.ibase = rest[0].upper()
        elif key == "OBASE":
            self.obase = rest[0].upper()
        elif key == "MODE":
            if not rest:
                raise C.ArgError(MSG_E_INCOMPLETE)
            want = rest[0].upper()
            if want == "EDIT":
                self._enter_edit(lines)
                return
            self.mode = "BROWSE"
        else:
            raise C.ArgError(MSG_E_INVALID_KEYWORD % args[0])

    def _enter_edit(self, lines: List[str]) -> None:
        self._out(lines, MSG_PASSWORD_PROMPT.rstrip(": "))
        supplied = self.password
        if supplied is None:
            supplied = input(MSG_PASSWORD_PROMPT)
        if supplied.strip() != "bbed":
            raise C.ObfIOError(MSG_E_PASSWORD)
        self.mode = "EDIT"

    # ----------------------------------------------------------------- SHOW
    def _cmd_show(self, lines: List[str]) -> None:
        self._out(lines, "     FILENAME   %s" % self.io.path)
        self._out(lines, "     MODE       %s" % self.mode)
        self._out(lines, "     CURRENT    DBA %d, block %d, offset %d"
                  % (self.cur_file, self.block, self.offset))
        self._out(lines, "     BLOCKSIZE  %d" % self.blocksize)
        self._out(lines, "     COUNT      %d" % self.count)
        self._out(lines, "     WIDTH      %d" % self.width)
        self._out(lines, "     IBASE      %s" % self.ibase)
        self._out(lines, "     OBASE      %s" % self.obase)

    # ------------------------------------------------------------------ MAP
    def _cmd_map(self, args: List[str], lines: List[str]) -> None:
        data = self._read_block()
        ob = self._odb()
        self._out(lines, "Block %d  rdba=0x%08X  type=0x%02X"
                  % (self.block, struct.unpack_from(self.io.endian + "I",
                                                    data, 4)[0], data[1]))
        if ob is None:
            self._out(lines, "  (not a transactional table block - "
                             "raw layout only)")
            return
        self._out(lines, "  kcbh   @0x000  (20 bytes)")
        self._out(lines, "  ktbbh  @0x014  typ=%d sid=%d itc=%d"
                  % (ob.typ, ob.sid, ob.itc))
        self._out(lines, "    itl  @0x%03X  (%d x 24 bytes)"
                  % (ob.itl_off, ob.itc))
        self._out(lines, "  ktbdb  @0x%03X  fsbo=0x%X fseo=0x%X"
                  % (ob.ktbdb_off, ob.fsbo, ob.fseo))
        self._out(lines, "  rowdir @0x%03X  ntab=%d rows=%d"
                  % (ob.rowdir_off, ob.ntab,
                     sum(t["nrow"] for t in ob.tables)))
        base = ob.rowdir_off + 1
        for t in ob.tables:
            base += 4 + 2 * (t["nrow"] + 1)
        self._out(lines, "  data   @0x%03X .. 0x%X"
                  % (base, self.blocksize - 4))
        for row in ob.rows[:8]:
            self._out(lines, "    row slot=%d off=0x%03X tl=%d cc=%d %s%s"
                      % (row.slot, row.offset, row.length, row.cc,
                         row.flags_str(),
                         " DELETED" if row.deleted else ""))
        if len(ob.rows) > 8:
            self._out(lines, "    ... %d more row(s)" % (len(ob.rows) - 8))

    # ----------------------------------------------------------------- DUMP
    def _cmd_dump(self, args: List[str], lines: List[str]) -> None:
        self._apply_positional_dba(args)
        data = self._read_block()
        start = self.offset
        count = min(self.count, len(data) - start)
        if count <= 0:
            raise C.ArgError(MSG_E_OUT_OF_RANGE_OFFSET % self.offset)
        for line in C.format_hexdump(data[start:start + count],
                                     base_offset=start):
            self._out(lines, line)

    # ---------------------------------------------------------------- PRINT
    def _resolve_target(self, args: List[str]) -> Tuple[int, int, int, str]:
        """Return (file#, block#, offset, symbol_name) from target spec."""
        fno, bno = self.cur_file, self.block
        off = self.offset
        symbol = ""
        i = 0
        while i < len(args):
            a = args[i].upper()
            if a == "DBA" and i + 1 < len(args):
                parts = args[i + 1].replace(",", " ").split()
                fno, bno = int(parts[0]), int(parts[1])
                i += 2
                continue
            if a == "FILE" and i + 1 < len(args):
                fno = int(args[i + 1])
                i += 2
                continue
            if a == "BLOCK" and i + 1 < len(args):
                bno = int(args[i + 1])
                i += 2
                continue
            if a == "OFFSET" and i + 1 < len(args):
                off = int(args[i + 1], 0)
                i += 2
                continue
            symbol = args[i].lower()
            break
        return fno, bno, off, symbol

    def _symbol_value(self, data: bytes, symbol: str
                      ) -> Tuple[int, int, int, str]:
        """Resolve a symbol -> (offset, size, kind, value_str)."""
        if symbol in BBED_SYMBOLS:
            off, size, kind = BBED_SYMBOLS[symbol]
            fmt = self.io.endian + {"u8": "B", "u16": "H", "u32": "I"}[kind]
            val = struct.unpack_from(fmt, data, off)[0]
            return off, size, kind, str(val)
        odb = self._odb(data)
        if odb is None:
            raise C.ArgError(MSG_E_UNKNOWN_SYMBOL % symbol)
        if symbol == "ktbdb.fsbo":
            return odb.ktbdb_off + 2, 2, "u16", str(odb.fsbo)
        if symbol == "ktbdb.fseo":
            return odb.ktbdb_off + 4, 2, "u16", str(odb.fseo)
        if symbol == "ktbdb.avsp":
            return odb.ktbdb_off + 6, 2, "u16", "0"
        if symbol.startswith("kdrh.row") and "." in symbol:
            try:
                idx = int(symbol.rsplit(".", 1)[1])
                row = odb.rows[idx]
            except (ValueError, IndexError):
                raise C.ArgError(MSG_E_NO_ROW)
            return row.offset, 1, "u8", "tl=%d cc=%d %s" % (
                row.length, row.cc, row.flags_str())
        raise C.ArgError(MSG_E_UNKNOWN_SYMBOL % symbol)

    def _cmd_print(self, args: List[str], lines: List[str]) -> None:
        fmt = self._take_fmt(args, default="x")
        fno, bno, off, symbol = self._resolve_target(args)
        data = self._read_block() if (fno == self.cur_file
                                      and bno == self.block) else \
            self.files[fno].read_raw(bno)
        if symbol:
            off, size, kind, val = self._symbol_value(data, symbol)
            self._out(lines, "%s = %s" % (symbol, val))
            return
        self._print_raw(data, off, fmt, lines)

    def _print_raw(self, data: bytes, off: int, fmt: str, lines: List[str]) -> None:
        if off >= len(data):
            raise C.ArgError(MSG_E_OUT_OF_RANGE_OFFSET % off)
        if fmt == "n":
            window = data[off:off + 21]
            self._out(lines, "%s" % decode_oracle_number_str(window))
            return
        if fmt == "t":
            self._out(lines, decode_oracle_date(data[off:off + 7]))
            return
        if fmt == "i":
            # internal 10-byte rowid: obj#(4) + file#(2) + block#(4)
            raw = data[off:off + 10]
            if len(raw) < 10:
                raise C.ArgError(MSG_E_OUT_OF_RANGE_OFFSET % off)
            objd = struct.unpack_from(">I", raw, 0)[0]
            rfile = struct.unpack_from(">H", raw, 4)[0]
            block = struct.unpack_from(">I", raw, 6)[0]
            self._out(lines, ext_rowid(objd, rfile, block, 0))
            return
        size = {"x": 1, "d": 1, "u": 1, "o": 1, "c": 1}[fmt]
        b = data[off]
        if fmt == "x":
            self._out(lines, "%02x" % b)
        elif fmt == "d":
            self._out(lines, "%d" % struct.unpack("b", bytes([b]))[0])
        elif fmt == "u":
            self._out(lines, "%d" % b)
        elif fmt == "o":
            self._out(lines, "%o" % b)
        elif fmt == "c":
            self._out(lines, chr(b) if 32 <= b < 127 else ".")

    # -------------------------------------------------------------- EXAMINE
    def _cmd_examine(self, args: List[str], lines: List[str]) -> None:
        count, unit, fmt = 1, "b", "x"
        fmt_given = False
        if args and args[0].startswith("/"):
            spec = args.pop(0)[1:]
            digits = ""
            i = 0
            while i < len(spec) and spec[i].isdigit():
                digits += spec[i]
                i += 1
            if digits:
                count = int(digits)
            if i < len(spec):
                unit = spec[i]
                i += 1
            if i < len(spec):
                fmt = spec[i]
                fmt_given = True
            if unit not in ("b", "h", "w", "r"):
                raise C.ArgError(MSG_E_INVALID_KEYWORD % ("/" + spec))
        fno, bno, off, symbol = self._resolve_target(args)
        data = self._read_block() if (fno == self.cur_file
                                      and bno == self.block) else \
            self.files[fno].read_raw(bno)
        if unit == "r":
            odb = self._odb(data)
            if odb is None or not odb.rows:
                raise C.ArgError(MSG_E_NO_ROW)
            # rows are mixed-type: default to per-column auto-detection,
            # an explicit format (n/t/c/...) is applied to every column
            col_fmt = fmt if fmt_given else "auto"
            for row in odb.rows[:count or len(odb.rows)]:
                vals = [self._fmt_cell(raw, col_fmt) for raw in row.cols]
                self._out(lines, "slot=%d off=0x%03X fb=%s: %s"
                          % (row.slot, row.offset, row.flags_str(),
                             " | ".join(vals)))
            return
        sizes = {"b": 1, "h": 2, "w": 4}
        size = sizes[unit]
        for k in range(count):
            o = off + k * size
            if o + size > len(data):
                break
            self._out(lines, "%06x  %s" % (o, self._fmt_bytes(
                data[o:o + size], fmt)))

    def _fmt_cell(self, raw, fmt: str) -> str:
        if raw is None or raw == b"":
            return "NULL"
        if fmt == "n":
            return decode_oracle_number_str(raw)
        if fmt == "t":
            return decode_oracle_date(raw) if len(raw) >= 7 else "0x" + raw.hex()
        if fmt == "c":
            return raw.decode("utf-8", "replace")
        if fmt == "auto":
            return decode_column_value(raw)
        return "0x" + raw.hex()

    def _fmt_bytes(self, data: bytes, fmt: str) -> str:
        if fmt == "x":
            return data.hex()
        if fmt == "d":
            return str(int.from_bytes(data, self.io.endian, signed=True))
        if fmt == "u":
            return str(int.from_bytes(data, self.io.endian))
        if fmt == "o":
            return oct(int.from_bytes(data, self.io.endian))
        if fmt == "c":
            return "".join(chr(b) if 32 <= b < 127 else "." for b in data)
        return data.hex()

    # ----------------------------------------------------------------- FIND
    def _take_fmt(self, args: List[str], default: str) -> str:
        if args and args[0].startswith("/"):
            return args.pop(0)[1:] or default
        return default

    def _cmd_find(self, args: List[str], lines: List[str]) -> None:
        fmt = self._take_fmt(args, default="c")
        if not args:
            raise C.ArgError(MSG_E_INCOMPLETE)
        token = args[0]
        top = bool(args[1:2] and args[1].upper() == "TOP")
        if fmt == "c":
            needle = token.encode("latin-1")
        elif fmt == "x":
            needle = bytes.fromhex(token)
        else:
            val = int(token, {"d": 10, "u": 10, "o": 8}[fmt])
            needle = val.to_bytes(max(1, (val.bit_length() + 7) // 8),
                                  self.io.endian)
        self.find_string = needle
        data = self._read_block()
        start = 0 if top else (self.offset + 1 if self.find_offset is not None
                               else self.offset)
        pos = data.find(needle, start)
        if pos < 0:
            raise C.ObfIOError(MSG_E_SEARCH_NOT_FOUND)
        self.offset = pos
        self.find_offset = pos
        self._out(lines, "found at offset %d (0x%04X)" % (pos, pos))

    # ------------------------------------------------------------------ SUM
    def _cmd_sum(self, args: List[str], lines: List[str]) -> None:
        apply = bool(args and args[-1].upper() == "APPLY")
        data = self._read_block()
        ob = self.io.read_block(self.block)
        computed = ob.compute_checksum()
        self._out(lines, "Checksum value: 0x%04X" % ob.chkval)
        self._out(lines, "Checksum calculated: 0x%04X" % computed)
        if apply:
            self._require_edit()
            original = data
            ob.fix_checksum()
            self.undo_stack.append((self.cur_file, original))
            self.io.backup_block(self.block, original)
            self.io.write_block(self.block, ob.data, backup=False)
            self._out(lines, "Checksum applied: 0x%04X" % ob.chkval)

    # --------------------------------------------------------------- VERIFY
    def _cmd_verify(self, args: List[str], lines: List[str]) -> None:
        self._apply_positional_dba(args)
        data = self._read_block()
        problems: List[str] = []
        # kcbh.h: type@0, frmt@1; frmt = 2 for Oracle8+
        if data[1] != 2:
            problems.append(VERIFY_CHECKS[0])
        btype = data[0]
        if btype == 0:
            problems.append(VERIFY_CHECKS[2])
        elif btype not in C.BLOCK_TYPES:
            problems.append(VERIFY_CHECKS[1])
        rdba = struct.unpack_from(self.io.endian + "I", data, 4)[0]
        if (rdba & 0x3FFFFF) != self.block:
            problems.append(VERIFY_CHECKS[3])
        # seq: 0xFF marks a corrupt block; 0 means non-logged changes (legal)
        if data[14] == 0xFF:
            problems.append(VERIFY_CHECKS[4])
        ob = self.io.read_block(self.block)
        if not ob.check_checksum():
            problems.append(VERIFY_CHECKS[5])
        if problems:
            self._out(lines, "Block %d is corrupt" % self.block)
            for p in problems:
                self._out(lines, p.rstrip("\n"))
        else:
            self._out(lines, "Block %d is OK" % self.block)

    # --------------------------------------------------------------- MODIFY
    def _cmd_modify(self, args: List[str], lines: List[str]) -> None:
        self._require_edit()
        fmt = self._take_fmt(args, default="c")
        if not args:
            raise C.ArgError(MSG_E_INCOMPLETE)
        token = args[0]
        fno, bno, off, symbol = self._resolve_target(args[1:])
        self.cur_file, self.block = fno, bno
        data = self._read_block()
        size = None
        if symbol:
            off, size, kind, _ = self._symbol_value(data, symbol)
        new_bytes = self._encode_value(token, fmt, size)
        original = data
        patched = data[:off] + new_bytes + data[off + len(new_bytes):]
        if len(patched) != len(data):
            raise C.ArgError(MSG_E_OUT_OF_RANGE_OFFSET % off)
        self.undo_stack.append((self.cur_file, original))
        self.io.backup_block(self.block, original)
        self.io.write_block(self.block, patched, backup=False)
        self._out(lines, "modified %d byte(s) at offset %d (0x%04X)"
                  % (len(new_bytes), off, off))
        self.offset = off

    def _encode_value(self, token: str, fmt: str, size: Optional[int]) -> bytes:
        if fmt == "c":
            return token.encode("latin-1")
        base = {"x": 16, "d": 10, "u": 10, "o": 8}[fmt]
        val = int(token, base)
        nbytes = size if size else max(1, (val.bit_length() + 7) // 8)
        return val.to_bytes(nbytes, self.io.endian, signed=False)

    # --------------------------------------------------------------- ASSIGN
    def _cmd_assign(self, args: List[str], lines: List[str]) -> None:
        self._require_edit()
        text = " ".join(args)
        if "=" not in text:
            raise C.ArgError(MSG_E_INCOMPLETE)
        target, value = text.split("=", 1)
        target = target.strip().lower()
        value = value.strip()
        data = self._read_block()
        off, size, kind, _ = self._symbol_value(data, target)
        val = _parse_num(value, self.ibase)
        fmt = self.io.endian + {"u8": "B", "u16": "H", "u32": "I"}[kind]
        maxv = {"u8": 0xFF, "u16": 0xFFFF, "u32": 0xFFFFFFFF}[kind]
        if not (0 <= val <= maxv):
            raise C.ArgError("unable to assign: (%s) is out of range (%d, %d)"
                             % (value, 0, maxv))
        self.undo_stack.append((self.cur_file, data))
        patched = data[:off] + struct.pack(fmt, val) + data[off + size:]
        self.io.backup_block(self.block, data)
        self.io.write_block(self.block, patched, backup=False)
        self._out(lines, "%s = %d" % (target, val))

    # ----------------------------------------------------------------- COPY
    def _cmd_copy(self, args: List[str], lines: List[str]) -> None:
        self._require_edit()
        if "TO" not in [a.upper() for a in args]:
            raise C.ArgError(MSG_E_INCOMPLETE)
        to_idx = [a.upper() for a in args].index("TO")
        src_f, src_b, _, _ = self._resolve_target(args[:to_idx])
        dst_f, dst_b, _, _ = self._resolve_target(args[to_idx + 1:])
        src_data = self.files[src_f].read_raw(src_b)
        original = self.files[dst_f].read_raw(dst_b)
        self.undo_stack.append((dst_f, original))
        self.files[dst_f].backup_block(dst_b, original)
        self.files[dst_f].write_block(dst_b, src_data, backup=False)
        self._out(lines, "copied file %d block %d -> file %d block %d"
                  % (src_f, src_b, dst_f, dst_b))

    # -------------------------------------------------------------- CORRUPT
    def _cmd_corrupt(self, args: List[str], lines: List[str]) -> None:
        self._require_edit()
        self._apply_positional_dba(args)
        data = self._read_block()
        original = data
        self.undo_stack.append((self.cur_file, original))
        patched = bytearray(data)
        struct.pack_into(self.io.endian + "I", patched, len(data) - 4,
                         0xDEADBEEF)
        struct.pack_into(self.io.endian + "H", patched, 16, 0)
        self.io.backup_block(self.block, original)
        self.io.write_block(self.block, bytes(patched), backup=False)
        self._out(lines, "block %d marked corrupt" % self.block)

    # ------------------------------------------------------- PUSH/POP/UNDO
    def _cmd_push(self, args: List[str], lines: List[str]) -> None:
        fno, bno, off, _ = self._resolve_target(args)
        self.stack.append((fno, bno, off))
        self._out(lines, "pushed (file=%d block=%d offset=%d)"
                  % (fno, bno, off))

    def _cmd_pop(self, args: List[str], lines: List[str]) -> None:
        if args and args[0].upper() == "ALL":
            n = len(self.stack)
            self.stack.clear()
            self._out(lines, "popped %d location(s)" % n)
            return
        if not self.stack:
            raise C.ObfIOError(MSG_E_STACK_EMPTY)
        fno, bno, off = self.stack.pop()
        self.cur_file, self.block, self.offset = fno, bno, off
        self._out(lines, "file=%d block=%d offset=%d" % (fno, bno, off))

    def _cmd_undo(self, lines: List[str]) -> None:
        if not self.undo_stack:
            raise C.ObfIOError("nothing to undo")
        fno, before = self.undo_stack.pop()
        self.files[fno].write_block(self.block, before, backup=False)
        self._out(lines, "undo: block %d of file %d restored (before-image)"
                  % (self.block, fno))

    def _cmd_revert(self, args: List[str], lines: List[str]) -> None:
        self._require_edit()
        self._apply_positional_dba(args)
        bakdir = self.io.bakdir
        prefix = "%s_blk%d_" % (self.io.path.stem, self.block)
        cands = sorted(bakdir.glob(prefix + "*.bin")) if bakdir.exists() else []
        if not cands:
            raise C.ObfIOError("no backup found for block %d" % self.block)
        latest = cands[-1]
        data = latest.read_bytes()
        self.io.write_block(self.block, data, backup=False)
        self._out(lines, "reverted block %d from %s" % (self.block, latest))

    # ----------------------------------------------------------------- INFO
    def _cmd_info(self, lines: List[str]) -> None:
        for i, io in enumerate(self.files):
            mark = "*" if i == self.cur_file else " "
            self._out(lines, "%s V-1 File #%d  %s  (%d blocks, bsz=%d)"
                      % (mark, i, io.path, io.num_blocks(), io.block_size))

    # ----------------------------------------------------------------- HELP
    def _cmd_help(self, args: List[str], lines: List[str]) -> None:
        if not args:
            self._out(lines, HELP_TEXT["set"])
            return
        if args[0].upper() == "ALL":
            for k in ("set", "show", "map", "dump", "modify", "assign",
                      "find", "print", "examine", "push", "pop", "info",
                      "revert", "sum", "undo", "verify", "help", "copy",
                      "corrupt"):
                self._out(lines, HELP_TEXT[k])
            return
        key = args[0].lower()
        text = HELP_TEXT.get(key)
        if text is None:
            raise C.ArgError(MSG_E_UNKNOWN_SYMBOL % args[0])
        self._out(lines, text)
        if key == "examine":
            self._out(lines, HELP_TEXT["examine_fmt"])

    # ------------------------------------------------------------ dispatcher
    def _apply_positional_dba(self, args: List[str]) -> None:
        """Handle optional 'DBA f,b' / 'BLOCK n' / 'FILE n' prefixes in place."""
        i = 0
        while i < len(args):
            a = args[i].upper()
            if a == "DBA" and i + 1 < len(args):
                parts = args[i + 1].replace(",", " ").split()
                self.cur_file, self.block = int(parts[0]), int(parts[1])
                args.pop(i)
                args.pop(i)
                continue
            if a == "FILE" and i + 1 < len(args):
                self.cur_file = int(args[i + 1])
                args.pop(i)
                args.pop(i)
                continue
            if a == "BLOCK" and i + 1 < len(args):
                self.block = int(args[i + 1])
                args.pop(i)
                args.pop(i)
                continue
            i += 1

    def execute(self, line: str) -> List[str]:
        """Execute one command line; returns output lines (no trailing NL)."""
        lines: List[str] = []
        parts = line.strip().split()
        if not parts:
            return lines
        cmd = parts[0].lower()
        args = parts[1:]
        try:
            if cmd in ("quit", "exit"):
                self._out(lines, "quit")
            elif cmd == "set":
                self._cmd_set(args, lines)
            elif cmd == "show":
                self._cmd_show(lines)
            elif cmd == "map":
                self._cmd_map(args, lines)
            elif cmd == "dump":
                self._cmd_dump(args, lines)
            elif cmd == "print":
                self._cmd_print(args, lines)
            elif cmd == "examine":
                self._cmd_examine(args, lines)
            elif cmd == "find":
                self._cmd_find(args, lines)
            elif cmd == "sum":
                self._cmd_sum(args, lines)
            elif cmd == "verify":
                self._cmd_verify(args, lines)
            elif cmd == "modify":
                self._cmd_modify(args, lines)
            elif cmd == "assign":
                self._cmd_assign(args, lines)
            elif cmd == "copy":
                self._cmd_copy(args, lines)
            elif cmd == "corrupt":
                self._cmd_corrupt(args, lines)
            elif cmd == "push":
                self._cmd_push(args, lines)
            elif cmd == "pop":
                self._cmd_pop(args, lines)
            elif cmd == "undo":
                self._cmd_undo(lines)
            elif cmd == "revert":
                self._cmd_revert(args, lines)
            elif cmd == "info":
                self._cmd_info(lines)
            elif cmd == "help":
                self._cmd_help(args, lines)
            else:
                raise C.ArgError(MSG_E_INVALID_KEYWORD % parts[0])
        except C.ObfError as e:
            self._out(lines, "BBED-00%03d: %s" % (getattr(e, "code", 1),
                                                  e.message))
        except (ValueError, IndexError) as e:
            self._out(lines, "BBED-00203: %s (%s)"
                      % (MSG_E_INCOMPLETE, e))
        return lines

    def repl(self) -> int:
        """Interactive read-eval-print loop (reads stdin until QUIT/EOF)."""
        import sys
        print("ORACLE BLOCK FIX - BBED-compatible browser/editor "
              "(BROWSE mode; SET MODE EDIT to enable writes)")
        while True:
            try:
                line = input("BBED> ")
            except EOFError:
                break
            except KeyboardInterrupt:
                print()
                continue
            for out in self.execute(line):
                print(out)
            if line.strip().lower() in ("quit", "exit"):
                break
        return C.EXIT_OK
