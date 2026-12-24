import contextlib, io, json, os, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
import score


def log(batch="ORI-001", who="ada", period=2.0, n=10, name=None, **more):
    rows = [{"tic": i, "status": "searched", "best": {"period_days": 3.3}} if i < n else {"tic": i, "status": "error"} for i in range(10)]
    rows[0]["best"] = {"period_days": period}
    return {"batch": batch, "finished_at": "2000-01-01T00:00:00Z", "submitted_by": {"github": who, "credit_name": name or who}, "stars": rows, **more}


def cand(tic=5, period=3.0, who="ada", epoch_btjd=2000.0, duration_hours=2.0, **more):
    return {"signal": {"tic": tic, "period_days": period, "epoch_btjd": epoch_btjd, "duration_hours": duration_hours}, "submitted_by": {"github": who, "credit_name": who}, "constellation": "ORI", **more}


class Score(unittest.TestCase):
    def run_with(self, logs, candidates=()):
        """logs: list of logs, or of (file name, content), in the order they were merged."""
        with tempfile.TemporaryDirectory() as d:
            for p in ("tasks/open", "logs", "candidates"):
                os.makedirs(f"{d}/{p}")
            def put(path, x):
                with open(f"{d}/{path}", "w") as h:
                    h.write(x if isinstance(x, str) else json.dumps(x))
            for b in ("ORI-001", "ORI-002", "LEO-001"):
                put(f"tasks/open/{b}.json", {"id": b, "constellation": b[:3], "stars": [{"tic": i} for i in range(10)]})
            put("key", {b: {"tic": 0, "period_days": 2.0} for b in ("ORI-001", "ORI-002", "LEO-001")})
            order = []
            for l in logs:
                f, x = l if isinstance(l, tuple) else (l["batch"], l)
                put(f"logs/{f}.json", x); order.append(f"{d}/logs/{f}.json")
            for i, c in enumerate(candidates):
                put(f"candidates/{i}.json", c)
            with contextlib.redirect_stderr(io.StringIO()):
                return score.build(d, f"{d}/key", when=lambda f: order.index(f) if f in order else 0)

    def test_empty(self):
        r = self.run_with([])
        self.assertEqual((r["people"], r["totals"]["stars"], r["batches"]["ORI"]), ([], 0, 2))

    def test_signals_and_finished(self):
        with tempfile.TemporaryDirectory() as d:
            def put(p, x):
                os.makedirs(os.path.dirname(f"{d}/{p}"), exist_ok=True)
                with open(f"{d}/{p}", "w") as h:
                    json.dump(x, h)
            for i, (v, c) in enumerate([(None, None), ({"verdict": None}, None), ({"verdict": "rejected", "reasons": ["FP: off-target", "FA: bad transit shape"]}, None),
                                        ({"verdict": "candidate", "reasons": []}, {}), ({"verdict": "candidate", "reasons": []}, {"sent": "2027-01-01"}), ({"verdict": "candidate", "reasons": []}, {"accepted_by": "TOI"})]):
                put(f"submissions/ORI-001/TIC{i}_P3.0000.json", {"batch": "ORI-001", "search": {"sectors": [1, 2]}, **cand(i, epoch_btjd=2000.5, duration_hours=2)})
                if v:
                    put(f"verdicts/ORI-001_TIC{i}_P3.0000.json", v)
                if c is not None:
                    put(f"candidates/ORI-001_TIC{i}_P3.0000.json", c)
            r = score.signals(d, {"ORI-001": {"stars": [{"tic": 1, "gaia": "12345678901234567890", "sectors": [1, 2], "ccd": [11, 32]}]}})
        self.assertEqual([x["state"] for x in r], ["testing", "testing", "rejected", "candidate", "sent", "accepted"])
        self.assertEqual((r[0]["epoch"], r[0]["hours"], r[0]["sectors"]), (2000.5, 2.0, [1, 2]))
        self.assertEqual([(x.get("gaia"), x.get("ccd")) for x in r[:2]], [(None, None), ("12345678901234567890", [11, 32])])   # the page needs these for faint stars
        self.assertEqual(r[2]["why"], ["the dip comes from a neighboring star", "the dip does not have the shape of a transit"])
        self.assertEqual(self.run_with([log()])["finished"], {"ORI-001": "ada"})

    def test_empty_batch_earns_points(self):
        p = self.run_with([log()])["people"][0]
        self.assertEqual((p["points"], p["rank"], p["founder"], p["home"], p["github"]), (10, "Scout", True, "ORI", "ada"))

    def test_missed_control_earns_nothing(self):
        self.assertEqual(self.run_with([log(period=3.3)])["people"], [])

    def test_harmonic_of_control_is_fine(self):
        self.assertEqual(len(self.run_with([log(period=4.0)])["people"]), 1)

    def test_half_searched_earns_nothing(self):
        self.assertEqual(self.run_with([log(n=5)])["people"], [])

    def test_bare_searched_rows_earn_nothing(self):
        l = log()
        for r in l["stars"][1:]:
            del r["best"]
        self.assertEqual(self.run_with([l])["people"], [])

    def test_copy_under_another_name_earns_nothing(self):
        r = self.run_with([log(who="finder"), ("AAA", log(who="thief"))])
        self.assertEqual([p["name"] for p in r["people"]], ["finder"])

    def test_founder_order_ignores_the_date_in_the_log(self):
        score_founders, score.FOUNDERS = score.FOUNDERS, 1
        try:
            r = self.run_with([log("ORI-002", who="first", finished_at="2030-01-01T00:00:00Z"), log("LEO-001", who="backdated")])
        finally:
            score.FOUNDERS = score_founders
        self.assertEqual({p["name"]: p["founder"] for p in r["people"]}, {"first": True, "backdated": False})

    def test_broken_files_do_not_stop_the_board(self):
        broken = [("ORI-002", "[1, 2]"), ("LEO-001", dict(log("LEO-001"), stars=[None])), ("X", "{not json"), ("Y", log("Y", who=5))]
        self.assertEqual(len(self.run_with([log(), *broken], [{}, [], {"signal": None}])["people"]), 1)

    def test_same_account_any_case(self):
        r = self.run_with([log(who="Ada"), log("LEO-001", who="ada")])
        self.assertEqual((len(r["people"]), r["people"][0]["batches"]), (1, 2))

    def test_candidate_and_accepted(self):
        r = self.run_with([log()], [cand(), cand(tic=6, accepted_by="TOI")])
        self.assertEqual(r["people"][0]["points"], 10 + 200 + 1000)

    def test_same_candidate_twice_counts_once(self):
        self.assertEqual(self.run_with([], [cand(), cand(period=6.0, who="bob")])["totals"]["candidates"], 1)

    def test_name_is_cleaned(self):
        p = self.run_with([log(name="\u2605 a\u202e\n" + "b" * 80)])["people"][0]
        self.assertEqual((len(p["name"]), any(c in p["name"] for c in "\u202e\n\u2605")), (40, False))


if __name__ == "__main__":
    unittest.main()
