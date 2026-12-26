# NTFS nonresident ATTRIBUTE_LIST, directories and named streams

The volume recovery path can decode a nonresident ATTRIBUTE_LIST from a bounded
source image using validated cluster geometry and a 64 MiB default read cap.
Its extension references are resolved against sequence-checked MFT records;
unnamed DATA extents are merged by VCN and passed into the existing bounded
sparse-aware exporter.

FILE_NAME entries are retained as independent links, including parent record
reference, sequence number and namespace. The directory graph builder checks
parent identity, missing parents, stale sequence numbers and cycles. It keeps
hard links as separate edges rather than flattening them to a single filename.

Named resident DATA streams and named nonresident DATA streams present in the
base record are inventoried and exported to generated safe filenames. Named
stream bytes are included in the unified recovery report.

Directory INDEX_ROOT and INDEX_ALLOCATION now have a bounded B+Tree reader. It applies INDX update-sequence fixups, validates VCN-to-stream position, walks child VCNs in key order, decodes FILE_NAME keys and rejects missing, repeated or cyclic children. The MFT parser attaches the reconstructed index to directory metadata.

Limitations: the nonresident ATTRIBUTE_LIST itself must fit in one mapped extent; multi-extent ATTRIBUTE_LIST self-resolution is not yet implemented. INDEX_ALLOCATION extents split across ATTRIBUTE_LIST extension records are not yet merged. Index bitmap reachability, collation-equivalent duplicate ordering and repair of damaged index blocks are not performed.B+Tree
reconstruction and actual path materialization are not yet implemented.
Compressed/encrypted streams and deleted-cluster reuse remain unsupported.
