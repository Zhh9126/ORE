# Ordered WAL segment parsing

`WalReader(first_path).parse_segments(ordered_paths)` carries incomplete records across complete WAL segment files. It reads one page at a time. Supply uncompressed, complete segments in LSN order from one cluster and timeline. Segment names are not used as proof of continuity.

The reader checks long headers, system identifiers, page addresses, timelines, magic values, segment dimensions and full file lengths. Invalid chains raise `WalError` and discard partial records, images and statistics. A trailing unfinished record is reported in warnings. The existing `parse()` interface retains single-file salvage behavior.

This engine API does not yet connect directory selection to the CLI or Web UI. Cross-timeline recovery, record CRC validation, committed-transaction filtering and database PITR are outside this change. Synthetic regression fixtures verify byte-exact cross-segment assembly, repeated parsing, missing or duplicate segments, mixed clusters, timeline changes and truncation. Real WAL replay and offline binary rebuild remain pending.
