# NTFS volume recovery

This module connects the previous record and data-run engines into direct recovery from a regular NTFS volume image, including a volume at a known whole-disk offset. It does not require an exported MFT or a manually entered cluster size.

## Implemented work

1. Parse and validate boot geometry, including supported 512/1024/2048/4096-byte sectors, power-of-two clusters and signed FILE record-size encoding.
2. Locate MFT record zero through the boot sector and validate its active nonresident DATA mapping.
3. Traverse fragmented MFT runs, including FILE records split across mapping boundaries, within initialized metadata bounds.
4. Provide explicit opt-in MFTMirr bootstrap fallback and report the fallback source and primary failure. This is not automatic repair or proof of mirror freshness.
5. Recover resident and supported uncompressed nonresident files directly from the volume, reusing exclusive-create, bounded, read-only source handling.
6. Preview candidates and structured per-record errors without exporting files.
7. Expose info, preview and recovery through a module CLI, including partition offset/length and scan limits.
8. Add progress and cancellation callbacks to the shared MFT recovery engine. Cancellation leaves completed outputs in place and raises InterruptedError. This is not persistent restart/resume.

## Usage

Run from oracle_block_fix:

```sh
python3 -m windows_recovery.ntfs_volume volume.img --info-only
python3 -m windows_recovery.ntfs_volume disk.img --offset 1048576 --length 268435456 --list-only
python3 -m windows_recovery.ntfs_volume volume.img recovered
```

By default only deleted records are exported. --include-active includes active records. --allow-mft-mirror enables bootstrap fallback if the primary MFT record zero cannot be read. --max-records bounds a scan; JSON identifies a limited scan. This is a separate module command, not yet the main application CLI/Web menu.

`NtfsVolume.recover(..., progress=callback, cancelled=predicate)` reports zero-based record indexes before processing. A true cancellation predicate stops before processing the next record. Candidate original filenames are metadata only; generated output names prevent source paths from escaping the destination directory.

## Validation and limits

Fourteen focused tests pass across the new volume module and prior resident/nonresident engines. Constructed volume fixtures cover 512/4096-byte sector geometry, exact resident and nonresident exports, unchanged source, fragmented MFT record boundaries, partition offsets, explicit mirror fallback, cancellation and real module CLI subprocesses.

No real Windows incident images, raw devices, full regression or offline package build were validated in this change. The first bootstrap record must be readable at the boot location or its opt-in mirror. Sparse MFT mappings, attribute-list/extension-record resolution, compression/encryption, directory reconstruction and alternate data streams remain unsupported. Partition table auto-discovery and the product Web interface remain separate work. Deleted cluster reuse is not detected. Extracted database file bytes still require database-level consistency and recovery validation.

Format sources:

- https://github.com/torvalds/linux/blob/master/fs/ntfs3/ntfs.h
- https://learn.microsoft.com/en-us/windows/win32/devnotes/attribute-record-header
- https://learn.microsoft.com/en-us/windows/win32/devnotes/file-record-segment-header
