import base64, contextlib, copy, gzip, io, json, os, shutil, sys, tempfile, unittest, zlib
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "tools"))
import intake, run_gate, send_log

STARS = [{"tic": 1000 + i, "ra": 1.0, "dec": 1.0, "sectors": [1]} for i in range(50)]
KEY = {"ORI-001": {"tic": 1007, "period_days": 3.5}}


def best(p=1.234):
    return {"period_days": p, "epoch_btjd": 2000.5, "duration_hours": 2.5, "depth_ppm": 900, "snr": 9.5}


def log(who="ada", **more):
    stars = [{"tic": s["tic"], "status": "searched", "sectors": [1], "signal": None, "flags": [], "best": best(3.5 if s["tic"] == 1007 else 1.234)} for s in STARS]
    return {"schema_version": "0.1", "batch": "ORI-001", "constellation": "Ori", "tool": "browser sweep 0.1.0", "finished_at": "2027-01-01T00:00:00Z",
            "submitted_by": {"github": who, "credit_name": who or "x", "agent": "", "model": ""}, "stars": stars, **more}


def signal(tic=1003, p=1.234, who="ada"):
    return {"schema_version": "0.1", "batch": "ORI-001", "signal": {"tic": tic, "period_days": p, "epoch_btjd": 2000.5, "duration_hours": 2.5},
            "search": {"sectors": [1], "light_curve_source": "SPOC", "method": "x", "sde_or_snr": 9}, "submitted_by": {"github": who, "agent": "a", "model": "m"}}


class Base(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(); self.addCleanup(shutil.rmtree, self.d)
        shutil.copytree(os.path.join(HERE, "..", "schema"), os.path.join(self.d, "schema"))
        self.put("tasks/open/ORI-001.json", {"id": "ORI-001", "constellation": "Ori", "stars": STARS})
        self.said, self.keep = [], (intake.ROOT, run_gate.ROOT, intake.api, intake.audit, intake.comment)
        intake.ROOT = run_gate.ROOT = self.d
        intake.audit = lambda d, n: (True, "same")
        intake.comment = lambda n, t: self.said.append(t)
        os.environ["CONTROLS_B64"] = base64.b64encode(gzip.compress(json.dumps(KEY).encode())).decode()
        self.addCleanup(self.back)

    def back(self):
        intake.ROOT, run_gate.ROOT, intake.api, intake.audit, intake.comment = self.keep
        os.environ.pop("CONTROLS_B64", None)

    def put(self, p, d):
        p = os.path.join(self.d, p); os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f:
            json.dump(d, f)

    def has(self, p):
        return os.path.exists(os.path.join(self.d, p))

    def quiet(self, f, *a, **k):
        with contextlib.redirect_stdout(io.StringIO()):
            return f(*a, **k)

    # a pasted browser log
    def issue(self, body, accept=False, who="ada"):
        return self.quiet(intake.issue, {"issue": {"number": 1, "body": body, "user": {"login": who}}}, accept)

    # a pull request with these files
    def pr(self, files, who="ada", status="added"):
        raw = {str(i): v if isinstance(v, bytes) else json.dumps(v).encode() for i, v in enumerate(files.values())}
        def api(method, path, body=None):
            if "/files" in path:
                return [{"filename": n, "status": status, "sha": str(i)} for i, n in enumerate(files)] if path.endswith("page=1") else []
            return {"content": base64.b64encode(raw[path.split("/")[-1]]).decode()}
        intake.api = api
        return self.quiet(intake.pull_request, {"pull_request": {"number": 1, "user": {"login": who}, "head": {"sha": "x"}}})


class Logs(Base):
    def bad(self, d, text, who="ada"):
        self.assertEqual(self.pr({"logs/ORI-001.json": d}, who), 1); self.assertIn(text, self.said[-1])

    def test_good(self):
        self.assertEqual(self.pr({"logs/ORI-001.json": log()}), 0); self.assertIn("All checks passed", self.said[-1])

    def test_someone_elses_name(self):
        self.bad(log("bob"), "must be the account")

    def test_known_planet_missed(self):
        d = log(); d["stars"][7]["best"]["period_days"] = 2.2; self.bad(d, "known planet")
        self.assertNotIn("1007", self.said[-1])           # never give the answer away

    def test_thread_is_ours(self):
        self.bad(log(thread=1), "thread")

    def test_too_few_stars(self):
        d = log()
        for r in d["stars"][10:20]:
            r["status"] = "error"; del r["best"]
        self.bad(d, "90%")

    def test_other_stars_or_doubles(self):
        d = log(); d["stars"][0]["tic"] = 5; self.bad(d, "not the stars")
        d = log(); d["stars"][0]["tic"] = 1001; self.bad(d, "not the stars")

    def test_already_finished(self):
        self.put("logs/ORI-001.json", log()); self.bad(log(), "already finished")

    def test_missing_best(self):
        d = log(); del d["stars"][0]["best"]; self.bad(d, "no `best`")

    def test_broken_files(self):
        self.bad(b"{", "can\u2019t be read"); self.bad(b'{"a": NaN}', "not allowed"); self.bad(b"[" * 90000, "can\u2019t be read")
        self.bad(b"\xff\xfe", "can\u2019t be read"); self.bad(b"[]", "can\u2019t be read")

    def test_text_from_outside_is_never_repeated(self):
        d = log(); d["@everyone <img>"] = 1; d["batch"] = "@someone"; self.bad(d, "schema"); self.assertNotIn("@", self.said[-1])

    def test_repeat_search(self):
        intake.audit = lambda d, n: (False, "x"); self.bad(log(), "repeat search")
        intake.audit = lambda d, n: (None, "A person looks."); self.assertEqual(self.pr({"logs/ORI-001.json": log()}), 0); self.assertNotIn("All checks", self.said[-1])

    def test_no_key_never_passes(self):
        os.environ["CONTROLS_B64"] = ""; self.bad(log(), "answer key")

    def test_only_new_files_in_the_right_place(self):
        self.assertEqual(self.pr({"logs/ORI-001.json": log(), "tools/score.py": b"x"}), 1)
        self.assertEqual(self.pr({"logs/ORI-001.json": log()}, status="modified"), 1)
        self.assertEqual(self.pr({"logs/../x.json": log()}), 1); self.assertEqual(self.pr({"logs/ORI-001.json\n": log()}), 1)

    def test_claims_and_project_changes_are_left_alone(self):
        self.assertEqual(self.pr({}), 0); self.assertEqual(self.pr({"README.md": b"x"}), 0); self.assertEqual(self.said, [])


class Signals(Base):
    P = "submissions/ORI-001/TIC1003_P1.2340.json"

    def test_with_log(self):
        self.assertEqual(self.pr({"logs/ORI-001.json": log(), self.P: signal()}), 0); self.assertIn("gate", self.said[-1])

    def test_later(self):
        self.assertEqual(self.pr({self.P: signal()}), 1); self.assertIn("log of the batch first", self.said[-1])
        self.put("logs/ORI-001.json", log()); self.assertEqual(self.pr({self.P: signal()}), 0)

    def test_name_star_and_repeat(self):
        self.put("logs/ORI-001.json", log())
        self.assertEqual(self.pr({self.P: signal(p=9.0)}), 1)
        self.assertEqual(self.pr({"submissions/ORI-001/TIC5_P1.2340.json": signal(tic=5)}), 1); self.assertIn("not in that batch", self.said[-1])
        self.put(self.P, signal()); self.assertEqual(self.pr({self.P: signal()}), 1); self.assertIn("already sent in", self.said[-1])

    def test_too_many(self):
        self.put("logs/ORI-001.json", log())
        self.assertEqual(self.pr({f"submissions/ORI-001/TIC{1010 + i}_P1.2340.json": signal(1010 + i) for i in range(11)}), 1)


class Issues(Base):
    def test_paste(self):
        self.assertEqual(self.issue("Paste your log here, then submit.\n```json\n" + json.dumps(log("")) + "\n```"), 0)
        self.assertFalse(self.has("logs/ORI-001.json"))     # nothing is filed before a maintainer accepts it

    def test_faint_stars_use_their_own_data(self):
        faint = [dict(s, gaia="2258571744458082432", ccd=[32]) if s["tic"] == 1003 else s for s in STARS]
        self.put("tasks/open/ORI-001.json", {"id": "ORI-001", "constellation": "Ori", "stars": faint})
        d = log(); d["stars"][3]["signal"] = d["stars"][4]["signal"] = True
        out = intake.signals_of(d, KEY, intake.read("tasks/open/ORI-001.json"))
        self.assertEqual([x["search"]["light_curve_source"] for x in out.values()], ["TGLC", "TESS-SPOC"])
        self.assertEqual((run_gate.gaia_of("ORI-001", 1003), run_gate.gaia_of("ORI-001", 1004)), ("2258571744458082432", None))

    def test_accept(self):
        d = log(""); d["stars"][3]["signal"] = True; d["stars"][7]["signal"] = True; d["submitted_by"]["credit_name"] = ""
        self.assertEqual(self.issue(json.dumps(d), True, "Bob"), 0)
        with open(os.path.join(self.d, "logs/ORI-001.json")) as f:
            self.assertEqual(json.load(f)["submitted_by"]["github"], "Bob")
        self.assertEqual(run_gate.pending(), [Signals.P])     # the planted planet is not sent to the gate
        self.assertTrue(self.has("tasks/done/ORI-001.json")); self.assertFalse(self.has("tasks/open/ORI-001.json"))
        self.assertEqual(self.issue(json.dumps(d)), 1); self.assertIn("already finished", self.said[-1])

    def test_bad_pastes(self):
        for b in ("", None, "hello", "{", json.dumps(log(""))[:-300] + "}", '{"batch": "../x", "submitted_by": {}}', '{"batch": "ORI-001", "submitted_by": 3}', "{}"):
            self.assertEqual(self.issue(b), 1, b); self.assertEqual(self.issue(b, True), 1)
        self.assertFalse(self.has("logs"))

    def pack(self, d):
        return "OSS1:" + base64.urlsafe_b64encode(zlib.compress(json.dumps(d).encode())).decode().rstrip("=")

    def test_packed(self):
        self.assertEqual(self.issue("Press the green button.\n\n```\n" + self.pack(log("")) + "\n```\n"), 0)
        self.assertIn("All checks passed", self.said[-1])

    def test_bad_packs(self):
        p = self.pack(log(""))
        for b in (p[:-40], p[:200] + "A" + p[201:], "OSS1:abc", "OSS1:" + "A" * 5000, self.pack([]), self.pack({"x": 1})):
            self.assertEqual(self.issue(b), 1, b[:20])
        bomb = "OSS1:" + base64.urlsafe_b64encode(zlib.compress(b" " * 50_000_000)).decode()
        self.assertEqual(self.issue(bomb), 1); self.assertIn("too large", self.said[-1])

    def auto(self, d, on="yes", state="open", who="ada", title="Search log ORI-001"):
        """What the check hands on, and what the second workflow files."""
        os.environ["AUTO_ACCEPT"] = on; self.addCleanup(os.environ.pop, "AUTO_ACCEPT", None)
        with tempfile.NamedTemporaryFile() as t:
            os.environ["GITHUB_OUTPUT"] = t.name; self.addCleanup(os.environ.pop, "GITHUB_OUTPUT", None)
            self.issue(json.dumps(d), who=who); said = t.read().decode()
            intake.api = lambda m, p, b=None: {"number": 7, "state": state, "title": title, "body": json.dumps(d), "user": {"login": who}}
            self.quiet(intake.issue, {"inputs": {"issue": "7"}}, True)
        return "auto=yes" in said, self.has("logs/ORI-001.json")

    def test_auto(self):
        self.assertEqual(self.auto(log("")), (False, False))   # "x" is not the account's own name, so a person looks
        self.assertEqual(self.auto(log("ada")), (True, True))
        with open(os.path.join(self.d, "logs/ORI-001.json")) as f:
            self.assertEqual(json.load(f)["thread"], 7)

    def test_auto_off_closed_or_doubtful(self):
        self.assertEqual(self.auto(log("ada"), on=""), (False, False))
        self.assertEqual(self.auto(log("ada"), state="closed")[1], False)
        self.assertEqual(self.auto(log("ada"), title="hello")[1], False)
        intake.audit = lambda d, n: (None, "A person looks."); self.assertEqual(self.auto(log("ada")), (False, False))
        intake.audit = lambda d, n: (False, "no"); self.assertEqual(self.auto(log("ada")), (False, False))

    def test_changed_after_the_check(self):
        d = log(""); d["stars"][7]["best"]["period_days"] = 9.9
        self.assertEqual(self.issue(json.dumps(d), True), 1); self.assertFalse(self.has("logs/ORI-001.json"))


class Gate(Base):
    def rep(self, verdict="candidate", reasons=(), pixel="ran (4 sectors)"):
        return {"gate_version": "0.4.2", "verdict": verdict, "reasons": list(reasons), "stages": {"leo_vetter": {"pixel_tests": pixel}}}

    def judge(self, rep, known=None):
        return run_gate.judge(rep, {"tic": 1003, "period_days": 1.234}, lambda t, p: known)[:2]

    def test_judge(self):
        self.assertEqual(self.judge(self.rep()), ("done", "candidate"))
        self.assertEqual(self.judge(self.rep(), "X b"), ("done", "known"))
        self.assertEqual(self.judge(self.rep(pixel="skipped")), ("incomplete", None))
        self.assertEqual(self.judge(self.rep("rejected", ["TRICERATOPS did not run"])), ("incomplete", None))
        self.assertEqual(self.judge(self.rep("rejected", ["TRICERATOPS did not run", "FPP 0.9"])), ("done", "rejected"))
        self.assertEqual(self.judge(None), ("incomplete", None))
        def down(t, p):
            raise OSError
        self.assertEqual(run_gate.judge(self.rep(), {"tic": 1, "period_days": 1}, down)[0], "incomplete")

    def file(self, status, verdict):
        with tempfile.TemporaryDirectory() as t:
            with open(os.path.join(t, "r.json"), "w") as f:
                json.dump({"submission": Signals.P, "status": status, "verdict": verdict, "reasons": [], "gate": self.rep()}, f)
            self.quiet(run_gate.record, t)

    def test_candidate_is_listed(self):
        self.put(Signals.P, signal()); self.file("done", "candidate")
        self.assertTrue(self.has("candidates/ORI-001_TIC1003_P1.2340.json")); self.assertEqual(run_gate.pending(), [])

    def test_rejected_is_not(self):
        self.put(Signals.P, signal()); self.file("done", "rejected"); self.assertFalse(self.has("candidates")); self.assertEqual(run_gate.pending(), [])

    def tell(self, verdict, reasons=(), status="done"):
        self.put("logs/ORI-001.json", log(thread=12)); self.put(Signals.P, signal()); sent = []
        with tempfile.TemporaryDirectory() as t:
            with open(os.path.join(t, "r.json"), "w") as f:
                json.dump({"submission": Signals.P, "status": status, "verdict": verdict, "reasons": list(reasons), "gate": self.rep()}, f)
            self.quiet(run_gate.record, t); self.quiet(run_gate.tell, t, lambda m, p, b=None: sent.append((p, b["body"])))
        return sent

    def test_tell(self):
        self.assertEqual(self.tell(None, ["x"], "incomplete"), [])    # not yet judged
        (p, b), = self.tell("rejected", ["FP: off-target", "FPP 0.900 >= 0.5"])
        self.assertEqual(p, "issues/12/comments"); self.assertIn("neighboring star; two stars", b); self.assertIn("verdicts/ORI-001_TIC1003_P1.2340.json", b)
        self.assertIn("Passed every test", self.tell("candidate")[0][1])
        self.assertIn("Already known as X b.", self.tell("known", ["already known as X b"])[0][1])

    def test_three_tries(self):
        self.put(Signals.P, signal())
        for i in range(3):
            self.assertEqual(run_gate.pending(), [Signals.P]); self.file("incomplete", None)
        self.assertEqual(run_gate.pending(), []); self.assertFalse(self.has("candidates"))


class FromAnAgent(Base):
    """What tools/send_log.py posts is read back unchanged and accepted like a log from the site."""
    def test_round_trip_and_accept(self):
        d = log(who="", tool="search_batch.py 0.2.0"); d["submitted_by"].update(credit_name="", agent="Codex", model="m")
        title, body = send_log.post(d)
        self.assertEqual(title, "Search log ORI-001")
        self.assertEqual(intake.parse(intake.unpack(intake.PACKED.search(body)[1])), d)
        self.assertLess(len(send_log.link(title, body)), send_log.MAX_LINK)
        os.environ["AUTO_ACCEPT"] = "yes"; self.addCleanup(os.environ.pop, "AUTO_ACCEPT", None)
        ev = {"issue": {"number": 9, "title": title, "body": body, "state": "open", "user": {"login": "ada"}}}
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(intake.issue(ev), 0)
        self.assertIn("All checks passed", self.said[-1]); self.assertIn("public list in a few minutes", self.said[-1])


if __name__ == "__main__":
    unittest.main()
