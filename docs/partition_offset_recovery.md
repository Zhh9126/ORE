# Recovery within a disk image

ORE can scan an ext2/3/4 or XFS filesystem at an explicit byte offset inside a whole-disk image. This avoids extracting the partition to another large temporary image.

```sh
aidbm linux-recover scan disk.img OFFSET=1048576 LENGTH=268435456 OUT=recovered
```

OFFSET is the nonnegative decimal byte position of the filesystem. LENGTH is its positive decimal byte length. Use known partition geometry. A nonzero OFFSET requires LENGTH to keep the selected partition bounded. Without both options, the existing whole-filesystem scan behavior is preserved. Values outside the source are rejected. OFFSET/LENGTH apply only to scan, and are rejected for other modes.

The backend capability was merged independently in PR #18 during this implementation. This change reuses that backend and connects it to the CLI. Both `Ext4Undelete(path, offset=..., length=...)` and `XfsUndelete(path, offset=..., length=...)` expose the same engine capability. The existing read-only PartitionView keeps filesystem seeks relative to the selected region and clamps reads at the boundary. This change adds context-manager support for the CLI probe. Existing calls without these arguments preserve their behavior. The source is opened read-only.

Five focused checks cover view bounds, invalid geometry, ext4 inode/data reads, XFS scan/export with exact bytes and unchanged source, and CLI parameter dispatch. These are constructed images. The CLI test executes its actual handler and parser with output formatting isolated, without importing the full application.

This change does not auto-discover GPT/MBR partitions, assemble LVM/RAID volumes, implement a Web partition selector, support raw block-device partition views or rebuild the offline package. Those are separate development and verification steps. A completed scan is not proof that every deleted file remained recoverable.
