"""0.2.0 regressions: comparison deltas, --json output and input bounds."""

import contextlib
import errno
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from chapter_cut_ledger import cli
from chapter_cut_ledger.inputs import MAX_CSV_ROWS, read_chapters, read_keeps
from chapter_cut_ledger.ledger import compare


ROOT = Path(__file__).resolve().parents[1]


class V11Tests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.chapters = self.root / "chapters.csv"
        self.keep = self.root / "keep.csv"
        self.probe = self.root / "probe.json"
        self.out = self.root / "review"
        # Planned keeps: [0,500) -> out [0,500), [1000,2500) -> out [500,2000).
        # Expected: (0,500,Alpha), (500,1500,Beta), (1500,2000,Gamma).
        self.chapters.write_bytes(b"start_ms,title\n0,Alpha\n1000,Beta\n2000,Gamma\n")
        self.keep.write_bytes(b"start_ms,end_ms\n0,500\n1000,2500\n")

    def base_args(self, out=None):
        return ["--chapters", str(self.chapters), "--keep", str(self.keep),
                "--out", str(self.out if out is None else out)]

    def run_cli(self, *args):
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            try:
                code = cli.main(list(args))
            except SystemExit as exc:
                code = exc.code
        return code, stdout.getvalue(), stderr.getvalue()

    def write_probe(self, rows, duration="2.000"):
        data = {
            "format": {"duration": duration},
            "chapters": [
                dict(start=a, end=b, time_base="1/1000",
                     **({"tags": {"title": t}} if t is not None else {}))
                for a, b, t in rows
            ],
        }
        self.probe.write_text(json.dumps(data), encoding="utf-8")
        return ["--probe", str(self.probe)]

    def load_disk(self, out=None):
        dest = self.out if out is None else out
        return json.loads((dest / "ledger.json").read_bytes())

    # --- compare() delta fixes ---

    def test_title_only_mismatch_deltas_and_text(self):
        probe = self.write_probe([(0, 500, "Alpha"), (500, 1500, "Renamed"),
                                  (1500, 2000, "Gamma")])
        code, stdout, stderr = self.run_cli(*self.base_args(), *probe)
        self.assertEqual((code, stderr), (1, ""))
        item = self.load_disk()["comparisons"][1]
        self.assertEqual(item["status"], "mismatch")
        self.assertEqual(item["differences"], ["title"])
        self.assertEqual(item["start_delta_ms"], 0)
        self.assertEqual(item["end_delta_ms"], 0)
        self.assertIn("Position 2: title.", stdout)

    def test_time_and_title_mismatch_deltas_and_text(self):
        probe = self.write_probe([(0, 500, "Alpha"), (497, 1495, "Renamed"),
                                  (1500, 2000, "Gamma")])
        code, stdout, _ = self.run_cli(*self.base_args(), *probe)
        self.assertEqual(code, 1)
        item = self.load_disk()["comparisons"][1]
        self.assertEqual(item["status"], "mismatch")
        self.assertEqual(item["differences"], ["start_ms", "end_ms", "title"])
        self.assertEqual(item["start_delta_ms"], -3)
        self.assertEqual(item["end_delta_ms"], -5)
        self.assertIn("Position 2: start_ms (-3 ms), end_ms (-5 ms), title.", stdout)

    def test_missing_and_extra_deltas_remain_none(self):
        probe = self.write_probe([(0, 500, "Alpha"), (500, 1500, "Beta")])
        code, _, _ = self.run_cli(*self.base_args(), *probe)
        self.assertEqual(code, 1)
        last = self.load_disk()["comparisons"][-1]
        self.assertEqual(last["status"], "missing")
        self.assertEqual(last["differences"], [])
        self.assertIsNone(last["start_delta_ms"])
        self.assertIsNone(last["end_delta_ms"])

        extra_out = self.root / "extra"
        probe = self.write_probe([(0, 500, "Alpha"), (500, 1500, "Beta"),
                                  (1500, 2000, "Gamma"), (2000, 2100, "Bonus")])
        code, _, _ = self.run_cli(*self.base_args(extra_out), *probe)
        self.assertEqual(code, 1)
        last = self.load_disk(extra_out)["comparisons"][-1]
        self.assertEqual(last["status"], "extra")
        self.assertEqual(last["differences"], [])
        self.assertIsNone(last["start_delta_ms"])
        self.assertIsNone(last["end_delta_ms"])

    def test_compare_unit_status_and_differences_contract(self):
        expected = [dict(row_id=1, start_ms=0, end_ms=10, title="A"),
                    dict(row_id=2, start_ms=10, end_ms=20, title="B")]
        observed = [dict(start_ms=1, end_ms=10, title="A2"),
                    dict(start_ms=10, end_ms=20, title="B")]
        result = compare(expected, observed)
        self.assertEqual([c["status"] for c in result], ["mismatch", "match"])
        self.assertEqual(result[0]["differences"], ["start_ms", "title"])
        self.assertEqual((result[0]["start_delta_ms"], result[0]["end_delta_ms"]), (1, 0))
        self.assertEqual((result[1]["start_delta_ms"], result[1]["end_delta_ms"]), (0, 0))
        more = compare(expected, observed[:1])
        self.assertEqual(more[1]["status"], "missing")
        self.assertIsNone(more[1]["end_delta_ms"])

    # --- --json behavior ---

    def test_json_exit0_matches_disk_report(self):
        probe = self.write_probe([(0, 500, "Alpha"), (500, 1500, "Beta"),
                                  (1500, 2000, "Gamma")])
        code, stdout, stderr = self.run_cli(*self.base_args(), *probe, "--json")
        self.assertEqual((code, stderr), (0, ""))
        disk = self.load_disk()
        self.assertEqual(json.loads(stdout), disk)
        self.assertTrue(stdout.lstrip().startswith("{"))
        self.assertNotIn("Kept ", stdout)
        self.assertTrue((self.out / "chapters.ffmeta").is_file())

    def test_json_exit1_mismatch_matches_disk_and_keeps_ffmeta(self):
        probe = self.write_probe([(0, 500, "Alpha"), (520, 1520, "Beta"),
                                  (1520, 2020, "Gamma")], duration="2.000")
        # Positions 2 and 3 shift by 20 ms; total duration matches 2000 ms plan.
        code, stdout, stderr = self.run_cli(*self.base_args(), *probe, "--json")
        self.assertEqual((code, stderr), (1, ""))
        self.assertEqual(json.loads(stdout), self.load_disk())
        self.assertFalse(json.loads(stdout)["checks"]["chapters_match"])
        self.assertTrue((self.out / "chapters.ffmeta").is_file())

    def test_json_exit1_duration_failure_withholds_ffmeta(self):
        code, stdout, stderr = self.run_cli(
            *self.base_args(), "--duration-ms", "1900", "--json")
        self.assertEqual((code, stderr), (1, ""))
        disk = self.load_disk()
        self.assertEqual(json.loads(stdout), disk)
        self.assertFalse(disk["checks"]["duration_ok"])
        self.assertFalse((self.out / "chapters.ffmeta").exists())
        self.assertTrue((self.out / "ledger.json").is_file())

    def test_json_reused_out_exit2_stdout_empty(self):
        self.out.mkdir()
        sentinel = self.out / "keep.txt"
        sentinel.write_bytes(b"sentinel")
        code, stdout, stderr = self.run_cli(
            *self.base_args(), "--duration-ms", "2000", "--json")
        self.assertEqual(code, 2)
        self.assertEqual(stdout, "")
        self.assertIn("already exists", stderr)
        self.assertEqual(sentinel.read_bytes(), b"sentinel")
        self.assertFalse((self.out / "ledger.json").exists())

    def test_json_write_report_oserror_exit2_stdout_empty(self):
        with patch("chapter_cut_ledger.cli.write_report",
                   side_effect=OSError(errno.ENOSPC, "No space left on device")):
            code, stdout, stderr = self.run_cli(
                *self.base_args(), "--duration-ms", "2000", "--json")
        self.assertEqual(code, 2)
        self.assertEqual(stdout, "")
        self.assertIn("No space left on device", stderr)
        self.assertFalse(self.out.exists())

    def test_repeated_json_flag_rejected(self):
        code, stdout, stderr = self.run_cli(
            *self.base_args(), "--duration-ms", "2000", "--json", "--json")
        self.assertEqual(code, 2)
        self.assertEqual(stdout, "")
        self.assertIn("--json", stderr)
        self.assertIn("once", stderr)
        self.assertFalse(self.out.exists())

    def test_json_utf16_probe_and_hash_preserved(self):
        rows = [(0, 500, "Alpha"), (500, 1500, "Beta"), (1500, 2000, "Gamma")]
        self.write_probe(rows)
        raw_utf16 = ("\ufeff" + self.probe.read_text(encoding="utf-8")).encode("utf-16-le")
        self.probe.write_bytes(raw_utf16)
        code, stdout, _ = self.run_cli(
            *self.base_args(), "--probe", str(self.probe), "--json")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(stdout)["inputs_sha256"]["probe"],
                         hashlib.sha256(raw_utf16).hexdigest())
        self.assertNotEqual(raw_utf16, json.dumps({"format":{"duration":"2.000"}}).encode())

    # --- Human text stability and FFmetadata escaping ---

    def test_default_text_stdout_byte_identical(self):
        code, stdout, stderr = self.run_cli(*self.base_args(), "--duration-ms", "2000")
        self.assertEqual((code, stderr), (0, ""))
        expected = (
            "Kept 3, carried 0, dropped 0. Planned 2000 ms, measured 2000 ms, delta +0 ms.\n"
            "Coincident projection groups: 0.\n"
            "Duration only. Delivered chapters were not checked. Use --probe to check them.\n"
            f"Evidence: {self.out / 'ledger.json'}\n"
            f"Correction candidate: {self.out / 'chapters.ffmeta'}\n"
        )
        self.assertEqual(stdout.encode("utf-8"), expected.encode("utf-8"))

    def test_ffmetadata_escaping_safe_with_json(self):
        self.chapters.write_bytes('start_ms,title\n0,"A=B;#1 \\X ""q"""\n'.encode("utf-8"))
        self.keep.write_bytes(b"start_ms,end_ms\n0,500\n")
        code, stdout, _ = self.run_cli(
            *self.base_args(), "--duration-ms", "500", "--json")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(stdout), self.load_disk())
        self.assertEqual(
            (self.out / "chapters.ffmeta").read_bytes(),
            b";FFMETADATA1\n[CHAPTER]\nTIMEBASE=1/1000\nSTART=0\nEND=500\n"
            b"title=A\\=B\\;\\#1 \\\\X \"q\"\n",
        )

    # --- Byte limits, non-regular files, symlinks ---

    def test_chapters_size_limit_exceeded_exit2_sparse(self):
        size = cli.MAX_CSV_BYTES + 1
        with self.chapters.open("wb") as stream:
            stream.truncate(size)
        code, stdout, stderr = self.run_cli(
            *self.base_args(), "--duration-ms", "2000")
        self.assertEqual(code, 2)
        self.assertEqual(stdout, "")
        self.assertIn("16 MiB", stderr)
        self.assertIn("size limit", stderr)
        self.assertNotIn("usage:", stderr)
        self.assertFalse(self.out.exists())

    def test_keep_csv_size_boundary_with_patched_limit(self):
        original_keep = self.keep.read_bytes()
        self.assertLessEqual(len(original_keep), 64)
        with patch.object(cli, "MAX_CSV_BYTES", 64):
            code, _, _ = self.run_cli(*self.base_args(), "--duration-ms", "2000")
            self.assertEqual(code, 0)
            over = self.root / "over.csv"
            over.write_bytes(b"start_ms,end_ms\n" + b"0,1\n" * 20)
            self.assertGreater(len(over.read_bytes()), 64)
            code, stdout, stderr = self.run_cli(
                "--chapters", str(self.chapters), "--keep", str(over),
                "--duration-ms", "1", "--out", str(self.root / "r2"))
        self.assertEqual(code, 2)
        self.assertEqual(stdout, "")
        self.assertIn("size limit", stderr)

    def test_probe_size_limit_exceeded_exit2_sparse(self):
        size = cli.MAX_PROBE_BYTES + 1
        with self.probe.open("wb") as stream:
            stream.truncate(size)
        code, stdout, stderr = self.run_cli(
            *self.base_args(), "--probe", str(self.probe))
        self.assertEqual(code, 2)
        self.assertEqual(stdout, "")
        self.assertIn("32 MiB", stderr)
        self.assertFalse(self.out.exists())

    def test_probe_small_limit_patch_boundary(self):
        probe_args = self.write_probe([(0, 500, "Alpha")])
        with patch.object(cli, "MAX_PROBE_BYTES", 16):
            code, stdout, stderr = self.run_cli(*self.base_args(), *probe_args)
        self.assertEqual(code, 2)
        self.assertEqual(stdout, "")
        self.assertIn("size limit", stderr)
        self.assertFalse(self.out.exists())

    def test_directory_and_device_inputs_rejected(self):
        code, stdout, stderr = self.run_cli(
            "--chapters", str(self.root), "--keep", str(self.keep),
            "--duration-ms", "2000", "--out", str(self.out))
        self.assertEqual(code, 2)
        self.assertEqual(stdout, "")
        self.assertIn("file", stderr)
        self.assertFalse(self.out.exists())
        if os.path.exists("/dev/null") and os.name == "posix":
            code, _, stderr = self.run_cli(
                "--chapters", "/dev/null", "--keep", str(self.keep),
                "--duration-ms", "2000", "--out", str(self.out))
            self.assertEqual(code, 2)
            self.assertIn("regular file", stderr)

    @unittest.skipIf(os.name != "posix" or not hasattr(os, "mkfifo"),
                     "POSIX FIFO support required")
    def test_fifo_rejected_without_blocking(self):
        fifo = self.root / "input.fifo"
        os.mkfifo(fifo)
        command = [sys.executable, "-B", "-m", "chapter_cut_ledger",
                   "--chapters", str(fifo), "--keep", str(self.keep),
                   "--duration-ms", "2000", "--out", str(self.out), "--json"]
        result = subprocess.run(command, cwd=ROOT, capture_output=True,
                                text=True, timeout=10)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(result.stdout, "")
        self.assertIn("regular file", result.stderr)
        self.assertFalse(self.out.exists())

    def test_regular_symlink_inputs_accepted(self):
        link_ch = self.root / "link-chapters.csv"
        link_keep = self.root / "link-keep.csv"
        try:
            link_ch.symlink_to(self.chapters)
            link_keep.symlink_to(self.keep)
        except (OSError, NotImplementedError) as exc:
            self.skipTest(f"symlinks unavailable: {exc}")
        code, stdout, _ = self.run_cli(
            "--chapters", str(link_ch), "--keep", str(link_keep),
            "--duration-ms", "2000", "--out", str(self.out), "--json")
        self.assertEqual(code, 0)
        report = json.loads(stdout)
        self.assertEqual(report["inputs_sha256"]["chapters"],
                         hashlib.sha256(self.chapters.read_bytes()).hexdigest())

    # --- Row count limits ---

    def test_row_limit_default_excess_raises_fixed_message(self):
        text = "start_ms,title\n" + "0,x\n" * (MAX_CSV_ROWS + 1)
        with self.assertRaisesRegex(ValueError, "exceeds the .*row limit"):
            read_chapters(text)
        keeps_text = "start_ms,end_ms\n" + "".join(
            f"{i},{i + 1}\n" for i in range(MAX_CSV_ROWS + 1))
        with self.assertRaisesRegex(ValueError, "exceeds the .*row limit"):
            read_keeps(keeps_text)

    def test_row_limit_cli_exit2_and_boundary_allowed(self):
        self.chapters.write_text(
            "start_ms,title\n" + "0,x\n" * 4, encoding="utf-8")
        with patch("chapter_cut_ledger.inputs.MAX_CSV_ROWS", 3):
            code, _, _ = self.run_cli(
                *self.base_args(), "--duration-ms", "2000")
            self.assertEqual(code, 2)
            self.assertFalse(self.out.exists())
            self.chapters.write_text(
                "start_ms,title\n" + "0,x\n" * 3, encoding="utf-8")
            code, _, _ = self.run_cli(
                *self.base_args(), "--duration-ms", "2000")
            self.assertEqual(code, 0)
