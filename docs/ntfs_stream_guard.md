# NTFS nonresident DATA physical-run guard

This read-only guard consumes a merged stream manifest and caller-supplied
source-volume geometry. It does not infer cluster size from an extension or
file name, and it does not locate the NTFS volume.

## Checks

- validates cluster-size and volume-length inputs;
- requires a contiguous logical VCN chain starting at zero;
- rejects malformed run tuples, zero/overflowing run lengths and VCN gaps;
- bounds every physical LCN range against the supplied volume length;
- detects overlapping physical cluster ranges;
- checks file, initialized and allocated sizes against logical/physical coverage;
- rejects sparse runs unless the caller explicitly opts in;
- returns a normalized manifest with export authorization always false.

The caller must obtain geometry and MFT/ATTRIBUTE_LIST evidence from the same
source volume. A successful result is not a file-system consistency proof and
does not establish database-format or cross-version compatibility. No source
or destination writes are performed.

## Validation evidence

The unit tests use synthetic run manifests and boundary/fault cases. No real
NTFS image, damaged disk, Windows volume, or database file was tested by this
change. Run the repository test suite before treating this guard as verified.
