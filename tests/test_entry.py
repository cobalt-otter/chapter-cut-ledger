"""Exercise the real module from a folder without repository examples."""

import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
CHAPTERS = "start_ms,title\n0,Intro\n2000,Demo\n"
KEEPS = "start_ms,end_ms\n500,1500\n2000,4000\n"
INPUTS = ("--chapters", "chapters.csv", "--keep", "keep.csv")
DURATION = ("--duration-ms", "3000")


class EntryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cwd = Path(tmp.name)

    def prepare(self):
        (self.cwd / "chapters.csv").write_bytes(CHAPTERS.encode())
        (self.cwd / "keep.csv").write_bytes(KEEPS.encode())
        (self.cwd / "probe.json").write_bytes(b'{"format":{"duration":"3"},"chapters":[]}')

    def invoke(self, code, *args, columns=80, encoding="utf-8"):
        env = dict(os.environ, PYTHONPATH=str(ROOT), COLUMNS=str(columns),
                   PYTHONIOENCODING=encoding, PYTHON_COLORS="0", NO_COLOR="1")
        result = subprocess.run([sys.executable, "-B", "-m", "chapter_cut_ledger", *args],
                                env=env, cwd=self.cwd, capture_output=True, encoding=encoding)
        self.assertNotIn("Traceback", result.stderr)
        self.assertEqual(result.returncode, code, result.stderr + result.stdout)
        if code == 2:
            self.assertEqual(result.stdout, "")
            return result.stderr
        self.assertEqual(result.stderr, "")
        return result.stdout

    def test_empty_invocation_points_to_help(self):
        message = self.invoke(2)
        for flag in ("--duration-ms", "--probe", "--help"):
            self.assertIn(flag, message)
        self.assertFalse(list(self.cwd.iterdir()))

    def test_narrow_help_and_standalone_example(self):
        for columns in (36, 48, 80):
            help_text = self.invoke(0, "--help", columns=columns)
            self.assertLessEqual(max(map(len, help_text.splitlines())), columns)
        self.assertFalse(list(self.cwd.iterdir()))
        lines = [line.strip() for line in help_text.splitlines()]
        for fixture in (CHAPTERS, KEEPS):
            self.assertIn(fixture, "\n".join(lines))
        args = (*INPUTS, *DURATION, "--out", "review")
        command = "python3 -m chapter_cut_ledger " + " ".join(args)
        self.assertIn(command, " ".join(help_text.replace("\\\n", " ").split()))
        self.prepare()
        self.assertIn("--probe", self.invoke(0, *args))
        self.assertIn(b"START=1000\nEND=3000", (self.cwd / "review/chapters.ffmeta").read_bytes())

    def test_repeated_options_cannot_silently_replace_values(self):
        self.prepare()
        for flag, value in (("--chapters", "chapters.csv"), ("--keep", "keep.csv"),
                            ("--probe", "probe.json"), ("--duration-ms", "3001"),
                            ("--out", "other"), ("--tolerance-ms", "1")):
            with self.subTest(flag=flag):
                measure = ("--probe", "probe.json") if flag == "--probe" else DURATION
                error = self.invoke(2, *INPUTS, *measure, "--out", "review",
                                    "--tolerance-ms", "0", f"{flag}={value}")
                self.assertIn(flag, error)
                self.assertIn("once", error)
        self.assertFalse((self.cwd / "review").exists())
        self.assertFalse((self.cwd / "other").exists())

    def test_read_errors_identify_the_option_and_file(self):
        self.prepare()
        (self.cwd / "invalid.json").write_bytes(b"\xff")
        for path, clue in (("missing.json", "path"), (".", "file"), ("invalid.json", "UTF-8")):
            with self.subTest(path=path):
                error = self.invoke(2, *INPUTS, "--probe", path, "--out", "review")
                self.assertNotIn("usage:", error)
                for word in ("--probe", path, clue):
                    self.assertIn(word, error)
        self.assertFalse((self.cwd / "review").exists())

    def test_truncated_utf16_probe_is_rejected(self):
        self.prepare()
        (self.cwd / "probe.json").write_bytes(b"\xff\xfe{")
        error = self.invoke(2, *INPUTS, "--probe", "probe.json", "--out", "review")
        self.assertIn("invalid UTF-16", error)
        self.assertFalse((self.cwd / "review").exists())

    def test_output_guidance_precedes_input_processing(self):
        self.prepare()
        destination = self.cwd / "review"
        self.invoke(0, *INPUTS, *DURATION, "--out", "review")
        before = (destination / "ledger.json").read_bytes()
        (self.cwd / "keep.csv").write_bytes(b"invalid")
        error = self.invoke(2, *INPUTS, *DURATION, "--out", "review")
        for word in ("--out", "review", "already exists", "new directory"):
            self.assertIn(word, error)
        self.assertEqual((destination / "ledger.json").read_bytes(), before)
        for path in ("missing/review", "chapters.csv/review"):
            error = self.invoke(2, *INPUTS, *DURATION, "--out", path)
            self.assertIn("--out", error)
            self.assertIn("parent", error)
        self.assertFalse((self.cwd / "missing").exists())

    def test_discrepancies_point_to_the_next_check(self):
        self.prepare()
        unsafe = self.invoke(1, *INPUTS, "--duration-ms", "2998", "--tolerance-ms", "1",
                             "--out", "short")
        self.assertIn("--keep", unsafe)
        self.assertIn("1 ms", unsafe)
        missing = self.invoke(1, *INPUTS, "--probe", "probe.json", "--out", "missing")
        self.assertIn("comparisons", missing)

    def test_unicode_destination_on_ascii_console(self):
        self.prepare()
        output = self.invoke(0, *INPUTS, "--duration-ms=3000", "--out=审阅", encoding="ascii")
        self.assertIn("ledger.json", output)
        self.assertTrue((self.cwd / "审阅/chapters.ffmeta").exists())
