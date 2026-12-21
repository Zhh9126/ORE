# XFS BMAP B+Tree reconstruction

The BMAP/BMA3 walker validates strictly increasing internal separator keys,
requires each child subtree's first logical extent to match its separator,
rejects null/invalid child pointers, and checks leaf extent ordering and
overlap. Existing depth-first traversal retains cycle detection, v5 CRC32C,
block address, UUID and owner validation, plus per-level sibling-chain
consistency.

The file reader reconstructs logical extents and zero-fills holes and
unwritten extents. Export now uses exclusive creation and independent
SHA-256 readback verification. Optional report_path produces the unified
acceptance JSON.

The walker remains read-only. Realtime-device files, reflink/shared extent
semantics, metadata repair and live damaged-device validation are not
certified by these changes.
