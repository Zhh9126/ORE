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


## Extended XFS inode-size handling

The reader accepts 256, 512, 1024 and 2048-byte inode records when the superblock geometry is internally consistent. Extended 1024/2048-byte inode records are accepted for v4 and v5 when block geometry permits them. The inode size cannot exceed half the filesystem block size; v5 requires at least 512-byte inodes, while v4 may use 256-byte inodes. The superblock's inodes-per-block value must exactly match block-size / inode-size. Candidate validation and disk scanning use the declared inode size rather than assuming a 512-byte record.

Synthetic fixtures cover v5 1024/2048-byte inode candidates and scan/export, v4/v5 minimum-size rules, half-block size limit, invalid inodes-per-block geometry, attribute/local fork bounds and B-tree root capacity. These tests do not certify mkfs.xfs output across kernel releases or real incident images. XFS v5 inode CRC and BMAP node CRC/owner validation remain separate unverified work.


## XFS v5 BMAP block identity checks

The v5 BMAP traversal compares each external BMAP block's recorded filesystem block address with the AG-encoded pointer used to locate it, verifies its UUID against the superblock UUID, and checks its owner inode against the inode being traversed. Synthetic BMAP fixtures populate these identity fields, with negative tests for forged block address, UUID mismatch and wrong owner inode.

This is an identity/structure check only. CRC32C validation, sibling-link consistency, real mkfs.xfs-generated v5 BMAP blocks and incident-image validation remain outstanding. Do not treat this as complete XFS metadata integrity certification.
