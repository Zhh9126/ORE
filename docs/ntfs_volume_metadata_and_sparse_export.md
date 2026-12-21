# NTFS full-volume DATA and metadata export

The full-volume NtfsVolume.recover() path resolves resident ATTRIBUTE_LIST
references through the initialized, bounded $MFT map. Referenced extension
record numbers are deduplicated before loading; the resolver validates the
record sequence, base reference, attribute ID, name and lowest VCN before
merging DATA mapping pairs.

The merged run map retains sparse runs (LCN=None). The existing partition
exporter emits zero-filled logical holes and uninitialized tails, enforces
volume bounds, checks cancellation and verifies the output SHA-256 by reading
the completed file back.

Recovery entries now retain $STANDARD_INFORMATION timestamps and flags,
plus $FILE_NAME parent reference, namespace, timestamps, sizes and file
attributes. The tool still writes generated safe filenames; untrusted NTFS
names are metadata only and are never used as output paths.

Limitations: resident ATTRIBUTE_LIST only; compressed/encrypted streams,
named DATA streams, directory reconstruction, hard-link restoration and
deleted-cluster reuse remain outside this path. Synthetic images are not
equivalent to validation against damaged production volumes.
