# XFS v5 reflink refcount verification

For v5 filesystems with the REFLINK read-only-compatible feature, the scanner
now inventories each allocation group's AGF refcount root and walks its R3FC
short-format B+Tree. It verifies AGF and tree CRC32C, UUID, block address,
allocation-group owner, node level/count, child separator keys, record
ranges, reference counts and sibling continuity.

Verified refcount records are intersected with each recovered inode's BMAP
extents. Recovery results identify shared physical ranges and their reference
counts. This uses the v5 read-only-compatible REFLINK feature bit and per-allocation-group reference-count B+Trees. If any allocation-group refcount tree fails validation, the inventory
is marked incomplete and shared-range annotations are withheld.

RMAPBT-enabled filesystems additionally validate the AGF reverse-map root and walk RMB3 trees, checking CRC32C, UUID, block identity, AG owner, record bounds, logical offsets, child separator keys and sibling continuity. Per-inode audits distinguish refcount COW staging ranges from shared data ranges and compare data-fork physical ownership with rmap records. The rmap parser uses the documented RMB3 short-pointer header, low/high separator keys for overlapping records, and the special COW owner value rather than inventing a COW offset flag.

This is metadata validation and shared-range identification, not a reflink reconstruction of missing inode forks or copy-on-write replay. Owner checks are reported as metadata evidence and still require validation against real damaged-device images. Realtime-device files remain unsupported.
