# PostgreSQL relation segment gap reporting

`build_relation_manifest()` now emits inclusive `missing_ranges` and an exact `missing_segment_count`. The legacy `missing_segments` field is a bounded sample controlled by `max_missing_segments` (default 1000), with `missing_segments_truncated` indicating whether the sample is incomplete.

Gap detection sorts the present segment numbers and walks adjacent values. Its work is proportional to the number of present segment files, not the numeric value of the largest suffix. This avoids constructing `set(range(...))` for sparse or hostile segment names.

The input iterator is bounded by `max_input_files` (default 100000). The configured limit is a defensive ceiling, not a claim about PostgreSQL's maximum relation size. Relation filenames still do not prove database, tablespace, catalog, major-version or WAL identity. The manifest continues to set `restore_authorized=false`; no page checksum, WAL replay or transaction consistency is certified.

Tests use synthetic filenames only. They do not establish live PostgreSQL restore compatibility or validate any vendor release combination.
