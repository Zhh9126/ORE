# PostgreSQL relation segment and page-header inspection

This release extends filename/segment discovery with conservative relation-file geometry and PostgreSQL page-header inspection. It validates supported block-size geometry, relfilenode/segment filename bounds, non-empty block-aligned segment length, configured segment-size ceiling, page-size marker, optional page-layout version, and PageHeaderData lower/upper/special boundaries. It reports per-page LSN, checksum field and invalid page indexes.

The checksum field is reported but NOT cryptographically verified. Page-header validity is not relation identity, database consistency, or recoverability. Database/tablespace/catalog mapping, major-version compatibility, base-backup consistency, WAL coverage and application-level validation remain separate mandatory steps. The result always sets restore_authorized=false.
