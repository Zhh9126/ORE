# NTFS ATTRIBUTE_LIST reference validation

This module adds conservative parsing for resident ATTRIBUTE_LIST values and verifies caller-supplied extension MFT records. It checks entry bounds, UTF-16 names, file-reference record/sequence fields, extension record USA fixups, base-record reference, extension sequence number, and referenced attribute type/id/lowest-VCN.

This is not full NTFS stream reconstruction. Nonresident ATTRIBUTE_LIST values, MFT discovery, attribute-list recursion, compression, encryption, ADS export and directory reconstruction remain unsupported. Base-record references are inventoried but are not independently revalidated by this helper. The result always sets `export_authorized=false`; do not treat successful reference validation as proof of recoverable file content.

## Parser hardening and bounded resolution

The parser rejects odd UTF-16 name offsets, non-zero bytes after an explicit end marker, and entry counts above the caller-supplied `max_entries` (default 100000). Extension-record maps above 100000 entries are rejected before record parsing. Exact duplicate list references are reported as unresolved rather than silently resolved twice. A reference back to the base MFT record is only inventoried when its sequence number matches the supplied base sequence.

These are defensive parser bounds, not NTFS volume limits or evidence of compatibility with a particular Windows release. The helper still handles resident ATTRIBUTE_LIST values only; it does not discover MFT records from a volume or merge nonresident ATTRIBUTE_LIST extents. Synthetic tests do not certify recovery on live NTFS volumes.


## Extension attribute metadata validation

Extension FILE records now require internally consistent first-attribute, used-size, allocated-size and USA bounds. Each attribute must use a supported resident/nonresident form and the corresponding minimum header size. Attribute names are checked for aligned, in-record UTF-16 bounds and decoded before matching; extension resolution now compares the referenced attribute name as well as type, id and lowest VCN. Caller-supplied extension-record map keys are validated as non-boolean 48-bit record numbers. Non-zero bytes after the extension attribute terminator are rejected.

This remains a conservative resident ATTRIBUTE_LIST resolver. It does not recurse through ATTRIBUTE_LIST chains, discover records from a live volume, or authorize export.
