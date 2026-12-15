"""Publish a complete report without exposing partially written output files."""

import json
import os
from contextlib import suppress
from pathlib import Path
from tempfile import TemporaryDirectory

from .ledger import iter_ffmetadata


def _write_json(stream, report):
    # Keep short reports fully indented. For long tables encode a record at
    # a time, so the JSON encoder never buffers the entire table as text.
    if all(len(value) <= 256 for value in report.values() if isinstance(value, list)):
        json.dump(report, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
        return

    encode = json.JSONEncoder(ensure_ascii=False).encode
    stream.write("{\n")
    for index, (key, value) in enumerate(report.items()):
        if index:
            stream.write(",\n")
        stream.write(f"  {encode(key)}: ")
        if isinstance(value, list) and value:
            stream.write("[\n")
            for i, record in enumerate(value):
                if i:
                    stream.write(",\n")
                stream.write("    " + encode(record))
            stream.write("\n  ]")
        else:
            stream.write(encode(value))
    stream.write("\n}\n")


def _publish(staged, destination):
    # Windows rename refuses existing paths. POSIX rename can silently replace
    # an empty directory, so first reserve the name with an exclusive mkdir.
    if os.name == "nt":
        staged.rename(destination)
        return
    destination.mkdir()
    try:
        staged.rename(destination)
    except BaseException:
        # Remove only our empty reservation. Never erase a populated result.
        with suppress(OSError):
            destination.rmdir()
        raise


def write_report(directory, report):
    # Same parent keeps the final rename on one filesystem. TemporaryDirectory
    # cleans up ordinary failures and Ctrl-C before the result is published.
    with TemporaryDirectory(prefix=".chapter-cut-ledger-", dir=directory.parent) as tmp:
        staged = Path(tmp) / "result"
        staged.mkdir()
        with (staged / "ledger.json").open("x", encoding="utf-8", newline="\n") as stream:
            _write_json(stream, report)
        if report["checks"]["duration_ok"]:
            with (staged / "chapters.ffmeta").open("x", encoding="utf-8", newline="\n") as stream:
                for block in iter_ffmetadata(report["expected"]):
                    stream.write(block)
        _publish(staged, directory)
