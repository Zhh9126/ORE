"""Read-only InnoDB tablespace integrity inventory.

This layer classifies page-level evidence. It never repairs bytes or claims
that a structurally sound page is transactionally consistent.
"""
import struct
from collections import Counter

from mysqlrec.innodb import (
    F_LSN, F_PAGE_NO, F_PAGE_TYPE, F_SPACE_ID, PAGE_TYPES,
    page_report,
)

SUPPORTED_PAGE_SIZES = (4096, 8192, 16384, 32768, 65536)


class TablespaceInspectionError(ValueError):
    """Invalid input geometry for an InnoDB tablespace inspection."""


def inspect_tablespace(data, page_size=16384, expected_space_id=None):
    """Inventory complete pages and report independent integrity findings.

    The final incomplete bytes are reported as a truncated tail and are never
    padded or interpreted as a page. Page numbers are compared to their
    physical ordinal; this detects misplaced/duplicated pages in a flat .ibd
    image but does not establish that the file is a complete tablespace.
    """
    if not isinstance(data, (bytes, bytearray, memoryview)):
        raise TablespaceInspectionError("data must be bytes-like")
    if page_size not in SUPPORTED_PAGE_SIZES:
        raise TablespaceInspectionError("unsupported InnoDB page size")
    if expected_space_id is not None and (
            not isinstance(expected_space_id, int) or isinstance(expected_space_id, bool)
            or not 0 <= expected_space_id <= 0xFFFFFFFF):
        raise TablespaceInspectionError("expected_space_id must be an unsigned 32-bit integer")
    view = memoryview(data)
    total_bytes = len(view)
    full_pages, tail_bytes = divmod(total_bytes, page_size)
    type_counts = Counter()
    space_counts = Counter()
    page_numbers = {}
    bad_checksums, trailer_mismatches = [], []
    ordinal_mismatches, duplicate_numbers = [], []
    empty_pages, unknown_types = [], []
    pages = []
    for ordinal in range(full_pages):
        start = ordinal * page_size
        page = bytes(view[start:start + page_size])
        if not any(page):
            empty_pages.append(ordinal)
            pages.append({"ordinal": ordinal, "empty": True, "ok": True})
            continue
        report = page_report(page, page_size)
        ptype = struct.unpack_from(">H", page, F_PAGE_TYPE)[0]
        page_no = struct.unpack_from(">I", page, F_PAGE_NO)[0]
        space_id = struct.unpack_from(">I", page, F_SPACE_ID)[0]
        lsn = struct.unpack_from(">Q", page, F_LSN)[0]
        type_name = PAGE_TYPES.get(ptype, "UNKNOWN(0x%04X)" % ptype)
        type_counts[type_name] += 1
        space_counts[space_id] += 1
        if type_name.startswith("UNKNOWN"):
            unknown_types.append({"ordinal": ordinal, "page_type": ptype})
        if page_no != ordinal:
            ordinal_mismatches.append({"ordinal": ordinal, "page_no": page_no})
        if page_no in page_numbers:
            duplicate_numbers.append({"page_no": page_no,
                                      "ordinals": [page_numbers[page_no], ordinal]})
        else:
            page_numbers[page_no] = ordinal
        trailer_lsn = struct.unpack_from(">I", page, page_size - 4)[0]
        if trailer_lsn != (lsn & 0xFFFFFFFF):
            trailer_mismatches.append({"ordinal": ordinal, "header_lsn_low": lsn & 0xFFFFFFFF,
                                       "trailer_lsn_low": trailer_lsn})
        trailer_checksum = struct.unpack_from(">I", page, page_size - 8)[0]
        if trailer_checksum != report["calc"]:
            trailer_mismatches.append({"ordinal": ordinal, "trailer_checksum": trailer_checksum,
                                       "calculated_checksum": report["calc"]})
        if not report["ok"]:
            bad_checksums.append({"ordinal": ordinal, "stored": report["stored"],
                                  "calculated": report["calc"]})
        if expected_space_id is not None and space_id != expected_space_id:
            pass
        pages.append({"ordinal": ordinal, "page_no": page_no, "space_id": space_id,
                      "page_type": ptype, "type_name": type_name, "lsn": lsn,
                      "checksum_ok": report["ok"]})
    space_id_mismatches = []
    if expected_space_id is not None:
        space_id_mismatches = [{"space_id": sid, "pages": count}
                               for sid, count in sorted(space_counts.items())
                               if sid != expected_space_id]
    mixed_space_ids = len(space_counts) > 1
    findings = []
    if tail_bytes:
        findings.append("truncated-tail")
    if bad_checksums:
        findings.append("page-checksum-mismatch")
    if trailer_mismatches:
        findings.append("page-trailer-mismatch")
    if ordinal_mismatches:
        findings.append("page-number-ordinal-mismatch")
    if duplicate_numbers:
        findings.append("duplicate-page-number")
    if mixed_space_ids:
        findings.append("mixed-space-id")
    if space_id_mismatches:
        findings.append("unexpected-space-id")
    if unknown_types:
        findings.append("unknown-page-type")
    return {
        "format": "innodb-tablespace-integrity-v1",
        "page_size": page_size, "total_bytes": total_bytes,
        "pages_total": full_pages, "tail_bytes": tail_bytes,
        "pages_empty": len(empty_pages), "page_types": dict(sorted(type_counts.items())),
        "space_ids": dict(sorted(space_counts.items())),
        "mixed_space_ids": mixed_space_ids,
        "expected_space_id": expected_space_id,
        "space_id_mismatches": space_id_mismatches,
        "bad_checksums": bad_checksums,
        "trailer_mismatches": trailer_mismatches,
        "page_number_mismatches": ordinal_mismatches,
        "duplicate_page_numbers": duplicate_numbers,
        "unknown_page_types": unknown_types,
        "empty_page_ordinals": empty_pages,
        "findings": findings,
        "structural_inventory_complete": tail_bytes == 0,
        "restore_authorized": False,
        "limitations": [
            "This inventory does not prove tablespace completeness or transaction consistency.",
            "Unknown page types are reported, not automatically treated as corruption.",
            "Encrypted/compressed pages may require the matching key and MySQL toolchain.",
            "Checksum algorithm compatibility must be confirmed for the source MySQL version.",
            "No source bytes are modified and no page repair is attempted.",
        ],
    }
