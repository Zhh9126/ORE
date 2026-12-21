# PostgreSQL WAL segment filename identity

`WalReader.parse_segments(..., verify_filenames=True)` enables a strict cross-check between each raw WAL segment's 24-hex archive filename and its first long page header.

The check validates:

- timeline ID encoded in the filename against the page header;
- segment index range for the segment size;
- log/segment number converted to the expected first page address;
- expected start address against the first page header.

The default remains disabled for compatibility with caller-named fixtures and nonstandard archive staging paths. Enable it when consuming canonical PostgreSQL WAL archive filenames. Existing page-header continuity and cluster/timeline checks remain active in strict segment parsing.

This is an identity and ordering preflight, not a transaction-consistency proof, timeline-switch implementation, redo validation, or recovery guarantee. Tests use synthetic filenames and arithmetic only; no live PostgreSQL WAL archive was exercised.
