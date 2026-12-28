import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


class CliTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root / "chapters.csv"
        self.keep = self.root / "keep.csv"
        self.out = self.root / "results"
        self.probe = self.root / "probe.json"
        self.source.write_bytes(
            b"\xef\xbb\xbfstart_ms,title\r\n0,A\r\n1,B\r\n6,C\r\n7,D\r\n7,E\r\n12,E\r\n14,F\r\n")
        self.keep.write_bytes(b"start_ms,end_ms\n3,6\n9,11\n11,14\n")

    def invoke(self, code, *arguments):
        command = [sys.executable, "-B", "-m", "chapter_cut_ledger",
                   "--chapters", str(self.source), "--keep", str(self.keep),
                   "--out", str(self.out), *arguments]
        result = subprocess.run(command, capture_output=True, text=True)
        self.stdout = result.stdout
        self.assertNotIn("Traceback", result.stderr)
        self.assertEqual(code, result.returncode, result.stderr + result.stdout)
        if code == 2:
            self.assertTrue(result.stderr)
            return
        return json.loads((self.out / "ledger.json").read_text(encoding="utf-8"))

    def test_boundary_evidence_and_repeatability(self):
        original = self.source.read_bytes()
        report = self.invoke(0, "--duration-ms", "8")
        self.assertIn("Delivered chapters were not checked", self.stdout)
        self.assertIn("3 ms: rows 3, 4, 5, winner 5", self.stdout)
        self.assertEqual(self.source.read_bytes(), original)
        self.assertEqual(report["inputs_sha256"]["chapters"], hashlib.sha256(original).hexdigest())
        self.assertEqual([r["reason"] or r["status"] for r in report["rows"]],
                         ["fully_cut", "carried", "fully_cut", "duplicate_start",
                          "carried", "kept", "after_keeps"])
        self.assertEqual([(g["projected_ms"], g["row_ids"], g["winner_id"]) for g in report["groups"]],
                         [(0, [1, 2], 2), (3, [3, 4, 5], 5), (6, [6], 6), (8, [7], None)])
        self.assertEqual(report["rows"][4]["first_retained_ms"], 9)
        self.assertEqual([p["keep_id"] for p in report["rows"][4]["pieces"]], [2, 3])
        self.assertIsNone(report["checks"]["chapters_match"])
        first = self.out
        self.out = self.root / "again"
        self.invoke(0, "--duration-ms", "8")
        for name in ("ledger.json", "chapters.ffmeta"):
            self.assertEqual((first / name).read_bytes(), (self.out / name).read_bytes())

    def test_utf8_escaping(self):
        self.source.write_bytes('start_ms,title\n0," 汉,=;#\\X""! "\n'.encode())
        self.invoke(0, "--duration-ms", "8")
        self.assertEqual((self.out / "chapters.ffmeta").read_bytes(),
                         (';FFMETADATA1\n[CHAPTER]\nTIMEBASE=1/1000\nSTART=0\nEND=8\n'
                          'title= 汉,\\=\\;\\#\\\\X"! \n').encode())

    def test_duration_guards(self):
        for measured, tolerance, within, positive in [(9, 0, False, True), (6, 2, True, False)]:
            self.out = self.root / str(measured)
            report = self.invoke(1, "--duration-ms", str(measured), "--tolerance-ms", str(tolerance))
            self.assertEqual(report["duration"]["within_tolerance"], within)
            self.assertEqual(report["duration"]["positive_final_chapter"], positive)
            self.assertEqual(report["expected"][-1]["end_ms"], 8)
            self.assertFalse((self.out / "chapters.ffmeta").exists())

    def observed(self, chapters):
        data = {"format": {"duration": "0.0085"}, "chapters": [
            dict(start=a, end=b, time_base="1/1000", tags={"title": t} if t else {})
            for a, b, t in chapters]}
        self.probe.write_bytes(json.dumps(data).encode())
        return ("--probe", str(self.probe), "--tolerance-ms", "1")

    def test_safe_adjustment_and_exact_match(self):
        report = self.invoke(0, *self.observed([(0, 3, "B"), (3, 6, "E"), (6, 9, "E")]))
        self.assertTrue(report["checks"]["chapters_match"])
        self.assertEqual(report["expected"][-1]["end_ms"], 9)
        self.assertEqual(report["rows"][5]["output_end_ms"], 8)
        self.assertIn(b"END=9\n", (self.out / "chapters.ffmeta").read_bytes())

    def m4a(self):
        self.observed([(0, 3, "B"), (3, 6, "E"), (6, 8, "E")])
        data = json.loads(self.probe.read_bytes())
        data["format"] = dict(duration="0.008", nb_streams=2, tags=dict(major_brand="M4A "))
        data["streams"] = [
            dict(codec_type="audio", codec_name="aac", time_base="1/48000",
                 start_pts=0, duration_ts=288),
            dict(codec_type="data", time_base="1/1000", start_pts=0, duration_ts=8),
        ]
        return data

    def test_m4a_chapter_track_can_outlast_audio(self):
        data = self.m4a()
        # The final chapter starts at 6 ms. One extra sample actually reaches it.
        for ticks in (287, 288, 289):
            with self.subTest(ticks=ticks):
                self.out = self.root / str(ticks)
                data["streams"][0]["duration_ts"] = ticks
                self.probe.write_bytes(json.dumps(data).encode())
                reaches = ticks > 288
                report = self.invoke(0 if reaches else 1, "--probe", str(self.probe),
                                     "--tolerance-ms", "20")
                self.assertEqual(report["duration"]["measured_ms"], 8)
                self.assertTrue(report["checks"]["chapters_match"])
                self.assertEqual(report["checks"]["duration_ok"], reaches)
                self.assertEqual(report["checks"]["aac_reaches_final_chapter"], reaches)
                self.assertEqual((self.out / "chapters.ffmeta").exists(), reaches)
                if not reaches:
                    self.assertIn("AAC stream ends at or before", self.stdout)

    def test_ambiguous_streams_keep_container_only_check(self):
        for index, change in enumerate([
            {"start_pts": 1}, {"time_base": "1/0"}, {"duration_ts": True},
            {"codec_name": "alac"}, {"duration_ts": None}, {"time_base": "unknown"},
            "video", "audio", "filtered", "other brand",
        ]):
            with self.subTest(change=change):
                data = self.m4a()
                if isinstance(change, dict):
                    data["streams"][0].update(change)
                elif change == "filtered":
                    data["streams"].pop()
                elif change == "other brand":
                    data["format"]["tags"]["major_brand"] = "isom"
                else:
                    data["streams"][1]["codec_type"] = change
                self.out = self.root / str(index)
                self.probe.write_bytes(json.dumps(data).encode())
                report = self.invoke(0, "--probe", str(self.probe))
                self.assertNotIn("aac_reaches_final_chapter", report["checks"])

    def test_tolerance_does_not_hide_chapter_offsets(self):
        report = self.invoke(1, *self.observed([(0, 2, "B"), (2, 6, None)]))
        self.assertTrue((self.out / "chapters.ffmeta").exists())
        self.assertIn("Position 1: end_ms (-1 ms)", self.stdout)
        self.assertIn("Position 2: start_ms (-1 ms), title", self.stdout)
        self.assertIn("Position 3: missing", self.stdout)
        first, second, last = report["comparisons"]
        self.assertEqual(first["end_delta_ms"], -1)
        self.assertEqual(second["differences"], ["start_ms", "title"])
        self.assertEqual(second["start_delta_ms"], -1)
        self.assertEqual(second["end_delta_ms"], 0)
        self.assertIsNone(last["start_delta_ms"])
        self.assertIsNone(last["end_delta_ms"])
        self.assertEqual(last["status"], "missing")

    def test_extra_chapter(self):
        report = self.invoke(1, *self.observed([(0, 3, "B"), (3, 6, "E"), (6, 8, "E"), (8, 9, "F")]))
        self.assertEqual(report["comparisons"][-1]["status"], "extra")

    def test_empty_chapters_is_evidence(self):
        report = self.invoke(1, *self.observed([]))
        self.assertEqual([c["status"] for c in report["comparisons"]], ["missing"] * 3)

    def test_no_output_on_invalid_input(self):
        for args in [(), ("--duration-ms", "0"), ("--duration-ms", "1", "--probe", "x"),
                     ("--duration-ms", "1", "--tolerance-ms", "-1"), ("--probe", "missing")]:
            self.invoke(2, *args)
            self.assertFalse(self.out.exists())
        self.source.write_bytes(b"start_ms,title\n0,\xff")
        self.invoke(2, "--duration-ms", "8")
        self.assertFalse(self.out.exists())

    def test_existing_output_and_input_preserved(self):
        self.out.mkdir()
        sentinel = self.out / "ledger.json"
        sentinel.write_bytes(b"prior")
        self.invoke(2, "--duration-ms", "8")
        self.assertEqual(sentinel.read_bytes(), b"prior")
        self.out = self.source
        original = self.source.read_bytes()
        self.invoke(2, "--duration-ms", "8")
        self.assertEqual(self.source.read_bytes(), original)

    def test_dangling_symlink(self):
        target = self.root / "target"
        try:
            self.out.symlink_to(target, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks unavailable")
        self.invoke(2, "--duration-ms", "8")
        self.assertTrue(self.out.is_symlink())
        self.assertFalse(target.exists())
