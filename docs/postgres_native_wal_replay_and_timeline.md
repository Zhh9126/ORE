# PostgreSQL timeline validation and native WAL replay

The timeline parser validates .history syntax, parent IDs and monotonic switch
LSNs. When a history directory and base timeline are supplied, the chain
validator checks every parent history file and verifies ancestry prefixes.

The recovery-instance workflow clones a physical base backup into a new,
nonexistent data directory, writes recovery.signal and recovery settings, and
starts it with pg_ctl. PostgreSQL itself performs WAL record redo, including
resource-manager-specific recovery logic. The workflow supports a recovery
target time, LSN or name and uses recovery_target_action=pause by default.

The source backup is not modified. Symlinked tablespaces or pg_wal paths are
rejected until the operator explicitly clones and remaps them. The workflow
does not promote a standby or perform HA failover/failback. Use the isolated
socket directory and port only after checking pg_is_in_recovery() and the
recovery target state.

Live WAL archive replay against a production PostgreSQL instance has not been
executed by synthetic unit tests; use a disposable physical backup for
end-to-end validation.
