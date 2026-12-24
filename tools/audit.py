#!/usr/bin/env python3
"""Search a few stars of a finished log again and compare.

    python tools/audit.py logs/ORI-101.json tasks/open/ORI-101.json --n 3

Works for logs made with tools/search_batch.py. Exit code 1 means a mismatch,
which a maintainer should look at before the batch counts.
"""
import argparse, json, os, random, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import search_batch as sb


def same(a, b):
    if a.get("status") != b.get("status"):
        return False
    x, y = a.get("best"), b.get("best")
    if not x or not y:
        return x == y
    return abs(x["period_days"] - y["period_days"]) < 1e-3 * y["period_days"] and abs(x["snr"] - y["snr"]) < 0.02 * max(1, y["snr"])


if __name__ == "__main__":
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("log"); a.add_argument("batch"); a.add_argument("--n", type=int, default=3); a.add_argument("--seed", type=int); a.add_argument("--cache")
    o = a.parse_args()
    log, batch = json.load(open(o.log)), json.load(open(o.batch))
    if not log["tool"].startswith("search_batch.py"):
        sys.exit("This log was made with another tool, so it needs a manual check.")
    rows = {r["tic"]: r for r in log["stars"]}
    bad = 0
    for e in random.Random(o.seed).sample(batch["stars"], min(o.n, len(batch["stars"]))):
        ok = e["tic"] in rows and same(rows[e["tic"]], sb.star(e, o.cache))
        bad += not ok
        print(f"TIC {e['tic']}: {'matches' if ok else 'DOES NOT MATCH'}")
    sys.exit(1 if bad else 0)
