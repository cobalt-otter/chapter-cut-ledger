"""Strict input readers. All media times leave this module in integer ms."""

import csv
import io
import json
import re
from decimal import Decimal
from fractions import Fraction

MAX_TIME = (1 << 63) - 1
MAX_CSV_ROWS = 100_000


def unsigned(text, field):
    if not isinstance(text, str) or not re.fullmatch(r"[0-9]+", text):
        raise ValueError(f"{field} must be an unsigned ASCII integer")
    digits = text.lstrip("0") or "0"
    if len(digits) > 19 or int(digits) > MAX_TIME:
        raise ValueError(f"{field} exceeds {MAX_TIME}")
    return int(digits)


def _csv_line(line, where):
    # Every field is single-line. A missing quote must not absorb later rows.
    try:
        return next(csv.reader([line], strict=True))
    except csv.Error as exc:
        raise ValueError(f"{where} invalid CSV ({exc}). Keep quoted fields on one line "
                         "and double embedded quotes.") from exc


def _records(text, name, header):
    lines = io.StringIO(text, newline="")
    if _csv_line(lines.readline(), f"{name} line 1") != header:
        raise ValueError(f"{name} line 1 requires header {','.join(header)}")
    for number, line in enumerate(lines, 2):
        if number - 1 > MAX_CSV_ROWS:
            raise ValueError(f"{name} exceeds the {MAX_CSV_ROWS}-row limit")
        where = f"{name} line {number}"
        record = _csv_line(line, where)
        if len(record) != 2:
            hint = " (quote titles containing commas)" if name == "chapters" and len(record) > 2 else ""
            raise ValueError(f"{where} requires two columns{hint}")
        start = unsigned(record[0], f"{where} start_ms")
        # csv.reader accepts bare quotes even in strict mode. The validated
        # integer first field ensures the first comma is the field separator.
        if '"' in record[1] and not line.partition(",")[2].startswith('"'):
            raise ValueError(f"{where} quote the whole field and double embedded quotes")
        yield where, start, record[1]


def read_chapters(text):
    rows = []
    for where, start, title in _records(text, "chapters", ["start_ms", "title"]):
        if not rows and start != 0:
            raise ValueError(f"{where} must start at 0")
        if rows and start < rows[-1][0]:
            raise ValueError(f"{where} starts before the preceding chapter")
        if not title.strip() or re.search(r"[\x00-\x1f\x7f\x85\u2028\u2029]", title):
            raise ValueError(f"{where} requires a nonblank single-line title without controls")
        if title.endswith("\\"):
            raise ValueError(f"{where} ends in a backslash, unsafe for FFmetadata line endings")
        rows.append((start, title))
    if not rows:
        raise ValueError("chapters requires at least one chapter")
    return rows


def read_keeps(text):
    keeps = []
    total = 0
    for where, start, raw_end in _records(text, "keep", ["start_ms", "end_ms"]):
        end = unsigned(raw_end, f"{where} end_ms")
        if end <= start:
            raise ValueError(f"{where} requires end_ms > start_ms")
        if keeps and start < keeps[-1]["end_ms"]:
            raise ValueError(f"{where} overlaps or precedes the previous keep")
        keeps.append(dict(id=len(keeps) + 1, start_ms=start, end_ms=end,
                          output_start_ms=total, output_end_ms=total + end - start))
        total += end - start
    if not keeps:
        raise ValueError("keep requires at least one interval")
    return keeps


def _unique_object(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(f"duplicate JSON key {key!r}")
        obj[key] = value
    return obj


def _invalid_constant(value):
    raise ValueError(f"invalid JSON constant {value}")


def _milliseconds(seconds, where):
    value = seconds * 1000
    ms = (2 * value.numerator + value.denominator) // (2 * value.denominator)
    if ms > MAX_TIME:
        raise ValueError(f"{where} exceeds {MAX_TIME} ms")
    return ms


def _observed(chapter, index):
    where = f"probe chapter {index}"
    if not isinstance(chapter, dict):
        raise ValueError(f"{where} must be an object")
    base = chapter.get("time_base")
    if not isinstance(base, str) or not re.fullmatch(r"[0-9]+/[0-9]+", base):
        raise ValueError(f"{where} requires rational time_base N/D")
    n, d = (unsigned(part, f"{where} time_base") for part in base.split("/"))
    if not n or not d:
        raise ValueError(f"{where} requires positive time_base")
    start, end = chapter.get("start"), chapter.get("end")
    if (type(start) is not int or type(end) is not int
            or not 0 <= start < end <= MAX_TIME):
        raise ValueError(f"{where} requires integer ticks 0 <= start < end <= {MAX_TIME}")
    tags = chapter.get("tags", {})
    if not isinstance(tags, dict) or ("title" in tags and not isinstance(tags["title"], str)):
        raise ValueError(f"{where} expects a tags object with optional string title")
    title = tags.get("title")
    if title is not None:
        try:
            title.encode("utf-8")  # Reject lone surrogates in JSON escapes.
        except UnicodeEncodeError as exc:
            raise ValueError(f"{where} tags.title contains invalid Unicode") from exc
    scale = Fraction(n, d)
    return dict(start=start, end=end, time_base=base, title=title,
                start_ms=_milliseconds(start * scale, f"{where} start"),
                end_ms=_milliseconds(end * scale, f"{where} end"))


def _last_aac_ms(data):
    """Last millisecond touched by a single zero-based AAC stream in M4A."""
    streams = data.get("streams")
    fmt = data["format"]
    tags = fmt.get("tags")
    if (not isinstance(tags, dict) or tags.get("major_brand") != "M4A "
            or not isinstance(streams, list) or type(fmt.get("nb_streams")) is not int
            or len(streams) != fmt["nb_streams"]):
        return None
    audio = None
    for stream in streams:
        if not isinstance(stream, dict):
            return None
        if stream.get("codec_type") == "data":
            continue
        if (audio is not None or stream.get("codec_type") != "audio"
                or stream.get("codec_name") != "aac"):
            return None
        audio = stream
    if not audio or type(audio.get("start_pts")) is not int or audio["start_pts"] != 0:
        return None
    ticks, base = audio.get("duration_ts"), audio.get("time_base")
    if type(ticks) is not int or not 0 < ticks <= MAX_TIME or not isinstance(base, str):
        return None
    try:
        n, d = (unsigned(part, "time_base") for part in base.split("/", 1))
    except ValueError:
        return None
    if n and d:
        # The end is exclusive. Rounding it first can erase a single sample.
        last = (ticks * n * 1000 - 1) // d
        if last <= MAX_TIME:
            return last
    return None


def read_probe(text):
    return read_probe_details(text)[:3]


def read_probe_details(text):
    try:
        data = json.loads(text, object_pairs_hook=_unique_object,
                          parse_float=Decimal, parse_constant=_invalid_constant)
    except json.JSONDecodeError as exc:
        raise ValueError(f"invalid probe JSON at line {exc.lineno} column {exc.colno} "
                         f"({exc.msg}). Use ffprobe -show_format -show_chapters -of json.") from exc
    if not isinstance(data, dict) or not isinstance(data.get("format"), dict):
        raise ValueError("probe requires a format object (use ffprobe -show_format)")
    seconds = data["format"].get("duration")
    if not isinstance(seconds, str) or not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", seconds):
        raise ValueError("probe format.duration must be a decimal string in seconds. "
                         "Use --duration-ms for a length-only check if unavailable.")
    # Only the first four fractional digits affect nearest-ms half-up rounding.
    whole, _, fraction = seconds.partition(".")
    duration = Fraction(unsigned(whole, "duration"))
    duration += Fraction(int(fraction[:4].ljust(4, "0")), 10000)
    ms = _milliseconds(duration, "duration")
    if ms == 0:
        raise ValueError("probe duration must round to a positive number of ms")
    chapters = data.get("chapters")
    if not isinstance(chapters, list):
        raise ValueError("probe requires a chapters array (use -show_chapters)")
    observed = [_observed(item, i) for i, item in enumerate(chapters, 1)]
    return ms, seconds, observed, _last_aac_ms(data)
