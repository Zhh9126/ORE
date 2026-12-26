"""Infer an Oracle column layout from raw row bytes when no DDL survives.

With SYSTEM gone there is no dictionary and often no CREATE TABLE either.
``SEGMENTS=1`` already reports how many columns each data object has, but an
operator still had to hand-write ``TYPES=...`` to get readable values.  This
module looks at the *raw* (undecoded) column bytes of a handful of rows and
proposes an Oracle internal type code per column.

The result is deliberately a **suggestion** with a confidence and a human
readable reason.  Nothing is applied unless the operator asks for ``INFER=1``,
and ambiguous shapes (inline LOB, mixed binary) stay on auto-detection instead
of being guessed.
"""
from __future__ import annotations

import struct
from typing import Dict, List, Optional, Sequence

from core import rowdata as R

TYPE_NAMES = {
    0: "AUTO", 1: "VARCHAR2", 2: "NUMBER", 12: "DATE", 23: "RAW",
    96: "CHAR", 100: "BINARY_FLOAT", 101: "BINARY_DOUBLE",
    109: "NCHAR", 112: "CLOB", 113: "BLOB",
    119: "NVARCHAR2", 180: "TIMESTAMP", 181: "TIMESTAMP_TZ",
    182: "INTERVAL_YM", 183: "INTERVAL_DS", 231: "TIMESTAMP_LTZ",
}

# Fixed-width binary shapes that cannot be told apart from RAW without a
# layout.  Real 11.2.0.4 bytes proved the encodings below, but INFER=1 still
# leaves these columns on RAW hex: guessing would manufacture business data.
_AMBIGUOUS_WIDTHS = {4: "BINARY_FLOAT", 8: "BINARY_DOUBLE",
                     5: "INTERVAL_YM", 11: "INTERVAL_DS"}


def _printable(v: bytes) -> bool:
    return all(0x20 <= b <= 0x7E or b in (0x09, 0x0A, 0x0D) for b in v)


def _is_number(v: bytes) -> bool:
    # A printable all-ASCII value ("123", "Y") is text, even though its
    # leading byte also fits Oracle's *negative* NUMBER exponent range.
    if _printable(v):
        return False
    if not R.looks_like_number(v):
        return False
    return not R.decode_oracle_number_str(v).startswith("0x")


def _is_timestamp(v: bytes) -> bool:
    return 8 <= len(v) <= 13 and R.looks_like_date(v[:7])


def _is_inline_lob(v: bytes, endian: str) -> bool:
    if len(v) < 4:
        return False
    try:
        ln = struct.unpack(endian + "I", v[:4])[0]
    except struct.error:
        return False
    return ln in (len(v) - 4, len(v) - 8) and 0 < ln <= 32767


def _classify(values: Sequence[bytes], endian: str) -> Dict[str, object]:
    n = len(values)
    if not n:
        return {"type": 0, "type_name": "AUTO", "confidence": 0.0,
                "reason": "no non-NULL samples", "samples": 0}

    dates = sum(1 for v in values if R.looks_like_date(v))
    stamps = sum(1 for v in values if _is_timestamp(v))
    numbers = sum(1 for v in values if _is_number(v))
    texts = sum(1 for v in values if R.looks_like_text(v))
    lobs = sum(1 for v in values if _is_inline_lob(v, endian))
    ascii_text = sum(1 for v in values if _printable(v))

    def out(code, conf, reason):
        return {"type": code, "type_name": TYPE_NAMES.get(code, str(code)),
                "confidence": conf, "reason": reason, "samples": n}

    if dates == n:
        return out(R.TYPE_DATE, 0.95,
                   "all %d samples match the 7-byte Oracle DATE layout" % n)
    if stamps == n:
        return out(R.TYPE_TIMESTAMP, 0.9,
                   "all %d samples match DATE + fraction bytes" % n)
    # NUMBER must not win over printable ASCII digits / codes.
    if ascii_text == n:
        return out(R.TYPE_VARCHAR2, 0.85,
                   "all %d samples are printable text" % n)
    if numbers == n:
        return out(R.TYPE_NUMBER, 0.9 if n >= 3 else 0.75,
                   "all %d samples decode as Oracle NUMBER" % n)
    if lobs == n:
        return out(0, 0.5,
                   "all %d samples look like inline LOB (CLOB/BLOB "
                   "indistinguishable) -> left on auto-detect" % n)
    if texts == n:
        return out(R.TYPE_VARCHAR2, 0.75,
                   "all %d samples are decodable text (non-ASCII charset)" % n)
    if texts / n >= 0.8:
        return out(R.TYPE_VARCHAR2, 0.55,
                   "%.0f%% of %d samples are text (mixed shapes)"
                   % (100.0 * texts / n, n))
    widths = {len(v) for v in values}
    if len(widths) == 1:
        w = widths.pop()
        if w in _AMBIGUOUS_WIDTHS:
            return out(R.TYPE_RAW, 0.4,
                       "%d samples are fixed %d-byte binary -> RAW hex; "
                       "%s / other fixed-width types need DDL= or TYPES="
                       % (n, w, _AMBIGUOUS_WIDTHS[w]))
    return out(R.TYPE_RAW, 0.4,
               "%d samples are binary / mixed -> RAW hex" % n)


def infer_column_types(
        raw_rows: Sequence[Sequence[Optional[bytes]]],
        endian: str = ">") -> List[Dict[str, object]]:
    """Return one layout suggestion per column position.

    ``raw_rows`` are undecoded row pieces (``RowPiece.cols``).  NULLs
    (``None`` / empty) are excluded from the evidence.  Chained row pieces
    are not reassembled here - the caller samples head pieces only.
    """
    if not raw_rows:
        return []
    width = max(len(r) for r in raw_rows)
    out: List[Dict[str, object]] = []
    for i in range(width):
        values = [bytes(v) for r in raw_rows if i < len(r)
                  for v in [r[i]] if v]
        item = _classify(values, endian)
        item["col"] = i
        item["name"] = "COL_%d" % i      # same name as Unloader's no-DDL header
        out.append(item)
    return out


def format_layout(layout: Sequence[Dict[str, object]]) -> str:
    lines = ["  col  type        conf   reason"]
    for c in layout:
        lines.append("  %-4s %-11s %-5s  %s"
                     % (c["name"], c["type_name"],
                        "%.2f" % float(c["confidence"]), c["reason"]))
    return "\n".join(lines)


def type_agreement(layout: Sequence[Dict[str, object]],
                   ddl_types: Sequence[int]) -> Dict[str, object]:
    """Compare an inferred layout with a DDL's declared type codes.

    AUTO (0) evidence is not counted, so a weak inference cannot manufacture
    agreement.  Returns {score, compared, matched}.
    """
    pairs = [(int(c["type"]), int(t)) for c, t in zip(layout, ddl_types)
             if int(c["type"]) != 0]
    if not pairs:
        return {"score": 0.0, "compared": 0, "matched": 0}
    matched = sum(1 for got, want in pairs if got == want)
    return {"score": round(matched / len(pairs), 3),
            "compared": len(pairs), "matched": matched}
