import unittest
from windows_recovery.ntfs_stream_guard import NtfsStreamValidationError, validate_nonresident_stream

def manifest(**changes):
    value = {"runs": [(0, 10, 2), (2, 30, 2)], "size": 2048,
             "initialized": 2048, "allocated": 2048,
             "lowest_vcn": 0, "highest_vcn": 3}
    value.update(changes)
    return value

class NtfsStreamGuardTests(unittest.TestCase):
    def test_valid_fragmented_runs(self):
        result = validate_nonresident_stream(manifest(), cluster_size=512, volume_bytes=64*512)
        self.assertTrue(result["physical_ranges_verified"])
        self.assertTrue(result["logical_vcn_chain_verified"])
        self.assertFalse(result["export_authorized"])

    def test_rejects_logical_gap(self):
        with self.assertRaisesRegex(NtfsStreamValidationError, "vcn-gap"):
            validate_nonresident_stream(manifest(runs=[(0,10,1),(2,30,2)]),
                                        cluster_size=512, volume_bytes=64*512)

    def test_rejects_logical_overlap(self):
        with self.assertRaises(NtfsStreamValidationError):
            validate_nonresident_stream(manifest(runs=[(0,10,2),(1,30,2)]),
                                        cluster_size=512, volume_bytes=64*512)

    def test_rejects_physical_overlap(self):
        with self.assertRaisesRegex(NtfsStreamValidationError, "physical-cluster-overlap"):
            validate_nonresident_stream(manifest(runs=[(0,10,3),(3,12,1)]),
                                        cluster_size=512, volume_bytes=64*512)

    def test_rejects_run_past_volume(self):
        with self.assertRaisesRegex(NtfsStreamValidationError, "outside-volume"):
            validate_nonresident_stream(manifest(runs=[(0,63,2)]),
                                        cluster_size=512, volume_bytes=64*512)

    def test_sparse_run_requires_explicit_opt_in(self):
        sparse = manifest(runs=[(0,10,1),(1,None,2),(3,30,1)], allocated=1024)
        with self.assertRaisesRegex(NtfsStreamValidationError, "sparse-run"):
            validate_nonresident_stream(sparse, cluster_size=512, volume_bytes=64*512)
        result = validate_nonresident_stream(sparse, cluster_size=512, volume_bytes=64*512,
                                             allow_sparse=True)
        self.assertEqual(result["sparse_clusters"], 2)
        self.assertEqual(result["physical_clusters"], 2)

    def test_rejects_size_beyond_vcn_coverage(self):
        with self.assertRaisesRegex(NtfsStreamValidationError, "logical-coverage"):
            validate_nonresident_stream(manifest(size=4096), cluster_size=512,
                                         volume_bytes=64*512)

    def test_rejects_inconsistent_allocation_metadata(self):
        with self.assertRaisesRegex(NtfsStreamValidationError, "physical-runs"):
            validate_nonresident_stream(manifest(allocated=4096), cluster_size=512,
                                         volume_bytes=64*512)

    def test_rejects_boolean_geometry_and_integer_fields(self):
        for kwargs in ({"cluster_size":True,"volume_bytes":32768},
                       {"cluster_size":512,"volume_bytes":True}):
            with self.subTest(kwargs=kwargs), self.assertRaises(NtfsStreamValidationError):
                validate_nonresident_stream(manifest(), **kwargs)
        with self.assertRaises(NtfsStreamValidationError):
            validate_nonresident_stream(manifest(size=True), cluster_size=512,
                                         volume_bytes=64*512)

if __name__ == "__main__":
    unittest.main()
