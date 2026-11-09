"""No-redo / no-flashback / no-backup matrix: real Oracle 19c cold .dbf."""
from __future__ import annotations

import csv
import os
import subprocess
import sys
from collections import Counter

ROOT = "/opt/ORE-master/oracle_block_fix"
BASE = "/opt/ORE-master/testrun/extreme/ora"
PY = sys.executable
SC = os.path.join(BASE, "scenes")
DDL = os.path.join(os.path.dirname(BASE), "ora_t_ext.sql")
OBJD = open(os.path.join(BASE, "objd.txt")).read().strip()


def truth(name):
    out = Counter()
    with open(os.path.join(BASE, name), encoding="utf-8") as f:
        for line in f:
            r = line.strip().split(",")
            if len(r) >= 4 and r[0].isdigit():
                out[(r[0], r[1], "%.2f" % float(r[2]), r[3])] += 1
    return out


def rows_of(path):
    if not os.path.exists(path):
        return Counter(), 0
    c, total = Counter(), 0
    with open(path, newline="", encoding="utf-8", errors="replace") as f:
        rd = csv.DictReader(f)
        if not rd.fieldnames:
            return c, 0
        # blind scan (ALL=1) has no dictionary: columns are COL_0..COL_n
        keys = (["ID", "NAME", "AMT", "NOTE"] if "ID" in rd.fieldnames
                else ["COL_0", "COL_1", "COL_2", "COL_3"])
        if not all(k in rd.fieldnames for k in keys):
            return c, 0
        for r in rd:
            total += 1
            try:
                amt = "%.2f" % float(r.get(keys[2]) or 0)
            except ValueError:
                amt = r.get(keys[2]) or ""
            c[((r.get(keys[0]) or "").strip(),
                (r.get(keys[1]) or "").strip(), amt,
                (r.get(keys[3]) or "").strip())] += 1
    return c, total


def case(title, cmd, outfile, expect=()):
    p = subprocess.run([PY, os.path.join(ROOT, "oracle_block_fix.py")] + cmd,
                       cwd=ROOT, capture_output=True, text=True, timeout=900)
    log = (p.stdout + p.stderr).strip()
    got, total = rows_of(outfile)
    summary = " ".join(x for x in log.splitlines() if x.startswith(
        ("unloaded", "Error", "data object", "blocks", "note")))[:190]
    parts = []
    for label, fn in expect:
        t = truth(fn)
        hit = sum(min(v, got[k]) for k, v in t.items())
        parts.append("%s %d/%d" % (label, hit, sum(t.values())))
    print("[%s]\n    %s\n    rc=%d rows=%d | %s" %
          (title, summary or "(no summary)", p.returncode, total,
           ", ".join(parts)))


def main():
    print("Oracle 19c extreme matrix | objd=%s | NO REDO / NO FLASHBACK" % OBJD)
    common = ["OBJ=" + OBJD, "DDL=" + DDL, "CHARSET=AL32UTF8", "DELETED=1"]
    exp_all = [("all", "truth_all.csv")]
    exp_ud = [("live", "truth_live_after_ud.csv"),
              ("deleted", "truth_deleted.csv"),
              ("old", "truth_update_old.csv")]

    case("O1 intact cold .dbf",
         ["unload", "table", os.path.join(SC, "00_base.dbf")] + common +
         ["OUTPUT=/tmp/oo1.csv"], "/tmp/oo1.csv", exp_all)

    case("O2 after UPDATE 20 + DELETE 10, include deleted rows",
         ["unload", "table", os.path.join(SC, "A_delete_update.dbf")] +
         common + ["OUTPUT=/tmp/oo2.csv"], "/tmp/oo2.csv", exp_ud)

    case("O3 pre-TRUNCATE cold image (only surviving artefact)",
         ["unload", "table", os.path.join(SC, "pre_truncate.dbf")] +
         common + ["OUTPUT=/tmp/oo3.csv"], "/tmp/oo3.csv", exp_ud)

    # After TRUNCATE / DROP PURGE the pre-accident block bytes are still in
    # the cold file: the recoverable truth is the LAST committed state.
    exp_survived = [("live", "truth_live_after_ud.csv"),
                    ("deleted", "truth_deleted.csv")]

    case("O4 post-TRUNCATE .dbf (old blocks still on disk)",
         ["unload", "table", os.path.join(SC, "B_truncate.dbf")] +
         common + ["OUTPUT=/tmp/oo4.csv"], "/tmp/oo4.csv", exp_survived)

    case("O5 post-DROP PURGE .dbf (old blocks still on disk)",
         ["unload", "table", os.path.join(SC, "C_drop.dbf")] +
         common + ["OUTPUT=/tmp/oo5.csv"], "/tmp/oo5.csv", exp_survived)

    case("O6 post-DROP PURGE, blind file scan (no OBJ / no dictionary)",
         ["unload", "table", os.path.join(SC, "C_drop.dbf"), "ALL=1",
          "SEGMENTS=1", "OUTPUT=/tmp/oo6.csv"], "/tmp/oo6.csv", exp_survived)

    rc = subprocess.run(
        [PY, os.path.join(ROOT, "oracle_block_fix.py"),
         "recover-any", os.path.join(SC, "00_base.dbf"),
         "--scenario", "truncate", "--outdir", "/tmp/oo7"],
        cwd=ROOT, capture_output=True, text=True, timeout=900)
    picked = [l.strip() for l in (rc.stdout + rc.stderr).splitlines()
              if "file " in l and "bytes" in l or "rationale" in l
              or "type:" in l or "rows:" in l]
    print("[O7] recover-any on an Oracle .dbf\n    %s" %
          " | ".join(picked[:5]))


if __name__ == "__main__":
    main()
