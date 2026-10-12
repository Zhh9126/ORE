"""dmrec.carve: page-size auto-probe + raw-file scanning for DM data files."""
from __future__ import annotations

import os
from typing import Callable, Dict, List, Optional

from dmrec.pages import PAGE_KIND_NAMES, parse_page
from dmrec.rows import decode_row, decode_row_real, DmRowError


def probe_page_size(data: bytes) -> Optional[int]:
    """Guess the DM page size.  A candidate size only scores when its pages
    are strictly page_no-monotonic; ties go to the larger size (DM default
    is 8K, and a smaller-size false positive is a subset artefact)."""
    best = None
    best_score = -1
    for ps in (8192, 16384, 32768, 4096):
        if len(data) < ps * 2:
            continue
        npages = min(len(data) // ps, 512)
        hits = 0
        monotonic = 0
        prev_no = -1
        for i in range(npages):
            p = parse_page(data, i * ps, ps,
                           protected=ps in (16384, 32768))
            if p is None:
                continue
            hits += 1
            if p.page_no > prev_no:
                monotonic += 1
            prev_no = p.page_no
        if hits < 2 or monotonic != hits:
            continue                             # weak/fragmented evidence
        score = hits * 2 + ps                   # larger size wins ties
        if score > best_score:
            best_score = score
            best = ps
    return best


def scan_file(path: str, cols: List[dict],
              progress: Optional[Callable[[int, int], None]] = None,
              layout: str = "dmdul", charset: str = "gbk") -> Dict:
    """Scan a DM data file: auto page size, extract rows (live + deleted)."""
    with open(path, "rb") as fh:
        data = fh.read()
    ps = probe_page_size(data)
    if ps is None:
        raise ValueError("not a DM data file (no valid pages found): %s"
                         % path)
    rows: List[dict] = []
    pages_hit = 0
    pages_seen = len(data) // ps
    bad = 0
    protected = ps in (16384, 32768)
    for i, pg in parse_stream(data, ps, protected):
        pages_hit += 1
        if not pg.is_data_page:
            continue
        for r in pg.rows:
            try:
                if layout == "real":
                    decoded = decode_row_real(r["body"], cols, charset)
                    trx_id = decoded["trx"]
                    # deleted flag (calibrated on a real DM8 MAIN.DBF):
                    # live rows carry an all-0xFF roll pointer in the trx
                    # tail; deleted rows show their undo chain there
                    # (alice: ff*7; 张三/李四: 4f010000/6a00eb...)
                    trx_hex = decoded["trx"]
                    if isinstance(trx_hex, str):
                        deleted = "ffffffff7fffff" not in trx_hex
                    else:
                        deleted = (b"\xff\xff\xff\xff\x7f\xff\xff"
                                   not in bytes(trx_hex))
                else:
                    decoded = decode_row(r["body"], cols)
                    trx_id = decoded["trx"]["trx_id"]
                    deleted = r["deleted"]
            except DmRowError:
                bad += 1
                continue
            rows.append({"values": decoded["values"],
                         "trx_id": trx_id,
                         "deleted": deleted,
                         "page": i, "slot": r["slot"]})
        if progress:
            progress(i + 1, pages_seen)
    live = sum(1 for r in rows if not r["deleted"])
    return {"path": path, "page_size": ps, "pages_seen": pages_seen,
            "pages_hit": pages_hit, "rows": rows, "live": live,
            "deleted": len(rows) - live, "bad_rows": bad}


def parse_stream(data: bytes, ps: int, protected: bool = False):
    for i in range(len(data) // ps):
        p = parse_page(data, i * ps, ps, protected)
        if p is not None:
            yield i, p


def write_csv(out: str, cols: List[dict], rows: List[dict]) -> str:
    import csv
    with open(out, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow([c["name"] for c in cols] + ["_page", "_deleted", "_trx"])
        for r in rows:
            vals = []
            for v in r["values"]:
                if isinstance(v, (bytes, bytearray)):
                    vals.append(v.decode("utf-8", "replace"))
                elif isinstance(v, dict) and "_lob" in v:
                    vals.append("0x" + v["_lob"])
                else:
                    vals.append(v)
            w.writerow(vals + [r.get("page", ""), r["deleted"],
                               r.get("trx_id", "")])
    return out


def write_sql(out: str, table: str, cols: List[dict], rows: List[dict]) -> str:
    def lit(v):
        if v is None:
            return "NULL"
        if isinstance(v, (bytes, bytearray)):
            return "'%s'" % v.decode("utf-8", "replace").replace("'", "''")
        if isinstance(v, dict) and "_lob" in v:
            return "NULL /* LOB 0x%s - manual recovery */" % v["_lob"][:64]
        if isinstance(v, str):
            return "'%s'" % v.replace("'", "''")
        return str(v)

    with open(out, "w", encoding="utf-8") as fh:
        fh.write("-- DM recovery generated by oracle_block_fix (dmrec)\n")
        for r in rows:
            if r["deleted"]:
                fh.write("-- deleted row: ")
            fh.write("INSERT INTO %s VALUES (%s);\n"
                     % (table, ", ".join(lit(v) for v in r["values"])))
    return out
