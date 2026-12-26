"""No-WAL / no-backup extreme recovery matrix for real KES V9R3C011 bytes."""
from __future__ import annotations

import csv
import os
import subprocess
import sys
from collections import Counter

ROOT = "/opt/ORE-master/oracle_block_fix"
BASE = "/opt/ORE-master/testrun/extreme/kes"
PY = sys.executable
COLS = "id:int4,name:text,amt:numeric(10,2),note:varchar(60)"
DBOID = open(os.path.join(BASE, "dboid.txt")).read().strip()
RNODE = open(os.path.join(BASE, "rnode.txt")).read().strip()
RNODE2 = open(os.path.join(BASE, "rnode_after_truncate.txt")).read().strip()
KEYS = ("id", "name", "amt", "note")


def truth(name):
    with open(os.path.join(BASE, name), newline="", encoding="utf-8") as f:
        return Counter(tuple(r) for r in csv.reader(f) if r)


def run(cmd):
    p = subprocess.run([PY, os.path.join(ROOT, "oracle_block_fix.py")] + cmd,
                       cwd=ROOT, capture_output=True, text=True, timeout=600)
    return p.returncode, (p.stdout + p.stderr).strip()


def rows_of(path):
    if not os.path.exists(path):
        return Counter(), 0
    with open(path, newline="", encoding="utf-8", errors="replace") as f:
        rd = csv.DictReader(f)
        if not rd.fieldnames or "id" not in rd.fieldnames:
            return Counter(), 0
        c, total = Counter(), 0
        for r in rd:
            total += 1
            c[tuple((r.get(k) or "").strip() for k in KEYS)] += 1
        return c, total


def case(title, cmd, outfile, expect=()):
    rc, log = run(cmd)
    got, total = rows_of(outfile)
    summary = " ".join(x for x in log.splitlines() if x.startswith(
        ("pages=", "pages_seen=", "Error", "note:", "carved:")))[:190]
    checks = ""
    if expect:
        parts = []
        for label, fn in expect:
            t = truth(fn)
            hit = sum(min(v, got[k]) for k, v in t.items())
            parts.append("%s %d/%d" % (label, hit, sum(t.values())))
        checks = " | " + ", ".join(parts)
    print("[%s]\n    %s\n    rc=%d rows=%d%s" %
          (title, summary or "(no summary)", rc, total, checks))


def main():
    print("KES V9R3C011 extreme matrix | dboid=%s rnode=%s -> %s | NO WAL"
          % (DBOID, RNODE, RNODE2))
    a = os.path.join(BASE, "scenes/A_delete_update")
    c = os.path.join(BASE, "scenes/C_drop")
    e = os.path.join(BASE, "scenes/E_raw_residual.img")
    orphan = os.path.join(BASE, "orphan", RNODE + "_after_ud")
    exp = [("live", "truth_live_after_ud.csv"),
           ("deleted", "truth_deleted.csv"),
           ("old", "truth_update_old.csv")]

    case("A1 KES security-shift heap, single file + COLS",
         ["pgrecover", os.path.join(a, "base", DBOID, RNODE),
          "--cols", COLS, "--deleted", "1", "--out", "/tmp/kx_a1"],
         "/tmp/kx_a1", exp)

    case("A2 kbrecover catalog mode (no COLS)",
         ["kbrecover", "--pgdata", a, "--db", DBOID, "--table", "t_ext",
          "--deleted", "1", "--out", "/tmp/kx_a2"],
         "/tmp/kx_a2", exp)

    case("B1 TRUNCATE pre-image heap",
         ["pgrecover", orphan, "--cols", COLS, "--deleted", "1",
          "--out", "/tmp/kx_b1"],
         "/tmp/kx_b1", exp)

    case("C1 DROP TABLE, dead-catalog layout + residual carving",
         ["pgrecover", "--pgdata", c, "--db", DBOID, "--table", "t_ext",
          "--carve", e, "--out", "/tmp/kx_c1"],
         "/tmp/kx_c1", exp)

    case("E1 unlinked residual blocks, 512 grid",
         ["pgcarve", e, "--cols", COLS, "--out", "/tmp/kx_e1.csv"],
         "/tmp/kx_e1.csv", exp)

    case("E2 unlinked residual blocks, byte level",
         ["pgcarve", e, "--cols", COLS, "--align", "1",
          "--out", "/tmp/kx_e2.csv"],
         "/tmp/kx_e2.csv", exp)

    rc, log = run(["recover-any", e, "--scenario", "drop",
                   "--pgdata", c, "--db", DBOID, "--table", "t_ext",
                   "--outdir", "/tmp/kx_f1"])
    picked = [l.strip() for l in log.splitlines()
              if "file " in l and "bytes" in l or "rationale" in l
              or "type:" in l or "rows:" in l]
    print("[F1] recover-any on KES residual image\n    %s" %
          " | ".join(picked[:5]))


if __name__ == "__main__":
    main()
