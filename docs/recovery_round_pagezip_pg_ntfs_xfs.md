# ORE recovery round: Page-Zip, PostgreSQL PITR, NTFS index streams and XFS ownership

## MySQL InnoDB Page-Zip

The new `mysqlrec.pagezip` path is deliberately separate from transparent
`FIL_PAGE_COMPRESSED` page compression. It validates a physical compressed
INDEX page, checks heap/record counters and dense-directory offsets, inflates
the Page-Zip zlib stream with the logical page's window size, and uses the
system zlib `Z_BLOCK` boundary to decode the compact index-field descriptor
when the system zlib ABI is available. The scanner exposes this through
`view_page_zip`.

For secondary-index leaf pages with an empty modification log, ORE now reconstructs
raw record bodies, heap numbers, linked-list headers and the sparse page directory.
For clustered leaf records call scanner.view_page_zip_records(n, index_is_clustered=True)
with the physical frame stride. The logical page is 16 KiB. The decoder uses
compact NULL flags and reverse variable lengths to restore the 6-byte transaction
ID and 7-byte roll pointer in physical heap order. Records are returned in key
order with raw bytes, trx_id, roll_ptr and delete flags. Free slots are excluded.
Structural checks do not establish checksum validity or transaction visibility.
Synthetic fixtures only. The clustered path replays changes to inline variable lengths
and NULL flags within physical record bounds. External fields require unchanged
metadata. Clear operations must finish on the free list or be followed by
replacement. Inserts require sequential heap numbers and a packed suffix of
fixed-width non-null records. Skipped heap numbers and overlaps reject the page.
updated_heap_numbers gives log order, inserted_heap_numbers lists allocations,
and cleared_heap_numbers lists records still cleared at the end of replay.
For short variable fields and nullable columns, the first log records may
allocate a contiguous packed suffix in order. Long-variable descriptors,
interleaved allocations and external-field inserts remain unsupported.
No SQL decoding or internal nodes.

Use resolve_external=True with a scanner over the complete same-space file
to bind legacy ZBLOB and ZBLOB2 pages. Each external entry retains the inline
prefix and reference plus either value or error. max_lob_bytes limits the
aggregate remote payload. Only unflagged references with offsets 12 or 38
are supported. For ZLOB_FIRST the reference must match the current LOB version.
The checked Page-Zip route follows first-page local index links and reads
nonfragment ZLOB_DATA continuations. It requires a unique exact zlib stream
when locating the first page payload heuristically. External index pages,
fragment pages, older versions and external free slots are unsupported.
Synthetic tests only. See [MySQL z_first_page_t](https://dev.mysql.com/doc/dev/mysql-server/latest/structlob_1_1z__first__page__t.html).
See [InnoDB zipdecompress](https://dev.mysql.com/doc/dev/mysql-server/8.4.0/zipdecompress_8cc.html).

## PostgreSQL 12/13/14+

The integration harness starts a version-matched PostgreSQL container, takes a
physical base backup, creates a named restore point, archives the exact WAL
segment containing it, performs native PITR with recovery pause, verifies the
target LSN, and invokes the ORE target-LSN-gated promotion API. The CI matrix is
PostgreSQL 12, 13, 14, 16 and 17. A successful matrix run is required before
claiming real engine validation.

## NTFS directory index streams

Nonresident stream extents can be merged only when their VCN ranges are
contiguous and their stream identity/size metadata agree. MFT directory
reconstruction now collects multiple `$I30` INDEX_ALLOCATION and BITMAP
extents, resolves extension-record references through ATTRIBUTE_LIST, and
checks referenced/loaded INDX VCNs against the bitmap. Root-only directories
with no INDEX_ALLOCATION do not require a bitmap.

The ATTRIBUTE_LIST itself still needs a bounded, multi-extent self-resolution
path before every possible fragmented list can be handled.

## XFS

RMAPBT inventory is independent of the reflink refcount feature. Inode audits
now check BMAP-to-RMAP and RMAP-to-BMAP ownership, including logical offsets.
COW staging ranges are not treated as inode file data: any overlap with a
candidate BMAP extent fails closed. Sparse logical gaps and unwritten extents
remain zero-filled rather than being fabricated from stale physical blocks.

This is metadata-based ownership validation, not a COW transaction replay
engine. Recovery of data that exists only in an interrupted COW staging fork
remains unsupported.

## Unified acceptance

A DB-API streaming adapter builds source and target table manifests using
explicit schema/data queries and stable ORDER BY keys. The caller must establish
equivalent consistent-read snapshots on both connections. The unified report
requires MySQL, PostgreSQL, NTFS and XFS engine reports plus passing MySQL and
PostgreSQL table-manifest comparisons; missing evidence cannot pass the gate.
