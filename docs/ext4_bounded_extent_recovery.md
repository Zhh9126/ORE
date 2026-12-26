# ext4 bounded block and extent recovery

The ext4 undelete reader now rejects negative/non-integral block ranges, filesystem block-range overruns, image-byte-range overruns, and short block reads. Reads are complete-block operations: partial bytes are never silently returned as valid filesystem blocks.

Extent tree parsing validates header availability, entry/max/capacity relationships, supported tree depth, non-zero extent length and physical address, logical range overflow, logical overlap, physical filesystem bounds, and repeated child-block references. The traversal is bounded and rejects cyclic child references rather than recursing indefinitely.

These checks are structural corruption guards. They do not replay JBD2 transactions, validate ext4 metadata checksums, prove that an inode belongs to a particular kernel/mkfs release, or establish recoverability of overwritten blocks. Synthetic fixtures only are added here; no real incident image or cross-kernel compatibility certification is claimed. Filesystem feature flags, block size, descriptor size and creator/kernel versions still need evidence from the image and corresponding e2fsprogs/kernel documentation before a compatibility statement is made.
