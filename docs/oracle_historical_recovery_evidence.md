# Oracle historical recovery evidence discovery

## Entry point
The online Oracle probe now calls recovery.ora_online.probe_oracle_recovery_evidence through the existing recover-any probe. The probe is read-only and reports:

- V$DATABASE: DB name, DBID, current SCN and Flashback Database state.
- V$PARAMETER and V$UNDOSTAT: configured UNDO_RETENTION, tuned retention estimate, max query length and oldest sampled statistics time.
- V$FLASHBACK_DATABASE_LOG: oldest flashback SCN/time, retention target and flashback log size, where accessible.
- V$ARCHIVED_LOG: available archived-log sequence ranges grouped by thread and RESETLOGS incarnation, with coarse gap suspicion.
- V$LOG: online redo group count and CURRENT/ACTIVE counts.
- Recycle Bin, dictionary and Flashback Archive accessibility/counts.

## Safety interpretation
- UNDO_RETENTION is a setting, not proof that the requested historical version remains available.
- V$UNDOSTAT values are rolling estimates; the actual requested SCN must still be queried.
- Flashback Database logging and Flashback Query over UNDO are distinct mechanisms.
- Archive sequence min/max/count is an inventory only; a real REDO apply must validate every required sequence, thread, incarnation, checksum and backup checkpoint.
- The probe does not run FLASHBACK, RMAN, ALTER DATABASE, INSERT, UPDATE or DELETE; it never starts recovery or mutates the source.

## Existing recovery engine
flashback_undelete remains the actual logical row recovery path: it probes historical snapshots, falls back to SCN-based lookup where supported, extracts deleted rowids and writes an undo_insert.sql artifact. This PR adds automatic evidence discovery and evidence-aware planning; it does not claim an end-to-end Oracle restore has been executed on a live database.

## Remaining work
- Bind the selected target SCN to the measured UNDO window and report the exact failure reason per candidate.
- Add automatic archived REDO gap verification per thread/incarnation and RMAN restore/recover staging.
- Add isolated Oracle recovery target creation, execution approval, row-by-row verification and rollback.
- Validate view access and query behavior against supported Oracle releases (11g, 12c, 19c, 21c, 23ai).
