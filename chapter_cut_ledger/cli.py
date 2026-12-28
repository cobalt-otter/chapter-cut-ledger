"""Offline chapter reconciliation command line."""

import argparse
import codecs
import hashlib
import json
import os
import shutil
import stat
import sys
from collections import Counter
from decimal import InvalidOperation
from pathlib import Path

from . import __version__
from .inputs import read_chapters, read_keeps, read_probe_details, unsigned
from .ledger import reconcile
from .output import write_report


MAX_CSV_BYTES = 16 * 1024 * 1024
MAX_PROBE_BYTES = 32 * 1024 * 1024


class _Once(argparse.Action):
    """Do not silently replace a measurement, input or destination."""

    def __call__(self, parser, namespace, values, option_string=None):
        if getattr(namespace, self.dest, None) is not None:
            raise argparse.ArgumentError(self, "specify this option only once")
        setattr(namespace, self.dest, values)


class _FlagOnce(argparse.Action):
    """Boolean switch that follows the once-only option policy."""

    def __init__(self, option_strings, dest, default=False, required=False, help=None):
        super().__init__(option_strings, dest, nargs=0, default=default,
                         required=required, help=help)

    def __call__(self, parser, namespace, values, option_string=None):
        if getattr(namespace, self.dest, False):
            raise argparse.ArgumentError(self, "specify this option only once")
        setattr(namespace, self.dest, True)


def _formatter(prog):
    # On small screens, put descriptions below the flags instead of beside them.
    position = 4 if shutil.get_terminal_size().columns < 60 else 24
    return argparse.RawDescriptionHelpFormatter(prog, max_help_position=position)


def parser():
    command = ("python3 -m chapter_cut_ledger" if Path(sys.argv[0]).name == "__main__.py"
               else "chapter-cut-ledger")
    p = argparse.ArgumentParser(
        prog="chapter-cut-ledger", allow_abbrev=False, formatter_class=_formatter,
        usage="%(prog)s\n  --chapters FILE --keep FILE\n  (--duration-ms N | --probe FILE)"
              "\n  --out DIR [--tolerance-ms N]",
        description="Check chapters after a cut.\nSource order and normal speed only."
                    "\nNo media files are opened.",
        epilog=f"""Try a 3-second cut with two files
  chapters.csv
    start_ms,title
    0,Intro
    2000,Demo

  keep.csv
    start_ms,end_ms
    500,1500
    2000,4000

Check the duration (POSIX shell)
  {command} \\
    --chapters chapters.csv \\
    --keep keep.csv \\
    --duration-ms 3000 \\
    --out review

To check delivered chapters too,
replace --duration-ms 3000 with
--probe and a saved JSON file.

Exit codes
    0  Requested checks agree.
    1  Length or chapters differ.
    2  Argument, input or I/O error.
  130  Interrupted.""",
    )
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    p.add_argument("--chapters", action=_Once, required=True, type=Path, metavar="FILE",
                   help="UTF-8 CSV start_ms,title from 0, sorted, last duplicate wins")
    p.add_argument("--keep", action=_Once, required=True, type=Path, metavar="FILE",
                   help="UTF-8 CSV start_ms,end_ms of kept ranges in source order, end exclusive")
    duration = p.add_mutually_exclusive_group(required=True)
    duration.add_argument("--duration-ms", action=_Once, metavar="N",
                          help="measured export length in whole milliseconds (positive)")
    duration.add_argument("--probe", action=_Once, type=Path, metavar="FILE",
                          help="saved ffprobe -show_format -show_chapters -of json output "
                               "(add -show_streams for single-track AAC in M4A)")
    p.add_argument("--tolerance-ms", action=_Once, metavar="N",
                   help="allowed total length difference in ms (default 0)")
    p.add_argument("--out", action=_Once, required=True, type=Path, metavar="DIR",
                   help="new directory in an existing parent for ledger.json and, "
                        "when length checks pass, chapters.ffmeta")
    p.add_argument("--json", action=_FlagOnce,
                   help="write --out as usual and print only ledger JSON to stdout")
    return p


def _read_bounded(path, limit):
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0))
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError("input must be a regular file")
        chunks = []
        remaining = limit + 1
        while remaining > 0:
            chunk = os.read(fd, remaining)
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)
        return b"".join(chunks)
    finally:
        os.close(fd)


def _build(args):
    hashes = {}

    def load(name, path, reader):
        label = f"--{name} {str(path)!r}"
        limit = MAX_PROBE_BYTES if name == "probe" else MAX_CSV_BYTES
        try:
            raw = _read_bounded(path, limit)
            if len(raw) > limit:
                raise ValueError(
                    f"file exceeds the {limit // (1024 * 1024)} MiB size limit")
            hashes[name] = hashlib.sha256(raw).hexdigest()
            # Some shells save redirected JSON as UTF-16. Require a BOM for byte order.
            utf16 = name == "probe" and raw.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE))
            return reader(raw.decode("utf-16" if utf16 else "utf-8-sig"))
        except OSError as exc:
            raise ValueError(f"{label}: {exc.strerror or exc}. "
                             "Check the file path and permissions.") from exc
        except UnicodeDecodeError as exc:
            encoding = "UTF-16" if utf16 else "UTF-8"
            raise ValueError(f"{label}: invalid {encoding}. Save the file as UTF-8.") from exc
        except (ValueError, InvalidOperation, RecursionError) as exc:
            raise ValueError(f"{label}: {exc}") from exc

    tolerance = 0 if args.tolerance_ms is None else unsigned(args.tolerance_ms, "--tolerance-ms")
    chapters = load("chapters", args.chapters, read_chapters)
    keeps = load("keep", args.keep, read_keeps)
    if args.probe is None:
        measured = unsigned(args.duration_ms, "--duration-ms")
        if not measured:
            raise ValueError("--duration-ms must be positive")
        seconds = observed = last_aac_ms = None
    else:
        measured, seconds, observed, last_aac_ms = load("probe", args.probe, read_probe_details)
    return reconcile(chapters, keeps, measured, tolerance, seconds, observed, hashes, last_aac_ms)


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
        print("Duration only. Delivered chapters were not checked. Use --probe to check them.")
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
    if failures:
        print("See comparisons in ledger.json. Timing deltas are observed minus expected.")


def _show_path(label, path):
    text = str(path)
    try:
        print(f"{label}: {text if text.isprintable() else repr(text)}")
    except UnicodeEncodeError:
        # An ASCII console should not turn a completed review into a failure.
        print(f"{label}: {ascii(text)}")


def _review(args):
    label = f"--out {str(args.out)!r}"
    try:
        # Fail fast on a stale result. Publication still checks the name exclusively.
        if os.path.lexists(args.out):
            raise FileExistsError
        if not args.out.parent.is_dir():
            raise NotADirectoryError
        report = _build(args)
        write_report(args.out, report)
        return report
    except FileExistsError as exc:
        raise ValueError(f"{label} already exists. Choose a new directory.") from exc
    except (FileNotFoundError, NotADirectoryError) as exc:
        raise ValueError(f"{label} needs an existing parent directory.") from exc
    except OSError as exc:
        raise ValueError(f"{label}: {exc.strerror or exc}. "
                         "Check parent permissions and free space.") from exc


def _run(argv):
    p = parser()
    if not argv:
        p.print_usage(sys.stderr)
        p.exit(2, "Run with --help for a CSV example.\n")
    args = p.parse_args(argv)
    try:
        report = _review(args)
    except ValueError as exc:
        p.exit(2, f"{p.prog}: error: {exc}\n")
    if args.json:
        sys.stdout.write(json.dumps(report, ensure_ascii=True,
                                    separators=(",", ":")) + "\n")
        if not report["checks"]["duration_ok"]:
            return 1
        return int(report["checks"]["chapters_match"] is False)
    counts = Counter(row["status"] for row in report["rows"])
    duration = report["duration"]
    print(f"Kept {counts['kept']}, carried {counts['carried']}, dropped {counts['dropped']}. "
          f"Planned {duration['planned_ms']} ms, measured {duration['measured_ms']} ms, "
          f"delta {duration['delta_ms']:+d} ms.")
    if not duration["within_tolerance"]:
        print(f"Duration outside tolerance ({report['options']['tolerance_ms']} ms).")
    if not duration["positive_final_chapter"]:
        print("Measured duration would erase the final chapter.")
    if report["checks"].get("aac_reaches_final_chapter") is False:
        print(f"AAC stream ends at or before the planned final chapter "
              f"({report['expected'][-1]['start_ms']} ms). Check the audio export.")
    _summarize_groups(report["groups"])
    _summarize_comparisons(report["comparisons"])
    _show_path("Evidence", args.out / "ledger.json")
    if not report["checks"]["duration_ok"]:
        print("FFmetadata withheld. Check --keep against the measured export length.")
        return 1
    _show_path("Correction candidate", args.out / "chapters.ffmeta")
    return int(report["checks"]["chapters_match"] is False)


def main(argv=None):
    try:
        return _run(sys.argv[1:] if argv is None else argv)
    except KeyboardInterrupt:
        print("\nInterrupted. Check the output directory before retrying.", file=sys.stderr)
        return 130
