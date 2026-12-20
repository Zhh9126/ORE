# NTFS ATTRIBUTE_LIST reference validation

This module adds conservative parsing for resident ATTRIBUTE_LIST values and verifies caller-supplied extension MFT records. It checks entry bounds, UTF-16 names, file-reference record/sequence fields, extension record USA fixups, base-record reference, extension sequence number, and referenced attribute type/id/lowest-VCN.

This is not full NTFS stream reconstruction. Nonresident ATTRIBUTE_LIST values, MFT discovery, attribute-list recursion, compression, encryption, ADS export and directory reconstruction remain unsupported. Base-record references are inventoried but are not independently revalidated by this helper. The result always sets `export_authorized=false`; do not treat successful reference validation as proof of recoverable file content.
