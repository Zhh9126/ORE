"""dmrec.auto: table attribution for carved DM segments.

An offline recovery faces a simple problem: a data file holds the rows
of *many* tables and the on-disk page header only carries a storage id,
not a table name.  This module decides which catalogue table a carved
segment belongs to by decoding sample rows against every candidate
column spec and scoring the result.

The score combines independent signals, so a wrong guess stays visible
to the operator instead of silently wrong:

* ``violations`` - how many column values failed their own type check;
* ``value quality`` - printable/plausible values (dmrec's internal
  heuristic: a decimal must not decode as raw bytes, ...);
* ``consumption`` - whether the decoded columns land on the transaction
  tail, i.e. the column spec explains the row length.
"""
from __future__ import annotations

from typing import Dict, List, Optional, Sequence

from .rows import DmRowError, decode_row_real, _value_quality

FIXED_WIDTH = {
    "int": 4, "int4": 4, "int8": 8, "bigint": 8, "int2": 2, "short": 2,
    "float4": 4, "float": 4, "float8": 8, "double": 8, "byte": 1,
    "int1": 1,
}


def _fixed_total(cols: Sequence[Dict]) -> int:
    total = 0
    for c in cols:
        t = c.get("type", "varchar")
        if t == "char":
            total += int(c.get("size") or 0)
        else:
            total += FIXED_WIDTH.get(t, 0)
    return total


def _min_row_len(cols: Sequence[Dict], trx: int = 19) -> int:
    """Smallest possible row length for a column spec."""
    fixed = _fixed_total(cols)
    nvar = sum(1 for c in cols if c.get("type") in ("varchar", "text", "raw"))
    return fixed + nvar + 1 + trx


def score_spec(bodies: Sequence[bytes], cols: Sequence[Dict],
               charset: str = "gbk") -> Optional[Dict]:
    """Score a column spec against sample row bodies."""
    if not bodies or not cols:
        return None
    viol = 0
    quality = 0.0
    hits = 0
    consumed = 0
    for body in bodies:
        try:
            dec = decode_row_real(body, cols, charset)
        except DmRowError:
            viol += len(cols)          # a fully broken row
            continue
        hits += 1
        quality += _value_quality(dec["values"], cols)
        consumed += dec["layout"].get("off", 0) or 0
    if not hits:
        return None
    return {"hits": hits, "violations": viol,
            "quality": quality / float(hits),
            "consumed": consumed / float(hits),
            "ncols": len(cols)}


def attribute_segment(bodies: Sequence[bytes],
                      candidates: Sequence[Dict],
                      charset: str = "gbk",
                      samples: int = 6) -> Optional[Dict]:
    """Pick the best catalogue table for one carved segment.

    ``candidates`` are dictionary records holding a ``spec`` list of
    column specs.  The result carries the table name, the spec and a
    confidence in percent.
    """
    if not bodies or not candidates:
        return None
    sample = list(bodies[:samples])
    avg_len = sum(len(b) for b in sample) / float(len(sample))
    best = None
    for rec in candidates:
        cols = rec.get("spec") or []
        if not cols:
            continue
        if avg_len < _min_row_len(cols):
            continue
        sc = score_spec(sample, cols, charset)
        if sc is None or sc["hits"] == 0:
            continue
        # lower is better
        key = (sc["violations"], -sc["quality"], abs(sc["consumed"] -
                                                     (avg_len - 19)))
        if best is None or key < best[0]:
            best = (key, rec, sc)
    if best is None:
        return None
    _key, rec, sc = best
    ncols = sc["ncols"]
    viol_ratio = sc["violations"] / float(max(1, ncols * sc["hits"]))
    conf = max(0, min(100, int(100 - viol_ratio * 100)))
    return {"name": rec.get("name", ""), "spec": rec.get("spec") or [],
            "confidence": conf, "score": sc,
            "id": rec.get("id"), "cols": rec.get("cols") or []}


def attribute_file(segments: Dict[int, List[bytes]],
                   candidates: Sequence[Dict],
                   charset: str = "gbk",
                   samples: int = 6,
                   used: Optional[set] = None) -> Dict[int, Dict]:
    """Attribute every segment of a file to a catalogue table.

    A table is normally stored in exactly one segment, so a table that
    was already claimed is not offered again (this keeps a small table
    from stealing a large segment's rows).
    """
    out: Dict[int, Dict] = {}
    used = used if used is not None else set()
    for seg, bodies in sorted(segments.items(), key=lambda kv: -len(kv[1])):
        pool = [c for c in candidates if c.get("name") not in used]
        if not pool:
            pool = list(candidates)
        res = attribute_segment(bodies, pool, charset, samples)
        if res:
            out[seg] = res
            used.add(res["name"])
    return out
