#!/usr/bin/env python3
"""Take a closer look at the flagged stars of a finished log.

    python tools/look.py logs/ORI-101.json              every flagged star
    python tools/look.py logs/ORI-101.json --tic 1234   one star, flagged or not

Downloads the star again and prints each dip, the odd and even dips and any dip
halfway between. It only prints: the log stays as it is.
"""
import argparse, glob, json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import numpy as np
import search_batch as sb


def measure(t, f, period, epoch, days):
    """Depth in ppm of every dip (None in a data gap), and of the box halfway between dips with its error."""
    n = np.round((t - epoch) / period).astype(int)
    away = t - epoch - n * period
    dips = []
    for k in range(n.min(), n.max() + 1):
        inside, around = (n == k) & (np.abs(away) < .4 * days), (n == k) & (np.abs(away) > .7 * days) & (np.abs(away) < 1.6 * days)
        full = max(2, .7 * .8 * days / sb.BIN)             # the same rule as the search: enough points, or it's a gap
        dips.append((k, epoch + k * period, 1e6 * (np.median(f[around]) - f[inside].mean()) if inside.sum() >= full and around.sum() >= full else None))
    half = np.abs(np.abs(away) - period / 2) < .4 * days
    quiet = f[(np.abs(away) > days) & ~half]
    second = (1e6 * (np.median(quiet) - f[half].mean()), 1e6 * quiet.std() / half.sum() ** .5) if half.sum() > 2 and len(quiet) else None
    return dips, second


def warnings(dips, second, average):
    """What speaks against a planet, in plain words. A hint for the reader, the gate decides."""
    odd, even = ([d for k, _, d in dips if k % 2 == side and d is not None] for side in (1, 0))
    seen, out = odd + even, []
    if not seen:
        return out
    if len(seen) > 3 and np.median(seen) < .4 * average:
        out.append("only a few of the dips are really there, so the period is probably wrong")
    if second and second[0] > max(5 * second[1], .15 * np.median(seen)):
        ratio = second[0] / np.median(seen)
        out.append("the dips halfway are about as deep, so the real period is probably half as long" if ratio > .8
                   else f"there is a second dip halfway, {ratio:.0%} as deep as the main one, so this is probably two stars")
    if min(len(odd), len(even)) > 2:
        a, b = np.median(odd), np.median(even)
        err = 1.25 * (np.var(odd) / len(odd) + np.var(even) / len(even)) ** .5       # error of the difference of two medians
        if abs(a - b) > max(4 * err, .1 * max(a, b)):
            out.append("odd and even dips differ in depth, so this is probably two stars")
    return out


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("log"); a.add_argument("--tic", type=int); a.add_argument("--cache")
    o = a.parse_args()
    with open(o.log, encoding="utf-8") as h:
        log = json.load(h)
    rows = log["stars"]
    entry, batch = {}, glob.glob(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tasks", "*", log["batch"] + ".json"))
    if batch:
        with open(batch[0], encoding="utf-8") as h:
            entry = {s["tic"]: s for s in json.load(h)["stars"]}
    rows = [r for r in rows if r.get("best") and (r["tic"] == o.tic if o.tic else r["signal"])]
    if not rows:
        print("There is no such star with a result in this log." if o.tic else "No star was flagged, so there is nothing to look at.")
    for r in rows:
        b = r["best"]
        print(f"\nTIC {r['tic']}: an average dip of {b['depth_ppm']} ppm ({b['depth_ppm'] / 1e4:.2f}%) for about {b['duration_hours']} hours, every {b['period_days']} days")
        if r.get("flags"):
            print(f"  not flagged because: {', '.join(r['flags'])}")
        parts = [sb.clean(x) for x in (sb.download(entry.get(r["tic"], r), s, o.cache) for s in r["sectors"]) if x]
        dips, second = measure(np.concatenate([p[0] for p in parts]), np.concatenate([p[1] for p in parts]), b["period_days"], b["epoch_btjd"], b["duration_hours"] / 24)
        for k, when, depth in dips[:20]:
            print(f"  day {when:8.2f}  {'odd ' if k % 2 else 'even'}  " + ("data gap" if depth is None else f"{depth:6.0f} ppm"))
        if len(dips) > 20:
            print(f"  and {len(dips) - 20} later ones")
        for name, side in (("odd", 1), ("even", 0)):
            d = [x for k, _, x in dips if k % 2 == side and x is not None]
            print(f"  {name} dips: " + (f"{np.median(d):.0f} ppm in the middle of {len(d)}" if d else "none seen"))
        print("  halfway between: " + (f"{second[0]:.0f} ppm, give or take {second[1]:.0f}" if second else "no data"))
        for w in warnings(dips, second, b["depth_ppm"]):
            print(f"  warning: {w}")
        faint = f" --gaia {entry[r['tic']]['gaia']}" if "gaia" in entry.get(r["tic"], {}) else ""
        print(f"  to run the gate yourself (optional): python gate/exoplanet_gate.py --tic {r['tic']} --period {b['period_days']} --epoch {b['epoch_btjd']} --duration {b['duration_hours']}{faint} --out results/")


if __name__ == "__main__":
    main()
