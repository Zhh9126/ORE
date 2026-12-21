# Explicit InnoDB off-page LOB row resolution

`InnodbScanner.iter_rows()` and `scan()` now accept an opt-in `external_columns` list. Only the named BLOB/JSON/GEOMETRY columns are interpreted as 20-byte external references; ordinary 20-byte inline values are never guessed to be pointers unless the caller explicitly selects that column.

Selected references are passed to `mysqlrec.lob.read_lob_checked`, which enforces page-size policy, a maximum page-read budget, a maximum declared LOB length, full page reads and exact recovered length. Text BLOB columns are decoded using their column charset; binary BLOB, JSON and GEOMETRY payloads remain bytes for the caller's serializer or format-specific decoder.

If a selected external reference is malformed, incomplete or exceeds the resource budget, row scanning raises `InnoDBError` rather than silently exporting a pointer or truncated value.

The option is deliberately opt-in: callers must obtain external-column selection from trusted table metadata/row-format evidence. It does not infer external storage from a 20-byte value. Synthetic page tests only; no live MySQL instance or production `.ibd` was tested by this change.
