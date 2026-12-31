"""Read an offline clustered Page-Zip leaf chain into a new SQLite recovery file."""
import argparse
import hashlib
import json
import mmap
import os
import sqlite3
import struct
import tempfile
from pathlib import Path

from mysqlrec.innodb import InnodbScanner, _zip_values, parse_columns

NULL = 0xffffffff


def _order(links, direction):
    # The opposite direction may be corrupt. Infer the initial page from
    # incoming edges in the selected direction alone.
    incoming = {pair[direction] for pair in links.values()}
    roots = set(links) - incoming
    if len(roots) != 1:
        return None
    n = roots.pop()
    order = []
    seen = set()
    while n != NULL:
        if n not in links or n in seen:
            return None
        seen.add(n)
        order.append(n)
        n = links[n][direction]
    if len(order) != len(links):
        return None
    return order if direction else order[::-1]


def _complementary_order(links):
    """Join surviving reciprocal edges without guessing across missing pages."""
    prev, nxt = {}, {}
    for n, (left, right) in links.items():
        for a, b in ((left, n), (n, right)):
            if a not in links or b not in links:
                continue
            if a == b or nxt.setdefault(a, b) != b or prev.setdefault(b, a) != a:
                raise ValueError("ambiguous clustered leaf adjacency")
    if len(links) < 2 or len(nxt) != len(links)-1:
        return None
    return _order({n: (prev.get(n, NULL), nxt.get(n, NULL)) for n in links}, 1)


def leaves(scanner, space, index, *, verified_output=False, report=None, numeric_key=None):
    links = {}
    for n in range(scanner.num_pages):
        page = scanner.page(n)
        if (page[24:26] != b"\x45\xbf" or page[64:66] != bytes(2)
                or int.from_bytes(page[66:74], "big") != index):
            continue
        if int.from_bytes(page[34:38], "big") != space or int.from_bytes(page[4:8], "big") != n:
            raise ValueError("leaf identity mismatch at %d" % n)
        links[n] = struct.unpack_from(">II", page, 8)
    forward, backward = _order(links, 1), _order(links, 0)
    if forward and backward and forward != backward:
        raise ValueError("contradictory clustered leaf orders")
    order = forward or backward
    if not order and verified_output:
        order = _complementary_order(links)
    by_key = False
    if not order and verified_output and numeric_key and len(links) >= 2:
        # Both copies of a boundary can be gone. Rebuild a candidate only
        # for disjoint ascending integer ranges, then require whole-table proof.
        ranges = []
        for n in links:
            lo, hi = numeric_key(n)
            ranges.append((lo, hi, n))
        ranges.sort()
        if any(a[1] >= b[0] for a, b in zip(ranges, ranges[1:])):
            raise ValueError("overlapping clustered key ranges")
        order = [n for _, _, n in ranges]
        by_key = True
    if not order or (not verified_output and not (forward and backward)):
        raise ValueError("broken or detached clustered leaf chain")
    if report is not None:
        report["leaf_order"] = ("integer_ranges" if by_key else
                                "reciprocal" if forward and backward else
                                "forward_only" if forward else
                                "backward_only" if backward else "complementary")
        if not (forward and backward):
            report["reconstructed_links"] = sum(
                links[n][side] != expected
                for i, n in enumerate(order)
                for side, expected in enumerate((order[i-1] if i else NULL,
                    order[i+1] if i+1 < len(order) else NULL)))
    yield from order


def _verify_rows(db, report, reference):
    """Re-read committed rows in leaf order against canonical UTF-8 JSONL."""
    digest = hashlib.sha256()
    count = 0
    with open(reference, "rb") as baseline:
        for seq, leaf, pos, encoded in db.execute(
                "SELECT seq,leaf,pos,values_json FROM recovered ORDER BY seq"):
            count += 1
            raw = (encoded + "\n").encode("utf8")
            if seq != count or baseline.readline(len(raw)+1) != raw:
                raise ValueError(f"source mismatch at row {count}, leaf {leaf}, offset {pos}")
            digest.update(raw)
        if baseline.read(1):
            raise ValueError("reference contains extra rows")
    if count != report["rows"] or digest.hexdigest() != report["sha256"]:
        raise ValueError("recovered row readback mismatch")
    report.update(reference_rows_matched=count, source_digest_matched=True)


def export(source, output, *, size, space, index, columns, count, pk=1,
           logical=16384, expected=None, reference=None):
    cols = parse_columns(columns)
    if (size not in (1024, 2048, 4096, 8192) or not 0 < index < 2**64
            or not 0 <= space < 2**32 or count < 0 or not 1 <= pk <= len(cols)
            or any(c.nullable for c in cols[:pk]) or len({c.name for c in cols}) != len(cols)):
        raise ValueError("invalid schema or geometry")
    report = dict(rows=0, deleted=0, leaves=0, updates=0, external=0, index=index,
                  space=space, columns=columns, pk=pk, binary_encoding="hex-object-v1", source_digest_matched=False)
    digest = hashlib.sha256()
    with tempfile.TemporaryDirectory(dir=Path(output).parent) as tmp:
        path = Path(tmp)/"result"
        db = sqlite3.connect(path)
        try:
            db.executescript("""
                CREATE TABLE recovered(seq INTEGER PRIMARY KEY, key_json TEXT UNIQUE,
                    values_json TEXT, leaf INTEGER, pos INTEGER, trx INTEGER, raw BLOB);
                CREATE TABLE external_fields(seq INTEGER, field_group INTEGER, value BLOB,
                    PRIMARY KEY(seq,field_group));
                CREATE TABLE evidence(report TEXT);
            """)
            with open(source, "rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as image:
                if len(image) % size:
                    raise ValueError("partial physical page")
                scanner = InnodbScanner.from_bytes(image, size)
                def bounds(n):
                    page = scanner.view_page_zip_records(n, index_is_clustered=True,
                        logical_page_size=logical, resolve_external=True, resolve_deleted=False)
                    low = high = None
                    for row in page["records"]:
                        if row["deleted"]:
                            continue
                        values = _zip_values(row, page["frame"]["field_descriptor"], cols, pk,
                                             binary_exact=True)
                        key = tuple(values[c.name] for c in cols[:pk])
                        if any(type(v) is not int for v in key) or (high is not None and key <= high):
                            raise ValueError("expected strictly ascending integer keys")
                        if low is None:
                            low = key
                        high = key
                    if low is None:
                        raise ValueError("empty disconnected leaf")
                    return low, high

                for n in leaves(scanner, space, index, report=report, numeric_key=bounds,
                                verified_output=expected is not None or reference is not None):
                    page = scanner.view_page_zip_records(n, index_is_clustered=True,
                        logical_page_size=logical, resolve_external=True, resolve_deleted=False)
                    report["leaves"] += 1
                    report["updates"] += page["modification_log_operation_count"]
                    for row in page["records"]:
                        if row["deleted"]:
                            report["deleted"] += 1
                            continue
                        values = _zip_values(row, page["frame"]["field_descriptor"], cols, pk, binary_exact=True)
                        key = json.dumps([values[c.name] for c in cols[:pk]], allow_nan=False)
                        encoded = json.dumps(values, ensure_ascii=False, allow_nan=False,
                                             separators=(",", ":"))
                        digest.update((encoded+"\n").encode())
                        report["rows"] += 1
                        seq = report["rows"]
                        db.execute("INSERT INTO recovered VALUES(?,?,?,?,?,?,?)",
                                   (seq, key, encoded, n, row["offset"], row["trx_id"], row["raw"]))
                        for field in row["external"]:
                            db.execute("INSERT INTO external_fields VALUES(?,?,?)",
                                       (seq, field["field_group"], field["value"]))
                            report["external"] += 1
            if report["rows"] != count:
                raise ValueError("source row count mismatch")
            report["sha256"] = digest.hexdigest()
            if expected is not None:
                if report["sha256"] != expected:
                    raise ValueError("source digest mismatch")
                report["source_digest_matched"] = True
            if reference is not None:
                db.commit()
                _verify_rows(db, report, reference)
            db.execute("INSERT INTO evidence VALUES(?)", (json.dumps(report),))
            db.commit()
            if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                raise ValueError("SQLite readback failure")
        finally:
            db.close()
        os.link(path, output)
    return report


def discover_export(source, output, *, columns, count, expected=None, reference=None,
                    pk=1, logical=None):
    """Identify a unique clustered index by independent full-table comparison."""
    from mysqlrec.innodb import InnoDBError
    if expected is None and reference is None:
        raise ValueError("automatic index selection requires a row baseline")
    with open(source, "rb") as stream:
        head = stream.read(58)
        if len(head) != 58 or head[4:8] != bytes(4) or head[24:26] != b"\0\x08":
            raise ValueError("missing InnoDB FSP header")
        space, fsp_space = struct.unpack_from(">II", head, 34)
        flags, = struct.unpack_from(">I", head, 54)
        size = 512 << ((flags >> 1) & 15)
        code = (flags >> 6) & 15
        page_size = 512 << code if code else 16384
        if (space != fsp_space or size not in (1024,2048,4096,8192)
                or page_size not in (4096,8192,16384) or size > page_size
                or logical not in (None, page_size)):
            raise ValueError("invalid compressed tablespace geometry")
        indexes = set()
        stream.seek(size)
        number = 1
        while page := stream.read(size):
            if len(page) != size:
                raise ValueError("partial physical page")
            if (page[24:26] == b"\x45\xbf" and page[64:66] == bytes(2)
                    and int.from_bytes(page[4:8], "big") == number
                    and int.from_bytes(page[34:38], "big") == space):
                indexes.add(int.from_bytes(page[66:74], "big"))
                if len(indexes) > 64:
                    raise ValueError("index discovery budget exceeded")
            number += 1
    with tempfile.TemporaryDirectory(dir=Path(output).parent) as tmp:
        winner = None
        for index in sorted(indexes):
            path = Path(tmp)/str(index)
            try:
                result = export(source, path, size=size, space=space, index=index,
                                columns=columns, count=count, logical=page_size, pk=pk,
                                expected=expected, reference=reference)
            except (ValueError, InnoDBError, sqlite3.IntegrityError, struct.error):
                continue
            if winner is not None:
                raise ValueError("multiple indexes match baseline")
            winner, report = path, result
        if winner is None:
            raise ValueError("no complete index matches baseline")
        os.link(winner, output)
        return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source")
    parser.add_argument("output")
    for name in ("size", "space", "index", "count"):
        parser.add_argument("--"+name, required=name == "count", type=int)
    parser.add_argument("--columns", required=True)
    parser.add_argument("--pk", type=int, default=1)
    parser.add_argument("--logical", type=int)
    parser.add_argument("--discover", action="store_true")
    parser.add_argument("--expected")
    parser.add_argument("--reference", help="source rows in clustered order as compact UTF-8 JSONL, LF terminated")
    options = vars(parser.parse_args())
    auto = options.pop("discover")
    for field in ("size", "space", "index"):
        if auto:
            if options.pop(field) is not None:
                parser.error("--discover derives size, space and index")
        elif options[field] is None:
            parser.error("supply size, space and index or --discover")
    if not auto and options["logical"] is None:
        options["logical"] = 16384
    print(json.dumps((discover_export if auto else export)(**options)))
