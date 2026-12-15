"""Check publication and interruption without needing a full disk or real media."""

import contextlib
import errno
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from chapter_cut_ledger import cli


class OutputTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.out = self.root / "review"
        self.args = ["--chapters", "examples/chapters.csv", "--keep", "examples/keep.csv",
                     "--duration-ms", "9000", "--out", str(self.out)]

    def during_output(self, action):
        # Observe the real CLI between the two writes without depending on OS scheduling.
        opened = []
        original = Path.open

        def intercept(path, *args, **kwargs):
            if path.name in ("ledger.json", "chapters.ffmeta"):
                opened.append(path.name)
                if len(opened) == 2:
                    action()
            return original(path, *args, **kwargs)

        with patch.object(Path, "open", intercept), contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(io.StringIO()) as error:
            try:
                code = cli.main(self.args)
            except SystemExit as exc:
                code = exc.code
            except KeyboardInterrupt:
                self.fail("KeyboardInterrupt escaped the CLI")
        self.assertCountEqual(opened, ["ledger.json", "chapters.ffmeta"])
        return code, error.getvalue()

    def test_outputs_hidden_until_complete(self):
        visible = []
        code, _ = self.during_output(lambda: visible.extend(self.out.glob("*")))
        self.assertEqual(visible, [])
        self.assertEqual(code, 0)
        self.assertCountEqual([f.name for f in self.out.iterdir()], ["ledger.json", "chapters.ffmeta"])
        self.assertTrue(json.loads((self.out / "ledger.json").read_bytes())["checks"]["ffmetadata_written"])

    def test_disk_full_keeps_no_partial_result(self):
        def disk_full():
            raise OSError(errno.ENOSPC, "No space left on device")

        code, error = self.during_output(disk_full)
        self.assertEqual(code, 2)
        self.assertIn("No space", error)
        self.assertEqual(list(self.root.iterdir()), [])

    def test_interrupt_is_clean_and_retryable(self):
        def interrupt():
            raise KeyboardInterrupt

        code, error = self.during_output(interrupt)
        self.assertEqual(code, 130)
        self.assertIn("interrupt", error.lower())
        self.assertEqual(list(self.root.iterdir()), [])
        self.assertEqual(self.during_output(lambda: None)[0], 0)

    def test_output_claimed_while_computing_is_preserved(self):
        def other_run():
            self.out.mkdir(exist_ok=True)
            (self.out / "existing").write_bytes(b"other run")

        code, _ = self.during_output(other_run)
        self.assertEqual(code, 2)
        self.assertEqual([p.name for p in self.out.iterdir()], ["existing"])
        self.assertEqual((self.out / "existing").read_bytes(), b"other run")
        self.assertEqual(list(self.root.iterdir()), [self.out])

    def test_large_reports_are_written_incrementally(self):
        chapters = self.root / "many.csv"
        chapters.write_text("start_ms,title\n" + "".join(
            f"{i},Track {i} 片段\n" for i in range(2049)), encoding="utf-8")
        keep = self.root / "keep.csv"
        keep.write_text("start_ms,end_ms\n0,2049\n", encoding="utf-8")
        original = Path.open
        writes = {"ledger.json": 0, "chapters.ffmeta": 0}

        @contextlib.contextmanager
        def count_writes(path, *args, **kwargs):
            with original(path, *args, **kwargs) as stream:
                write = stream.write

                def counted(text):
                    writes[path.name] += bool(text.strip())
                    return write(text)

                stream.write = counted
                yield stream

        def observe(path, *args, **kwargs):
            if path.name in writes:
                return count_writes(path, *args, **kwargs)
            return original(path, *args, **kwargs)

        with patch.object(Path, "open", observe), contextlib.redirect_stdout(io.StringIO()):
            code = cli.main(["--chapters", str(chapters), "--keep", str(keep),
                             "--duration-ms", "2049", "--out", str(self.out)])
        self.assertEqual(code, 0)
        ledger = json.loads((self.out / "ledger.json").read_bytes())
        self.assertEqual([r["start_ms"] for r in ledger["expected"]], list(range(2049)))
        meta = (self.out / "chapters.ffmeta").read_text(encoding="utf-8")
        self.assertEqual(meta.count("[CHAPTER]\n"), 2049)
        self.assertTrue(meta.endswith("title=Track 2048 片段\n"))
        for filename, count in writes.items():
            self.assertGreater(count, 1, filename)
