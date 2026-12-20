# XFS recovery corrections for delivery

This change addresses recovery from XFS images, not portability of the executable.

The inode core now reads di_nextents at byte 76 and di_forkoff at byte 82, as specified in Linux fs/xfs/libxfs/xfs_format.h. Version 3 inodes with NREXT64 use di_big_nextents at byte 24. Data fork bounds prevent attribute bytes from being treated as file extents.

Filesystem block addresses are AG-encoded. Convert them using sb_agblklog and sb_agblocks before reading image offsets, including internal log locations. Extents are checked against AG and filesystem bounds. Unwritten extents produce zeroes instead of stale physical contents. Truncated reads, log overlaps and realtime files without their separate device return errors instead of reporting successful recovery.

## Completed validation

Eight focused tests pass, including nine scan/export combinations across 1K/4K/64K blocks and inode v2, v3 and v3 NREXT64. These fixtures use non-power-of-two AG sizes so an unconverted address reads deliberately different bytes. Exported files match expected bytes and the source image digest remains unchanged. Negative tests cover truncated data, invalid addresses, attribute fork boundaries, internal log overlap and missing realtime device support.

Tests use constructed on-disk fixtures. They do not certify real mkfs.xfs images, kernel deletion behavior, journal chronology, reflink recovery or every distribution. Existing B-tree traversal needs a separate layout review and real large-file validation before release certification. This change does not establish full B-tree recovery correctness.

Source definitions:
https://github.com/torvalds/linux/blob/master/fs/xfs/libxfs/xfs_format.h

## Remaining release acceptance work

- Create and preserve actual ext4 and XFS incident images from representative Linux systems, including their mkfs settings.
- Verify deleted files, sparse files, fragmented files, large B-tree-mapped files and database files against independent reference bytes.
- Verify CLI and Web scan/export failure states and avoid marking incomplete recovery successful.
- Exercise partition offsets, LVM and RAID as separate source-layout capabilities.
- Rebuild and smoke-test the offline artifact from the accepted source commit.

Only tested cases should be presented as supported at delivery. Keep these remaining items visible as acceptance work rather than implied completed features.


## Bounded I/O and geometry hardening

The XFS reader now rejects unsupported block sizes and superblock versions, invalid sector/inode geometry, inconsistent allocation-group totals, and source images shorter than the declared data area. Block and byte reads validate integer types (excluding booleans), non-negative offsets, positive block counts, declared filesystem bounds, and exact read lengths. AG-encoded physical block conversion rejects invalid numeric arguments. File reconstruction rejects malformed, overflowing, and overlapping logical extent ranges before copying bytes.

These checks are parser-safety guards, not a claim that every XFS feature or kernel format is supported. The new tests are synthetic fixtures; they do not replace mkfs.xfs/mount-based integration tests or incident-image validation.


## XFS inode-candidate fail-closed validation

The inode scanner and internal-log miner share one candidate validator. It checks the exact inode-size buffer, magic, supported v2/v3 core version, fork format, mode/link-count consistency, declared recovery-size limit, attribute-fork split, inline extent count, local-fork payload bound and inline B-tree root geometry. Malformed candidates are skipped rather than promoted into a recovery result.

The focused tests use synthetic inode fixtures. They do not verify v5 inode CRCs, external BMAP node owner/CRC identity, real-world kernel-version coverage, or deleted-file recovery from incident images. Such cases remain unverified; the validator is a structural admission gate, not a format compatibility certification.
