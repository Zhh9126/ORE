# MySQL InnoDB LOB bounded read entry point

`mysqlrec.lob.read_lob_checked` is an opt-in fail-closed wrapper around the existing legacy BLOB, FIRST_BLOB and ZLOB decoders. It requires an exact 20-byte inline reference, accepts only the configured page-size allowlist, bounds the maximum declared LOB length and page-read count, checks that each page read returns exactly one configured page, and requires recovered output length to equal the reference length.

The wrapper does not change the legacy `read_lob` behavior. Callers must explicitly select the checked entry point. A zero-length reference returns an empty byte string without reading a page.

The allowlist is a parser geometry policy, not proof that every MySQL release or tablespace mode supports every size. Existing LOB layout comments describe format families, not a certification of every 5.7/8.0/8.4/9.x release. This code does not validate page checksums, LOB ownership/version visibility, redo/undo dependencies, transaction consistency, compression variants beyond existing decoder behavior, or server startup. No direct cross-major or cross-platform file reuse is authorized by this wrapper.

Tests use synthetic page bytes only. Live-server fixtures, exact source release/build, vendor documentation mapping and recovery comparisons are still required before marking any release combination supported.
