#!/usr/bin/env python3
"""Run the gate on signals people sent in. Run by GitHub Actions.

    python tools/run_gate.py list                     signals still to do, as JSON for the job matrix
    python tools/run_gate.py run FILE --out DIR       run the gate on one submission
    python tools/run_gate.py record DIR               file the results under verdicts/ and candidates/
    python tools/run_gate.py tell DIR                 tell the people who sent the signals in

The gate decides. This script adds two things around it: a signal whose checks
could not all run is tried again on another day instead of being judged, and a
signal that passes is compared with NASA's Exoplanet Archive, because the gate
itself only knows ExoFOP's lists.
"""
import argparse, csv, glob, io, json, os, re, subprocess, sys, urllib.parse, urllib.request
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from score import plain, same_period

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.environ.get("INTAKE_ROOT") or os.path.dirname(HERE)
TRIES, AT_ONCE, HOURS = 3, 20, 4
NAME = re.compile(r"submissions/([A-Z]{3}-\d{3})/(TIC\d+_P\d+\.\d{4})\.json")


def verdict_file(sub):
    m = NAME.fullmatch(sub)
    return f"verdicts/{m[1]}_{m[2]}.json"


def pending():
    out = []
    for f in sorted(glob.glob(os.path.join(ROOT, "submissions/*/*.json"))):
        f = os.path.relpath(f, ROOT).replace(os.sep, "/")
        if not NAME.fullmatch(f):
            continue
        v = os.path.join(ROOT, verdict_file(f))
        if os.path.exists(v):
            with open(v) as h:
                d = json.load(h)
            if d["status"] == "done" or d["tries"] >= TRIES:
                continue
        out.append(f)
    return out[:AT_ONCE]


def archive_match(tic, period):
    """Name of a confirmed planet on this star with this period (or half, or double), or None."""
    sql = f"select pl_name,pl_orbper from ps where tic_id='TIC {int(tic)}'"
    url = "https://exoplanetarchive.ipac.caltech.edu/TAP/sync?" + urllib.parse.urlencode({"query": sql, "format": "csv"})
    with urllib.request.urlopen(url, timeout=120) as r:
        text = r.read().decode()
    rows = csv.DictReader(io.StringIO(text))
    if rows.fieldnames != ["pl_name", "pl_orbper"]:
        raise ValueError("unexpected answer from the archive")
    return next((x["pl_name"] for x in rows if x["pl_orbper"] and same_period(period, float(x["pl_orbper"]))), None)


def judge(rep, sig, match=archive_match):
    """(status, verdict, reasons). 'incomplete' means a check could not run and nothing else ruled the signal out."""
    if not rep:
        return "incomplete", None, ["the gate stopped before it had an answer"]
    leo = rep["stages"].get("leo_vetter", {})
    if rep["verdict"] == "rejected":
        could_not = ("LEO-Vetter stage errored", "TRICERATOPS did not run", "cross-match errored", "faint-star tests errored")
        real = [r for r in rep["reasons"] if r not in could_not]
        return ("done", "rejected", real) if real else ("incomplete", None, rep["reasons"])
    if not str(leo.get("pixel_tests", "")).startswith("ran"):
        return "incomplete", None, ["the pixel test did not run"]
    if rep["verdict"] == "candidate":
        try:
            known = match(sig["tic"], sig["period_days"])
        except Exception as e:
            return "incomplete", None, [f"NASA’s Exoplanet Archive could not be reached ({type(e).__name__})"]
        if known:
            return "done", "known", [f"already known as {known}"]
    return "done", rep["verdict"], rep["reasons"]


def gaia_of(batch, tic):
    """The Gaia number of a faint star, or None. It comes from our own batch file, never from what was sent in."""
    with open(glob.glob(os.path.join(ROOT, f"tasks/*/{batch}.json"))[0]) as h:
        star = next(x for x in json.load(h)["stars"] if x["tic"] == tic)
    return str(int(star["gaia"])) if "gaia" in star else None


def run(sub, out):
    with open(os.path.join(ROOT, sub)) as h:
        d = json.load(h)
    s = d["signal"]; work = os.path.join(out, "gate"); os.makedirs(work, exist_ok=True)
    cmd = [sys.executable, os.path.join(HERE, "..", "gate", "exoplanet_gate.py"), "--tic", str(int(s["tic"])), "--period", repr(float(s["period_days"])),
           "--epoch", repr(float(s["epoch_btjd"])), "--duration", repr(float(s["duration_hours"])), "--out", work]
    gaia = gaia_of(d["batch"], s["tic"])
    if gaia:
        cmd += ["--gaia", gaia]
    try:
        subprocess.run(cmd, timeout=HOURS * 3600)
    except subprocess.TimeoutExpired:
        print("the gate ran out of time", file=sys.stderr)
    rep = None
    for f in glob.glob(os.path.join(work, "TIC*.json")):
        with open(f) as h:
            rep = json.load(h)
    status, verdict, reasons = judge(rep, s)
    m = NAME.fullmatch(sub)
    with open(os.path.join(out, f"{m[1]}_{m[2]}.json"), "w") as h:
        json.dump({"submission": sub, "status": status, "verdict": verdict, "reasons": reasons, "gate": rep}, h, indent=1)
    print(status, verdict, reasons)


def record(folder):
    n = 0
    for f in sorted(glob.glob(os.path.join(folder, "**", "*.json"), recursive=True)):
        with open(f) as h:
            d = json.load(h)
        if "submission" not in d:
            continue
        sub = d["submission"]; v = os.path.join(ROOT, verdict_file(sub)); old = 0
        if os.path.exists(v):
            with open(v) as h:
                old = json.load(h)["tries"]
        d["tries"] = old + 1
        if d["status"] != "done" and d["tries"] >= TRIES:
            d["verdict"] = "could not be checked"
        os.makedirs(os.path.dirname(v), exist_ok=True)
        with open(v, "w") as h:
            json.dump(d, h, indent=1)
        n += 1
        if d["status"] == "done" and d["verdict"] == "candidate":
            with open(os.path.join(ROOT, sub)) as h:
                s = json.load(h)
            with open(glob.glob(os.path.join(ROOT, f"tasks/*/{s['batch']}.json"))[0]) as h:
                con = json.load(h)["constellation"]
            c = os.path.join(ROOT, "candidates", os.path.basename(v)); os.makedirs(os.path.dirname(c), exist_ok=True)
            with open(c, "w") as h:
                json.dump({"batch": s["batch"], "constellation": con, "signal": s["signal"], "submitted_by": s["submitted_by"],
                           "gate_version": d["gate"]["gate_version"], "verdict_file": verdict_file(sub), "accepted_by": None}, h, indent=1)
    print(n, "results filed")


SAY = {"candidate": "**Passed every test.** It is now a candidate, not yet a planet. A person looks at it before anything goes to astronomers.",
       "known": "**A real signal that astronomers already know.** Your search works.",
       "rejected": "**Did not pass.**",
       "could not be checked": "**Could not be checked.** The data the tests need would not load on three different days."}


def message(results):
    """What the finder reads. `results` holds (submission, verdict record)."""
    out = ["The gate has an answer for " + ("your signal" if len(results) == 1 else f"{len(results)} of your signals") + ".", ""]
    for s, v in results:
        why = plain(v["reasons"]) if v["verdict"] == "rejected" else [r for r in v["reasons"] if r.startswith("already known as ")]
        out.append(f"- **TIC {int(s['signal']['tic'])}**, a dip every {float(s['signal']['period_days']):.4g} days. {SAY[v['verdict']]}" + (" " + "; ".join(why)[:1].upper() + "; ".join(why)[1:] + "." if why else "")
                   + f" [Full result](https://github.com/openskysearch/openskysearch/blob/main/{verdict_file(v['submission'])})")
    if any(v["verdict"] == "rejected" for _, v in results):
        out += ["", "Most signals end this way, and it still helps: nobody has to chase them again. The tests are strict and also turn away some real planets."]
    return "\n".join(out + ["", "[Search 50 more stars](https://openskysearch.org/#sweep)"])


def thread_of(batch, sub, api):
    """The issue or pull request a signal came from, or None."""
    try:
        with open(os.path.join(ROOT, f"logs/{batch}.json")) as h:
            n = json.load(h).get("thread")
        if isinstance(n, int):
            return n
        r = subprocess.run(["git", "-C", ROOT, "log", "--diff-filter=A", "--format=%H", "--", sub], capture_output=True, text=True).stdout.split()
        prs = api("GET", f"commits/{r[-1]}/pulls") if r else []
        return prs[0]["number"] if prs else None
    except (OSError, ValueError):
        return None


def tell(folder, api):
    by = {}
    for f in sorted(glob.glob(os.path.join(folder, "**", "*.json"), recursive=True)):
        with open(f) as h:
            sub = json.load(h).get("submission")
        if not sub or not NAME.fullmatch(sub) or not os.path.exists(os.path.join(ROOT, verdict_file(sub))):
            continue
        with open(os.path.join(ROOT, verdict_file(sub))) as h:
            v = json.load(h)
        if v["verdict"] is None:
            continue                                          # it is tried again another day
        with open(os.path.join(ROOT, sub)) as h:
            s = json.load(h)
        n = thread_of(s["batch"], sub, api)
        if n:
            by.setdefault(n, []).append((s, v))
    for n, r in by.items():
        try:
            api("POST", f"issues/{n}/comments", {"body": message(r)})
        except OSError as e:
            print(f"could not write to {n}: {e}", file=sys.stderr)
    print(len(by), "people told")


if __name__ == "__main__":
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("what", choices=["list", "run", "record", "tell"]); a.add_argument("path", nargs="?"); a.add_argument("--out", default="out")
    o = a.parse_args()
    if o.what == "list":
        print(json.dumps(pending()))
    elif o.what == "run":
        run(o.path, o.out)
    elif o.what == "record":
        record(o.path)
    else:
        from intake import api
        tell(o.path, api)
