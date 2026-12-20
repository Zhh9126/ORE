# Windows source-file recovery development

ORE now includes a first NTFS 3.x resident-file recovery module. This is a source filesystem recovery capability, separate from running the product on Windows.

## Available module

From oracle_block_fix, run:

```sh
python3 -m windows_recovery.ntfs_mft exported_MFT recovered
```

The input is a fixed-record, raw exported $MFT stream with its on-disk update sequence words intact. The default FILE record size is 1024 bytes. Supply `--record-size` for another known multiple of 512, up to 65536 bytes. `--include-active` includes active files. By default only deleted file records are exported.

The module validates the FILE header, bounds and 512-byte update-sequence strides before parsing resident attributes. It extracts Unicode FILE_NAME metadata and the unnamed resident DATA bytes. Destination names are generated from record indexes, with exclusive creation to avoid overwriting existing files or following untrusted source filenames. Original names remain in the JSON result. Errors are reported per record and processing continues. Deleted metadata does not prove the original file was never reused.

Nonresident DATA, compression, encryption, sparse streams, attribute lists and extension records are rejected. Named alternate streams and directory reconstruction are outside this module's scope. Directory records and active records are not exported by default. No data is written to the source MFT stream.

## Compatibility work queue

1. Locate and read the MFT through NTFS volume geometry and its own data mapping.
2. Recover nonresident runlists, fragmented and sparse files, including large database files.
3. Connect NTFS volume scanning to partition offset selection and CLI/Web recovery workflows.
4. Expand GPT/MBR, FAT32/exFAT and additional Windows source layouts according to actual evidence.
5. Validate Windows-deployed SQL Server MDF/NDF/LDF, Oracle DBF, MySQL and PostgreSQL files through the appropriate database recovery engines.
6. Handle Windows paths, Unicode, long paths and destination naming conflicts in the user interface.

BitLocker/EFS data requires legitimate keys and supported established decryption tooling. No encryption bypass is included.

## Validation

Four focused synthetic checks pass for Chinese filenames, resident content crossing a fixup stride, torn records, unsupported nonresident data, truncated input, invalid attribute bounds, no-overwrite exports and source preservation. Real NTFS incident images, Windows releases, whole-volume recovery, database consistency, full regression and offline package rebuild remain unverified.

Microsoft NTFS 3.0/3.1 format references:

- https://learn.microsoft.com/en-us/windows/win32/devnotes/file-record-segment-header
- https://learn.microsoft.com/en-us/windows/win32/devnotes/multi-sector-header
- https://learn.microsoft.com/en-us/windows/win32/devnotes/attribute-record-header
