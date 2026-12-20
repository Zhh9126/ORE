# InnoDB tablespace integrity inventory

This module adds a read-only page inventory for raw InnoDB tablespace bytes. It reports complete page count and truncated trailing bytes, page-type distribution, space-ID distribution, expected space-ID mismatches, page ordinal mismatches, duplicate page numbers, page checksum mismatches using the existing mysqlrec implementation, trailer LSN/checksum mismatches, unknown page types and all-zero pages.

It does not pad partial pages, modify source data, repair checksums, infer table identity, or establish redo/undo consistency. A clean report is not a database recovery acceptance result. Source-version checksum compatibility, encryption/compression keys, dictionary metadata and recovery through the matching MySQL toolchain remain necessary.
