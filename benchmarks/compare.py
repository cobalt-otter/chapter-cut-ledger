"""Benchmark the real CLI offline on macOS or Linux.

Pass one or more source directories, oldest first. Runs alternate order.
Time includes process startup, input parsing and output writes. Fixture
generation, output checks and hashing happen outside the measured process.
"""
import argparse
import hashlib
import json
import os
import platform
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(262144), b""):
            h.update(chunk)
    return h.hexdigest()


def fixture(base, n, mode):
    # Alternating kept/carried, exactly 1 s retained per 1.2 s source chapter.
    ch, keep, probe = (base / name for name in ("chapters.csv", "keep.csv", "probe.json"))
    with ch.open("w", encoding="utf-8") as a, keep.open("w", encoding="utf-8") as b, \
            probe.open("w", encoding="utf-8") as p:
        a.write("start_ms,title\n")
        b.write("start_ms,end_ms\n")
        p.write('{"format":{"duration":"%d.000000"},"chapters":[' % n)
        for i in range(n):
            src, title = 1200*i, f"章节 #{i+1}"
            left = src + 100*(i%2)
            a.write(f"{src},{title}\n")
            b.write(f"{left},{left+1000}\n")
            if i:
                p.write(",")
            json.dump(dict(time_base="1/90000", start=i*90000, end=(i+1)*90000,
                           tags=dict(title=title)), p, ensure_ascii=False)
        p.write("]}\n")
    inputs = {"chapters": ch, "keep": keep}
    extra = ["--duration-ms", str(n*1000)]
    if mode == "probe":
        inputs["probe"], extra = probe, ["--probe", str(probe)]
    for f in inputs.values():
        f.chmod(0o444)
    return inputs, ["--chapters", str(ch), "--keep", str(keep)] + extra


def invoke(root, args, dest):
    env = dict(LANG="en_US.UTF-8", PYTHONUTF8="1", PYTHONHASHSEED="0", PYTHONNOUSERSITE="1")
    cmd = [sys.executable, "-B", "-m", "chapter_cut_ledger", *args, "--out", str(dest)]
    with tempfile.TemporaryFile(dir=dest.parent) as log:
        start = time.perf_counter()
        with subprocess.Popen(cmd, cwd=root, env=env, stdin=subprocess.DEVNULL,
                              stdout=log, stderr=subprocess.STDOUT) as child:
            # Measure one child, independent of previous runs or the verifier's RSS.
            _, status, stats = os.wait4(child.pid, 0)
            elapsed = time.perf_counter() - start
            child.returncode = os.waitstatus_to_exitcode(status)
        if child.returncode:
            log.seek(0)
            raise RuntimeError(log.read().decode(errors="replace"))
    rss = stats.ru_maxrss / (1048576 if sys.platform == "darwin" else 1024)
    return round(elapsed, 6), round(stats.ru_utime + stats.ru_stime, 6), round(rss, 3)


def check(dest, n, mode, hashes):
    data = json.loads((dest / "ledger.json").read_bytes())
    assert data["inputs_sha256"] == hashes
    assert data["duration"]["planned_ms"] == data["duration"]["measured_ms"] == n*1000
    assert data["checks"]["duration_ok"] and data["checks"]["ffmetadata_written"]
    assert data["checks"]["chapters_match"] is (True if mode == "probe" else None)
    assert all(len(data[k]) == n for k in ("keeps", "rows", "groups", "expected"))
    if mode == "probe":
        assert len(data["comparisons"]) == len(data["observed"]) == n
        assert all(x["status"] == "match" for x in data["comparisons"])
    else:
        assert data["comparisons"] is data["observed"] is None
    with (dest / "chapters.ffmeta").open(encoding="utf-8") as f:
        assert next(f) == ";FFMETADATA1\n"
        for i, row in enumerate(data["expected"]):
            assert row == dict(row_id=i+1, start_ms=i*1000, end_ms=(i+1)*1000, title=f"章节 #{i+1}")
            assert data["rows"][i]["status"] == ("carried" if i%2 else "kept")
            assert "".join(next(f) for _ in range(5)) == (
                f"[CHAPTER]\nTIMEBASE=1/1000\nSTART={i*1000}\nEND={(i+1)*1000}\ntitle=章节 \\#{i+1}\n")
        assert f.read(1) == ""
    compact = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(compact.encode("utf-8")).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("roots", nargs="+", type=Path)
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--sizes", nargs="+", type=int, default=[100, 20000])
    parser.add_argument("--modes", nargs="+", choices=["duration", "probe"], default=["duration", "probe"])
    a = parser.parse_args()
    if not __debug__ or sys.platform not in {"darwin", "linux"}:
        parser.error("requires macOS or Linux with Python assertions enabled")
    if a.runs < 1 or min(a.sizes) < 1:
        parser.error("sizes and repetitions must be positive")
    roots = [r.resolve(strict=True) for r in a.roots]
    for root in roots:
        if not (root / "chapter_cut_ledger" / "__main__.py").is_file():
            parser.error(f"missing chapter_cut_ledger/__main__.py in {root}")
    print(json.dumps(dict(python=platform.python_version(), platform=platform.platform(), runs=a.runs)),
          flush=True)
    equivalent = True
    for n in a.sizes:
        for mode in a.modes:
            rows = [dict(root=root.name, n=n, mode=mode, wall_s=[], cpu_s=[], peak_MiB=[])
                    for root in roots]
            with tempfile.TemporaryDirectory() as d:
                base = Path(d)
                inputs, args = fixture(base, n, mode)
                hashes = {k: digest(v) for k, v in inputs.items()}
                for j in range(a.runs):
                    for i in (range(len(roots)) if j%2 == 0 else reversed(range(len(roots)))):
                        row = rows[i]
                        with tempfile.TemporaryDirectory(dir=d) as temp:
                            dest = Path(temp) / "review"
                            sec, cpu, rss = invoke(roots[i], args, dest)
                            row["wall_s"].append(sec)
                            row["cpu_s"].append(cpu)
                            row["peak_MiB"].append(rss)
                            files = {p.name: (p.stat().st_size, digest(p)) for p in sorted(dest.iterdir())}
                            assert set(files) == {"ledger.json", "chapters.ffmeta"}
                            if j == 0:
                                row["normalized_json_sha256"] = check(dest, n, mode, hashes)
                                row["files"] = files
                            assert files == row["files"], "nondeterministic output"
                            assert hashes == {k: digest(v) for k, v in inputs.items()}, "changed inputs"
            for row in rows:
                same = (row["normalized_json_sha256"] == rows[0]["normalized_json_sha256"]
                        and row["files"]["chapters.ffmeta"] == rows[0]["files"]["chapters.ffmeta"])
                equivalent &= same
                row.update(median_s=statistics.median(row["wall_s"]),
                           median_cpu_s=statistics.median(row["cpu_s"]),
                           median_MiB=statistics.median(row["peak_MiB"]),
                           equivalent_to_first=same,
                           byte_equal_to_first=row["files"] == rows[0]["files"])
                print(json.dumps(row), flush=True)
    if not equivalent:
        raise SystemExit("Different ledger content or FFmetadata bytes across source directories")


if __name__ == "__main__":
    main()
