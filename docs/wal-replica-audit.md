# PostgreSQL WAL replica audit

From oracle_block_fix run `python -m pgrec.wal_archive manifest.json /archive /mirror`.
Add `"min_copies": 2` to the existing manifest to require two distinct matching files per segment. Use 1 to scan all mirrors while allowing one valid copy. Omission or null keeps first-match selection. The maximum threshold is the number of roots. Split requests exceeding 65536 segment/root pairs in audit mode.

Inspect roots[].counts and segments[].attempts for failed locations. Counts exclude segments without a valid manifest digest. The first match is selected for parsing. Later matches with the same device and inode are duplicates. Use stable read-only snapshots with reliable file identities. Distinct files do not guarantee separate failure domains.

gaps contains segments without a verified copy, including absent digests. under_replicated contains segments with some verified copies below threshold. Both use half-open byte ranges rounded to whole segments. Either blocks reader creation and returns CLI status 1. Even with enough copies, WAL parsing and cluster identity checks must pass. No files are repaired or written.
