# Linux filesystem recovery compatibility

Compatibility here means recovering files from Linux filesystem images and devices across on-disk formats. The distribution running the recovery tool does not determine the source filesystem's layout. Record filesystem features, block size, sector size and volume layout when reproducing incidents.

## ext4 format corrections

- Select 64-byte or larger group descriptors from INCOMPAT_64BIT (0x80). RO_COMPAT_GDT_CSUM and METADATA_CSUM alone do not change descriptor size. Legacy 32-byte descriptors with checksum features remain readable.
- Include s_blocks_count_hi when 64bit is enabled, and read all 32 bits of each group-descriptor high address field.
- Treat extent length 32768 as initialized. Only values above 32768 encode unwritten extents, whose bytes must remain zero-filled.

Sources are the Linux kernel ext4 format documentation:
https://docs.kernel.org/filesystems/ext4/group_descr.html
https://docs.kernel.org/filesystems/ext4/super.html
https://docs.kernel.org/filesystems/ext4/ifork.html

## Validation and remaining coverage

Synthetic image fixtures verify byte-exact file reconstruction with 1 KiB, 2 KiB, 4 KiB and 64 KiB blocks across five descriptor/checksum feature combinations. Separate fixtures test high block counts, full-width high addresses, invalid descriptor sizes and initialized/unwritten extent boundaries. These tests verify parsing and reconstruction from constructed images, not kernel-mounted deletion scenarios or a real multi-terabyte disk.

Real-image creation and deletion tests remain pending because mkfs.ext4/debugfs are unavailable in this execution environment. No new distribution-specific certification is claimed.

| Recovery source | Status in this change |
| --- | --- |
| ext4 legacy and 64bit descriptors | Corrected and tested with format fixtures |
| XFS v4/v5, bigtime and inobtcount variants | No new validation |
| GPT/MBR whole-disk partition offsets | No new implementation |
| LVM, RAID and external XFS log assembly | No new implementation |
| ext4 meta_bg/bigalloc/inline_data special layouts | Not certified by these fixtures |
| Btrfs structural recovery | No new implementation |

Future recovery validation should create incident images on representative CentOS/Rocky, Ubuntu/Debian, Kylin/UOS systems and preserve their actual mkfs feature settings. File bytes, sparse regions, names and directory structure should be compared independently. Existing physical limitations on overwritten, trimmed or encrypted data still apply.
