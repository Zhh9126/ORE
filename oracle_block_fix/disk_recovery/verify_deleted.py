"""Verify deleted-file recovery against pre-deletion originals on volume images.

python -m disk_recovery.verify_deleted xfs volume.img 128=original.bin
Use a filesystem volume, not a whole partitioned disk. The number is the
pre-deletion inode or NTFS MFT record. Exports are temporary.
"""
import argparse
import hashlib
import json
from pathlib import Path
import tempfile


def fingerprint(path):
    digest = hashlib.sha256()
    size = 0
    with Path(path).open("rb") as stream:
        for data in iter(lambda: stream.read(1024 * 1024), b""):
            size += len(data)
            digest.update(data)
    return size, digest.hexdigest()


def scan(fs, image, out):
    if fs == "ntfs":
        from windows_recovery.ntfs_volume import NtfsVolume
        with NtfsVolume(image) as volume:
            return volume.recover(out, deleted_only=True)
    if fs == "ext4":
        from linux_recovery.ext4_undelete import Ext4Undelete
        with Ext4Undelete(str(image)) as volume:
            return volume.scan_journal(str(out))
    if fs == "xfs":
        from linux_recovery.xfs_undelete import XfsUndelete
        with XfsUndelete(str(image)) as volume:
            return volume.scan(str(out))
    raise ValueError("unknown filesystem")


def compare(fs, expected, records, out):
    found = {}
    for row in records:
        if not row.get("recovered"):
            continue
        if fs == "ntfs":
            if not row.get("deleted") or row.get("directory"):
                continue
            number = row["record"]
        else:
            allowed = ("log",) if fs == "xfs" else ("main", "journal")
            if row.get("source") not in allowed:
                continue
            number = row["inode"]
        if number in expected:
            found.setdefault(number, []).append(row)
    results = []
    for number, (length, digest) in sorted(expected.items()):
        hits = found.get(number, [])
        entry = dict(number=number, expected_sha256=digest, expected_bytes=length,
                     status="missing" if not hits else "ambiguous")
        if len(hits) == 1:
            row = hits[0]
            target = Path(row["output"])
            if target.is_symlink() or out.resolve() not in target.resolve().parents:
                raise ValueError("unexpected export location")
            actual = fingerprint(target)
            entry.update(source=row.get("source", "mft"), actual_bytes=actual[0],
                         actual_sha256=actual[1],
                         status="matched" if actual == (length, digest) else "mismatch")
        results.append(entry)
    return results


def verify(fs, image, originals):
    image = Path(image)
    if not image.is_file() or not originals:
        raise ValueError("volume image and pre-deletion originals required")
    expected = {}
    for number, path in originals:
        if type(number) is not int or number <= 0 or number in expected:
            raise ValueError("invalid or duplicate file identifier")
        if not Path(path).is_file() or image.samefile(path):
            raise ValueError("separate original file required")
        expected[number] = fingerprint(path)
    before = fingerprint(image)
    with tempfile.TemporaryDirectory(prefix="ore-verify-") as tmp:
        out = Path(tmp)
        rows = compare(fs, expected, scan(fs, image, out), out)
    unchanged = fingerprint(image) == before
    matched = sum(r["status"] == "matched" for r in rows)
    return dict(filesystem=fs, image_sha256=before[1], source_unchanged=unchanged,
                requested=len(rows), matched=matched, results=rows,
                passed=unchanged and matched == len(rows))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("filesystem", choices=("ext4", "xfs", "ntfs"))
    parser.add_argument("image")
    parser.add_argument("originals", nargs="+", metavar="NUMBER=FILE")
    args = parser.parse_args()
    try:
        originals = []
        for pair in args.originals:
            number, path = pair.split("=", 1)
            originals.append((int(number), path))
        report = verify(args.filesystem, args.image, originals)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    print(json.dumps(report))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
