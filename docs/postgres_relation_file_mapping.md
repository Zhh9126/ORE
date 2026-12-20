# PostgreSQL relation-file name mapping (initial support)

ORE now has a conservative filename parser for PostgreSQL relation files: numeric relfilenode names, numbered segments, and the _fsm, _vm, and _init forks. It builds a manifest with logical segment offsets, missing-segment detection, duplicate detection, and rejected-name details.

This is discovery metadata only, not a database restore implementation. A relfilenode is not globally unique: resolve its database and tablespace directory and catalog mapping before treating it as a relation. Validate cluster major version, block size, page headers, backup consistency and WAL coverage before recovery. A contiguous list of filenames is not evidence of valid contents or transaction consistency.

The manifest deliberately returns restore_authorized=false. No file is rewritten, replayed, or presented as a recovered database. FSM/VM/INIT are classified independently and are not reconstructed by this module.
