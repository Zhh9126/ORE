# Unified recovery acceptance report

disk_recovery.recovery_report emits ore-recovery-acceptance-v1 JSON with
engine/source identity, records seen, output counts, per-output size and
SHA-256, verification status, and structured failure reasons.

NTFS full-volume recovery and XFS scan can write this report with their
report_path argument. MySQL SDI row export can do the same while producing
JSONL with a record count. Existing verified export primitives are reused;
the report independently reads each completed output and recomputes SHA-256.

A verified hash proves only that the output bytes match the bytes written by
the recovery process. It does not prove source transaction consistency,
semantic validity of every database row, or successful import into a live
database. Record counts are recovery/export counts, not necessarily source
database table cardinalities.
