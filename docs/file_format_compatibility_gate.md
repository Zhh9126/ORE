# Evidence-gated database file-format compatibility

This is an evidence-gated policy primitive, not a populated vendor compatibility matrix. It requires exact source and target profiles including database engine/version, OS/release, CPU architecture, endianness, page size, storage format and toolchain; filesystem is compared when supplied.

No matching rule means direct file reuse is denied. A rule must bind exact source/target profiles and include a vendor reference. A `direct_file_reuse` rule additionally requires a test reference. Vendor-tool restore and logical export/import are distinct actions and do not imply byte-for-byte file portability. Duplicate rules fail closed. Version classification only describes numeric dotted versions; it does not infer vendor compatibility.

No Oracle, SQL Server, MySQL, PostgreSQL, DM8, KingbaseES or openGauss cross-version/platform combination is approved by default. Populate rules only after attaching exact vendor documentation and reproducible tests for the relevant versions and platforms. This module does not claim that any currently supported database has a complete compatibility matrix.
