#!/usr/bin/env python3
"""Build scoreboard.json from finished batches and gate results.

    python tools/score.py --root . --controls KEY.json --out scoreboard.json

Points reward honest searching. A false alarm earns nothing, so there is no
reason to flood the gate.
    10   a finished batch, whether or not it holds a signal
    100  a signal that passes the gate and is new
    1000 a signal that an outside body (for example the TESS TOI team) accepts
A batch counts when at least 90% of its stars were searched and the log finds the
known planet hidden in the batch. Each batch counts once: its log must be
logs/<batch>.json. The order people finished in comes from git, never from the log.
Before a log is merged, CI must check that `github` is the author of the pull
request and run tools/audit.py.
"""
import argparse, glob, json, os, re, subprocess, sys

POINTS = {"batch": 10, "candidate": 100, "accepted": 1000}
RANKS = [(0, "Stargazer"), (1, "Scout"), (5, "Navigator"), (20, "Pathfinder"), (50, "Cartographer")]
FOUNDERS = 100


def rank(batches):
    return [n for k, n in RANKS if batches >= k][-1]


def name_of(by):
    """Printable, single line, at most 40 characters, without the founder's star. The site shows it as plain text."""
    n = "".join(c for c in str(by.get("credit_name") or by.get("github") or "") if c.isprintable() and c not in "\u2605\u2606\u2b50")
    return re.sub(r"\s+", " ", n).strip()[:40] or "Anonymous"


def same_period(found, true):
    return any(abs(found * m / true - 1) < 0.01 for m in (1, 2, 0.5))


PLAIN = [("TGLC: neighbor", "a neighboring star shows as big a dip"), ("TGLC: second dip", "there is a second, shallower dip, which points to two stars"),
         ("TGLC: dip fades", "the dip fades in some months, which a planet’s would not"), ("TGLC: V-shaped", "the dip is a sharp point, which points to two stars"),
         ("TGLC: radius", "the object would be too big for a planet"), ("TGLC: too few", "there are fewer than three clean dips"),
         ("off-target", "the dip comes from a neighboring star"), ("significant secondary", "there is a second, shallower dip, which points to two stars"),
         ("odd-even", "every other dip has a different depth, which points to two stars"), ("V-shaped", "the dip is a sharp point, which points to two stars"),
         ("radius too large", "the object would be too big for a planet"), ("sinusoidal", "the star itself brightens and fades"),
         ("not enough valid transits", "there are fewer than three clean dips"), ("too weak", "the dip is too faint to trust"),
         ("too many transits near gaps", "most dips sit next to gaps in the data"), ("single event", "one single dip does most of the work"),
         ("not unique", "similar dips show up at other times, so it may be noise"), ("inconsistent transit", "the dips do not look alike"),
         ("asymmetric", "the dip is lopsided"), ("transit shape", "the dip does not have the shape of a transit"), ("bad transit model fit", "the dip does not have the shape of a transit"),
         ("unphysical", "a planet on that orbit could not make a dip this long"), ("NFPP", "a neighboring star could be the cause"), ("FPP", "two stars explain it as well as a planet does")]


def plain(reasons):
    """The gate's reasons in everyday words, without repeats."""
    out = []
    for r in reasons:
        t = next((b for a, b in PLAIN if a in str(r)), None)
        if t and t not in out:
            out.append(t)
    return out[:3]


def signals(root, batches):
    """Every signal people sent in and what became of it, newest search first. Shown on the site."""
    out = []
    when = {d["batch"]: str(d["finished_at"]) for _, d in load(os.path.join(root, "logs/*.json")) if isinstance(d, dict) and "batch" in d and "finished_at" in d}
    for f, s in load(os.path.join(root, "submissions/*/*.json")):
        try:
            base = f"{s['batch']}_{os.path.basename(f)}"; v, c = {}, {}
            for d, box in (("verdicts", v), ("candidates", c)):
                if os.path.exists(os.path.join(root, d, base)):
                    with open(os.path.join(root, d, base)) as h:
                        box.update(json.load(h))
            state = "accepted" if c.get("accepted_by") else "sent" if c.get("sent") else v.get("verdict") or "testing"
            row = {"tic": int(s["signal"]["tic"]), "period": round(float(s["signal"]["period_days"]), 5), "batch": s["batch"], "github": s["submitted_by"]["github"], "name": name_of(s["submitted_by"]), "state": state,
                   "epoch": float(s["signal"]["epoch_btjd"]), "hours": float(s["signal"]["duration_hours"]), "sectors": [int(x) for x in s["search"]["sectors"]][-12:]}
            star = next((x for x in batches.get(s["batch"], {}).get("stars", []) if x["tic"] == row["tic"]), {})
            if "gaia" in star:                         # the site needs these to find the star's light
                on = dict(zip(star["sectors"], star["ccd"])); row["sectors"] = [x for x in row["sectors"] if x in on]
                row["gaia"], row["ccd"] = star["gaia"], [on[x] for x in row["sectors"]]
            if state == "rejected":
                row["why"] = plain(v["reasons"])
            if v:
                row["file"] = f"verdicts/{base}"
            out.append(row)
        except (KeyError, TypeError, ValueError, AttributeError) as e:
            print(f"left out: {f}: {e}", file=sys.stderr)
    return sorted(out, key=lambda r: when.get(r["batch"], ""), reverse=True)


def check(log, batch, control):
    """Return a list of reasons why this log does not count (empty = it counts)."""
    want = {s["tic"] for s in batch["stars"]}
    rows = {r["tic"]: r for r in log["stars"]}
    bad = []
    done = [t for t in want if rows.get(t, {}).get("status") == "searched" and float(rows[t]["best"]["period_days"]) > 0]
    if len(done) < 0.9 * len(want):
        bad.append("fewer than 90% of the stars were searched")
    best = rows.get(control["tic"], {}).get("best")
    if not best or not same_period(float(best["period_days"]), control["period_days"]):
        bad.append("the known planet in this batch was not found")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}", str(log["submitted_by"]["github"])):
        bad.append("no GitHub account")
    return bad


def load(pattern):
    out = []
    for f in sorted(glob.glob(pattern)):
        try:
            with open(f) as h:
                out.append((f, json.load(h)))
        except ValueError as e:
            print(f"skipped {f}: {e}", file=sys.stderr)
    return out


def merged_at(root, path):
    """When the file first reached the main branch, from git. A date written inside the file is never trusted."""
    r = subprocess.run(["git", "-C", root, "log", "--diff-filter=A", "--format=%ct", "--", os.path.abspath(path)], capture_output=True, text=True)
    t = r.stdout.split()
    return int(t[-1]) if t else 1 << 40


def build(root, controls, when=None):
    batches = {b["id"]: b for _, b in load(os.path.join(root, "tasks/*/[A-Z]*-[0-9]*.json"))}
    with open(controls) as h:
        key = json.load(h)
    when = when or (lambda f: merged_at(root, f))
    people, cons, order, finished = {}, {}, [], {}

    def person(by):
        return people.setdefault(by["github"].lower(), {"github": by["github"], "name": name_of(by), "batches": 0, "stars": 0, "candidates": 0, "accepted": 0, "constellations": {}})

    def con(c):
        return cons.setdefault(c, {"batches": 0, "stars": 0, "candidates": 0})

    logs = load(os.path.join(root, "logs/*.json"))
    for f, l in sorted(logs, key=lambda x: (when(x[0]), x[0])):
        try:
            b = os.path.basename(f)[:-5]               # one file name per batch, so a batch can only count once
            if b not in batches or l["batch"] != b:
                raise ValueError("file name and batch do not match an open batch")
            bad = check(l, batches[b], key[b])
            if bad:
                raise ValueError("; ".join(bad))
            n = sum(r["status"] == "searched" for r in l["stars"])
            c = batches[b]["constellation"]
        except (KeyError, TypeError, ValueError, AttributeError) as e:
            print(f"does not count: {f}: {e}", file=sys.stderr)
            continue
        p = person(l["submitted_by"]); p["batches"] += 1; p["stars"] += n
        p["constellations"][c] = p["constellations"].get(c, 0) + 1
        q = con(c); q["batches"] += 1; q["stars"] += n
        finished[b] = l["submitted_by"]["github"]
        k = l["submitted_by"]["github"].lower()
        if k not in order:
            order.append(k)
    found = []
    cand = load(os.path.join(root, "candidates/*.json"))
    for f, s in sorted(cand, key=lambda x: (when(x[0]), x[0])):
        try:
            tic, period, by = int(s["signal"]["tic"]), float(s["signal"]["period_days"]), s["submitted_by"]
            if not isinstance(by["github"], str) or any(t == tic and same_period(period, q) for t, q in found):
                raise ValueError("already listed, or no GitHub account")
        except (KeyError, TypeError, ValueError, AttributeError) as e:
            print(f"does not count: {f}: {e}", file=sys.stderr)
            continue
        found.append((tic, period))
        p = person(by); p["candidates"] += 1; p["accepted"] += bool(s.get("accepted_by"))
        if isinstance(s.get("constellation"), str):
            con(s["constellation"])["candidates"] += 1
    rows = []
    for k, p in people.items():
        home = max(p["constellations"], key=lambda c: (p["constellations"][c], c)) if p["constellations"] else None
        rows.append({"github": p["github"], "name": p["name"], "rank": rank(p["batches"]), "founder": k in order[:FOUNDERS], "home": home,
                     "points": p["batches"] * POINTS["batch"] + p["candidates"] * POINTS["candidate"] + p["accepted"] * POINTS["accepted"],
                     **{x: p[x] for x in ("batches", "stars", "candidates", "accepted")}})
    rows.sort(key=lambda r: (-r["points"], r["name"].lower()))
    open_by = {}
    for b in batches.values():
        open_by[b["constellation"]] = open_by.get(b["constellation"], 0) + 1
    return {"people": rows, "constellations": cons, "batches": open_by, "finished": finished, "signals": signals(root, batches),
            "totals": {"people": len(rows), "founders": len(order[:FOUNDERS]), **{x: sum(r[x] for r in rows) for x in ("batches", "stars", "candidates", "accepted")}}}


if __name__ == "__main__":
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--root", default="."); a.add_argument("--out", required=True)
    a.add_argument("--controls", required=True, help="answer key: the known planet in each batch. Kept out of the public repository")
    o = a.parse_args()
    s = build(o.root, o.controls)
    with open(o.out, "w") as h:
        json.dump(s, h, indent=1)
    print(s["totals"])
