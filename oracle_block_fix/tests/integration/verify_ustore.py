"""Compare a binary UNDO delta with a separately captured pre-update page.

Run from oracle_block_fix with PYTHONPATH=. and a JSON array of cases.
Build names come from the capture operator and are not inferred from pages.
"""
from contextlib import ExitStack
import json
from pathlib import Path
import sys

from pgrec.ustore import BLOCK, extract, discover_offsets
from pgrec.undo_segment import from_segments


def check(case):
    def read(which):
        with open(case[which],"rb") as stream:
            stream.seek(case["block"]*BLOCK)
            page = stream.read(BLOCK)
        if case.get("discover_offsets"):
            report = discover_offsets(page,case["block"],case["slot"],case[which+"_sha256"],
                                      case.get("layout"),case.get("packed"))
        else:
            report = extract(page,case["directory_offset"],case["block"],case["slot"],
                             case[which+"_sha256"],case.get("layout"),case.get("packed"),
                             td_offset=case["td_offset"] if which == "after" else None)
        if len(report["rows"]) != 1 or report["rejected"]:
            raise ValueError("missing or rejected slot")
        row = report["rows"][0]
        if "decode_error" in row or "physical_values" not in row:
            raise ValueError("independent typed layout required")
        return report,row

    before,old = read("before")
    after,new = read("after")
    if old["payload_hex"] == new["payload_hex"]:
        raise ValueError("expected a changed row body")
    if not 1 <= len(case["segments"]) <= 128:
        raise ValueError("invalid segment count")
    with ExitStack() as stack:
        segments = [(z,n,stack.enter_context(open(p,"rb"))) for z,n,p in case["segments"]]
        result = from_segments(after,segments,slot=case["slot"],reloid=case["reloid"],
                               relfilenode=case["relfilenode"],sha256=old["tuple_sha256"],
                               page_header=case["page_header"])
    if (result["image_mode"] != "inplace_delta" or result["tuple_hex"] != old["tuple_hex"]
            or result["physical_values"] != old["physical_values"]
            or result["physical_values"] != case["sql_before"]
            or new["physical_values"] != case["sql_after"]):
        raise ValueError("in-place delta, row bytes or independent SQL values do not agree")
    return dict(before_directory=before["directory_offset"],after_directory=after["directory_offset"],
                after_td=after["td_offset"],build=case["build"],page_header=result["page_header"],page_version=after["page_version"],utype=result["utype"],
                uinfo=result["uinfo"],old_sha256=old["tuple_sha256"],new_sha256=new["tuple_sha256"],
                delta=result["delta"],undo_path=result["undo_path"])


if __name__ == "__main__":
    cases = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    if not isinstance(cases,list) or not cases:
        raise ValueError("capture cases required")
    print(json.dumps([check(c) for c in cases]))
