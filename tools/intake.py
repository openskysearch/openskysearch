#!/usr/bin/env python3
"""Check what people send in. Run by GitHub Actions, never by hand.

    python tools/intake.py pr       a pull request that adds logs or signals
    python tools/intake.py issue    a log sent as an issue, by the site or by an agent
    python tools/intake.py accept   file such a log: a maintainer put the label "accept" on the
                                    issue, or every check passed and automatic accepting is on

Everything that comes from outside is read as JSON and never run. The scripts
used are always the ones on the main branch.
"""
import base64, gzip, json, math, os, re, subprocess, sys, tempfile, urllib.request, zlib
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import score
from jsonschema import Draft202012Validator

ROOT = os.environ.get("INTAKE_ROOT") or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOG_PATH = re.compile(r"logs/([A-Z]{3}-\d{3})\.json")
SIG_PATH = re.compile(r"submissions/([A-Z]{3}-\d{3})/TIC(\d+)_P(\d+\.\d{4})\.json")
PACKED = re.compile(r"OSS1:([A-Za-z0-9_-]+)")          # a log as the website packs it: JSON, zlib, base64url
MAX_BYTES, MAX_SIGNALS, MARK = 200_000, 10, "<!-- open-sky-search check -->"


def read(path):
    with open(os.path.join(ROOT, path), encoding="utf-8") as f:
        return json.load(f)


def exists(path):
    return os.path.exists(os.path.join(ROOT, path))


def key():
    """The answer key: gzip + base64 in a repository secret, because the plain file is over GitHub's size limit."""
    s = os.environ.get("CONTROLS_B64", "").strip()
    return json.loads(gzip.decompress(base64.b64decode(s))) if s else None


def parse(raw):
    """JSON without NaN or Infinity, or ValueError."""
    if len(raw) > MAX_BYTES:
        raise ValueError("the file is too large")
    def no(_):
        raise ValueError("NaN and Infinity are not allowed")
    try:
        d = json.loads(raw, parse_constant=no)
    except RecursionError:
        raise ValueError("the JSON is nested too deeply")
    if not isinstance(d, dict):
        raise ValueError("this is not a JSON object")
    return d


def unpack(text):
    """The JSON inside a packed log, or ValueError. It never grows past MAX_BYTES, whatever was sent."""
    try:
        z = zlib.decompressobj()
        raw = z.decompress(base64.urlsafe_b64decode(text + "=" * (-len(text) % 4)), MAX_BYTES + 1)
    except (ValueError, zlib.error):
        raise ValueError("the log is cut off or changed. Send it again from the site")
    if len(raw) <= MAX_BYTES and not z.eof:
        raise ValueError("the log is cut off or changed. Send it again from the site")
    return raw


def by_schema(d, name):
    """Problems by place in the file only: the values came from outside, so they are never repeated in a comment."""
    out = []
    for e in list(Draft202012Validator(read(f"schema/{name}.schema.json")).iter_errors(d))[:5]:
        where = "/".join(re.sub(r"[^A-Za-z0-9_]", "", str(p))[:30] for p in e.absolute_path) or "the file"
        out.append(f"`{where}` does not follow `schema/{name}.schema.json` ({e.validator})")
    return out


def task(name):
    """Where a batch is: tasks/open until its log is accepted, then tasks/done."""
    return next((p for p in (f"tasks/open/{name}.json", f"tasks/done/{name}.json") if exists(p)), None)


def check_log(d, name, author, controls):
    bad = by_schema(d, "log")
    if bad:
        return bad
    if d["batch"] != name:
        return ["the batch inside the log is not the batch in its name"]
    if exists(f"logs/{name}.json"):
        return [f"batch {name} is already finished, thank you anyway. Please pick another one"]
    if not exists(f"tasks/open/{name}.json"):
        return [f"there is no open batch {name}"]
    if "thread" in d:
        bad.append("`thread` is filled in by the project, so please remove it")
    batch = read(f"tasks/open/{name}.json")
    if d["submitted_by"]["github"].lower() != author.lower():
        bad.append("`submitted_by/github` must be the account that sends the log in")
    tics = [r["tic"] for r in d["stars"]]
    if len(set(tics)) != len(tics) or set(tics) != {s["tic"] for s in batch["stars"]}:
        bad.append("the stars in the log are not the stars in the batch")
    if any(r["status"] == "searched" and not r.get("best") for r in d["stars"]):
        bad.append("a searched star has no `best` entry")
    if not all(math.isfinite(v) for r in d["stars"] for v in (r.get("best") or {}).values() if isinstance(v, (int, float))):
        bad.append("a number is out of range")
    if not bad:
        if controls is None or name not in controls:
            bad.append("the answer key is not set up yet, so a maintainer has to look at this one")
        else:
            bad += score.check(d, batch, controls[name])
    return bad


def check_signal(d, path, author, have_log):
    m = SIG_PATH.fullmatch(path)
    bad = by_schema(d, "submission")
    if bad:
        return bad
    s = d["signal"]
    if d["batch"] != m[1] or s["tic"] != int(m[2]) or f"{s['period_days']:.4f}" != m[3]:
        bad.append("the file name does not match the batch, star and period inside it")
    if not task(m[1]) or s["tic"] not in {x["tic"] for x in read(task(m[1]))["stars"]}:
        bad.append("this star is not in that batch")
    if not have_log:
        bad.append("send in the log of the batch first, or together with the signal")
    if d["submitted_by"]["github"].lower() != author.lower():
        bad.append("`submitted_by/github` must be the account that sends the signal in")
    if exists(path):
        bad.append("this signal was already sent in")
    return bad


def audit(d, name):
    """Search three random stars again. Returns (ok, text); ok is None when a person has to look."""
    browser = d["tool"].startswith("browser sweep")
    if not browser and not d["tool"].startswith("search_batch.py"):
        return None, "This log was made with another search tool, so a maintainer will look at it."
    with tempfile.TemporaryDirectory() as t:
        f = os.path.join(t, "log.json")
        with open(f, "w") as h:
            json.dump(d, h)
        here, batch = os.path.dirname(os.path.abspath(__file__)), os.path.join(ROOT, f"tasks/open/{name}.json")
        cmd = ["node", os.path.join(here, "audit_browser.cjs"), f, batch, "3"] if browser else [sys.executable, os.path.join(here, "audit.py"), f, batch, "--n", "3"]
        env = {k: v for k, v in os.environ.items() if k not in ("CONTROLS_B64", "GITHUB_TOKEN")}
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=900, env=env)
        except subprocess.TimeoutExpired:
            return None, "The repeat search took too long. A maintainer can run it again."
    lines = [x for x in r.stdout.splitlines() if re.fullmatch(r"TIC \d+: (matches|DOES NOT MATCH)", x)]
    if r.returncode == 0 and len(lines) == 3:
        return True, "We searched 3 of its stars again and got the same answers."
    if r.returncode == 1 and any("NOT" in x for x in lines):
        return False, "We searched 3 of its stars again and got a different answer:\n" + "\n".join(f"  - {x}" for x in lines)
    return None, "The repeat search could not run, probably because the archive was down. A maintainer can run it again."


def signals_of(d, controls, batch):
    """Turn the signals flagged in a browser log into gate submissions. The planted known planet is left out."""
    out, faint = {}, {s["tic"] for s in batch["stars"] if "gaia" in s}
    for r in d["stars"]:
        b = r.get("best") or {}
        if r.get("signal") is not True or controls and r["tic"] == controls[d["batch"]]["tic"]:
            continue
        s = {"schema_version": "0.1", "batch": d["batch"],
             "signal": {"tic": r["tic"], "period_days": b["period_days"], "epoch_btjd": b["epoch_btjd"], "duration_hours": b["duration_hours"], "depth_ppm": b["depth_ppm"]},
             "search": {"sectors": r.get("sectors") or [1], "light_curve_source": "TGLC" if r["tic"] in faint else "TESS-SPOC", "method": d["tool"], "sde_or_snr": b["snr"]},
             "submitted_by": d["submitted_by"]}
        if not by_schema(s, "submission"):
            out[f"submissions/{d['batch']}/TIC{r['tic']}_P{b['period_days']:.4f}.json"] = s
    return dict(list(out.items())[:MAX_SIGNALS])


# ----- GitHub -----
def api(method, path, body=None):
    url = path if path.startswith("https://api.github.com/") else f"https://api.github.com/repos/{os.environ['GITHUB_REPOSITORY']}/{path}"
    q = urllib.request.Request(url, method=method, data=None if body is None else json.dumps(body).encode(),
                               headers={"Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}", "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"})
    with urllib.request.urlopen(q, timeout=60) as r:
        t = r.read()
    return json.loads(t) if t else None


def comment(n, text):
    """One comment per thread, kept up to date."""
    body = f"{MARK}\n{text}"
    for page in range(1, 6):
        c = api("GET", f"issues/{n}/comments?per_page=100&page={page}")
        for x in c:
            if x["user"]["login"] == "github-actions[bot]" and x["body"].startswith(MARK):
                return api("PATCH", f"issues/comments/{x['id']}", {"body": body})
        if len(c) < 100:
            break
    return api("POST", f"issues/{n}/comments", {"body": body})


def listed(bad):
    return "\n".join(f"- {b}" for b in bad)


def pull_request(ev):
    pr = ev["pull_request"]; n, author, sha = pr["number"], pr["user"]["login"], pr["head"]["sha"]
    files = [f for p in range(1, 4) for f in api("GET", f"pulls/{n}/files?per_page=100&page={p}")]
    ours = [f for f in files if f["filename"].startswith(("logs/", "submissions/"))]
    if not ours:
        return 0      # a claim without files yet, or a change to the project itself
    bad, text, data = [], [], {}
    if len(ours) != len(files):
        bad.append("a search pull request may only add files in `logs/` and `submissions/`")
    if any(f["status"] != "added" for f in ours):
        bad.append("a search pull request may only add files, not change or remove them")
    if sum(f["filename"].startswith("submissions/") for f in ours) > MAX_SIGNALS:
        bad.append(f"at most {MAX_SIGNALS} signals per pull request")
    if any(not (LOG_PATH.fullmatch(f["filename"]) or SIG_PATH.fullmatch(f["filename"])) for f in ours):
        bad.append("a file has the wrong name. Use `logs/ORI-101.json` or `submissions/ORI-101/TIC123_P1.2345.json`")
    if not bad:
        for f in ours:
            try:
                b = api("GET", f"git/blobs/{f['sha']}")
                data[f["filename"]] = parse(base64.b64decode(b["content"]))
            except ValueError as e:
                bad.append(f"`{f['filename']}` can’t be read: {str(e) if 'allowed' in str(e) or 'large' in str(e) else 'it is not valid JSON'}")
    controls, look = key(), False
    logs = {LOG_PATH.fullmatch(p)[1]: d for p, d in data.items() if LOG_PATH.fullmatch(p)}
    if not bad:
        for name, d in logs.items():
            b = check_log(d, name, author, controls)
            if b:
                bad += [f"{name}: {x}" for x in b]; continue
            ok, t = audit(d, name); text.append(f"**{name}:** {t}"); look |= ok is None
            if ok is False:
                bad.append(f"{name}: the repeat search does not match the log")
        for p, d in data.items():
            if SIG_PATH.fullmatch(p):
                m = SIG_PATH.fullmatch(p)[1]
                bad += [f"`{p}`: {x}" for x in check_signal(d, p, author, m in logs or exists(f"logs/{m}.json"))]
    return report(n, bad, text, look, "A maintainer will merge it." + (" After that the gate runs on each signal." if any(SIG_PATH.fullmatch(p) for p in data) else ""))


def report(n, bad, text, look, then):
    body = "\n\n".join(text)
    if bad:
        comment(n, f"This can’t count yet:\n\n{listed(bad)}\n\n{body}\n\nFix it here and the check runs again.")
    elif look:
        comment(n, f"The format is right and the known planet was found.\n\n{body}")
    else:
        comment(n, f"All checks passed.\n\n{body}\n\n{then} Thank you!")
    print("problems:", bad, "| needs a person:", look)
    return 1 if bad else 0


def from_issue(ev):
    i = ev["issue"]; body, author = i.get("body") or "", i["user"]["login"]
    m = PACKED.search(body); a, b = body.find("{"), body.rfind("}")
    if m:
        d = parse(unpack(m[1]))
    elif a < 0 or b < a:
        raise ValueError("no log found. Open the site, press “Copy my log” and paste all of it here")
    else:
        d = parse(body[a:b + 1])
    if not isinstance(d.get("submitted_by"), dict) or not isinstance(d.get("batch"), str) or not re.fullmatch(r"[A-Z]{3}-\d{3}", d["batch"]):
        raise ValueError("this is not a search log")
    d["submitted_by"]["github"] = author                      # the page can't know the account, GitHub does
    if not d["submitted_by"].get("credit_name"):
        d["submitted_by"]["credit_name"] = author[:40]
    return d, author


def output(**kv):
    """Hand values to the next steps of the workflow."""
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as f:
            f.write("".join(f"{k}={v}\n" for k, v in kv.items()))


def issue(ev, accept=False):
    if "issue" not in ev:                                     # started by the check, which passes only the number
        ev = {"issue": api("GET", f"issues/{int(ev['inputs']['issue'])}"), "auto": True}
        if ev["issue"]["state"] != "open" or not ev["issue"]["title"].startswith("Search log ") or "pull_request" in ev["issue"]:
            print("nothing to do"); return 0
    n = ev["issue"]["number"]
    try:
        d, author = from_issue(ev)
        bad = check_log(d, d["batch"], author, key())
    except json.JSONDecodeError:
        d, bad = None, ["the log is cut off or changed. Copy it again and paste all of it"]
    except ValueError as e:
        d, bad = None, [str(e)]
    text, look = [], False
    if not bad:
        ok, t = audit(d, d["batch"]); text.append(t); look = ok is None
        if ok is False:
            bad.append("the repeat search does not match the log")
    # A name other than the account's own is shown to everyone, so a person reads it first.
    own = d is not None and d["submitted_by"].get("credit_name", "").lower() == author[:40].lower()
    clean = not bad and not look and own and os.environ.get("AUTO_ACCEPT") == "yes"
    if not accept:
        output(auto="yes" if clean else "no")
        return report(n, bad, text, look, "It goes on the public list in a few minutes." if clean else "A maintainer will add it to the public list.")
    if bad:
        return report(n, bad, text, look, "")
    if ev.get("auto") and not clean:
        print("a maintainer has to accept this one"); return 0
    sig = signals_of(d, key(), read(f"tasks/open/{d['batch']}.json")); d["thread"] = n               # where the gate's answers go
    for p, x in {f"logs/{d['batch']}.json": d, **sig}.items():
        p = os.path.join(ROOT, p); os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            json.dump(x, f, indent=1)
    done = os.path.join(ROOT, f"tasks/done/{d['batch']}.json"); os.makedirs(os.path.dirname(done), exist_ok=True)
    os.replace(os.path.join(ROOT, f"tasks/open/{d['batch']}.json"), done)
    output(batch=d["batch"], signals=len(sig), issue=n)
    print(f"accepted {d['batch']} with {len(sig)} signals")
    return 0


if __name__ == "__main__":
    with open(os.environ["GITHUB_EVENT_PATH"], encoding="utf-8") as h:
        event = json.load(h)
    what = sys.argv[1]
    sys.exit(pull_request(event) if what == "pr" else issue(event, what == "accept"))
