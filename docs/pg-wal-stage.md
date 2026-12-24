# Assemble a PostgreSQL WAL directory

From oracle_block_fix run

    python -m pgrec.wal_stage manifest.json /archive /mirror --parent /restore --max-bytes 1073741824

Use the wal_archive manifest, optionally with min_copies. Supply stable read-only sources and an existing trusted writable parent outside the archives. The byte limit applies to output after rounding out to whole segments, not to the initial archive audit or memory. Free space is checked but not reserved.

Only consume directory from a successful JSON result (staged true, exit 0). Each run creates a private ore-* folder, verifies copied bytes against the manifest, and renames .pending to wal on success. Handled copy errors clean up the run. A hard crash can leave temporary files. Check for inactive runs before manual cleanup. No automatic retention or power-loss durability guarantee.

This stages a single timeline of complete segments. Supply base backups and any timeline history separately. No PostgreSQL instance is started or modified.
