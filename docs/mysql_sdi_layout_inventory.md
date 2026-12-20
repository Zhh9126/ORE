# MySQL InnoDB SDI tablespace layout inventory

`SdiExtractor.inspect_layout()` performs a read-only structural inventory over complete fixed-size InnoDB pages. It reports the requested page size, complete page count, unpadded trailing bytes, page-type histogram, SDI page positions, per-Space-ID counts, and physical/header page-number mismatches.

Supported page-size values accepted by this preflight are 4, 8, 16, 32 and 64 KiB. Acceptance here is a parser geometry constraint only; it is not a claim that every MySQL release, compression mode, encryption mode or tablespace configuration supports every size.

SDI is a MySQL 8.0+ feature. The presence of an SDI page is not an exact server-version fingerprint. This inventory does not validate page checksums, SDI B-tree reachability, zlib payload semantics, redo/undo dependencies, transaction consistency, or server startup. It always returns `export_authorized=false`. MySQL 5.7 has no SDI and must use an explicitly supported metadata source such as FRM-era metadata or backup/catalog evidence; do not infer a table definition from absent SDI.

Synthetic tests do not establish compatibility with live MySQL releases. Release-specific page-size, SDI and checksum behavior remains to be tested against the vendor server binaries and representative tablespace fixtures.
