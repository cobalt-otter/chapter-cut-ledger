# Verification · 0.1.1

Local check on 2026-12-12, macOS 27.2.1 arm64, CPython 3.9.6. All 39 tests passed with zero skips, including the two optional FFmpeg 9.1 checks. The inputs were synthetic. The local FFmpeg build had networking disabled.

Run `python3 -B -m unittest discover -v` in the source root. Without ffprobe the reader test skips. The Matroska test needs both FFmpeg and ffprobe with WAV, PCM, FFmetadata and Matroska support. It generates nine seconds of silence and checks four delivered chapters.

## Regression checks

The 0.1.0 baseline is Git commit `b165c18722397e15fd8a33fcab37c27c8c9e94f9`. Its original 22 tests passed. The following cases reproduce the problems before the changes.

| Case | 0.1.0 | 0.1.1 |
| --- | --- | --- |
| 36-column help | Longest line 58 columns | Fits 36 columns, includes a standalone CSV example |
| Repeated measurement or output flag | Last value silently won | Exit 2 naming the repeated option |
| Stray double quote in an unquoted title | Accepted and wrote a candidate | Exit 2 on the affected line |
| Unclosed quote on line 2 of four lines | Reported line 4 | Reports line 2 |
| Ctrl-C during output | Traceback | Exit 130, no partial files at the destination |
| Termination during a 20,000-row write | Observed an empty final ledger | No final files exposed. A hidden staging folder remained. |

The suite also checks 500 seeded timelines millisecond by millisecond, a 125 ms internal shift at constant length, exact half-up rounding, write failures, output collisions, original file preservation and ASCII terminals with Unicode paths.

## Same-input CLI comparison

One paired run on the same shared host used 20,000 chapters, 20,000 keeps and a matching 90 kHz probe. This is a single observation. Scheduling varied considerably, so wall time should not be used as a speed guarantee.

| CLI | Peak RSS | CPU time | Wall time | Ledger bytes |
| --- | ---: | ---: | ---: | ---: |
| 0.1.0 | 296.0 MiB | 2.272 s | 11.000 s | 24,666,146 |
| 0.1.1 | 95.9 MiB | 1.722 s | 5.695 s | 17,906,050 |

Both ledgers had identical parsed content. Large reports now use one line per table record. FFmetadata was byte-identical. The benchmark checked the input hashes and every expected interval. To repeat with a separate local copy of the baseline, run the following command from this source directory.

```sh
python3 -B benchmarks/compare.py /path/to/old/source . --runs 1 --sizes 20000 --modes probe
```

## Limits

Windows, Linux, Intel Macs, real recordings, playback devices and other containers were not tested. The full 0.1.1 suite was run only on CPython 3.9.6. A forced stop may require ignoring a hidden temporary folder. File staging cannot guarantee durability after power loss.

## 中文摘要

macOS 27.2.1 arm64、Python 3.9.6 下通过全部 39 项测试，含 FFmpeg 9.1 实际回读。两万章的单次同条件对照中，峰值内存由 296.0 降至 95.9 MiB。大报告的空白排版有变化，JSON 内容和章节文件一致。共享机器的耗时有波动。未实测 Windows、Linux、Intel Mac、真实素材或播放器。
