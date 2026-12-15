"""Input diagnostics through the real command, plus exact conversion boundaries."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from chapter_cut_ledger.inputs import MAX_TIME, read_chapters, read_keeps, read_probe


class ValidationTests(unittest.TestCase):
    def test_invalid_inputs_stop_before_creating_output(self):
        with tempfile.TemporaryDirectory() as root:
            base = Path(root)
            inputs = {
                "chapters": ("chapters.csv", "start_ms,title\n0,Intro\n"),
                "keep": ("keep.csv", "start_ms,end_ms\n0,1000\n"),
                "probe": ("probe.json", '{"format":{"duration":"1"},"chapters":[]}'),
            }
            for i, (name, invalid, hints) in enumerate([
                ("chapters", 'start_ms,title\n0,Intro"\n', ("line 2", "quote")),
                ("chapters", 'start_ms,title\n0,"Intro\n1,Part\n2,End', ("line 2", "quote")),
                ("keep", "start_ms,title\n0,Intro\n", ("line 1", "start_ms,end_ms")),
                ("probe", ";FFMETADATA1\n[CHAPTER]\n", ("line 1", "ffprobe", "-of json")),
                ("probe", '{"chapters":[]}', ("format", "-show_format")),
            ]):
                with self.subTest(name=name, invalid=invalid):
                    out = base / f"review-{i}"
                    command = [sys.executable, "-B", "-m", "chapter_cut_ledger", "--out", out]
                    originals = {}
                    for key, (file, valid) in inputs.items():
                        path = base / file
                        originals[path] = (invalid if key == name else valid).encode()
                        path.write_bytes(originals[path])
                        command.extend(["--" + key, path])
                    result = subprocess.run(command, capture_output=True, text=True)
                    self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
                    self.assertNotIn("Traceback", result.stderr)
                    for hint in (inputs[name][0], *hints):
                        self.assertIn(hint, result.stderr)
                    self.assertFalse(out.exists())
                    for path, content in originals.items():
                        self.assertEqual(path.read_bytes(), content)

    def test_csv_quotes_preserve_title_and_spaces(self):
        text = '"start_ms","title"\r\n"0"," ""开头"", one "\r\n1,""""\r\n2,It’s fine'
        self.assertEqual(read_chapters(text), [(0, ' "开头", one '), (1, '"'), (2, "It’s fine")])
        self.assertEqual(read_keeps('start_ms,end_ms\r"0","1"\r')[0]["end_ms"], 1)
        for title in ('Pre"View', 'Intro"', ' "Intro"', 'Intro""', '"Intro"tail'):
            with self.subTest(title=title), self.assertRaisesRegex(ValueError, "line 2.*quote"):
                read_chapters("start_ms,title\n0," + title)

    def test_csv_problem_points_to_starting_line(self):
        with self.assertRaisesRegex(ValueError, "chapters line 2.*quote"):
            read_chapters("start_ms,title\n0,Intro, part 1\n")
        with self.assertRaisesRegex(ValueError, "keep line 3"):
            read_keeps('start_ms,end_ms\r\n0,2\r\n3,"4\r\n5,6\r\n')

    def test_malformed_probe_identifies_field_and_chapter(self):
        good = dict(start=0, end=1, time_base="1/1000")
        for change, field in [
            (dict(tags={"title": "\ud800"}), "tags.title"),
            (dict(time_base=f"1/{MAX_TIME + 1}"), "time_base"),
            (dict(time_base="1/1", end=MAX_TIME), "end"),
        ]:
            with self.subTest(change=change), self.assertRaisesRegex(
                    ValueError, f"probe chapter 2.*{field}"):
                read_probe(json.dumps(dict(format={"duration": "1"},
                                           chapters=[good, {**good, **change}])))

    def test_rounding_at_limits_uses_ticks_not_display_times(self):
        chapter = dict(start=MAX_TIME // 2000, end=MAX_TIME // 2000 + 1,
                       start_time="0.000500", end_time="0.000500",
                       time_base=f"1/{MAX_TIME}")
        probe = dict(format={"duration": "9223372036854775.80749999999"}, chapters=[
            chapter, dict(start=MAX_TIME - 1, end=MAX_TIME, time_base="1/1000"),
            dict(start=MAX_TIME - 2, end=MAX_TIME, time_base="1/2000"),
        ])
        ms, _, items = read_probe(json.dumps(probe))
        self.assertEqual(ms, MAX_TIME)
        self.assertEqual([(c["start_ms"], c["end_ms"]) for c in items],
                         [(0, 1), (MAX_TIME - 1, MAX_TIME), (2**62 - 1, 2**62)])
        probe["format"]["duration"] = "9223372036854775.8075"
        with self.assertRaisesRegex(ValueError, "duration.*exceeds"):
            read_probe(json.dumps(probe))
