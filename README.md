# chapter-cut-ledger

[中文快速上手](README.zh-CN.md) · [Prior art](PRIOR-ART.md) · [MIT](LICENSE)

Check chapters **after** a recording has been edited. Given the original chapter list and the ranges kept in order, the CLI traces each surviving chapter back to the source. Supply a measured duration to check the total or a saved ffprobe report to check the delivered chapters as well.

In the sample, two exports are both nine seconds long. One has a join 125 ms late. The report identifies the two affected chapters and explains why just one of three source rows at that join survives.

## Quick start

Run from the repository root with Python 3.9+ and a new output directory for each run. There is no installation step, network access, media input or external runtime dependency. All examples are synthetic.

```sh
python3 -m chapter_cut_ledger --chapters examples/chapters.csv --keep examples/keep.csv --probe examples/matched.json --out review-ok
python3 -m chapter_cut_ledger --chapters examples/chapters.csv --keep examples/keep.csv --probe examples/shifted.json --out review-late
```

The first exits **0**. The second deliberately exits **1**. It reports +125 ms on the end of position 2 and the start of position 3. Both produce the same correction candidate. Inspect [the two inputs](examples/) and `review-late/ledger.json` side by side.

If you only know the duration, use the following command. It checks the length and reconstructs chapters. The delivered list is unverified (`chapters_match: null`).

```sh
python3 -m chapter_cut_ledger --chapters examples/chapters.csv --keep examples/keep.csv --duration-ms 9000 --out review-length
```

An installed distribution also provides `chapter-cut-ledger` in place of `python3 -m chapter_cut_ledger`. Run with `--help` for all flags.

## Prepare the inputs

| Input | Contract |
| --- | --- |
| [Chapters](examples/chapters.csv) | UTF-8 CSV with header `start_ms,title`. Start at 0 and keep starts in nondecreasing order. The next row ends the previous one. The last extends through the end of the keeps. For equal starts the last row wins. Equal titles at distinct surviving starts stay separate. |
| [Keeps](examples/keep.csv) | UTF-8 CSV with header `start_ms,end_ms`. One or more positive-length, ordered, non-overlapping source intervals. Touching is allowed. An interval includes the start and excludes the end. These are **kept** ranges. Invert removal lists yourself before use. |
| `--duration-ms` | Positive measured export length in integer milliseconds. Use exactly one of this and `--probe`. |
| [`--probe`](examples/matched.json) | Saved UTF-8 ffprobe JSON. Requires a positive decimal seconds string at `format.duration` and a `chapters` array. An empty array records a missing chapter list. Each entry needs integer ticks `0 <= start < end` and positive rational `time_base` such as `1/90000`. An absent `tags.title` counts as a discrepancy. |
| `--tolerance-ms` | Inclusive absolute tolerance for total length only. Defaults to 0. |
| `--out` | A new directory in an existing parent. Existing paths, including symlinks, are refused. |

CSV times and CLI time arguments use unsigned ASCII decimal integers with no spaces, signs, separators or fractions. Integer times, rational components and rounded results are limited to 2⁶³ − 1. Probe seconds and each tick time are independently rounded once to the nearest millisecond, ties up, using exact arithmetic. For example, 8.9995 s becomes 9,000 ms. The redundant `start_time` and `end_time` strings are ignored.

A UTF-8 BOM is accepted. Use standard CSV quotes for commas and double any embedded quote. Titles must be nonblank single lines. Surrounding spaces are significant. ASCII control characters, line separators and a final backslash are rejected. A final backslash can consume a line break in [FFmpeg's reader](PRIOR-ART.md). Internal backslashes, `=`, `;` and `#` are escaped on output.

To obtain a report locally, run [ffprobe](https://ffmpeg.org/ffprobe.html) separately if installed. Choose an unused filename. This POSIX shell example refuses to overwrite an existing file.

```sh
(set -C && ffprobe -v error -show_format -show_chapters -of json export.mkv > probe.json)
```

## How to read a decision

Each boundary projects to the number of retained milliseconds **before** its source time. IDs count data rows from 1. Each chapter owns the intersections of its original interval with the keeps. The CLI concatenates these pieces and emits at most one chapter per row.

| Source row | What survived | Planned output in ms |
| --- | --- | --- |
| 1 · Opening | The beginning was cut. Content resumes at 500 ms. | [0, 500) |
| 2 · Setup | Original boundary remains. | [500, 3500) |
| 3 · Ad break | Entire interval removed. | Dropped at 3500 |
| 4 · Early draft | A later row starts at the same instant. | Dropped at 3500 |
| 5 · Demo | [6000, 7500) and [8000, 9000) remain. | [3500, 6000) |
| 6 · Questions | Spans two adjacent keeps. | [6000, 9000) |
| 7–8 · Credits and Bonus | No retained time follows. | Dropped at 9000, no winner |

`ledger.json` (schema version 1) contains SHA-256 digests of the exact input bytes, options, policy, duration and checks. Files are read only. The report includes titles but omits local paths and wall-clock timestamps.

- `keeps`, `rows` and `pieces` give the original and planned output intervals. `kept` means the start survived. `carried` means only later material survived. `dropped` records a reason. A projected time on a dropped row is evidence, never an emitted chapter.
- `groups` lists all rows at each projection. Only a row with positive retained time wins. The tail can have no winner.
- `expected` is the proposed list. When the total is within tolerance and the final chapter stays positive, only its last end is adjusted to the measured duration. The original planned intervals remain in `rows`.
- `observed` preserves probe ticks and normalized values. `comparisons` checks ordered positions for exact title, start and end equality. Deltas are observed minus expected, reported only for equal titles. An insertion can affect every later position. There is no fuzzy alignment. Without a probe these two fields are null.

| Exit | Meaning | Output in a fresh directory |
| --- | --- | --- |
| 0 | All requested checks agree | `ledger.json` and `chapters.ffmeta` |
| 1 | Delivered chapters differ but length is acceptable | Both files. The FFmetadata is a proposed correction. |
| 1 | Length exceeds tolerance or would erase the last chapter | Only `ledger.json`. Comparisons use the planned timeline. |
| 2 | Invalid arguments, input, path collision or I/O failure | Diagnostic on stderr. Correct the problem before using any result. |

The candidate uses [FFmetadata](https://github.com/FFmpeg/FFmpeg/blob/master/doc/metadata.texi) with `TIMEBASE=1/1000` and exclusive ends. Review it before importing. This tool never muxes or edits media.

## Limits and verification

One source, normal speed, hard cuts, chronological playback, zero-based export clock. No EDL parsing, reordering, crossfades, added material, nested chapters or subtitle processing. There is no original duration input to validate the last keep against. A matching report confirms agreement between the supplied metadata and the plan. It cannot establish frame accuracy, the truth of the cut list or where speech actually starts.

```sh
python3 -B -m unittest discover -v
```

Tests use synthetic data, including 500 seeded small timelines checked millisecond by millisecond. FFmetadata readback needs `ffprobe`. An additional Matroska round trip runs when both `ffmpeg` and `ffprobe` are on PATH. See [verification notes](VERIFICATION.md) for tested versions and limitations.
