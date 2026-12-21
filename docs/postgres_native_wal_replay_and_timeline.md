# PostgreSQL timeline validation and native WAL replay

The timeline parser validates .history syntax, parent IDs and monotonic switch
LSNs. When a history directory and base timeline are supplied, the chain
validator checks every parent history file and verifies ancestry prefixes.

The recovery-instance workflow currently requires PostgreSQL 12 or later (the recovery.signal-based configuration format); older recovery.conf-based releases are rejected rather than silently starting outside recovery. For PostgreSQL 12/13, pg_is_wal_replay_paused() is used as the actual paused-state check (these releases document true as recovery paused). PostgreSQL 14 and later use pg_get_wal_replay_pause_state() to distinguish not-paused, pause-requested and paused states. The workflow clones a physical base backup into a new,
nonexistent data directory, writes recovery.signal and recovery settings, and
starts it with pg_ctl. PostgreSQL itself performs WAL record redo, including
resource-manager-specific recovery logic. The workflow supports a recovery
target time, LSN or name and uses recovery_target_action=pause by default. Exactly one recovery target (time, LSN or name) is mandatory; replaying to end-of-archive without a target could otherwise let PostgreSQL finish recovery as a standalone writable server. The inspection helper queries pg_is_in_recovery(), pg_last_wal_replay_lsn() and the version-appropriate pause function. PG12/13 pg_is_wal_replay_paused() returns true only when recovery is paused; PG14+ pg_get_wal_replay_pause_state() distinguishes not-paused, pause-requested and paused. An optional expected PITR LSN is compared numerically with the replay LSN; handoff is withheld until the target is reached. The operator can distinguish read-only recovery access from a writable post-recovery instance.

The source backup is not modified. Symlinked tablespaces or pg_wal paths are
rejected until the operator explicitly clones and remaps them. The workflow
does not promote a standby or perform HA failover/failback. Use the isolated
socket directory and port only after checking pg_is_in_recovery() and the
recovery target state.

Live WAL archive replay against a production PostgreSQL instance has not been
executed by synthetic unit tests; use a disposable physical backup for
end-to-end validation.
