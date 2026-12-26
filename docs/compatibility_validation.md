# Compatibility validation

## Database formats

The WAL reader recognizes the upstream PostgreSQL 13, 14, 15, 16 and 17 page magic values from each REL_<major>_STABLE branch's src/include/access/xlog_internal.h. Synthetic fixtures exercise record reading for all five values. This verifies header routing and basic record extraction only. It does not certify every WAL record type, encoding, compression format or end-to-end recovery on those versions.

The existing 0xD118 field-sample format remains accepted without assigning it an upstream version. Earlier comments attributed it to upstream PostgreSQL 16, whose official value is 0xD113. The existing 0xD101 path remains KingBase-specific, but upstream PostgreSQL 12 uses the same magic. Upstream PG12 heap decoding requires explicit engine selection and further verification. Do not infer engine identity solely from that magic.

Reference source paths are https://github.com/postgres/postgres/blob/REL_13_STABLE/src/include/access/xlog_internal.h through REL_17_STABLE, inclusive.

## Linux build portability

build_offline.sh uses python3 from PATH by default. Set PYTHON to one executable path to select a different interpreter. Paths containing spaces are supported. Interpreter arguments belong in a wrapper script. Source restoration starts before any source moves and restores files already moved if a later move fails. If restoration fails, the backup directory is retained for recovery.

Build on the oldest glibc baseline intended for deployment, separately for each CPU architecture. PyInstaller does not bundle glibc. An x86_64 binary is not an ARM64 binary, and a newer glibc build is not evidence of compatibility with older Linux releases. See https://pyinstaller.org/en/stable/usage.html#making-gnu-linux-apps-forward-compatible .

Validation in this change ran under Linux x86_64, Python 3.12 and Bash. Build tests use a stub interpreter to exercise path selection, source movement, cleanup and failure propagation. They do not run Cython or PyInstaller.

## Outstanding real-host validation

| Target | Status for this change |
| --- | --- |
| CentOS 7 / glibc 2.17 baseline | Not tested |
| Rocky Linux 8 and 9 | Not tested |
| Ubuntu 20.04, 22.04 and 24.04 | Not tested |
| Oracle Linux 8 and 9 | Not tested |
| Kylin and UOS, x86_64 and ARM64 | Not tested |
| Windows and macOS | Linux build script does not produce packages for these systems |
| PostgreSQL 13–17 live recovery | Synthetic format fixtures only |
| Oracle, MySQL, DM, KingBase release matrices | Existing reports remain the evidence; no new real-host validation in this change |

Run `python3 -m unittest discover -s tests -p 'test_compatibility.py' -v` from oracle_block_fix to repeat the focused checks. Full regression, compiled extensions and offline binary rebuild are pending.
