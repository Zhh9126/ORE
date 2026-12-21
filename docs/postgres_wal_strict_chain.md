# PostgreSQL WAL strict segment and record recovery

WalReader.parse_segments(paths, verify_filenames=True) validates each
canonical 24-hex WAL archive filename against the first long page header:
timeline, segment size, segment index and expected first page address.
Segment page addresses and cluster/timeline identity remain continuous across
the supplied ordered files. Record continuations are assembled across page
and segment boundaries.

verify_records=True enables CRC32C and Prev-link checks through
pgrec.wal_integrity.validate_record. A mismatch aborts strict parsing and
clears partial records/FPI/statistics instead of exposing a partial recovery.

These switches are preflight and record-integrity checks, not a PostgreSQL
redo/replay implementation, timeline switch, or proof of transaction-
consistent PITR. Canonical archive names are required only when filename
verification is enabled.
