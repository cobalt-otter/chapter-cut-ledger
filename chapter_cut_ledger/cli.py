"""Offline command line and exclusive output handling."""

import argparse
import hashlib
import json
from collections import Counter
from decimal import InvalidOperation
from pathlib import Path

from . import __version__
from .inputs import read_chapters, read_keeps, read_probe, unsigned
from .ledger import ffmetadata, reconcile


def parser():
    p = argparse.ArgumentParser(
        prog="chapter-cut-ledger", allow_abbrev=False,
        description="Reconcile chapters after an ordered, unit-speed edit. No media is opened.",
        epilog="Exit 0 for agreement, 1 for discrepancies, 2 for input or I/O errors.",
    )
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    p.add_argument("--chapters", required=True, type=Path, metavar="FILE",
                   help="UTF-8 CSV start_ms,title from 0, sorted, last duplicate wins")
    p.add_argument("--keep", required=True, type=Path, metavar="FILE",
                   help="UTF-8 CSV start_ms,end_ms in source order, end exclusive")
    duration = p.add_mutually_exclusive_group(required=True)
    duration.add_argument("--duration-ms", metavar="N", help="positive integer export duration")
    duration.add_argument("--probe", type=Path, metavar="FILE",
                          help="saved ffprobe -show_format -show_chapters -of json output")
    p.add_argument("--tolerance-ms", default="0", metavar="N",
                   help="unsigned total duration tolerance only (default 0)")
    p.add_argument("--out", required=True, type=Path, metavar="NEW_DIRECTORY",
                   help="new directory for ledger.json and, when safe, chapters.ffmeta")
    return p


def _build(args):
    hashes = {}

    def load(name, path, reader):
        raw = path.read_bytes()
        hashes[name] = hashlib.sha256(raw).hexdigest()
        try:
            return reader(raw.decode("utf-8-sig"))
        except (ValueError, InvalidOperation, RecursionError) as exc:
            raise ValueError(f"{path}: {exc}") from exc

    tolerance = unsigned(args.tolerance_ms, "--tolerance-ms")
    chapters = load("chapters", args.chapters, read_chapters)
    keeps = load("keep", args.keep, read_keeps)
    if args.probe is None:
        measured = unsigned(args.duration_ms, "--duration-ms")
        if not measured:
            raise ValueError("--duration-ms must be positive")
        seconds = observed = None
    else:
        measured, seconds, observed = load("probe", args.probe, read_probe)
    return reconcile(chapters, keeps, measured, tolerance, seconds, observed, hashes)


def _write(directory, report):
    files = {"ledger.json": json.dumps(report, ensure_ascii=False, indent=2) + "\n"}
    if report["checks"]["duration_ok"]:
        files["chapters.ffmeta"] = ffmetadata(report["expected"])
    directory.mkdir()
    created = []
    try:
        for name, content in files.items():
            path = directory / name
            with path.open("x", encoding="utf-8", newline="\n") as stream:
                created.append(path)
                stream.write(content)
    except BaseException:
        # Never recursively remove a directory another process could have populated.
        for path in created:
            path.unlink(missing_ok=True)
        directory.rmdir()
        raise


def _summarize_groups(groups):
    ties = [g for g in groups if len(g["row_ids"]) > 1]
    print(f"Coincident projection groups: {len(ties)}.")
    for group in ties[:2]:
        ids = group["row_ids"]
        shown = ", ".join(map(str, ids[:6]))
        if len(ids) > 6:
            shown += f", ... ({len(ids)} total)"
        winner = group["winner_id"] or "none"
        print(f"  {group['projected_ms']} ms: rows {shown}, winner {winner}.")


def _summarize_comparisons(comparisons):
    if comparisons is None:
        print("Duration only. Delivered chapters were not checked.")
        return
    failures = [c for c in comparisons if c["status"] != "match"]
    print(f"Chapter positions with discrepancies: {len(failures)}.")
    for item in failures[:3]:
        fields = []
        for field in item["differences"]:
            delta = item.get(field.replace("_ms", "_delta_ms"))
            fields.append(field if delta is None else f"{field} ({delta:+d} ms)")
        detail = ", ".join(fields) or item["status"]
        print(f"  Position {item['position']}: {detail}.")


def main(argv=None):
    p = parser()
    args = p.parse_args(argv)
    try:
        report = _build(args)
        _write(args.out, report)
    except (OSError, ValueError) as exc:
        p.error(str(exc))
    counts = Counter(row["status"] for row in report["rows"])
    duration = report["duration"]
    print(f"Kept {counts['kept']}, carried {counts['carried']}, dropped {counts['dropped']}. "
          f"Planned {duration['planned_ms']} ms, measured {duration['measured_ms']} ms, "
          f"delta {duration['delta_ms']:+d} ms.")
    if not duration["within_tolerance"]:
        print("Duration outside tolerance.")
    if not duration["positive_final_chapter"]:
        print("Measured duration would erase the final chapter.")
    _summarize_groups(report["groups"])
    _summarize_comparisons(report["comparisons"])
    print(f"Evidence: {args.out / 'ledger.json'}")
    if not report["checks"]["duration_ok"]:
        print("FFmetadata withheld.")
        return 1
    print(f"Correction candidate: {args.out / 'chapters.ffmeta'}")
    return int(report["checks"]["chapters_match"] is False)
