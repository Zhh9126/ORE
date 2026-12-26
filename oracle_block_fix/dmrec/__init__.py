"""dmrec: DaMeng (达梦 DM8/DM9) offline recovery engine.

Distilled from the dmdul / bic-dmdul research (gitee sun-ying1119/dmdul,
github greatfinish/dmdul, xuji755/bic-dmdul) with the *defects of the
reference implementations fixed* in our engine:

* page size auto-probe (4/8/16/32 KiB) instead of a hard-coded 8K
* row-length status word is BIG-ENDIAN (both reference tools read it LE,
  which turns every length into garbage and the 0x8000 delete flag into
  random behaviour on rows > 255 bytes)
* the 19-byte transaction tail (clu_rowid + undo ptr + 48-bit trx_id) is
  stripped from the row payload before column decoding
* 2-bit-per-column metadata honouring the documented state table
  (00 = inline, 01 = out-of-line/LOB, 10 = reject, 11 = NULL)
* slot directory supports the protection-tail sizes of 16/32K pages
  (protection_tail = (page_size/4096 - 1) * 4 + 12), not only 8K

DaMeng has never published the on-disk format; offsets follow the
reverse-engineering notes of the reference projects and are validated
against synthetic pages in tests.  Real-world samples should always be
verified with ``dmscan`` first.
"""
