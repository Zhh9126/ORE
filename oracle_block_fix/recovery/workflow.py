"""Oracle no-SYSTEM workflow: DDL-driven mining, preview and evidence export.

Shared by both front ends (``aidbm workflow`` and ``POST /api/oracle/workflow``).
Everything here is read-only with respect to the source datafile: the file is
opened through ``BlockIO`` in read mode and only the requested output file is
written.  ``PREVIEW=1`` writes nothing at all.

Capabilities that were still missing against the pgder article:

  * ``FORMAT=json|txt``  - evidence exports in addition to csv / sqlldr
  * ``PREVIEW=1``        - collect rows without touching the filesystem
  * ``MATCH=1``          - suggest table names by matching a segment's column
                           count against the supplied CREATE TABLE scripts

The match is deliberately a *suggestion*: a column count is not a proof of
identity.  Ambiguous and unmatched segments are reported as such.
"""
from __future__ import annotations

import contextlib
import io
import os
from typing import Any, Dict, List, Tuple

from core import constants as C
from recovery.ddl import parse_ddl
from recovery.layout_infer import type_agreement
from recovery.unloader import FORMATS, Unloader

WORKFLOW_KW = {"FILE", "DDL", "DDLS", "DDLDIR", "COLS", "TYPES", "CHARSET",
               "NCHARSET", "BLOBMAX", "OBJ", "ALL", "DELETED", "LIMIT",
               "SCN", "FORMAT", "OUTPUT", "PREVIEW", "PREVIEWLIMIT",
               "MATCH", "SEGMENTS", "SAMPLES", "NAME", "INFER"}

DEFAULT_PREVIEW_LIMIT = 20


def _upper(params: Dict[str, Any]) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for k, v in (params or {}).items():
        if v is None:
            continue
        if isinstance(v, (list, tuple)):
            if not v:
                continue
            v = v[0]
        out[str(k).upper()] = str(v)
    return out


def _truth(v: str) -> bool:
    return str(v).strip().lower() in ("1", "yes", "true", "on")


def _split_list(text: str) -> List[str]:
    return [x.strip() for x in str(text).replace(";", ",").split(",")
            if x.strip()]


def load_ddls(kw: Dict[str, str]) -> List[Dict[str, Any]]:
    """Load one or more CREATE TABLE scripts for layout + name matching."""
    sources: List[str] = []
    ddl = kw.get("DDL", "")
    # DDL= accepts either inline SQL (which contains commas by definition)
    # or one/more paths to .sql scripts - only the latter may be split.
    if "CREATE TABLE" in ddl.upper():
        sources.append(ddl)
    else:
        sources += _split_list(ddl)
    sources += _split_list(kw.get("DDLS", ""))
    ddir = kw.get("DDLDIR", "")
    if ddir:
        if not os.path.isdir(ddir):
            raise C.ArgError("Error: DDLDIR is not a directory: %s" % ddir)
        sources += [os.path.join(ddir, n) for n in sorted(os.listdir(ddir))
                    if n.lower().endswith((".sql", ".ddl"))]
    specs = []
    for src in sources:
        spec = parse_ddl(src)
        specs.append({"name": spec["name"], "columns": list(spec["columns"]),
                      "types": list(spec["types"]),
                      "warnings": list(spec["warnings"]),
                      "source": src if os.path.isfile(src) else "<inline DDL>"})
    return specs


def match_segments(segments: List[Dict[str, object]],
                   specs: List[Dict[str, Any]],
                   layouts: Dict[int, List[Dict[str, object]]] = None
                   ) -> List[Dict[str, object]]:
    """Suggest a table per segment by column count.  Never claims certainty.

    A column count alone is weak evidence.  Two extra guards keep it honest:

    * several DDLs with the same column count -> AMBIGUOUS;
    * one DDL claimed by several segments -> also AMBIGUOUS.  On a real
      users01.dbf three 4-column segments all pointed at MIME_TYPES; calling
      each of them UNIQUE would have implied one table lives in three
      unrelated data objects.
    """
    claims: Dict[str, List[object]] = {}
    for seg in segments:
        ncols = int(seg.get("cols", 0) or 0)
        for s in specs:
            if len(s["columns"]) == ncols:
                claims.setdefault(s["name"], []).append(seg.get("objd", ""))

    out: List[Dict[str, object]] = []
    for seg in segments:
        ncols = int(seg.get("cols", 0) or 0)
        objd = seg.get("objd", "")
        cand = [s for s in specs if len(s["columns"]) == ncols]
        names = [s["name"] for s in cand]
        if not cand:
            status, table, reason = "NO_MATCH", "", "no DDL with this column count"
        elif len(cand) > 1:
            status, table, reason = "AMBIGUOUS", "", \
                "%d DDLs share %d columns" % (len(cand), ncols)
        else:
            rivals = [x for x in claims.get(cand[0]["name"], []) if x != objd]
            if rivals:
                status, table, reason = "AMBIGUOUS", "", \
                    "%s also claimed by %d other segment(s)" % (
                        cand[0]["name"], len(rivals))
            else:
                status, table, reason = "UNIQUE", cand[0]["name"], \
                    "one DDL with %d columns, claimed once" % ncols
        claimed = table or (names[0] if names else "")
        layout = (layouts or {}).get(objd) or []
        agreements: Dict[str, float] = {}
        for s in cand:
            agreements[s["name"]] = float(
                type_agreement(layout, s["types"])["score"])
        out.append({"objd": objd, "cols": ncols,
                    "rows": seg.get("rows", 0),
                    "status": status, "table": table,
                    "candidates": names, "reason": reason,
                    "shared_segments": [x for x in claims.get(claimed, [])
                                        if x != objd] if claimed else [],
                    "agreements": agreements,
                    "type_agreement": max(agreements.values())
                    if agreements else 0.0,
                    "preferred": False})
    # When one DDL is claimed by several segments, byte-shape evidence can
    # single out one of them - but only if exactly one segment scores strictly
    # higher.  The status stays AMBIGUOUS; "preferred" is a hint, not a proof.
    by_table: Dict[str, list] = {}
    for m in out:
        m["preferred"] = False
        t = str(m["table"] or (m["candidates"][0] if m["candidates"] else ""))
        if t:
            by_table.setdefault(t, []).append(m)
    for _t, group in by_table.items():
        if len(group) < 2:
            continue
        scores = [float(m["type_agreement"]) for m in group]
        best = max(scores)
        if best > 0 and scores.count(best) == 1:
            group[scores.index(best)]["preferred"] = True
    return out


def _parse_scn(text: str) -> Tuple[int, int]:
    from cli.handlers import _parse_scn as parse
    return parse(text)


def run_workflow(params: Dict[str, Any]) -> Dict[str, Any]:
    """Run the no-dictionary workflow and return a structured result."""
    from cli import handlers as H

    kw = _upper(params)
    for key in kw:
        if key not in WORKFLOW_KW:
            raise C.ArgError("Error: unknown option: %s" % key)
    path = kw.get("FILE", "")
    if not path:
        raise C.ArgError("Error: FILE=<datafile> is required")
    if not os.path.isfile(path):
        raise C.ObfIOError("Error: not a file: %s" % path)

    specs = load_ddls(kw)
    layout = dict(kw)
    if len(specs) == 1:
        layout["DDL"] = specs[0]["source"] if \
            specs[0]["source"] != "<inline DDL>" else kw.get("DDL", "")
    elif specs:
        # more than one script: they are name candidates, not a single layout;
        # the operator must still state which column layout to decode with
        layout.pop("DDL", None)
        layout.pop("DDLS", None)

    notes = io.StringIO()
    with contextlib.redirect_stdout(notes):
        colnames, types, charset, blob_limit, ncharset = \
            H._unload_layout(layout)
    notes_out = [ln for ln in notes.getvalue().splitlines() if ln.strip()]
    warnings = [n for n in notes_out if n.startswith("warning:")]
    for spec in specs:
        warnings += ["%s: %s" % (spec["name"], w) for w in spec["warnings"]]

    fmt = kw.get("FORMAT", "csv").lower()
    if fmt not in FORMATS:
        raise C.ArgError("Error: unknown format: %s (use %s)"
                         % (fmt, "|".join(FORMATS)))
    preview_only = _truth(kw.get("PREVIEW", "0"))
    do_match = _truth(kw.get("MATCH", "0"))
    do_infer = _truth(kw.get("INFER", "0"))
    want_segments = do_match or _truth(kw.get("SEGMENTS", "0"))
    samples = 5
    try:
        samples = max(0, int(kw.get("SAMPLES", "5")))
    except ValueError:
        raise C.ArgError("Error: invalid SAMPLES: %r" % kw.get("SAMPLES"))

    objd = None
    if kw.get("OBJ"):
        try:
            objd = int(kw["OBJ"])
        except ValueError:
            raise C.ArgError("Error: invalid OBJ: %r" % kw["OBJ"])
    all_objects = _truth(kw.get("ALL", "0"))
    if objd is None and not all_objects and not want_segments:
        raise C.ArgError("Error: OBJ=<dataobj> or ALL=1 required "
                         "(or SEGMENTS=1 / MATCH=1 to inspect the file)")

    limit = 0
    if kw.get("LIMIT"):
        try:
            limit = int(kw["LIMIT"])
        except ValueError:
            raise C.ArgError("Error: invalid LIMIT: %r" % kw["LIMIT"])
    # A preview goes back as a Web JSON response.  Never materialise a whole
    # large table into that envelope; sample the first N rows by default.
    preview_limit = DEFAULT_PREVIEW_LIMIT
    if kw.get("PREVIEWLIMIT"):
        try:
            preview_limit = max(1, int(kw["PREVIEWLIMIT"]))
        except ValueError:
            raise C.ArgError("Error: invalid PREVIEWLIMIT: %r"
                             % kw["PREVIEWLIMIT"])
    effective_limit = limit
    if preview_only:
        effective_limit = min(limit, preview_limit) if limit else preview_limit
    scn_min, scn_max = _parse_scn(kw["SCN"]) if kw.get("SCN") else (0, 0)
    include_deleted = _truth(kw.get("DELETED", "0"))

    reader = H.open_io(path)
    try:
        u = Unloader(reader, ncharset=ncharset)
        segments: List[Dict[str, object]] = []
        samples_out: List[Dict[str, object]] = []
        if want_segments:
            segments, samples_out = u.scan_segments(
                2, 0, samples=samples, charset=charset,
                blob_limit=blob_limit, include_deleted=include_deleted)
        inferred_by_objd: Dict[int, List[Dict[str, object]]] = {}
        inferred_layout: List[Dict[str, object]] = []
        if do_infer:
            inferred_by_objd = u.infer_all_segments(
                max_rows=20, include_deleted=include_deleted)
            target_objd = objd if objd is not None else (
                int(segments[0]["objd"]) if segments else None)
            inferred_layout = inferred_by_objd.get(target_objd, []) \
                if target_objd is not None else []
            if inferred_layout and types is None:
                # Only applied when the operator supplied neither DDL types
                # nor TYPES=; explicit knowledge always wins over inference.
                types = [int(c["type"]) for c in inferred_layout]
                warnings.append(
                    "INFER=1: column types inferred from raw byte shapes, "
                    "not from a dictionary - verify against sample values")
        matches = match_segments(segments, specs, inferred_by_objd) \
            if do_match else []

        # SEGMENTS=1 / MATCH=1 alone is an inspection request: do not emit a
        # misleading "0 rows unloaded from a full scan" result.
        if objd is None and not all_objects:
            return {
                "file": path, "mode": "inspect", "written": False,
                "output": "", "rows": 0, "header": [],
                "segments": segments, "samples": samples_out,
                "inferred_layout": inferred_layout,
                "inferred_segments": len(inferred_by_objd),
                "matches": matches, "ddls": specs,
                "warnings": warnings + (["column count matching is a "
                                         "suggestion only; verify against "
                                         "the primary key / sample values"]
                                        if do_match else []),
            }

        header, rows, stats = u.collect(
            2, 0, objd=objd, with_objd=(objd is None), types=types,
            colnames=colnames, include_deleted=include_deleted,
            limit=effective_limit,
            scn_min=scn_min, scn_max=scn_max,
            charset=charset, blob_limit=blob_limit)
        truncated = bool(preview_only and stats["rows"] >= effective_limit)
        result: Dict[str, Any] = {
            "file": path, "mode": "preview" if preview_only else "export",
            "format": fmt, "written": False, "output": "",
            "header": header, "rows": stats["rows"],
            "blocks_scanned": stats["blocks_scanned"],
            "blocks_hit": stats["blocks_hit"],
            "deleted_skipped": stats["deleted_skipped"],
            "chained": stats["chained"], "orphans": stats["orphans"],
            "layout_mismatch": stats["layout_mismatch"],
            "segments": segments, "samples": samples_out,
            "inferred_layout": inferred_layout,
            "inferred_segments": len(inferred_by_objd),
            "matches": matches, "ddls": specs, "warnings": warnings,
            "preview_limit": preview_limit if preview_only else 0,
            "preview_truncated": truncated,
        }
        if preview_only:
            result["preview"] = [dict(zip(header, ["" if v is None else str(v)
                                                   for v in r]))
                                 for r in rows]
            result["note"] = (
                "PREVIEW=1: no file written; sampled at most %d row(s)%s"
                % (effective_limit, " (truncated)" if truncated else ""))
        else:
            out, ctl = u._write_rows(
                rows, header, kw.get("OUTPUT", ""), fmt,
                "no_dict_rows.csv", kw.get("NAME", "RECOVERED_TABLE").upper())
            result["written"] = True
            result["output"] = out
            result["ctl"] = ctl
        return result
    finally:
        reader.close()
