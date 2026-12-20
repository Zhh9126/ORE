# Recovery within a disk image

ORE can scan an ext2/3/4 or XFS filesystem at an explicit byte offset inside a whole-disk image. This avoids extracting the partition to another large temporary image.

```sh
aidbm linux-recover scan disk.img OFFSET=1048576 LENGTH=268435456 OUT=recovered
```

OFFSET is the nonnegative decimal byte position of the filesystem. LENGTH is its positive decimal byte length. Use known partition geometry. Omitting LENGTH extends the view to the end of the source, so supply it for multi-partition images. Values outside the source are rejected. OFFSET/LENGTH apply only to scan, and are rejected for other modes.

Both `Ext4Undelete(path, offset=..., length=...)` and `XfsUndelete(path, offset=..., length=...)` expose the same engine capability. The read-only ImageSlice keeps filesystem seeks relative to the selected region and clamps reads at the boundary. Existing calls without these arguments preserve their behavior. The source is opened read-only.

Five focused checks cover view bounds, invalid geometry, ext4 inode/data reads, XFS scan/export with exact bytes and unchanged source, and CLI parameter dispatch. These are constructed images. The CLI test executes its actual handler and parser with output formatting isolated, without importing the full application.

This change does not auto-discover GPT/MBR partitions, assemble LVM/RAID volumes, implement a Web partition selector, certify real block devices or rebuild the offline package. Those are separate development and verification steps. A completed scan is not proof that every deleted file remained recoverable.
