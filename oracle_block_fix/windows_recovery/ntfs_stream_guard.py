"""Strict, read-only validation of merged NTFS nonresident DATA runs.

Validates logical VCN coverage and physical cluster bounds against geometry
provided by the caller. It does not discover NTFS geometry or authorize export.
"""
class NtfsStreamValidationError(ValueError):
    """A nonresident stream manifest is unsafe or inconsistent."""

_LIMIT = 1 << 63

def validate_nonresident_stream(spec, *, cluster_size, volume_bytes, allow_sparse=False):
    """Validate a merged stream manifest against known source-volume geometry."""
    if not isinstance(spec, dict):
        raise NtfsStreamValidationError("stream manifest must be an object")
    if (type(cluster_size) is not int or cluster_size < 512 or
            cluster_size > 2 * 1024 * 1024 or cluster_size & (cluster_size - 1)):
        raise NtfsStreamValidationError("invalid-cluster-size")
    if type(volume_bytes) is not int or volume_bytes <= 0:
        raise NtfsStreamValidationError("invalid-volume-length")
    if type(allow_sparse) is not bool:
        raise NtfsStreamValidationError("allow_sparse must be boolean")

    def number(field):
        value = spec.get(field)
        if type(value) is not int or value < 0 or value >= _LIMIT:
            raise NtfsStreamValidationError("invalid-" + field)
        return value

    size, initialized, allocated = (number("size"), number("initialized"),
                                    number("allocated"))
    if initialized > size:
        raise NtfsStreamValidationError("initialized-size-exceeds-file-size")
    if allocated % cluster_size:
        raise NtfsStreamValidationError("allocated-size-not-cluster-aligned")
    raw_runs = spec.get("runs")
    if not isinstance(raw_runs, (list, tuple)) or not raw_runs:
        raise NtfsStreamValidationError("missing-data-runs")

    expected_vcn, physical_clusters = 0, 0
    physical, normalized = [], []
    for index, run in enumerate(raw_runs):
        if not isinstance(run, (list, tuple)) or len(run) != 3:
            raise NtfsStreamValidationError("invalid-run-shape")
        vcn, lcn, count = run
        if (type(vcn) is not int or type(count) is not int or vcn < 0 or
                count <= 0 or vcn >= _LIMIT or count >= _LIMIT or
                vcn + count >= _LIMIT):
            raise NtfsStreamValidationError("invalid-run-range")
        if vcn != expected_vcn:
            raise NtfsStreamValidationError("logical-vcn-gap-or-overlap")
        if lcn is None:
            if not allow_sparse:
                raise NtfsStreamValidationError("sparse-run-not-authorized")
        else:
            if type(lcn) is not int or lcn < 0 or lcn >= _LIMIT:
                raise NtfsStreamValidationError("invalid-physical-lcn")
            if (lcn + count) * cluster_size > volume_bytes:
                raise NtfsStreamValidationError("physical-run-outside-volume")
            physical.append((lcn, lcn + count, index))
            physical_clusters += count
        normalized.append((vcn, lcn, count))
        expected_vcn += count

    physical.sort()
    for previous, current in zip(physical, physical[1:]):
        if current[0] < previous[1]:
            raise NtfsStreamValidationError("physical-cluster-overlap")
    if spec.get("lowest_vcn", 0) != 0:
        raise NtfsStreamValidationError("base-vcn-must-be-zero")
    declared_highest = spec.get("highest_vcn")
    if declared_highest is not None and (
            type(declared_highest) is not int or declared_highest != expected_vcn - 1):
        raise NtfsStreamValidationError("highest-vcn-mismatch")
    if size > expected_vcn * cluster_size:
        raise NtfsStreamValidationError("file-size-exceeds-logical-coverage")
    if allocated > physical_clusters * cluster_size:
        raise NtfsStreamValidationError("allocated-size-exceeds-physical-runs")
    return {
        "format": "ntfs-nonresident-stream-validation-v1",
        "runs": normalized, "size": size, "initialized": initialized,
        "allocated": allocated, "logical_clusters": expected_vcn,
        "physical_clusters": physical_clusters,
        "sparse_clusters": expected_vcn - physical_clusters,
        "cluster_size": cluster_size, "volume_bytes": volume_bytes,
        "physical_ranges_verified": True, "logical_vcn_chain_verified": True,
        "export_authorized": False,
    }
