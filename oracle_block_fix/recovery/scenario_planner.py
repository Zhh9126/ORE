"""Evidence-gated recovery planning for common database incidents.

This module only builds a recovery plan. It never executes SQL, replays logs,
modifies a source database, or writes to source datafiles. A strategy is
eligible only when every required evidence flag is explicitly True. Readiness
is kept separate from evidence so a detected source does not imply that an
engine adapter is production-ready.
"""
from __future__ import annotations

from typing import Any, Dict, Iterable, List, Mapping, Tuple


ENGINE_ALIASES = {
    "oracle": "oracle",
    "mysql": "mysql",
    "postgres": "postgresql",
    "postgresql": "postgresql",
    "pg": "postgresql",
    "dm": "dameng",
    "dameng": "dameng",
    "kingbase": "kingbase",
    "kingbasees": "kingbase",
    "kes": "kingbase",
    "opengauss": "opengauss",
    "gauss": "opengauss",
}

SCENARIO_ALIASES = {
    "delete": "delete_rows",
    "delete_rows": "delete_rows",
    "update": "update_rows",
    "update_rows": "update_rows",
    "drop": "drop_table",
    "drop_table": "drop_table",
    "truncate": "truncate_table",
    "truncate_table": "truncate_table",
    "drop_database": "drop_database",
    "database_drop": "drop_database",
    "corruption": "data_corruption",
    "data_corruption": "data_corruption",
    "corrupt_block": "data_corruption",
    "datafile_loss": "datafile_loss",
    "file_loss": "datafile_loss",
}

EVIDENCE_KEYS = frozenset({
    "online", "undo", "binlog", "wal", "redo", "backup", "snapshot",
    "datafile", "dictionary", "catalog", "recyclebin",
})

# Each tuple is (strategy id, label, required evidence, readiness).
# "implemented" means an existing engine path is registered; it does not
# certify the user's exact version or incident. "partial" is never promoted
# to the automatic recommendation. "planned" is shown for gap visibility.
_STRATEGIES: Dict[Tuple[str, str], Tuple[Tuple[str, str, Tuple[str, ...], str], ...]] = {
    ("oracle", "delete_rows"): (
        ("oracle_flashback_versions", "Flashback Versions / Undo", ("online", "undo"), "implemented"),
        ("oracle_redo_reconstruction", "REDO / Archive Log reconstruction", ("redo",), "partial"),
        ("oracle_heap_mining", "Datafile heap-row mining", ("datafile", "dictionary"), "implemented"),
    ),
    ("oracle", "update_rows"): (
        ("oracle_flashback_versions", "Flashback Versions / Undo", ("online", "undo"), "implemented"),
        ("oracle_redo_reconstruction", "REDO / Archive Log reconstruction", ("redo",), "partial"),
        ("oracle_heap_mining", "Datafile historical-row mining", ("datafile", "dictionary"), "implemented"),
    ),
    ("oracle", "drop_table"): (
        ("oracle_recyclebin", "Recycle Bin object restore", ("online", "recyclebin"), "implemented"),
        ("oracle_pitr", "Isolated backup + REDO PITR", ("backup", "redo"), "partial"),
        ("oracle_segment_mining", "Datafile segment reconstruction", ("datafile", "dictionary"), "implemented"),
    ),
    ("oracle", "truncate_table"): (
        ("oracle_flashback_table", "Flashback Table / Undo", ("online", "undo"), "partial"),
        ("oracle_pitr", "Isolated backup + REDO PITR", ("backup", "redo"), "partial"),
        ("oracle_segment_mining", "Historical segment mining", ("datafile", "dictionary"), "partial"),
    ),
    ("oracle", "drop_database"): (
        ("oracle_database_pitr", "Backup + archived REDO recovery", ("backup", "redo"), "partial"),
        ("oracle_snapshot_restore", "Storage snapshot recovery", ("snapshot",), "partial"),
        ("oracle_datafile_salvage", "Datafile salvage", ("datafile",), "partial"),
    ),
    ("oracle", "data_corruption"): (
        ("oracle_block_recovery", "RMAN block recovery", ("online", "backup", "redo"), "partial"),
        ("oracle_snapshot_block_copy", "Snapshot block replacement", ("snapshot",), "partial"),
        ("oracle_heap_mining", "Offline block and row mining", ("datafile",), "implemented"),
    ),
    ("oracle", "datafile_loss"): (
        ("oracle_backup_restore", "Backup datafile restore", ("backup",), "partial"),
        ("oracle_snapshot_restore", "Storage snapshot restore", ("snapshot",), "partial"),
    ),

    ("mysql", "delete_rows"): (
        ("mysql_binlog_flashback", "Binlog row-image flashback", ("binlog",), "implemented"),
        ("mysql_pitr", "Backup + Binlog point-in-time recovery", ("backup", "binlog"), "partial"),
        ("mysql_ibd_mining", "InnoDB deleted-row mining", ("datafile", "dictionary"), "implemented"),
    ),
    ("mysql", "update_rows"): (
        ("mysql_binlog_flashback", "Binlog before-image reconstruction", ("binlog",), "implemented"),
        ("mysql_pitr", "Backup + Binlog point-in-time recovery", ("backup", "binlog"), "partial"),
        ("mysql_ibd_mining", "InnoDB historical-page mining", ("datafile", "dictionary"), "partial"),
    ),
    ("mysql", "drop_table"): (
        ("mysql_pitr", "Backup + Binlog isolated PITR", ("backup", "binlog"), "partial"),
        ("mysql_ibd_mining", "Orphan IBD and SDI reconstruction", ("datafile",), "implemented"),
        ("mysql_snapshot_restore", "Storage snapshot recovery", ("snapshot",), "partial"),
    ),
    ("mysql", "truncate_table"): (
        ("mysql_pitr", "Backup + Binlog isolated PITR", ("backup", "binlog"), "partial"),
        ("mysql_ibd_mining", "Residual InnoDB page mining", ("datafile", "dictionary"), "partial"),
        ("mysql_snapshot_restore", "Storage snapshot recovery", ("snapshot",), "partial"),
    ),
    ("mysql", "drop_database"): (
        ("mysql_database_pitr", "Backup + Binlog database recovery", ("backup", "binlog"), "partial"),
        ("mysql_snapshot_restore", "Storage snapshot recovery", ("snapshot",), "partial"),
        ("mysql_ibd_mining", "Orphan tablespace salvage", ("datafile",), "partial"),
    ),
    ("mysql", "data_corruption"): (
        ("mysql_page_recovery", "InnoDB page and tablespace recovery", ("datafile", "dictionary"), "partial"),
        ("mysql_backup_restore", "Backup restore", ("backup",), "partial"),
        ("mysql_snapshot_restore", "Snapshot page replacement", ("snapshot",), "partial"),
    ),
    ("mysql", "datafile_loss"): (
        ("mysql_backup_restore", "Tablespace / database backup restore", ("backup",), "partial"),
        ("mysql_snapshot_restore", "Storage snapshot restore", ("snapshot",), "partial"),
    ),

    ("postgresql", "delete_rows"): (
        ("pg_wal_reconstruction", "WAL transaction reconstruction", ("wal",), "implemented"),
        ("pg_pitr", "Base backup + WAL PITR", ("backup", "wal"), "partial"),
        ("pg_heap_mining", "Heap dead-tuple mining", ("datafile", "catalog"), "implemented"),
    ),
    ("postgresql", "update_rows"): (
        ("pg_wal_reconstruction", "WAL before-image reconstruction", ("wal",), "partial"),
        ("pg_pitr", "Base backup + WAL PITR", ("backup", "wal"), "partial"),
        ("pg_heap_mining", "Historical heap-version mining", ("datafile", "catalog"), "partial"),
    ),
    ("postgresql", "drop_table"): (
        ("pg_pitr", "Base backup + WAL isolated PITR", ("backup", "wal"), "partial"),
        ("pg_wal_object_recovery", "WAL object-history reconstruction", ("wal",), "partial"),
        ("pg_heap_mining", "Heap and catalog reconstruction", ("datafile", "catalog"), "partial"),
    ),
    ("postgresql", "truncate_table"): (
        ("pg_pitr", "Base backup + WAL isolated PITR", ("backup", "wal"), "partial"),
        ("pg_wal_object_recovery", "Old relfilenode WAL reconstruction", ("wal",), "partial"),
        ("pg_heap_mining", "Residual heap mining", ("datafile", "catalog"), "partial"),
    ),
    ("postgresql", "drop_database"): (
        ("pg_database_pitr", "Base backup + WAL database recovery", ("backup", "wal"), "partial"),
        ("pg_snapshot_restore", "Storage snapshot recovery", ("snapshot",), "partial"),
        ("pg_heap_mining", "Datafile and catalog salvage", ("datafile", "catalog"), "partial"),
    ),
    ("postgresql", "data_corruption"): (
        ("pg_wal_fpi_recovery", "WAL full-page-image recovery", ("wal",), "partial"),
        ("pg_page_recovery", "Heap page reconstruction", ("datafile", "catalog"), "partial"),
        ("pg_backup_restore", "Base backup restore", ("backup",), "partial"),
    ),
    ("postgresql", "datafile_loss"): (
        ("pg_backup_restore", "Base backup + WAL restore", ("backup", "wal"), "partial"),
        ("pg_snapshot_restore", "Storage snapshot restore", ("snapshot",), "partial"),
    ),

    ("dameng", "delete_rows"): (
        ("dm_redo_undo", "DM transaction-log reconstruction", ("online", "redo"), "partial"),
        ("dm_dbf_mining", "MAIN.DBF deleted-row recovery", ("datafile", "dictionary"), "implemented"),
        ("dm_backup_pitr", "Backup + REDO recovery", ("backup", "redo"), "partial"),
    ),
    ("dameng", "update_rows"): (
        ("dm_redo_undo", "DM transaction before-image reconstruction", ("online", "redo"), "partial"),
        ("dm_dbf_mining", "Historical DBF page mining", ("datafile", "dictionary"), "partial"),
        ("dm_backup_pitr", "Backup + REDO recovery", ("backup", "redo"), "partial"),
    ),
    ("dameng", "drop_table"): (
        ("dm_backup_pitr", "Backup + REDO isolated recovery", ("backup", "redo"), "partial"),
        ("dm_dbf_mining", "DBF segment reconstruction", ("datafile", "dictionary"), "partial"),
    ),
    ("dameng", "truncate_table"): (
        ("dm_backup_pitr", "Backup + REDO isolated recovery", ("backup", "redo"), "partial"),
        ("dm_dbf_mining", "Residual DBF page mining", ("datafile", "dictionary"), "partial"),
    ),
    ("dameng", "drop_database"): (
        ("dm_database_restore", "Database backup restore", ("backup",), "partial"),
        ("dm_snapshot_restore", "Storage snapshot restore", ("snapshot",), "partial"),
    ),
    ("dameng", "data_corruption"): (
        ("dm_dbf_mining", "DBF page and row salvage", ("datafile", "dictionary"), "partial"),
        ("dm_backup_restore", "Backup restore", ("backup",), "partial"),
    ),
    ("dameng", "datafile_loss"): (
        ("dm_backup_restore", "Datafile backup restore", ("backup",), "partial"),
        ("dm_snapshot_restore", "Storage snapshot restore", ("snapshot",), "partial"),
    ),

    ("kingbase", "delete_rows"): (
        ("kes_wal_reconstruction", "Kingbase WAL reconstruction", ("wal",), "implemented"),
        ("kes_heap_mining", "KES heap-page recovery", ("datafile", "catalog"), "implemented"),
        ("kes_backup_pitr", "Backup + WAL PITR", ("backup", "wal"), "partial"),
    ),
    ("kingbase", "update_rows"): (
        ("kes_wal_reconstruction", "Kingbase WAL before-image reconstruction", ("wal",), "partial"),
        ("kes_heap_mining", "KES historical heap mining", ("datafile", "catalog"), "partial"),
        ("kes_backup_pitr", "Backup + WAL PITR", ("backup", "wal"), "partial"),
    ),
    ("kingbase", "drop_table"): (
        ("kes_backup_pitr", "Backup + WAL isolated recovery", ("backup", "wal"), "partial"),
        ("kes_wal_object_recovery", "WAL object-history reconstruction", ("wal",), "partial"),
        ("kes_heap_mining", "Heap and catalog reconstruction", ("datafile", "catalog"), "partial"),
    ),
    ("kingbase", "truncate_table"): (
        ("kes_backup_pitr", "Backup + WAL isolated recovery", ("backup", "wal"), "partial"),
        ("kes_wal_object_recovery", "Old relation WAL reconstruction", ("wal",), "partial"),
        ("kes_heap_mining", "Residual heap mining", ("datafile", "catalog"), "partial"),
    ),
    ("kingbase", "drop_database"): (
        ("kes_database_pitr", "Backup + WAL database recovery", ("backup", "wal"), "partial"),
        ("kes_snapshot_restore", "Storage snapshot recovery", ("snapshot",), "partial"),
    ),
    ("kingbase", "data_corruption"): (
        ("kes_wal_fpi_recovery", "WAL full-page-image recovery", ("wal",), "partial"),
        ("kes_heap_mining", "KES page reconstruction", ("datafile", "catalog"), "partial"),
        ("kes_backup_restore", "Backup restore", ("backup",), "partial"),
    ),
    ("kingbase", "datafile_loss"): (
        ("kes_backup_restore", "Datafile backup restore", ("backup", "wal"), "partial"),
        ("kes_snapshot_restore", "Storage snapshot restore", ("snapshot",), "partial"),
    ),

    ("opengauss", "delete_rows"): (
        ("gauss_wal_reconstruction", "openGauss WAL reconstruction", ("wal",), "partial"),
        ("gauss_astore_mining", "Astore page mining", ("datafile", "catalog"), "partial"),
    ),
    ("opengauss", "update_rows"): (
        ("gauss_wal_reconstruction", "openGauss WAL before-image reconstruction", ("wal",), "planned"),
        ("gauss_astore_mining", "Astore historical tuple mining", ("datafile", "catalog"), "partial"),
        ("gauss_ustore_undo", "Ustore undo-chain recovery", ("online", "undo"), "planned"),
    ),
    ("opengauss", "drop_table"): (
        ("gauss_pitr", "Backup + WAL isolated PITR", ("backup", "wal"), "partial"),
        ("gauss_wal_object_recovery", "WAL object-history reconstruction", ("wal",), "planned"),
        ("gauss_astore_mining", "Astore relation reconstruction", ("datafile", "catalog"), "partial"),
    ),
    ("opengauss", "truncate_table"): (
        ("gauss_pitr", "Backup + WAL isolated PITR", ("backup", "wal"), "partial"),
        ("gauss_wal_object_recovery", "Old relation WAL reconstruction", ("wal",), "planned"),
    ),
    ("opengauss", "drop_database"): (
        ("gauss_database_pitr", "Backup + WAL database recovery", ("backup", "wal"), "partial"),
        ("gauss_snapshot_restore", "Storage snapshot restore", ("snapshot",), "partial"),
    ),
    ("opengauss", "data_corruption"): (
        ("gauss_wal_fpi_recovery", "WAL page-image recovery", ("wal",), "partial"),
        ("gauss_astore_mining", "Astore page reconstruction", ("datafile", "catalog"), "partial"),
        ("gauss_backup_restore", "Backup restore", ("backup",), "partial"),
    ),
    ("opengauss", "datafile_loss"): (
        ("gauss_backup_restore", "Datafile backup restore", ("backup", "wal"), "partial"),
        ("gauss_snapshot_restore", "Storage snapshot restore", ("snapshot",), "partial"),
    ),
}


def normalize_engine(engine: str) -> str:
    """Return the canonical engine id or raise ValueError."""
    key = str(engine or "").strip().lower()
    if key not in ENGINE_ALIASES:
        raise ValueError("unsupported database engine: %s" % (key or "<empty>"))
    return ENGINE_ALIASES[key]


def normalize_scenario(scenario: str) -> str:
    """Return the canonical incident id or raise ValueError."""
    key = str(scenario or "").strip().lower().replace("-", "_").replace(" ", "_")
    if key not in SCENARIO_ALIASES:
        raise ValueError("unsupported recovery scenario: %s" % (key or "<empty>"))
    return SCENARIO_ALIASES[key]


def plan_recovery(engine: str, scenario: str,
                  evidence: Mapping[str, Any]) -> Dict[str, Any]:
    """Build a deterministic, evidence-gated plan without executing recovery.

    Evidence values must be actual booleans. Missing evidence is treated as
    unavailable; truthy strings/numbers are rejected to avoid unsafe routing.
    Only an eligible strategy marked "implemented" may be recommended.
    """
    canonical_engine = normalize_engine(engine)
    canonical_scenario = normalize_scenario(scenario)
    if not isinstance(evidence, Mapping):
        raise TypeError("evidence must be a mapping")
    unknown = sorted(set(evidence) - EVIDENCE_KEYS)
    if unknown:
        raise ValueError("unknown evidence keys: %s" % ", ".join(unknown))
    invalid = sorted(k for k, v in evidence.items() if type(v) is not bool)
    if invalid:
        raise TypeError("evidence values must be booleans: %s" % ", ".join(invalid))

    strategies = _STRATEGIES.get((canonical_engine, canonical_scenario), ())
    candidates: List[Dict[str, Any]] = []
    for strategy_id, label, required, readiness in strategies:
        missing = [key for key in required if evidence.get(key) is not True]
        candidates.append({
            "id": strategy_id,
            "label": label,
            "requires": list(required),
            "missing_evidence": missing,
            "eligible": not missing,
            "readiness": readiness,
            "automatic": readiness == "implemented" and not missing,
        })

    recommended = next((item for item in candidates if item["automatic"]), None)
    if recommended:
        status = "ready"
    elif any(item["eligible"] for item in candidates):
        status = "evidence_only"
    else:
        status = "insufficient_evidence"

    return {
        "format": "ore-recovery-plan-v1",
        "engine": canonical_engine,
        "scenario": canonical_scenario,
        "status": status,
        "recommended_strategy": recommended["id"] if recommended else None,
        "candidates": candidates,
        "source_mutation": False,
        "execution_started": False,
        "warnings": [
            "Planning only: no recovery command was executed.",
            "Run recovery against an isolated copy or recovery instance; do not overwrite the source.",
            "Readiness is not a version-specific compatibility or end-to-end acceptance certificate.",
        ],
    }
