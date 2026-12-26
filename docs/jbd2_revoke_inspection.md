# JBD2 revoke inspection

Read-only inventory of 32/64-bit revoke entries, using the validated superblock geometry and caller-provided filesystem block count and transaction sequence. Rejects unknown superblock features, wrong block type, sequence mismatch, truncated blocks, invalid used-byte counts and out-of-range entries. Reports duplicates and stored checksum without certifying it. No replay authorization or writes. Synthetic fixtures only; real images, checksum verification, transaction ordering and database recovery remain unverified.

Format reference: https://docs.kernel.org/filesystems/ext4/journal.html (revocation block section, consulted 2026-12-21).
