"""Synthetic fixtures only. Use small integer timelines as an independent oracle."""

import json
import random
import unittest
from bisect import bisect_right

from chapter_cut_ledger.inputs import read_chapters, read_keeps, read_probe, unsigned
from chapter_cut_ledger.ledger import project


class ProjectionTests(unittest.TestCase):
    def test_random_edits_against_each_millisecond(self):
        randomizer = random.Random(29)
        for _ in range(500):
            starts = sorted([0] + [randomizer.randrange(25) for _ in range(10)])
            intervals = []
            pos = 0
            while pos < 16:
                pos += randomizer.randrange(5)
                intervals.append((pos, pos + randomizer.randrange(1, 5)))
                pos = intervals[-1][1]
            keep = read_keeps("start_ms,end_ms\n" + "".join(f"{a},{b}\n" for a, b in intervals))
            rows, groups, expected = project([(s, "same title") for s in starts], keep)
            retained = [t for a, b in intervals for t in range(a, b)]
            owners = [bisect_right(starts, t) for t in retained]
            self.assertEqual(owners, [c["row_id"] for c in expected
                                      for _ in range(c["start_ms"], c["end_ms"])])
            self.assertEqual(len(set(owners)), len(expected))
            for row in rows:
                self.assertEqual(sum(t < row["start_ms"] for t in retained), row["projected_ms"])
                actual = [(t, o) for piece in row["pieces"] for t, o in zip(
                    range(piece["start_ms"], piece["end_ms"]),
                    range(piece["output_start_ms"], piece["output_end_ms"]))]
                self.assertEqual([(t, o) for o, t in enumerate(retained)
                                  if owners[o] == row["id"]], actual)
            for group in groups:
                winners = set(group["row_ids"]) & set(owners)
                self.assertEqual(winners, {group["winner_id"]} if winners else set())
                if not winners:
                    self.assertIsNone(group["winner_id"])


class InputTests(unittest.TestCase):
    def test_unsigned(self):
        for text in ("", " ", "-1", "12.0", "1e1", "+1", "1 ", "２", "1_2", "9" * 9999):
            with self.subTest(text=text[:15]), self.assertRaises(ValueError):
                unsigned(text, "ms")
        self.assertEqual(unsigned("00010", "ms"), 10)

    def test_bad_chapters(self):
        for body in ("", "1,first", "0,a\n3,b\n2,c", "0, ", "0,a\t", '0,"a\nb"',
                     "0,a,b", "0,z\\", "0,a\x00b", '0,"bad', "0,x\n\n"):
            with self.subTest(body=body), self.assertRaises(ValueError):
                read_chapters("start_ms,title\n" + body)

    def test_bad_keeps(self):
        for body in ("", "0,0", "3,1", "0,2\n1,3", "3,4\n0,1", "-1,2", "0,1.0", "0,1,2"):
            with self.subTest(body=body), self.assertRaises(ValueError):
                read_keeps("start_ms,end_ms\n" + body)

    def test_rounding(self):
        probe = {"chapters": [{"time_base": "3/6000", "start": 1, "end": 3},
                              {"time_base": "1/90000", "start": 44, "end": 45}],
                 "format": {"duration": "1.99950000"}}
        ms, raw, items = read_probe(json.dumps(probe))
        self.assertEqual((ms, raw), (2000, "1.99950000"))
        self.assertEqual([(v["start_ms"], v["end_ms"]) for v in items], [(1, 2), (0, 1)])
        probe["format"]["duration"] = "1.999499999999999999999"
        self.assertEqual(read_probe(json.dumps(probe))[0], 1999)

    def test_bad_probe(self):
        for text in ("[]", "{}", "{", '{"format":{"duration":"1"}}',
                     '{"format":{"duration":"1"},"chapters":[],"chapters":[]}',
                     '{"format":{"duration":"1"},"chapters":[],"other":NaN}'):
            with self.subTest(text=text), self.assertRaises(ValueError):
                read_probe(text)
        for duration in ("0", "0.00049", 1, "1e0", "NaN", "-1", "1 ", ".5", True, None):
            with self.subTest(duration=duration), self.assertRaises(ValueError):
                read_probe(json.dumps({"chapters": [], "format": {"duration": duration}}))

    def test_bad_observed(self):
        for changes in (dict(start=True), dict(start=-1), dict(end="2"), dict(end=0),
                        dict(end=2.0), dict(time_base="1/0"), dict(time_base="0/2"),
                        dict(time_base="-1/2"), dict(tags=[]), dict(tags={"title": None}),
                        dict(tags={"title": "\ud800"}), dict(end=2**63)):
            chapter = {"start": 0, "end": 1, "time_base": "1/1000", **changes}
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                read_probe(json.dumps({"chapters": [chapter], "format": {"duration": "1"}}))
