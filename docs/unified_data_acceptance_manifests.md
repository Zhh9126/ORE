# Unified file and table data acceptance

The unified recovery report independently reads recovered files and verifies
their size and SHA-256. It can also accept source and target table manifests
containing record_count and a canonical SHA-256 digest, with an optional
schema_sha256. The comparison reports missing tables, row-count mismatches,
data digest mismatches and schema digest mismatches.

The report labels file-only checks as file-integrity-only. It labels
data-and-file acceptance only when the supplied table-manifest comparison
passes. A file hash alone does not prove database semantic correctness or
successful import.
