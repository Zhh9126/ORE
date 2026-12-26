# NTFS nonresident recovery

The existing exported-MFT recovery command can now read uncompressed nonresident unnamed DATA from a matching source image. It supports signed relative LCN mappings, fragmented physical runs, sparse holes and uninitialized tails. Attribute lists and extension records still require a separate implementation.

```sh
python3 -m windows_recovery.ntfs_mft exported_MFT recovered \
  --volume-image disk.img --cluster-size 4096 \
  --volume-offset 1048576 --volume-length 268435456
```

Supply the actual source volume's cluster size and the matching partition image. These values are not inferred or verified against the NTFS boot sector in this change. Without --volume-image, the resident-only behavior remains unchanged. --include-active also remains available.

The reader validates runlist widths, lengths, termination and VCN coverage, rejects negative/out-of-partition physical addresses, and bounds reads through PartitionView. Exports stream in at most 1 MiB chunks, exclusive-create destinations and flush/fsync on success. Sparse and uninitialized ranges remain logically zero-filled. Failed newly created outputs are removed; existing outputs are not overwritten. Source images are read-only.

Eight focused checks pass across resident and nonresident recovery, including negative LCN deltas, sparse/initialized ranges, exact output bytes, unchanged source files, invalid mapping pairs, partition bounds and explicit rejection of encryption and extension records. These are synthetic fixtures, not real NTFS incident validation.

Remaining work includes boot-sector geometry and MFT discovery, cross-record attribute-list resolution, full NTFS volume traversal, directory/alternate stream reconstruction, compression support and CLI/Web volume selection. Raw devices, real Windows releases, database consistency, full regression and offline builds are not certified by these checks. Successfully extracting an MDF/DBF/IBD byte stream does not by itself prove database recoverability. Deleted cluster reuse is not detected by this module.

Format reference:
https://learn.microsoft.com/en-us/windows/win32/devnotes/attribute-record-header


## Multi-segment nonresident DATA extents

The parser accepts nonresident DATA attributes whose lowest VCN is nonzero and exposes the declared VCN range. The merge helper combines caller-supplied raw attribute extents only when a base VCN 0 extent exists, VCN ranges are exactly contiguous without overlap or gaps, each mapping-pairs list covers its declared range, and allocation/data/initialized size metadata is identical. The merged runlist can be passed to the existing bounded export_stream path.

This does not discover ATTRIBUTE_LIST records or extension MFT records itself. Callers must supply all raw nonresident DATA attribute records after independently resolving and validating their MFT references. Cluster geometry still comes from the caller; compression, encryption, and real Windows-volume validation remain unsupported/unverified. Added tests use synthetic runlists and a synthetic volume image.


NTFS extension DATA attributes may carry zero-valued size fields while the base VCN 0 attribute remains authoritative. The merge helper accepts zero as unspecified on extension records, but rejects any non-zero value that conflicts with the base extent's allocation/data/initialized sizes. Synthetic tests cover this convention; real Windows-volume compatibility remains unverified.
