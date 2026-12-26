"""Parse a CREATE TABLE statement into column names + Oracle type codes.

When the SYSTEM tablespace is gone there is no dictionary to translate the
raw row bytes.  The operator usually still has the original DDL; this module
turns it into the decoding layout for the cold datafile.

Deliberately conservative: an unrecognised type falls back to auto-detection
(type code 0) with an explicit warning, instead of being silently decoded
with the wrong format.
"""
from __future__ import annotations

import os
import re
from typing import Dict, List, Optional, Tuple

from core import constants as C
from core import rowdata as R

_CONSTRAINT_WORDS = {
    "CONSTRAINT", "PRIMARY", "UNIQUE", "CHECK", "FOREIGN", "KEY",
    "INDEX", "EXCLUDE", "PERIOD", "SUPPLEMENTAL",
}

# Words that end the type expression inside one column definition.
_CLAUSE_STOP = {
    "DEFAULT", "NOT", "NULL", "PRIMARY", "UNIQUE", "CHECK", "REFERENCES",
    "CONSTRAINT", "ENABLE", "DISABLE", "GENERATED", "COLLATE", "COMMENT",
    "VISIBLE", "INVISIBLE", "AS", "VIRTUAL", "ON", "IDENTITY",
}

# Longest prefixes first - TIMESTAMP WITH ... must win over TIMESTAMP.
_TYPE_MAP: List[Tuple[Tuple[str, ...], int]] = [
    (("TIMESTAMP", "WITH", "LOCAL", "TIME", "ZONE"), R.TYPE_TIMESTAMP_LTZ),
    (("TIMESTAMP", "WITH", "TIME", "ZONE"), R.TYPE_TIMESTAMP_TZ),
    (("NATIONAL", "CHARACTER", "VARYING"), R.TYPE_NVARCHAR2),
    (("NATIONAL", "CHAR", "VARYING"), R.TYPE_NVARCHAR2),
    (("CHARACTER", "VARYING"), R.TYPE_VARCHAR2),
    (("DOUBLE", "PRECISION"), R.TYPE_NUMBER),
    (("LONG", "RAW"), R.TYPE_LONG_RAW),
    (("INTERVAL", "YEAR", "TO", "MONTH"), R.TYPE_INTERVAL_YM),
    (("INTERVAL", "DAY", "TO", "SECOND"), R.TYPE_INTERVAL_DS),
    (("BINARY_DOUBLE",), R.TYPE_BINARY_DOUBLE),
    (("BINARY_FLOAT",), R.TYPE_BINARY_FLOAT),
    (("BINARY", "DOUBLE"), R.TYPE_BINARY_DOUBLE),
    (("BINARY", "FLOAT"), R.TYPE_BINARY_FLOAT),
    (("NVARCHAR2",), R.TYPE_NVARCHAR2),
    (("NVARCHAR",), R.TYPE_NVARCHAR2),
    (("VARCHAR2",), R.TYPE_VARCHAR2),
    (("VARCHAR",), R.TYPE_VARCHAR2),
    (("NUMBER",), R.TYPE_NUMBER),
    (("NUMERIC",), R.TYPE_NUMBER),
    (("DECIMAL",), R.TYPE_NUMBER),
    (("DEC",), R.TYPE_NUMBER),
    (("INTEGER",), R.TYPE_NUMBER),
    (("INT",), R.TYPE_NUMBER),
    (("SMALLINT",), R.TYPE_NUMBER),
    (("FLOAT",), R.TYPE_NUMBER),
    (("REAL",), R.TYPE_NUMBER),
    (("DATE",), R.TYPE_DATE),
    (("TIMESTAMP",), R.TYPE_TIMESTAMP),
    (("CHAR",), R.TYPE_CHAR),
    (("NCHAR",), R.TYPE_NCHAR),
    (("CLOB",), R.TYPE_CLOB),
    (("NCLOB",), R.TYPE_CLOB),
    (("BLOB",), R.TYPE_BLOB),
    (("RAW",), R.TYPE_RAW),
    (("LONG",), R.TYPE_LONG),
]


def _strip_comments(text: str) -> str:
    text = re.sub(r"/\*.*?\*/", " ", text, flags=re.S)
    return re.sub(r"--[^\n]*", " ", text)


def _find_body(text: str) -> Tuple[str, str]:
    m = re.search(r"\bCREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?(.+?)\s*\(",
                  text, re.I | re.S)
    if not m:
        raise ValueError("no CREATE TABLE ( ... ) found")
    raw_name = m.group(1).strip()
    # schema-qualified / quoted: "APP"."MIME_TYPES" -> MIME_TYPES
    toks = re.findall(r'"([^"]+)"|`([^`]+)`|([A-Za-z_$#][\w$#]*)',
                      raw_name)
    name = next((a or b or c for a, b, c in reversed(toks)), raw_name)
    start = m.end() - 1
    depth = 0
    quote: Optional[str] = None
    i = start
    while i < len(text):
        ch = text[i]
        if quote:
            if ch == quote:
                if i + 1 < len(text) and text[i + 1] == quote:
                    i += 2
                    continue
                quote = None
        elif ch in ("'", '"'):
            quote = ch
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                return name, text[start + 1:i]
        i += 1
    raise ValueError("unbalanced parentheses in CREATE TABLE")


def _split_top_level(body: str) -> List[str]:
    parts: List[str] = []
    buf: List[str] = []
    depth = 0
    quote: Optional[str] = None
    for ch in body:
        if quote:
            buf.append(ch)
            if ch == quote:
                quote = None
        elif ch in ("'", '"'):
            quote = ch
            buf.append(ch)
        elif ch == "(":
            depth += 1
            buf.append(ch)
        elif ch == ")":
            depth -= 1
            buf.append(ch)
        elif ch == "," and depth == 0:
            parts.append("".join(buf))
            buf = []
        else:
            buf.append(ch)
    if buf:
        parts.append("".join(buf))
    return [p.strip() for p in parts if p.strip()]


def _col_def(part: str):
    """Return (name, type_code, type_text) or None for a table constraint."""
    m = (re.match(r'"([^"]+)"\s*(.*)', part, re.S)
         if part.startswith('"')
         else re.match(r"([A-Za-z_$#][\w$#]*)\s*(.*)", part, re.S))
    if not m:
        return None
    name, rest = m.group(1), m.group(2).strip()
    if name.upper() in _CONSTRAINT_WORDS:
        return None
    # VARCHAR2(400) / NUMBER(19,2) / TIMESTAMP(6) WITH TIME ZONE /
    # INTERVAL DAY(2) TO SECOND(6): drop every parenthesised precision
    # before tokenising the type name (INTERVAL carries two of them).
    rest = re.sub(r"\([^)]*\)", " ", rest)
    type_words: List[str] = []
    for word in rest.split():
        upper = word.upper().rstrip(",;")
        if upper in _CLAUSE_STOP:
            break
        type_words.append(upper)
    for key, code in _TYPE_MAP:
        if tuple(type_words[:len(key)]) == key:
            return name, code, " ".join(type_words)
    return name, 0, " ".join(type_words) or "?"


def parse_ddl(source: str) -> Dict[str, object]:
    """Parse DDL text (or a path to a .sql file) into a decoding layout.

    Returns {"name", "columns", "types", "warnings"}.  Raises C.ArgError
    when no column definitions can be extracted - the exact error contract
    an operator needs when the DDL is not the final version.
    """
    try:
        is_file = bool(source) and os.path.isfile(source)
    except (OSError, ValueError):
        is_file = False
    if is_file:
        with open(source, encoding="utf-8", errors="replace") as fh:
            text = fh.read()
    else:
        text = str(source or "")
    text = _strip_comments(text)
    try:
        name, body = _find_body(text)
    except ValueError as e:
        raise C.ArgError("Error: DDL parse failed: %s" % e)
    columns: List[str] = []
    types: List[int] = []
    warnings: List[str] = []
    for part in _split_top_level(body):
        col = _col_def(part)
        if col is None:
            continue
        cname, code, type_text = col
        columns.append(cname)
        types.append(code)
        if code == 0:
            warnings.append("column %s: unsupported type %r -> "
                            "auto-detection (verify before import)"
                            % (cname, type_text))
    if not columns:
        raise C.ArgError("Error: DDL contains no column definitions "
                         "(expected standard CREATE TABLE with column list)")
    return {"name": name, "columns": columns, "types": types,
            "warnings": warnings}
