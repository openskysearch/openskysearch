import os, sys, unittest
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, "..", "gate"), os.path.join(HERE, "..", "tools")]
import faint, search_batch
from score import plain

P, E, D = 3.21, 2001.3, 0.12


def star(depth=.01, half=0, sharp=False, fade=1.0, noise=.001):
    """Three TESS months, 10 minutes a point, with dips of about three hours."""
    t = np.concatenate([np.arange(a, a + 26, 1 / 144) for a in (2000, 2030, 2060)])
    n = np.round((t - E) / P)
    x = np.abs(t - E - n * P)
    dip = np.clip(1 - x / (D / 2), 0, 1) if sharp else np.clip((D / 2 - x) / .01, 0, 1)
    f = 1 - depth * dip * np.where(t > 2055, fade, 1) + np.random.default_rng(1).normal(0, noise, len(t))
    return t, f - half * (np.abs(x - P / 2) < D / 2)


class Faint(unittest.TestCase):
    def reasons(self, near=(), radius=10, **k):
        return faint.problems(faint.shape(*star(**k), P, E, D), list(near), radius)

    def test_planet_passes(self):
        self.assertEqual(self.reasons(), [])

    def test_impostors(self):
        self.assertIn("TGLC: second dip", self.reasons(half=.003))
        self.assertIn("TGLC: V-shaped dip", self.reasons(sharp=True))
        self.assertIn("TGLC: dip fades in some months", self.reasons(fade=.3))
        self.assertIn("TGLC: radius too large (21.0 Earth radii)", self.reasons(radius=21))
        self.assertEqual(self.reasons(near=[{"tic": 7, "ratio": 3.0, "sigma": 12.0}]), ["TGLC: neighbor TIC 7 shows as big a dip"])
        self.assertEqual(self.reasons(near=[{"tic": 7, "ratio": .1, "sigma": -9.0}]), [])

    def test_no_data(self):
        t, f = star()
        self.assertIsNone(faint.shape(t[:300], f[:300], P, E, D))
        self.assertEqual(faint.problems(None, None, 5), ["TGLC: too few clean dips"])

    def test_every_reason_has_plain_words(self):
        for r in ("neighbor TIC 7 shows as big a dip", "second dip", "dip fades in some months", "V-shaped dip", "radius too large (21.0 Earth radii)", "too few clean dips"):
            self.assertEqual(len(plain(["TGLC: " + r])), 1, r)

    def test_address(self):
        s = {"tic": 1, "gaia": "2258571744458082432", "sectors": [40, 41], "ccd": [32, 21]}
        self.assertEqual(search_batch.address(s, 41), faint.tglc_url(2258571744458082432, 41, 2, 1))
        self.assertIn("/s0041/cam2-ccd1/0022/5857/1744/4580/", search_batch.address(s, 41))


if __name__ == "__main__":
    unittest.main()
