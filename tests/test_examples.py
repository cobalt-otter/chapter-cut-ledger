"""Black-box acceptance for the documented handoff, including emitted bytes."""

import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import wave

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
GOLDEN = r""";FFMETADATA1
[CHAPTER]
TIMEBASE=1/1000
START=0
END=500
title=Opening
[CHAPTER]
TIMEBASE=1/1000
START=500
END=3500
title=Setup
[CHAPTER]
TIMEBASE=1/1000
START=3500
END=6000
title=Demo, A\=B\; \#1 \\ 中文
[CHAPTER]
TIMEBASE=1/1000
START=6000
END=9000
title=Questions
"""


class HandoffTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)

    def review(self, name, exit_code, *args):
        destination = self.base / name
        result = subprocess.run(
            [sys.executable, "-B", "-m", "chapter_cut_ledger",
             "--chapters", "examples/chapters.csv", "--keep", "examples/keep.csv",
             "--out", destination, *args],
            cwd=ROOT, capture_output=True,
        )
        self.assertEqual(result.returncode, exit_code, result.stderr)
        return json.loads((destination / "ledger.json").read_bytes())

    def test_join_decisions_and_fingerprints(self):
        report = self.review("ok", 0, "--probe", "examples/matched.json")
        self.assertTrue(report["checks"]["chapters_match"])
        self.assertEqual(report["duration"]["delta_ms"], 0)
        self.assertEqual(report["groups"][2],
                         dict(projected_ms=3500, row_ids=[3, 4, 5], winner_id=5))
        self.assertEqual(report["groups"][-1],
                         dict(projected_ms=9000, row_ids=[7, 8], winner_id=None))
        self.assertEqual([row["reason"] or row["status"] for row in report["rows"]],
                         ["carried", "kept", "fully_cut", "duplicate_start", "carried",
                          "kept", "after_keeps", "after_keeps"])
        self.assertEqual([piece["keep_id"] for piece in report["rows"][4]["pieces"]], [2, 3])
        self.assertEqual((self.base / "ok/chapters.ffmeta").read_bytes(), GOLDEN.encode())
        for key, name in [("chapters", "chapters.csv"), ("keep", "keep.csv"),
                          ("probe", "matched.json")]:
            digest = hashlib.sha256((EXAMPLES / name).read_bytes()).hexdigest()
            self.assertEqual(report["inputs_sha256"][key], digest)

    def test_probe_with_utf16_bom_preserves_titles_and_original_hash(self):
        text = (EXAMPLES / "matched.json").read_text(encoding="utf-8")
        for encoding in ("utf-16-le", "utf-16-be"):
            with self.subTest(encoding=encoding):
                probe = self.base / "probe.json"
                raw = ("\ufeff" + text).encode(encoding)
                probe.write_bytes(raw)
                report = self.review(encoding, 0, "--probe", probe)
                self.assertTrue(report["checks"]["chapters_match"])
                self.assertEqual(report["inputs_sha256"]["probe"], hashlib.sha256(raw).hexdigest())
                self.assertEqual((self.base / encoding / "chapters.ffmeta").read_bytes(), GOLDEN.encode())

    def test_duration_agrees_but_boundary_moved(self):
        report = self.review("late", 1, "--probe", "examples/shifted.json", "--tolerance-ms", "125")
        self.assertTrue(report["checks"]["duration_ok"])
        self.assertFalse(report["checks"]["chapters_match"])
        changes = [(c["position"], c["differences"], c["start_delta_ms"], c["end_delta_ms"])
                   for c in report["comparisons"] if c["status"] != "match"]
        self.assertEqual(changes, [(2, ["end_ms"], 0, 125), (3, ["start_ms"], 125, 0)])
        self.assertEqual((self.base / "late/chapters.ffmeta").read_bytes(), GOLDEN.encode())

    def test_one_ms_changes_only_the_last_end_if_allowed(self):
        strict = self.review("strict", 1, "--duration-ms", "9001")
        self.assertIsNone(strict["checks"]["chapters_match"])
        self.assertFalse((self.base / "strict/chapters.ffmeta").exists())
        allowed = self.review("allowed", 0, "--duration-ms", "9001", "--tolerance-ms", "1")
        self.assertEqual(allowed["rows"], strict["rows"])
        self.assertEqual(allowed["expected"][-1]["end_ms"], 9001)
        self.assertEqual((self.base / "allowed/chapters.ffmeta").read_bytes(),
                         GOLDEN.replace("END=9000", "END=9001").encode())

    @unittest.skipUnless(shutil.which("ffprobe"), "optional FFmpeg reader is unavailable")
    def test_ffprobe_reads_the_emitted_chapters(self):
        self.review("meta", 0, "--duration-ms", "9000")
        data = subprocess.check_output([
            "ffprobe", "-v", "error", "-f", "ffmetadata", "-show_chapters", "-of", "json",
            str(self.base / "meta/chapters.ffmeta"),
        ])
        probe = json.loads(data)
        self.assertEqual(len(probe["chapters"]), 4)
        # The ffmetadata file contains no media. Supply a synthetic export length.
        probe["format"] = {"duration": "9.000000"}
        observed = self.base / "observed.json"
        observed.write_text(json.dumps(probe), encoding="utf-8")
        self.review("roundtrip", 0, "--probe", observed)

    @unittest.skipUnless(shutil.which("ffprobe") and shutil.which("ffmpeg"),
                         "optional FFmpeg and ffprobe tools are unavailable")
    def test_matroska_export_round_trip(self):
        self.review("meta", 0, "--duration-ms", "9000")
        audio = self.base / "silence.wav"
        export = self.base / "delivered.mka"
        with wave.open(str(audio), "wb") as stream:
            stream.setparams((1, 2, 8000, 72000, "NONE", "uncompressed"))
            stream.writeframes(bytes(72000 * 2))
        subprocess.run([
            "ffmpeg", "-nostdin", "-n", "-v", "error", "-i", str(audio),
            "-f", "ffmetadata", "-i", str(self.base / "meta/chapters.ffmeta"),
            "-map", "0:a", "-map_chapters", "1", "-c:a", "copy", "-f", "matroska", str(export),
        ], check=True)
        probe = self.base / "actual.json"
        probe.write_bytes(subprocess.check_output([
            "ffprobe", "-v", "error", "-show_format", "-show_chapters", "-of", "json", str(export),
        ]))
        report = self.review("from-mka", 0, "--probe", probe)
        self.assertTrue(report["checks"]["chapters_match"])
        self.assertEqual(report["duration"]["measured_ms"], 9000)
        self.assertEqual((self.base / "from-mka/chapters.ffmeta").read_bytes(), GOLDEN.encode())
