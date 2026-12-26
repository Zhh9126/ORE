"""No-binlog / no-backup extreme matrix: isolated MySQL 8.0.46, real .ibd."""
from __future__ import annotations

import csv
import os
import subprocess
import sys
from collections import Counter

ROOT = "/opt/ORE-master/oracle_block_fix"
BASE = "/opt/ORE-master/testrun/extreme/mysql"
PY = sys.executable
SC = os.path.join(BASE, "scenes")


def truth(name):
    out = Counter()
    with open(os.path.join(BASE, name), encoding="utf-8") as f:
        for line in f:
            r = line.rstrip("\n").split("\t")
            if len(r) >= 4:
                out[(r[0], r[1], "%.2f" % float(r[2]), r[3])] += 1
    return out


def rows_of(path):
    if not os.path.exists(path):
        return Counter(), 0
    c, total = Counter(), 0
    with open(path, newline="", encoding="utf-8", errors="replace") as f:
        rd = csv.DictReader(f)
        if not rd.fieldnames or "id" not in rd.fieldnames:
            return c, 0
        for r in rd:
            total += 1
            try:
                amt = "%.2f" % float(r.get("amt") or 0)
            except ValueError:
                amt = r.get("amt") or ""
            c[(r["id"].strip(), (r.get("name") or "").strip(), amt,
               (r.get("note") or "").strip())] += 1
    return c, total


def sql_rows(path):
    """Parse the INSERT ... VALUES tuples emitted by mysql-recover recover."""
    import re
    pat = re.compile(r"^\((\d+),\s*'([^']*)',\s*'([^']*)',\s*'([^']*)'\)")
    out = Counter()
    if not os.path.exists(path):
        return out
    for line in open(path, encoding="utf-8", errors="replace"):
        m = pat.match(line.strip())
        if m:
            try:
                amt = "%.2f" % float(m.group(3))
            except ValueError:
                amt = m.group(3)
            out[(m.group(1), m.group(2), amt, m.group(4))] += 1
    return out


def case(title, cmd, outfile, expect=()):
    p = subprocess.run([PY, os.path.join(ROOT, "oracle_block_fix.py")] + cmd,
                       cwd=ROOT, capture_output=True, text=True, timeout=600)
    log = (p.stdout + p.stderr).strip()
    got, total = rows_of(outfile)
    summary = " ".join(x for x in log.splitlines() if x.startswith(
        ("dictionary:", "index pages:", "Error", "note", "rows", "written")))[:190]
    parts = []
    for label, fn in expect:
        t = truth(fn)
        hit = sum(min(v, got[k]) for k, v in t.items())
        parts.append("%s %d/%d" % (label, hit, sum(t.values())))
    print("[%s]\n    %s\n    rc=%d rows=%d | %s" %
          (title, summary or "(no summary)", p.returncode, total,
           ", ".join(parts)))


def main():
    print("MySQL 8.0.46 extreme matrix | isolated instance, binlog DISABLED")
    exp_all = [("all", "truth_all.tsv")]
    exp_ud = [("live", "truth_live_after_ud.tsv"),
              ("deleted", "truth_deleted.tsv"),
              ("old", "truth_update_old.tsv")]

    case("M1 intact .ibd, SDI dictionary (no binlog)",
         ["myscan", os.path.join(SC, "00_base.ibd"), "DICT=1", "ALL=1",
          "OUT=/tmp/mm1.csv"], "/tmp/mm1.csv", exp_all)

    case("M2 after UPDATE 20 + DELETE 10 (no binlog)",
         ["myscan", os.path.join(SC, "A_delete_update.ibd"), "DICT=1",
          "ALL=1", "OUT=/tmp/mm2.csv"], "/tmp/mm2.csv", exp_ud)

    case("M3 post-TRUNCATE .ibd (rows may be physically gone)",
         ["myscan", os.path.join(SC, "B_truncate.ibd"), "DICT=1",
          "ALL=1", "OUT=/tmp/mm3.csv"], "/tmp/mm3.csv", exp_all)

    case("M4 pre-image .ibd is the only surviving artefact of TRUNCATE/DROP",
         ["myscan", os.path.join(SC, "00_base.ibd"), "DICT=1",
          "ALL=1", "OUT=/tmp/mm4.csv"], "/tmp/mm4.csv", exp_all)

    # mysql-recover recover (no binlog) writes live rows to OUT and the
    # delete-marked rows to OUT.deleted.sql
    p = subprocess.run(
        [PY, os.path.join(ROOT, "oracle_block_fix.py"),
         "mysql-recover", "recover", os.path.join(SC, "A_delete_update.ibd"),
         "OUT=/tmp/mm6.sql", "PK=1", "RECOVER_DELETED=1",
         "COLS=id:int4!,name:varchar(60),amt:decimal(10,2),note:varchar(60)"],
        cwd=ROOT, capture_output=True, text=True, timeout=600)
    log = (p.stdout + p.stderr).strip()
    got = sql_rows("/tmp/mm6.sql") + sql_rows("/tmp/mm6.sql.deleted.sql")
    parts = []
    for label, fn in exp_ud:
        t = truth(fn)
        hit = sum(min(v, got[k]) for k, v in t.items())
        parts.append("%s %d/%d" % (label, hit, sum(t.values())))
    print("[M6] mysql-recover recover, live + deleted (no binlog)\n"
          "    %s\n    rc=%d rows=%d | %s" %
          (" ".join(x for x in log.splitlines() if x.startswith("recover"))[:150],
           p.returncode, sum(got.values()), ", ".join(parts)))

    rc = subprocess.run(
        [PY, os.path.join(ROOT, "oracle_block_fix.py"),
         "recover-any", os.path.join(SC, "00_base.ibd"),
         "--scenario", "truncate", "--outdir", "/tmp/mm5"],
        cwd=ROOT, capture_output=True, text=True, timeout=600)
    picked = [l.strip() for l in (rc.stdout + rc.stderr).splitlines()
              if "file " in l and "bytes" in l or "rationale" in l
              or "type:" in l or "rows:" in l]
    print("[M5] recover-any on an .ibd (should pick the InnoDB engine)\n"
          "    %s" % " | ".join(picked[:5]))


if __name__ == "__main__":
    main()
