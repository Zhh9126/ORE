# MySQL SDI-driven row and external LOB export

SdiExtractor.external_lob_columns_for() derives BLOB, JSON and GEOMETRY
candidates from the recovered SDI table definition. SdiExtractor.iter_rows()
uses that schema and the InnoDB scanner without requiring callers to list
external columns manually.

A candidate is followed only when its 20-byte value points to an in-range
page whose page number, tablespace ID and LOB page type match the reference.
Inline values remain inline. External reads use the bounded LOB reader and
enforce page and byte budgets plus exact output length.

SdiExtractor.export_rows() streams decoded rows to JSONL, encodes binary
values as base64 objects, fsyncs the output and independently verifies the
finished file's SHA-256. An optional acceptance report records the output
hash and row count.

This does not establish MVCC visibility or prove that the source tablespace
was transaction-consistent. Encrypted/compressed tablespaces and every
version-specific MySQL LOB layout are not claimed as supported by this change.
