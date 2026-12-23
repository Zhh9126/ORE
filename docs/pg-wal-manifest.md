# PostgreSQL WAL archive checks

Call reader.parse_manifest(paths, system_id=42, timeline=1, start=0, stop=2097152, segment_size=1048576, sha256=digests) with ordered full segment paths and one hex SHA-256 per segment. Use independently trusted backup metadata. The synthetic example covers [0, 2097152) in byte LSN units. Use immutable source files and a separate reader per job. Consume output only after success.

Filename and record verification are mandatory. Digests cover the actual page stream, including padding. WalManifestError exposes code and optional zero-based index. Existing WAL and IO errors propagate. No replay, commit visibility guarantee, cross-timeline support or database version certification.

Run python -m unittest discover -s tests -p 'test_wal*.py' from oracle_block_fix. Synthetic coverage only.
