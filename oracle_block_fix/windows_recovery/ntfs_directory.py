"""NTFS parent-directory and hard-link reconstruction from FILE_NAME metadata."""
import json
import os
from pathlib import Path


def build_directory_tree(records, *, root_record=5):
    """Build a conservative directory graph from MFT FILE_NAME parent refs.

    Each FILE_NAME attribute creates one link, so hard links remain distinct.
    Missing parents, stale sequence references and cycles are reported rather
    than guessed. Names are data only; callers must sanitize before path use.
    """
    indexed = {}
    for item in records:
        metadata = item.get("metadata") or {}
        number = metadata.get("file_reference")
        sequence = metadata.get("sequence_number")
        if isinstance(number, int) and isinstance(sequence, int):
            indexed[number] = {"sequence": sequence, "directory": bool(item.get("directory")),
                               "name": item.get("name", ""), "links": []}
    edges = []
    unresolved = []
    for item in records:
        metadata = item.get("metadata") or {}
        number = metadata.get("file_reference")
        for link in metadata.get("file_names", []):
            parent_ref = link.get("parent_reference")
            if not isinstance(parent_ref, int):
                unresolved.append({"record": number, "name": link.get("name"),
                                   "reason": "invalid-parent-reference"})
                continue
            parent_number = parent_ref & 0x0000FFFFFFFFFFFF
            parent_sequence = parent_ref >> 48
            parent = indexed.get(parent_number)
            if parent is None:
                unresolved.append({"record": number, "name": link.get("name"),
                                   "parent": parent_number, "reason": "parent-missing"})
                continue
            if parent["sequence"] != parent_sequence:
                unresolved.append({"record": number, "name": link.get("name"),
                                   "parent": parent_number, "reason": "parent-sequence-mismatch"})
                continue
            if not parent["directory"]:
                unresolved.append({"record": number, "name": link.get("name"),
                                   "parent": parent_number, "reason": "parent-not-directory"})
                continue
            edge = {"parent": parent_number, "record": number,
                    "name": link.get("name", ""), "namespace": link.get("namespace")}
            edges.append(edge)
            if number in indexed:
                indexed[number]["links"].append(edge)
    adjacency = {}
    for edge in edges:
        adjacency.setdefault(edge["parent"], []).append(edge)
    cyclic = []
    def visit(node, active, done):
        if node in active:
            cyclic.append(node)
            return
        if node in done:
            return
        active.add(node)
        for edge in adjacency.get(node, []):
            if indexed.get(edge["record"], {}).get("directory"):
                visit(edge["record"], active, done)
        active.remove(node)
        done.add(node)
    done = set()
    for number, node in indexed.items():
        if node['directory']:
            visit(number, set(), done)
    return {
        "format": "ntfs-directory-graph-v1",
        "root_record": root_record,
        "records_indexed": len(indexed),
        "links": edges,
        "hard_link_records": [
            {"record": number, "link_count": len(node["links"])}
            for number, node in indexed.items() if len(node["links"]) > 1
        ],
        "unresolved": unresolved,
        "directory_cycles": sorted(set(cyclic)),
        "complete": not unresolved and not cyclic,
    }


def write_directory_graph(path, report):
    """Atomically persist an already reconstructed directory graph."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(target.name + ".tmp")
    created = False
    created = False
    try:
        with temporary.open("x", encoding="utf-8") as stream:
            created = True
            created = True
            json.dump(report, stream, ensure_ascii=False, indent=2, sort_keys=True)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, target)
    except Exception:
        if created:
            temporary.unlink(missing_ok=True)
        raise
    return report


def write_directory_tree(path, records, *, root_record=5):
    return write_directory_graph(
        path, build_directory_tree(records, root_record=root_record))
