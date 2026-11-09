"""Byte-level diagnosis of the real PG16.9 extreme-scene fixtures.

Prints line-pointer states and tuple flags so a missing row can be attributed
to a concrete on-disk fact instead of a guess.
"""
import os
import struct
import sys

ROOT = "/opt/ORE-master/oracle_block_fix"
sys.path.insert(0, ROOT)
from pgrec.pages import (BLOCKSZ, LP_NORMAL, LP_REDIRECT, LP_DEAD, LP_UNUSED,
                         Page, HEAP_HOT_UPDATED, HEAP_ONLY_TUPLE)

BASE = "/opt/ORE-master/testrun/extreme/pg"
DBOID = open(os.path.join(BASE, "dboid.txt")).read().strip()
RNODE = open(os.path.join(BASE, "rnode.txt")).read().strip()
A = os.path.join(BASE, "scenes/A_delete_update/base", DBOID, RNODE)
C = os.path.join(BASE, "scenes/C_drop/base", DBOID)


def flags_of(pg):
    from collections import Counter
    c = Counter(f for _, _, f in pg.items)
    return dict(c)


def scan(path):
    data = open(path, "rb").read()
    print("\n== %s (%d bytes, %d pages)" %
          (path, len(data), len(data) // BLOCKSZ))
    for i in range(len(data) // BLOCKSZ):
        blk = data[i * BLOCKSZ:(i + 1) * BLOCKSZ]
        pg = Page(blk)
        special = struct.unpack_from("<H", blk, 16)[0]
        print("page %d: lower=%d upper=%d special=%d lps=%s" %
              (i, pg.lower, pg.upper, special, flags_of(pg)))
        dead = [(o, l, f) for o, l, f in pg.items if f == 3]
        print("  LP_DEAD sample=%s" % (dead[:4],))
        tups = pg.tuples(include_deleted=True)
        print("  tuples=%d  deleted=%d" %
              (len(tups), sum(1 for t in tups if t["tuple"].deleted)))
        if i > 2:
            break
    # brute scan finds tuples whose line pointer was pruned/redirected
    pg0 = Page(data[:BLOCKSZ])
    brute = pg0.brute_scan()
    print("page 0 brute_scan tuples=%d" % len(brute))
    ids = []
    for b in brute:
        t = b["tuple"]
        try:
            raw = t.body()
            v = struct.unpack_from("<i", raw, 0)[0]
            if 1 <= v <= 999:
                ids.append(v)
        except Exception:
            pass
    print("page 0 brute ids (first 40)=%s" % sorted(ids)[:40])
    print("page 0 brute ids count=%d" % len(ids))


def probe_aligned_starts(path):
    data = open(path, "rb").read()[:BLOCKSZ]
    upper = struct.unpack_from("<H", data, 12)[0]
    starts = []
    for pos in range(upper, BLOCKSZ, 8):
        if pos + 23 > BLOCKSZ:
            break
        hoff = data[pos + 22]
        natts = struct.unpack_from("<H", data, pos + 18)[0] & 0x7FF
        xmin = struct.unpack_from("<I", data, pos)[0]
        if hoff in (24, 32, 40) and natts == 5 and 0 < xmin < 0xFFFFFFF0:
            starts.append(pos)
    print("\naligned tuple starts from pd_upper=%d: %d (first=%s last=%s)" %
          (upper, len(starts), starts[:4], starts[-4:]))
    # how many dead roots are physically present as unpointed tuples?
    from pgrec.pages import Page
    pg = Page(data)
    pointed = set(o for o, l, f in pg.items if f == 1 and l)
    lost = [p for p in starts if p not in pointed]
    print("unpointed (LP_DEAD / pruned) tuples still on page: %d" % len(lost))


def probe_residual(path):
    from pgrec.pages import Page
    data = open(path, "rb").read()[:BLOCKSZ]
    pg = Page(data)
    rs = pg.residual_tuples(expected_natts=5)
    print("\nresidual_tuples=%d deleted=%d" %
          (len(rs), sum(1 for r in rs if r["tuple"].deleted)))
    print("sample=%s" % [(r["offset"], r["tuple"].xmin, r["tuple"].xmax,
                         hex(r["tuple"].infomask), r["tuple"].hoff,
                         r["tuple"].natts) for r in rs[:6]])


def probe_values(path):
    from pgrec.pages import Page
    from pgrec.recover import RowDecoder
    from pgrec.catalog import Column
    cols = [Column("id", 23, 4, 1), Column("name", 25, -1, 2),
            Column("amt", 1700, -1, 3), Column("note", 1043, -1, 4),
            Column("created", 1114, 8, 5)]
    dec = RowDecoder(cols)
    pg = Page(open(path, "rb").read()[:BLOCKSZ])
    pointed = {o for o, l, f in pg.items if f == 1 and l}
    print("\nunpointed residual values:")
    for r in pg.residual_tuples(expected_natts=5):
        if r["offset"] in pointed:
            continue
        try:
            print("  @%-5d %s" % (r["offset"], dec.decode(r["tuple"])))
        except Exception as e:
            print("  @%-5d ERR %s" % (r["offset"], e))


def probe_all(path):
    from pgrec.pages import Page, BLOCKSZ
    from pgrec.recover import RowDecoder
    from pgrec.catalog import Column
    cols = [Column("id", 23, 4, 1), Column("name", 25, -1, 2),
            Column("amt", 1700, -1, 3), Column("note", 1043, -1, 4),
            Column("created", 1114, 8, 5)]
    dec = RowDecoder(cols)
    data = open(path, "rb").read()
    found = []
    for pn in range(len(data) // BLOCKSZ):
        pg = Page(data[pn * BLOCKSZ:(pn + 1) * BLOCKSZ])
        items = {r["offset"]: r["tuple"] for r in
                 pg.residual_tuples(expected_natts=5)}
        for o, l, f in pg.items:
            if f == 1 and l and o not in items:
                items[o] = pg.tuples(include_deleted=True) and \
                    next((x["tuple"] for x in pg.tuples(include_deleted=True)
                          if x["offset"] == o), None)
        for o, t in sorted(items.items()):
            if t is None:
                continue
            try:
                v = dec.decode(t)
                found.append((pn, o, v[0], str(v[1]), str(v[2]), t.xmax))
            except Exception:
                pass
    old = [x for x in found if isinstance(x[2], int) and 1 <= x[2] <= 20
           and "_改" not in x[3]]
    print("\nall decoded physical tuples=%d; id<=20 WITHOUT '_改'=%d" %
          (len(found), len(old)))
    print("old-version samples=%s" % old[:6])
    print("id<=20 rows=%s" % [x for x in found if
                              isinstance(x[2], int) and x[2] in (1, 2, 20)][:8])


def dump_dir(d):
    print("\n== post-DROP base dir: %s" % d)
    ents = sorted(os.listdir(d))
    print("files=%d first=%s" % (len(ents), ents[:12]))
    for name in ents:
        p = os.path.join(d, name)
        if not os.path.isfile(p):
            continue
        sz = os.path.getsize(p)
        if sz == 0:
            continue
        data = open(p, "rb").read(min(sz, 3 * BLOCKSZ))
        hit = data.find(b"t_ext")
        if hit >= 0:
            print("  %s size=%d contains 't_ext' at %d" % (name, sz, hit))


if __name__ == "__main__":
    scan(A)
    probe_aligned_starts(A)
    probe_residual(A)
    probe_values(A)
    probe_all(A)
    dump_dir(C)
