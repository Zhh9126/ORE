import unittest

from mssql_iam import parse_iam_page, map_iam_chain, owner_for_page


def report(page, sequence, prev, nxt, ranges, singles=""):
    return f"""PAGE HEADER:
m_pageId = (1:{page})
m_type = 10
m_objId = 42
m_indexId = 0
m_prevPage = ({prev[0]}:{prev[1]})
m_nextPage = ({nxt[0]}:{nxt[1]})
IAM: Header @0x100 Slot 0, Offset 96
sequenceNumber = {sequence} status = 0x0 objectId = 0
indexId = 0 page_count = 0 start_pg = (1:0)
IAM: Single Page Allocations @0x130
{singles}
IAM: Extent Alloc Status Slot 1 @0x160
{ranges}
"""


class IAMMapTests(unittest.TestCase):
    def test_extent_and_single_page_mapping(self):
        raw = report(125, 0, (0, 0), (0, 0),
                     "(1:0) - (1:488) = NOT ALLOCATED\n"
                     "(1:496) - (1:504) = ALLOCATED\n"
                     "(1:504) - (1:1024) = NOT ALLOCATED",
                     "Slot 0 = (1:143)\nSlot 1 = (1:153)")
        parsed = parse_iam_page(raw, allocation_unit_id=72057594000000001,
                                object_id=42, index_id=0)
        self.assertEqual(parsed["allocated_extents"],
                         [dict(file=1, start=496, pages=8)])
        self.assertEqual(parsed["allocated_pages"],
                         [dict(file=1, page=143, source="iam_single"),
                          dict(file=1, page=153, source="iam_single")])

    def test_chain_requires_sequence_and_reciprocal_links(self):
        first = report(125, 0, (0, 0), (1, 126),
                       "(1:0) - (1:8) = ALLOCATED")
        second = report(126, 1, (1, 125), (0, 0),
                        "(1:8) - (1:16) = ALLOCATED")
        mapped = map_iam_chain([second, first], allocation_unit_id=99,
                               object_id=42, index_id=0)
        self.assertEqual(mapped["iam_pages"], [(1, 125), (1, 126)])
        self.assertEqual([(x["file"], x["start"]) for x in mapped["extents"]],
                         [(1, 0), (1, 8)])
        self.assertEqual(owner_for_page(mapped, 1, 7), 99)
        self.assertEqual(owner_for_page(mapped, 1, 15), 99)
        self.assertIsNone(owner_for_page(mapped, 1, 16))

    def test_rejects_open_ended_or_unaligned_ranges(self):
        for line in ("(1:0) - = ALLOCATED", "(1:1) - (1:8) = ALLOCATED",
                     "(1:0) - (2:8) = ALLOCATED"):
            with self.assertRaises(ValueError):
                parse_iam_page(report(125, 0, (0, 0), (0, 0), line),
                               allocation_unit_id=1, object_id=42, index_id=0)

    def test_rejects_chain_gap_or_bad_link(self):
        first = report(125, 0, (0, 0), (1, 127), "(1:0) - (1:8) = ALLOCATED")
        with self.assertRaisesRegex(ValueError, "chain"):
            map_iam_chain([first], allocation_unit_id=1, object_id=42, index_id=0)

    def test_chain_rejects_single_page_inside_another_iam_extent(self):
        first = report(125, 0, (0, 0), (1, 126),
                       "(1:0) - (1:8) = ALLOCATED")
        second = report(126, 1, (1, 125), (0, 0),
                        "(1:8) - (1:16) = NOT ALLOCATED",
                        "Slot 0 = (1:3)")
        with self.assertRaisesRegex(ValueError, "overlapping"):
            map_iam_chain([first, second], allocation_unit_id=99,
                          object_id=42, index_id=0)


if __name__ == "__main__":
    unittest.main()
