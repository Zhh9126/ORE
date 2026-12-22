FAT32 read-only geometry and chain inspection

Reference: Microsoft EFI FAT32 specification v1.03 (2000-12-06), https://www.scs.stanford.edu/~zyedidia/docs/_other/fat.pdf (Microsoft FAT specification also describes the BPB).

Supply a volume-relative immutable reader and actual partition byte length. Backup verification requires the caller to read the declared backup sector. Mirrored FAT entries must agree after masking reserved high bits. Unsupported geometries are rejected conservatively. Chain inspection is bounded and optionally checks exact file length in clusters. No directory ownership, deleted-file recovery, file export, source writes, CLI/Web integration or database compatibility certification is provided. Synthetic tests are not real image validation.
