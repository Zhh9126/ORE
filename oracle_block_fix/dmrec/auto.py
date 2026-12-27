"""Attribute offline Dameng segments using the selected row decoder."""
from __future__ import annotations

from .rows import DmRowError, decode_row, decode_row_real, _value_quality


def score_spec(bodies, cols, charset="gbk", *, layout="real"):
    """Compare decoder coverage and row evidence for one catalogue layout."""
    if not bodies or not cols:
        return None
    decoder = decode_row_real if layout == "real" else decode_row
    hits = clean = violations = quality = 0
    for body in bodies:
        try:
            decoded = decoder(body, cols, charset)
        except DmRowError:
            continue
        hits += 1
        warnings = decoded.get("warnings", ())
        clean += not warnings
        field_warnings = sum("column" in warning for warning in warnings)
        violations += max(field_warnings, decoded.get("layout", {}).get("viol", 0))
        values = decoded["values"]
        # Legitimately omitted NULLs provide no negative type evidence.
        quality += _value_quality(values, cols) - values.count(None)
    if not hits:
        return None
    return {"hits": hits, "clean": clean, "violations": violations, "quality": quality}


def attribute_file(segments, candidates, charset="gbk", samples=6, *,
                   layout="real", ambiguities=None):
    """Attribute each segment independently and report equal-best matches."""
    attributed = {}
    for segment, bodies in segments.items():
        sample = bodies[:samples]
        best_key = None
        matches = []
        for record in candidates:
            spec = record["spec"]
            score = score_spec(sample, spec, charset, layout=layout)
            if score is None:
                continue
            key = (-score["clean"], -score["hits"], score["violations"], score["quality"])
            if best_key is None or key < best_key:
                best_key = key
                matches = []
            if key == best_key:
                matches.append((record, score))
        if len(matches) == 1:
            record, score = matches[0]
            attributed[segment] = dict(record, score=score,
                                       confidence=100 * score["clean"] // len(sample))
        elif matches and ambiguities is not None:
            ambiguities[segment] = sorted(record["name"] for record, _ in matches)
    return attributed
