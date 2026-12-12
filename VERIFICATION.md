# Verification · 0.1.0

Local acceptance on 2026-12-12 used synthetic files only. The CLI has no network or media dependency. The optional integration tests call separate FFmpeg utilities on temporary files.

| Environment | Result |
| --- | --- |
| macOS 27.2.1 arm64, CPython 3.9.6 | 22 passed, 0 skipped |
| Same host, CPython 3.10.22 | 22 passed, 0 skipped |
| Same host, CPython 3.15.2 | 22 passed, 0 skipped |
| Isolated wheel installation on CPython 3.15.2 | Console script and module produced byte-identical evidence and FFmetadata for the same synthetic export. |
| FFmpeg and ffprobe 9.1, local build with networking disabled | Direct FFmetadata readback and Matroska audio round trip passed. |

## Repeat the checks

From the repository root run `python3 -B -m unittest discover -v`. No installation is needed. The reader test skips without ffprobe. The Matroska test needs both executables with support for WAV, PCM, FFmetadata and Matroska.

- The projection test checks 500 seeded edits by independently assigning each retained millisecond to its original chapter. It checks output spans, membership, projection and ties.
- The [example tests](tests/test_examples.py) check the output bytes against a fixed answer, including the escaped multilingual title. A 125 ms change inside a nine-second export affects two positions even when total length tolerance is 125 ms.
- The duration checks include a 1 ms failure at zero tolerance, an accepted 1 ms adjustment and a final chapter that would disappear despite being within tolerance.
- The Matroska test generates nine seconds of mono 8 kHz PCM silence. FFmpeg copies it into a fresh container with the proposed chapters. The CLI reads the resulting ffprobe JSON and recovers the same four chapters and 9,000 ms length.
- The tests also cover malformed CSV and JSON, empty chapter arrays, exact rounding, repeatability, output collisions and symlinks where available.

For the installed entry point, build from a local checkout with a Python environment that already has pip and setuptools 77.0.3 or newer. Use an isolated environment and an unused wheel directory.

```sh
python3 -m pip wheel --no-index --no-deps --no-build-isolation --wheel-dir dist .
python3 -m pip install --no-index --no-deps dist/chapter_cut_ledger-0.1.0-py3-none-any.whl
chapter-cut-ledger --version
chapter-cut-ledger --chapters examples/chapters.csv --keep examples/keep.csv --probe examples/matched.json --out review-installed
```

The local wheel was built with setuptools 84.2.1. A separate acceptance run through the installed command passed 100 generated cases with read-only UTF-8 inputs, repeated starts, Unicode paths, times above 2⁵³ ms and half-millisecond ticks. This additional run is outside the 22-test suite.

## Untested

Windows, Linux, Intel Macs, other Python and FFmpeg versions, other containers, actual recordings, GUI editors and playback devices were not tested. The tests check metadata and arithmetic only. No claim of sample- or frame-accurate cutting is made.

## 实测范围

在 macOS 27.2.1 的 Apple 芯片机器上，三个 Python 版本各通过 22 项测试，无跳过。FFmpeg 9.1 封装合成音频后，ffprobe 读回的四章和 9,000 毫秒总长均吻合。另在独立环境通过已安装命令核对 100 组生成数据。未实测 Windows、Linux、Intel Mac、其他版本、其他容器、真实录音录像或播放器。
