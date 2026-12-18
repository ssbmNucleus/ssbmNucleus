"""Compare whole-game Watch Lite conversions with the app's settled detector."""
import argparse
from collections import Counter
import json
import os
from pathlib import Path
import re
import subprocess

from common import OUT, ROOT, output_dir
from tracker.store import game_trace, scan_pool, slp_guard
from tracker.video.interactions import detect_conversions


def sample(root, per_month):
    """Loose files and evenly spaced games from each direct YYYY-MM folder."""
    if root.is_relative_to(ROOT):
        raise ValueError("use a replay folder outside the repository")
    yield from sorted(root.glob("*.slp"))
    for folder in sorted(root.iterdir()):
        if folder.is_dir() and re.fullmatch(r"\d{4}-\d{2}", folder.name):
            files = sorted(folder.glob("*.slp"))
            n = min(len(files), per_month)
            for i in range(n):
                yield files[(2 * i + 1) * len(files) // (2 * n)]


def truth(path):
    trace = game_trace.load_trace(path)
    if trace is None:
        return None, False, slp_guard.unreadable(path) or "no usable GameTrace"
    if len(trace.players) != 2:
        return {}, False, None
    rows = {str(p): detect_conversions(trace, p) for p in (0, 1)}
    return rows, trace.n > trace.settled().n, None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--per-month", type=int, default=6)
    args = parser.parse_args()
    root = args.root.resolve(strict=True)
    scratch = output_dir(OUT / "conversions")
    os.environ.update(NUCLEUS_ALLOW_DEV_DATA_ROOT="1", NUCLEUS_DATA_ROOT=str(scratch))
    scan_pool.QUARANTINE_PATH = scratch / "scan_quarantine.json"
    files = list(sample(root, args.per_month))
    counts, skipped = Counter(), Counter()
    print(f"files={len(files)} loose={sum(p.parent == root for p in files)} "
          f"months={len({p.parent for p in files if p.parent != root})}", flush=True)
    worker = Path(__file__).with_suffix(".mjs")
    with subprocess.Popen(["node", worker], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          text=True, encoding="utf-8") as js:
        for path in files:
            expected, rollback, reason = scan_pool.run(truth, str(path))
            print(json.dumps({"path": str(path), "expected": expected}), file=js.stdin, flush=True)
            result = json.loads(js.stdout.readline())
            if expected is None:
                skipped[reason] += 1
            if "error" in result:
                counts["js_errors"] += 1
                print(path.name, result["error"], reason or "Python read this game")
                continue
            if expected is None:
                continue
            counts["games"] += 1
            counts["singles"] += int(bool(expected))
            counts["rollback"] += int(rollback)
            counts["rows"] += result["rows"]
            if set(expected) != set(result["keys"]):
                counts["shape_errors"] += 1
                print(path.name, "actor keys", list(expected), result["keys"])
            for diff in result["differences"]:
                counts["different"] += 1
                print(path.name, json.dumps(diff))
        js.stdin.close()
        if js.wait():
            raise RuntimeError("JS worker failed")
    print("No Python comparison:", dict(skipped))
    print(" ".join(f"{key}={counts[key]}" for key in
                   ("games", "singles", "rollback", "rows", "different", "shape_errors", "js_errors")))
    return int(not counts["singles"] or any(counts[k] for k in ("different", "shape_errors", "js_errors")))


if __name__ == "__main__":
    raise SystemExit(main())
