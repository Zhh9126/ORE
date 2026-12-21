# MySQL DYNAMIC and COMPRESSED row-format handling

SDI row-format metadata is normalized before row scanning. Numeric InnoDB row-format enums are mapped as REDUNDANT=0, COMPACT=1, COMPRESSED=2 and DYNAMIC=3. DYNAMIC and COMPACT
use the compact record header parser; DYNAMIC BLOB/JSON/GEOMETRY columns are
automatically selected for external LOB reference probing. Page identity,
tablespace identity and LOB page type are checked before following a
20-byte external reference.

COMPRESSED is detected distinctly and currently fails closed: the scanner
does not treat page-zip bytes as an ordinary uncompressed index page. Full COMPRESSED page-zip decompression and row decode are not yet implemented. The transparent FIL_PAGE_COMPRESSED path is separate; corrupt transparent-compression pages and encrypted pages now fail closed instead of falling back to raw bytes.
This is intentional to avoid plausible-looking but corrupt row exports.

SDI row export streams JSONL, records the row count, encodes binary values
as Base64 and verifies the output SHA-256 by reading it back.
