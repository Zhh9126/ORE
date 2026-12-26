# Read-only recovery evidence probe

## Scope
`recovery.evidence_probe.probe_evidence(engine, root)` inventories a local evidence directory without connecting to a database, reading credentials, modifying files, or starting recovery.

## Detection rules
- MySQL: recognize the binlog magic, parse the FORMAT_DESCRIPTION_EVENT and complete event stream using the existing BinlogReader; report GTID, XID/COMMIT, row events, decode errors and destructive DDL positions. A file is positive binlog evidence only when at least one complete event was parsed without decode errors.
- PostgreSQL / Kingbase / openGauss: validate WAL page magic and timeline, and compare the filename timeline where the standard 24-hex name is present. This does not prove segment continuity or vendor-specific record compatibility.
- Dameng: use the existing read-only rlog analyzer and require a valid DB magic plus physical packages before reporting REDO evidence.
- Oracle: inventory likely DBF, archive, backup and undo-named artifacts. These are filename candidates only; online state, actual Undo retention and recycle-bin state are not inferred.
- All engines: do not follow symlinked directories/files; bound file count and file size; report paths relative to the selected root and preserve scan limitations.

## Safety and interpretation
- A positive flag means a recognizable local artifact was found, not that a recovery target time is covered.
- WAL/binlog/REDO continuity, backup chain validity, encryption keys, catalog visibility and database version compatibility require additional checks.
- No credentials are accepted by this interface.
- Live read-only SQL probes must be separate opt-in adapters with explicit connection configuration and least-privilege credentials.
- Never run a generated inverse SQL script against the source database; execute only in an isolated recovery instance and verify row-level results.
