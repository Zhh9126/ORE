# ORE recovery capability acceptance ledger

Use this ledger together with current master and test results. A merged PR is evidence of a code change, not proof of a complete recovery capability.

## Review workflow

Suggested checks for each round

1. Read the latest `master` SHA, merged PRs since the previous round, all open PRs, and this ledger.
2. Map the requested work to a stable capability ID and inspect its implementation, CLI/Web entry points, and tests.
3. If the capability is accepted, do not reimplement it. Work on a different missing capability.
4. If code exists but real-environment acceptance is missing, schedule validation only; do not rewrite working code merely to create another PR.
5. If partially implemented, list the exact missing behavior and change only that gap.
6. If an open PR covers the same capability, review/update that work rather than opening a duplicate branch.
7. Record evidence, test type, exact supported versions/platforms, data recovery rate, missed rows, false-positive/wrong-row rate, and source immutability.
8. Never infer acceptance from PR count, CI alone, synthetic fixtures, or a successful process exit code.

## Status definitions

- **Accepted**: code merged, entry point usable, required tests passed, and the defined real-environment recovery acceptance passed.
- **Implemented / real validation pending**: code merged and targeted synthetic/unit tests passed; live database or real damaged-file acceptance is outstanding.
- **Partial**: some behavior exists, but a documented capability gap remains.
- **Not started**: no implementation evidence found in the reviewed master snapshot.
- **Unsupported / explicitly rejected**: tool safely reports the boundary and does not claim recovery.

Unknown status must remain **unverified** until source and evidence are inspected. Do not silently promote it to accepted.

## Current scope after PR 353

See the [delivery plan](recovery_delivery_plan.md) for the seven engines, client platforms and acceptance cases. The [offline evidence](../oracle_block_fix/OFFLINE_RECOVERY.md) supersedes the pending status below for the MySQL 5.7.29 two-INT 900-row compressed-table test and the PostgreSQL 16.2 two-table timeline 1 to 2 test only. Other versions, real damaged-file coverage and the four remaining P0 scenarios require separate evidence. R01 produces a reviewed JSONL snapshot and does not restore a vendor database.

## Historical database scope after PR 314

These five deliverables overlap the historical rows below. Do not add the two counts. The original 19 entries included 11 partial or gap-review entries and eight awaiting validation. They are a dated baseline, not an exhaustive inventory.

| Deliverable | Merged implementation | Still outstanding |
|---|---|---|
| MySQL compressed table | #312–314 replay, ZLOB extraction, SQLite export and binary-preserving MySQL insert generation | Run the 900-row compressed table round trip on a real instance and separately confirm external values on a real tablespace |
| Oracle SecureFile | #304, #313–314 digest-confirmed candidate routes across files | Decode native variable-length bucket entries and logical order, then verify against database contents |
| PostgreSQL cross-timeline PITR | #307, #313–314 named recovery point and paused table extraction | Execute on native PostgreSQL and compare the recovered table to the source at the target, excluding rolled-back and later changes |
| SQL Server MDF/NDF | #306, #313–314 reciprocal RID extraction and slot repair | Verify damaged file pairs against known rows and report rejected records |
| DM8 data pages | #295, #313–314 anchored runs with damaged slot directories | Compare against production page samples including delete flags and unresolved areas |

[Offline procedures and evidence](../oracle_block_fix/OFFLINE_RECOVERY.md) document the present limitations. The additional MySQL and Oracle fixes in #153, #179, #217, #225 and #226 have separate tests. They do not establish native database acceptance.

## Initial evidence snapshot

Baseline reviewed: `309586c110c59e908c7f0d2200c31db1fe52b12c` (2026-12-28).

| Capability ID | Area | Current evidence | Initial status | Do not repeat; next work |
|---|---|---|---|---|
| FS-XFS-BMAP | XFS BMAP B-tree traversal | Delivery queue records v4/v5 root and external-node parsing plus synthetic tests | Implemented / real validation pending | Validate real XFS large, sparse, fragmented files and CRC/metadata consistency |
| PG-WAL-COMPOUND | PostgreSQL compound WAL page reconstruction | PR #275 merged; 44 focused tests reported passing; synthetic captures only | Implemented / real validation pending | Test real multi-segment archives and committed/aborted transaction truth |
| ORA-SF-RANGE | Oracle SecureFile bounded index-range evidence | PR #274 merged; five synthetic cases; no real Oracle datafile | Partial | Continue native UFS/CFS list decoding, LOB chunk order and full logical-content verification; do not redo bounded-range repair |
| MYSQL-ZLOB-INDEX | MySQL ZLOB torn native index/fragment metadata | PR #273 merged; five synthetic cases; no real-server tablespace | Partial | Continue multi-level/native index and cross-page fragment reconstruction; do not redo merged seam/count/length repairs |
| GAUSS-ASTORE | openGauss Astore sparse/mixed capture | PR #272 merged | Implemented / real validation pending | Real file/version acceptance and Ustore gap analysis |
| KES-CATALOG-HEAP | Kingbase offline catalog and heap evidence | PR #271 merged | Implemented / real validation pending | Version matrix, complex types/LOB and real damaged-file acceptance |
| DM-EXPORT-SCOPE | Dameng offline export segment scope | PR #270 merged | Implemented / real validation pending | Real damaged-file and complex type/LOB acceptance |
| MSSQL-HEAP-PAGES | SQL Server ordinary heap-page extraction | PR #269 merged; docs limit support to 8 KiB uncompressed ordinary rows; real MDF/NDF not validated | Partial | Compression, forwarding/overflow, LOB, native checksum and real MDF/NDF validation |
| ORA-SF-BUCKETS | Oracle SecureFile native hash-bucket evidence | PR #265 merged; bucket integrity/initial extent classification; variable-length bucket entries not decoded | Partial | Decode native UFS/CFS bucket entries; do not redo bucket integrity and canonical-order checks |
| MYSQL-PAGEZIP-REPLAY | MySQL Page-Zip modification-log replay | PR #264 merged; synthetic test claims, no live MySQL | Partial | Verify supported non-empty log operations against real-version tablespaces; preserve frame identity/terminator guards |
| ORA-BLOCK-BOUNDS | Oracle block geometry/RDBA bounds | PR #263 merged; eleven focused boundary cases described; no live Oracle DBF | Implemented / real validation pending | Do not repeat bounds checks; validate real block layouts and checksums |
| MYSQL-ZLOB-CHAIN | MySQL ZLOB continuation and malformed compressed LOB rejection | PR #262 merged; 179 focused tests reported, with 3 skipped; no live MySQL | Implemented / real validation pending | Real MySQL tablespace/LOB validation; do not redo merged trailer, length, link and chain guards |
| PG-WAL-REPLAY | PostgreSQL native WAL replay and Timeline workflow | Existing docs describe PG12+ recovery-instance workflow; live archive replay explicitly untested | Partial | Exercise disposable PG12/13/14+ backups, timeline chain, PITR target and row-level truth |
| MYSQL-BINLOG-TXN | MySQL Binlog transaction-level recovery | Existing engine/docs and earlier test reports exist; full multi-segment real replay and end-to-end acceptance not evidenced in this snapshot | Partial / verify exact gaps | Inspect current code before work; only implement missing archive continuity, transaction replay or acceptance |
| ORA-LOB-CONTENT | Oracle SecureFile/BASICFILE complete LOB reconstruction | Docs describe BASICFILE short-index limitations and SecureFile external-map workflow; native multi-level SecureFile index not complete | Partial | Native index parsing, cross-file mapping, ordered chunks, compression/dedup and real content digest |
| LINUX-FS-RECOVERY | ext4/XFS deleted and damaged file recovery | Existing real-image evidence exists, but delivery queue explicitly leaves broad real deleted/fragmented/sparse scenarios outstanding | Partial | Validate scenario-by-scenario; don't repeat already verified image cases |
| DISK-LAYOUT | GPT/MBR/LVM/RAID source layout | GPT/MBR baseline functionality exists in historical delivery scope; LVM/RAID still listed as next work | Partial | Inspect current implementation and add only missing LVM/RAID source-layout support |
| RELEASE-OFFLINE | Offline distributable package | Historical package evidence exists; recent source changes require a fresh build/install smoke test | Real validation pending | Rebuild from current master, record artifact digest, install and run recovery smoke tests on target OS/architectures |
| CLI-WEB-PARITY | Unified scan/preview/export/cancel/resume/report UX | Recovery primitives and reports exist; queue still calls for full shared CLI/Web acceptance | Partial / verify exact gaps | Compare current entry points; implement only missing parity or workflow steps |

## Required per-capability acceptance record

For each capability, record:

- Capability ID and exact scope.
- Master SHA, PR(s), and changed files.
- Database engine/version, OS/release, CPU architecture, page size and file format.
- Test type: unit, synthetic fixture, real damaged file, or live database.
- Source truth: expected row/object counts and independently generated hashes.
- Recovered rows/objects, missed rows, wrong rows/false positives, duplicate rows.
- Recovery rate = correctly recovered expected rows / expected recoverable rows.
- Miss rate = missed expected recoverable rows / expected recoverable rows.
- False-positive rate = incorrect recovered rows / all emitted rows.
- Source immutability result and output SHA-256.
- Known unsupported cases and reproducible test command.
- Final status and next action.

A capability can be marked **Accepted** only against its declared support matrix and required real-environment evidence. Synthetic tests remain useful but never substitute for real acceptance.

### Joint recovery regression coverage (synthetic only)

- KES V9. The as-received runner accepts an independent JSON object in place of the legacy change list. Use `before` keyed by qualified table name with arrays of complete SQL rows, and `transactions` in commit order. Each item contains `xid`, `changes` in the legacy format, and `after` with all tracked tables. INSERT and DELETE use values, UPDATE uses where and values. Replay checks row multiplicity, committed parent mapping, operation order and every intermediate snapshot. The report lists verified_transactions. The caller supplies the independent snapshots. No real joint WAL/heap/TOAST capture was available.
- SQL Server. See mssql-heap.md for slot-relative IAM decoding and digest-backed link reconstruction. A synthetic torn chain plus two damaged data pages passes the as-received readback. No production version is certified.
- SecureFile. Experimental counted INODE hypothesis for 0x3d buckets uses a seven-byte prefix followed by N big-endian DBA/count pairs. The N>1 layout is inferred, with synthetic coverage only. Require every block to match the object and the sum of occupied lengths to match the declared total. Candidate ordering still requires independent full-content verification. Native variable-length UFS/CFS encoding and real DBF acceptance remain open.
