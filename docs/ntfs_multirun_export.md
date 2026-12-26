# NTFS ATTRIBUTE_LIST multi-extent DATA export

The NTFS volume recovery path now resolves resident ATTRIBUTE_LIST references
for unnamed nonresident DATA streams before exporting a file.

## Execution path

1. The base FILE record is parsed and its resident ATTRIBUTE_LIST value is
   extracted.
2. Each referenced extension record is loaded by record number through the
   volume's already validated, bounded $MFT mapping.
3. Existing sequence/base-reference/attribute-id/name/lowest-VCN checks are
   applied by the ATTRIBUTE_LIST resolver.
4. The selected unnamed DATA attribute bytes are passed to the existing
   nonresident extent merger. VCN gaps, overlaps and metadata drift fail closed.
5. The merged run map is exported from the same selected source partition
   through the bounded PartitionView path. The exporter performs SHA-256
   readback verification, honors cancellation, and removes partial output on
   failure.
6. Extension FILE records are not independently emitted as user files.

## Scope and limitations

- The ATTRIBUTE_LIST value must be resident.
- Extension records are fetched only from the same initialized MFT mapping;
  out-of-range references are rejected.
- Compressed, encrypted and named DATA streams remain unsupported.
- This does not reconstruct directories, hard-link names, indexes, or
  deleted-cluster allocation history.
- A merged mapping is not proof that the underlying filesystem was consistent
  at acquisition time.
- Synthetic unit fixtures are not a substitute for damaged real NTFS images.
  Real-world NTFS 3.x images and database files remain unverified by this change.
