"""pgrec: PostgreSQL data recovery engine (zero third-party dependencies).

Distilled from PDU.py (Python v1.3) and PDU-PostgreSQLDataUnloader (C), with
every defect found in those references fixed:

* runtime layout probing for pg_class/pg_attribute (PG<=11 / 12-13 / 14+ /
  KingbaseES) instead of compile-time offsets
* full t_infomask handling: HEAP_XMAX_INVALID distinguishes rolled-back
  deletes, HEAP_HASEXTERNAL drives TOAST
* TOAST full chain: 18-byte external pointer -> chunk reassembly -> inline
  pglz decompression
* real numeric decoding (short/long header, base-10000 digits)
* correct varlena short-header alignment rule (att_align_pointer)
* brute scan with true tuple length and the correct pd_upper offset

Modules
-------
pages    - 8K heap page / line pointer / heap tuple header parsing
types    - binary type decoding (per-OID), varlena, alignment
catalog  - pg_database / pg_class / pg_attribute dictionary, filenode map
recover  - table listing, live/dead tuple unload, CSV / SQL / JSON output
wal      - WAL segment parsing (long header, cross-page, block refs, pglz)
carve    - page carving from raw devices / orphaned files
"""
