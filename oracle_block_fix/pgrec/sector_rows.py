"""Recover one trusted 8 KiB KES security or experimental Astore v5 page.

Input captures are (page-relative byte offset, bytes) from one snapshot.
Only complete 512-byte sectors are used. The caller supplies the expected
page digest and physical Column list. Output is evidence, not MVCC visibility.
"""
import hashlib
from itertools import product
import re

from pgrec.astore import _page
from pgrec.pages import BLOCKSZ, Page, HEAP_HASEXTERNAL
from pgrec.recover import RowDecoder


def assemble(captures, digest):
    if not 1 <= len(captures) <= 64 or not re.fullmatch("[a-f0-9]{64}", digest):
        raise ValueError("invalid captures or digest")
    sectors = [{} for _ in range(BLOCKSZ//512)]
    for source, (offset, raw) in enumerate(captures):
        if (type(offset) is not int or offset < 0 or not isinstance(raw, bytes)
                or not raw or offset+len(raw) > BLOCKSZ):
            raise ValueError("invalid page slice")
        for i in range((offset+511)//512, (offset+len(raw))//512):
            start = i*512-offset
            sectors[i].setdefault(raw[start:start+512], []).append(source)
    gaps = [i for i, versions in enumerate(sectors) if not versions]
    if gaps:
        raise ValueError("missing sectors %s" % gaps)
    choices = [sorted(v, key=lambda block: -len(v[block])) for v in sectors]
    for trial, pieces in enumerate(product(*choices), 1):
        if trial > 8192:
            raise ValueError("sector combination budget exhausted")
        page = b"".join(pieces)
        if hashlib.sha256(page).hexdigest() == digest:
            return page, [v[p] for v, p in zip(sectors, pieces)]
    raise ValueError("page digest mismatch")


def recover(captures, digest, profile, columns, *, encoding="utf-8", dead=False):
    if profile not in ("kes", "astore") or not columns or any(c.dropped for c in columns):
        raise ValueError("explicit profile and physical columns required")
    raw, sources = assemble(captures, digest)
    decoder = RowDecoder(columns)
    if profile == "astore":
        rows = list(_page(raw, {}, decoder, dead, None, False, encoding))
        if not rows or any("error" in row or "values" not in row for row in rows):
            raise ValueError("incomplete Astore page")
    else:
        page = Page(raw)
        if not page.shift or page.slot_issues:
            raise ValueError("unsupported or ambiguous KES page")
        end = page.upper
        for offset, length, flag in sorted(page.items):
            if not flag:
                continue
            if offset < end or length < 23 or offset+length > page.special:
                raise ValueError("overlapping or invalid KES tuple")
            end = offset + length
        rows = []
        for item in page.tuples(include_deleted=dead):
            t = item["tuple"]
            if t.natts != len(columns) or t.infomask & HEAP_HASEXTERNAL:
                raise ValueError("incomplete KES tuple")
            values = decoder.decode(t, strict_inline=True, encoding=encoding)
            rows.append(dict(offset=item["offset"], values=values, raw_hex=t.raw.hex(),
                             xmin=t.xmin, xmax=t.xmax))
        if not rows:
            raise ValueError("no eligible KES records")
    return dict(profile=profile, sha256=digest, sector_sources=sources, rows=rows, page=raw)
