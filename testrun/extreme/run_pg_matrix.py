"""No-log / no-flashback / no-backup recovery matrix for real PG16.9 bytes.

Every case runs the shipped CLI against a real on-disk scene and compares the
recovered CSV with the SQL truth captured at scene-generation time.  The
scenes live in testrun/extreme/pg/ and contain NO pg_wal/, no backup and no
archive; the instance is not consulted during recovery.

Usage: python3 run_pg_matrix.py
"""
from __future__ import annotations

import csv
import os
import subprocess
import sys
from collections import Counter

ROOT = "/opt/ORE-master/oracle_block_fix"
BASE = "/opt/ORE-master/testrun/extreme/pg"
PY = sys.executable
COLS = "id:int4,name:text,amt:numeric(10,2),note:varchar(60),created:timestamp"
DBOID = open(os.path.join(BASE, "dboid.txt")).read().strip()
RNODE = open(os.path.join(BASE, "rnode.txt")).read().strip()
RNODE2 = open(os.path.join(BASE, "rnode_after_truncate.txt")).read().strip()

TRUTH = {
    "all": "truth_all.csv",
    "live": "truth_live_after_ud.csv",
    "deleted": "truth_deleted.csv",
    "old": "truth_update_old.csv",
}


def truth(name):
    with open(os.path.join(BASE, TRUTH[name]), newline="", encoding="utf-8") as f:
        return Counter(tuple(r) for r in csv.reader(f) if r)


def run(cmd, tag):
    p = subprocess.run([PY, os.path.join(ROOT, "oracle_block_fix.py")] + cmd,
                       cwd=ROOT, capture_output=True, text=True, timeout=600)
    out = (p.stdout + p.stderr).strip()
    return p.returncode, out


def rows_of(path):
    if not os.path.exists(path):
        return Counter(), 0
    with open(path, newline="", encoding="utf-8", errors="replace") as f:
        rd = csv.DictReader(f)
        if not rd.fieldnames or "id" not in rd.fieldnames:
            return Counter(), 0
        c = Counter()
        total = 0
        for r in rd:
            total += 1
            key = tuple((r.get(k) or "").strip() for k in
                        ("id", "name", "amt", "note", "created"))
            c[key] += 1
        return c, total


def case(title, cmd, outfile, expect=None, show=None):
    rc, log = run(cmd, title)
    got, total = rows_of(outfile)
    summary = " ".join(x for x in log.splitlines() if x.startswith(
        ("pages=", "pages_seen=", "Error", "note:")))[:180]
    checks = ""
    if expect:
        parts = []
        for label, want in expect.items():
            t = truth(label)
            hit = sum(min(v, got[k]) for k, v in t.items())
            parts.append("%s %d/%d" % (label, hit, sum(t.values())))
        checks = " | " + ", ".join(parts)
    print("[%s] %s\n    rc=%d rows=%d %s%s" %
          (title, summary or "(no summary)", rc, total, checks,
           show or ""))
    return got, total


def main():
    print("PG16.9 extreme matrix | dboid=%s rnode=%s -> %s | NO WAL, NO BACKUP"
          % (DBOID, RNODE, RNODE2))
    a = os.path.join(BASE, "scenes/A_delete_update")
    c = os.path.join(BASE, "scenes/C_drop")
    d = os.path.join(BASE, "scenes/D_badpage")
    e = os.path.join(BASE, "scenes/E_raw_residual.img")
    orphan = os.path.join(BASE, "orphan", RNODE + "_after_ud")
    expect_full = {"live": 1, "deleted": 1, "old": 1}

    case("A1 DELETE+UPDATE old, single heap + COLS",
         ["pgrecover", os.path.join(a, "base", DBOID, RNODE), "--cols", COLS,
          "--deleted", "1", "--out", "/tmp/mx_a1"],
         "/tmp/mx_a1", expect_full)

    case("A2 same heap, catalog from PGDATA (no COLS)",
         ["pgrecover", "--pgdata", a, "--db", DBOID, "--table", "t_ext",
          "--deleted", "1", "--out", "/tmp/mx_a2"],
         "/tmp/mx_a2", expect_full)

    case("B1 TRUNCATE pre-image heap (only surviving artefact)",
         ["pgrecover", orphan, "--cols", COLS, "--deleted", "1",
          "--out", "/tmp/mx_b1"],
         "/tmp/mx_b1", expect_full)

    case("B2 post-TRUNCATE live heap (rows must be honestly reported gone)",
         ["pgrecover", os.path.join(BASE, "scenes/B_truncate/base", DBOID,
                                    RNODE2), "--cols", COLS, "--deleted", "1",
          "--out", "/tmp/mx_b2"],
         "/tmp/mx_b2")

    case("C1 DROP TABLE, dead-catalog layout + residual page carving",
         ["pgrecover", "--pgdata", c, "--db", DBOID, "--table", "t_ext",
          "--carve", e, "--out", "/tmp/mx_c1"],
         "/tmp/mx_c1", expect_full)

    case("C2 DROP TABLE, catalog list",
         ["pgtables", "--pgdata", c, "--db", DBOID],
         "/tmp/mx_c2")

    case("D1 page-0 header destroyed + 2KB mid-page wiped",
         ["pgrecover", os.path.join(d, "base", DBOID, RNODE), "--cols", COLS,
          "--deleted", "1", "--out", "/tmp/mx_d1"],
         "/tmp/mx_d1")

    case("E1 unlinked residual blocks, default 512-byte grid",
         ["pgcarve", e, "--cols", COLS, "--out", "/tmp/mx_e1.csv"],
         "/tmp/mx_e1.csv", expect_full)

    case("E2 unlinked residual blocks, byte-level align=1",
         ["pgcarve", e, "--cols", COLS, "--align", "1",
          "--out", "/tmp/mx_e2.csv"],
         "/tmp/mx_e2.csv", expect_full)

    case("E3 no dictionary at all (raw evidence, must not invent types)",
         ["pgcarve", e, "--align", "1", "--out", "/tmp/mx_e3.csv"],
         "/tmp/mx_e3.csv")

    rc, log = run(["recover-any", orphan, "--scenario", "truncate"], "F1")
    picked = [l.strip() for l in log.splitlines()
              if "carve" in l or "pgcarve" in l or "pgrecover" in l
              or "strategy=" in l]
    print("[F1] recover-any on a PG heap (should pick the PG engine)\n"
          "    %s" % " | ".join(picked[:5]))


if __name__ == "__main__":
    main()
