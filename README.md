# chapter-cut-ledger

[中文快速上手](README.zh-CN.md) · [Prior art](PRIOR-ART.md) · [Verification](VERIFICATION.md) · [MITNC-1.0](LICENSE)

**Did the chapters land in the right places after editing?** Two exports can both last nine seconds, yet one can start the demo 125 ms late. This offline CLI checks the handoff against the original chapter starts and a list of ranges kept in the edit.

- With a **saved ffprobe report**, check the delivered chapter titles, boundaries and total length.
- With **only a measured length**, reconstruct the expected chapters and check the length. The delivered list remains unverified.

The tool reads text files only. It does not open media, edit subtitles, run FFmpeg or use the network.

## Quick start

Use Python 3.9+ in the source directory. No install or third-party modules are needed. Each command needs a **new** output directory. The examples use POSIX shell line continuations. You can also enter each command on one line without the backslashes.

**1. Check a matching export.** This should exit 0 and write `review-ok/ledger.json` and `review-ok/chapters.ffmeta`.

```sh
python3 -m chapter_cut_ledger \
  --chapters examples/chapters.csv --keep examples/keep.csv \
  --probe examples/matched.json --out review-ok
```

**2. Find an internal shift.** This example deliberately exits 1. It still writes a correction candidate because the total length agrees.

```sh
python3 -m chapter_cut_ledger \
  --chapters examples/chapters.csv --keep examples/keep.csv \
  --probe examples/shifted.json --out review-late
```

Look for these lines. Both point to the **same** join. Position 2 ends at 3,625 ms and position 3 begins there. The plan puts the join at 3,500 ms.

```text
Position 2: end_ms (+125 ms).
Position 3: start_ms (+125 ms).
```

**3. If you have only the measured duration**, supply integer milliseconds instead of a probe. This run should exit 0 with `checks.chapters_match` set to `null`.

```sh
python3 -m chapter_cut_ledger \
  --chapters examples/chapters.csv --keep examples/keep.csv \
  --duration-ms 9000 --out review-length
```

All sample data is synthetic. Installed the wheel? Use `chapter-cut-ledger --help` for a small example you can type without the example files. The installed command replaces `python3 -m chapter_cut_ledger` in every example.

## Check your own edit

Prepare two UTF-8 CSV files in **source time**. Use the exact headers below. A UTF-8 BOM is accepted. Each data row must stay on one line.

| File | Format |
| --- | --- |
| [chapters.csv](examples/chapters.csv) | `start_ms,title`. Start at 0, then use nondecreasing times. Each row ends at the next start. The last extends through the final keep. The last row at a duplicate start wins. Identical titles at distinct surviving starts stay separate. |
| [keep.csv](examples/keep.csv) | `start_ms,end_ms`. List the parts you **kept**, in playback order. Each includes its start and excludes its end. At least one positive-length interval is required. Touching is fine. Overlaps and reordering are rejected. |

Quote a title containing a comma or double quote, and double each embedded quote. For instance, `0,"Demo, ""A"""` means the title `Demo, "A"` at zero. Spaces are significant. Blank titles, line breaks, ASCII controls and a trailing backslash are rejected. A final backslash can consume the next line in [FFmpeg's reader](PRIOR-ART.md). Internal backslashes, `=`, `;` and `#` are escaped on export.

To measure the delivered file with [ffprobe](https://ffmpeg.org/ffprobe.html), run this separately. Pick an unused report filename. The POSIX shell command refuses to overwrite an existing regular file.

```sh
(set -C && ffprobe -v error -show_format -show_chapters -of json export.mkv > probe.json)
```

For **AAC in M4A**, include the stream list. A chapter track can make the container last three seconds even when the audio stops at 2.75 seconds.

```sh
(set -C && ffprobe -v error -show_format -show_chapters -show_streams -of json export.m4a > probe.json)
```

With a complete list, an M4A brand, one AAC stream starting at zero, valid timing ticks and only optional data tracks, the ledger adds `checks.aac_reaches_final_chapter`. A false result means the stream ends at or before the planned final start. The CLI exits 1 and withholds FFmetadata even within tolerance. `duration.last_aac_ms` identifies the last millisecond interval the stream touches. One sample past the start counts. This checks timing only. If the field is absent, only the container length and chapter list were checked.

Save the JSON as UTF-8 or UTF-16 with a byte-order mark (BOM). The report hashes the original bytes before decoding. Run the check after the command succeeds.

```sh
python3 -m chapter_cut_ledger \
  --chapters chapters.csv --keep keep.csv \
  --probe probe.json --out review-export
```

### Time and tolerance

- Use each option once. Pass exactly one of `--duration-ms` and `--probe`. CSV and command-line times are unsigned ASCII integers in milliseconds, without spaces or separators. Measured duration must be positive.
- [Probe JSON](examples/matched.json) needs a decimal string in seconds at `format.duration` and a `chapters` array. An empty array means the export has no chapters. Each chapter needs integer ticks `0 <= start < end` and a positive rational `time_base`, such as `1/90000`. An absent `tags.title` counts as a discrepancy.
- Convert each tick time independently using the exact rational time base. Round each result and the total length once to the nearest millisecond, ties up. For example, 8.9995 s gives 9,000 ms. Display strings `start_time` and `end_time` are ignored. Integer times, time base components and rounded results are limited to 2⁶³ − 1.
- `--tolerance-ms` defaults to 0. It accepts an absolute total-length difference up to and including the specified amount. If the last chapter stays positive, only its expected end changes to the measured duration. A 125 ms tolerance still flags the sample's internal shift.

## Read the evidence

A boundary maps to the time retained **before** it. Data rows are numbered from 1, excluding the header. In the [sample](examples/) three source rows reach 3,500 ms.

| Row | Source evidence | Decision |
| --- | --- | --- |
| 3 · Ad break | All of [4000, 5200) was removed. | `dropped / fully_cut` |
| 4 · Early draft | Row 5 starts at the same instant. | `dropped / duplicate_start` |
| 5 · Demo | [6000, 7500) and [8000, 9000) survived. | `carried` into [3500, 6000) |

Only row 5 has playable material at this join. Rows 7 and 8 both project to the end at 9,000 ms with no winner. A row marked `kept` retained its original start.

In `ledger.json` (schema 1), follow `groups[].winner_id` back to `rows[].id`. Each row's `pieces` links to the corresponding `keeps` by `keep_id`. These intervals always show the unadjusted plan. `expected` lists the proposed chapters, and `observed` preserves the delivered ticks and normalized times.

`comparisons` checks **ordered positions** for exact title, start and end equality. `start_delta_ms` and `end_delta_ms` are observed minus expected whenever both positions exist (including title or position mismatches); they are `null` only for `missing` and `extra` positions. An insertion can shift every later position. No alignment is guessed. Without a probe, `observed` and `comparisons` are null.

### JSON output for scripts

Add `--json` to write `--out` as usual (`ledger.json`, plus `chapters.ffmeta` when length checks pass) and print **only** the ledger report JSON on stdout. The printed JSON parses to the same object as `ledger.json`. Exit codes keep their meaning: 0 when all requested checks pass, 1 when duration or chapters differ, 2 on argument, input or I/O errors (with nothing on stdout). `--json` may be given at most once.

The report records options, policy and SHA-256 hashes of the original input bytes. It includes chapter titles and omits input paths and wall-clock timestamps. Review titles before sharing. A raw ffprobe file may contain local filenames and unrelated tags.

## Exit codes and recovery

| Exit | What to do |
| --- | --- |
| 0 | Requested checks passed. Review `ledger.json` and the proposed `chapters.ffmeta`. |
| 1 | Read `duration` and `comparisons`. If only the chapter list differs, both files are available. If the length exceeds tolerance, would erase the last chapter or the AAC stream fails to reach it, only the ledger is written. Check the export, keep list and units before retrying. |
| 2 | Correct the reported input, arguments or path. The parent of `--out` must exist. Choose a fresh name for each run. Existing paths, including symlinks, are refused. |
| 130 | Interrupted with Ctrl-C. Check whether publication finished. If a result exists, inspect it or retry with a new name. |

The CLI stages both files together in the output parent. A forced stop can leave a hidden `.chapter-cut-ledger-*` folder. Ignore it and use only a completed output directory. The candidate is [FFmetadata](https://github.com/FFmpeg/FFmpeg/blob/master/doc/metadata.texi) with `TIMEBASE=1/1000` and exclusive ends. Review before importing.

## Scope and tests

One source, normal speed, hard cuts in chronological order and an export starting at zero. Convert removal lists to keeps first. EDL parsing, reordering, crossfades, inserted material, nested chapters and subtitle processing are outside scope. The source duration is unknown. Metadata alone cannot verify that the last keep fits the source, that cuts are frame-accurate or that the spoken content matches the labels.

Run `python3 -B -m unittest discover -v` from the source root. Two optional integration tests use ffprobe and FFmpeg when available. See [verification notes](VERIFICATION.md) for tested platforms and limits.

本分支中本项目有权授权的原创材料使用 [MITNC-1.0](LICENSE)。已发布的旧版、第三方组件和单独标注许可的快照，均保留各自的原许可。

- - Input files must be regular files (directories, FIFOs and devices are refused with exit 2; symlinks to regular files work). `chapters.csv` and `keep.csv` are limited to 16 MiB and 100,000 data rows each; probe JSON is limited to 32 MiB. Exceeding a limit exits 2 before `--out` is written.
