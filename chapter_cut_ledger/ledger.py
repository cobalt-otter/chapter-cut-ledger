"""Build an auditable projection and compare it to an optional export."""

from itertools import zip_longest


def project(chapters, keeps):
    """Sweep disjoint intervals once. The output cursor counts retained ms."""
    rows, groups, expected = [], [], []
    cursor = k = 0
    for i, (start, title) in enumerate(chapters):
        end = chapters[i + 1][0] if i + 1 < len(chapters) else None
        projected = cursor
        pieces = []
        while k < len(keeps):
            keep = keeps[k]
            if end is not None and end <= keep["start_ms"]:
                break
            left = max(start, keep["start_ms"])
            right = keep["end_ms"] if end is None else min(end, keep["end_ms"])
            if left < right:
                pieces.append(dict(keep_id=keep["id"], start_ms=left, end_ms=right,
                                   output_start_ms=cursor, output_end_ms=cursor + right - left))
                cursor += right - left
            if right < keep["end_ms"]:
                break
            k += 1

        row_id = i + 1
        if not groups or groups[-1]["projected_ms"] != projected:
            groups.append(dict(projected_ms=projected, row_ids=[], winner_id=None))
        groups[-1]["row_ids"].append(row_id)
        first = pieces[0]["start_ms"] if pieces else None
        if pieces:
            status = "kept" if first == start else "carried"
            reason = None
            groups[-1]["winner_id"] = row_id
            expected.append(dict(row_id=row_id, start_ms=projected, end_ms=cursor, title=title))
        else:
            status = "dropped"
            if start == end:
                reason = "duplicate_start"
            elif start >= keeps[-1]["end_ms"]:
                reason = "after_keeps"
            else:
                reason = "fully_cut"
        rows.append(dict(id=row_id, title=title, start_ms=start, end_ms=end,
                         projected_ms=projected, first_retained_ms=first,
                         output_start_ms=projected if pieces else None,
                         output_end_ms=cursor if pieces else None,
                         status=status, reason=reason, pieces=pieces))
    return rows, groups, expected


def compare(expected, observed):
    """Compare ordinal slots without inferring chapter identity from a title."""
    comparisons = []
    for pos, (want, got) in enumerate(zip_longest(expected, observed), 1):
        differences = []
        start_delta = end_delta = None
        if want is None:
            status = "extra"
        elif got is None:
            status = "missing"
        else:
            differences = [key for key in ("start_ms", "end_ms", "title")
                           if want[key] != got[key]]
            status = "mismatch" if differences else "match"
            if "title" not in differences:
                start_delta = got["start_ms"] - want["start_ms"]
                end_delta = got["end_ms"] - want["end_ms"]
        comparisons.append(dict(position=pos, expected_row_id=want["row_id"] if want else None,
                                status=status, differences=differences,
                                start_delta_ms=start_delta, end_delta_ms=end_delta))
    return comparisons


def reconcile(chapters, keeps, measured, tolerance, seconds, observed, hashes, last_aac_ms=None):
    rows, groups, expected = project(chapters, keeps)
    planned = keeps[-1]["output_end_ms"]
    delta = measured - planned
    within = abs(delta) <= tolerance
    positive = measured > expected[-1]["start_ms"]
    reaches = last_aac_ms is None or last_aac_ms >= expected[-1]["start_ms"]
    safe = within and positive and reaches
    if safe:
        expected[-1]["end_ms"] = measured
    comparisons = match = None
    if observed is not None:
        comparisons = compare(expected, observed)
        match = all(item["status"] == "match" for item in comparisons)
    report = dict(
        schema_version=1, units="ms",
        policy=dict(intervals="[start,end)", duplicates="last wins",
                    projection="count retained milliseconds before source boundary",
                    rounding="nearest millisecond, half up",
                    duration="adjust final expected end only if within tolerance and positive",
                    comparison="ordered exact ms and title, observed minus expected"),
        inputs_sha256=hashes,
        options=dict(tolerance_ms=tolerance, duration_ms=measured if observed is None else None),
        duration=dict(planned_ms=planned, measured_ms=measured, delta_ms=delta,
                      within_tolerance=within, positive_final_chapter=positive),
        checks=dict(duration_ok=safe, chapters_match=match, ffmetadata_written=safe),
        keeps=keeps, rows=rows, groups=groups, expected=expected,
        observed_duration_seconds=seconds, observed=observed, comparisons=comparisons,
    )
    if last_aac_ms is not None:
        report["duration"]["last_aac_ms"] = last_aac_ms
        report["checks"]["aac_reaches_final_chapter"] = reaches
        report["policy"]["aac"] = "AAC stream must extend past the planned final chapter start"
    return report


def iter_ffmetadata(expected):
    """Yield complete chapter blocks so a large sidecar can be streamed."""
    yield ";FFMETADATA1\n"
    for chapter in expected:
        title = chapter["title"]
        for char in "\\=;#":
            title = title.replace(char, "\\" + char)
        yield ("[CHAPTER]\nTIMEBASE=1/1000\n"
               f"START={chapter['start_ms']}\nEND={chapter['end_ms']}\ntitle={title}\n")


def ffmetadata(expected):
    return "".join(iter_ffmetadata(expected))
