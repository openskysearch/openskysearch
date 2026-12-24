import os, sys, unittest
import numpy as np
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "gate"))
try:
    import exoplanet_gate as gate
except ImportError:                                        # the gate needs more packages than the other tools
    gate = None


@unittest.skipIf(gate is None, "gate/requirements.txt is not installed")
class Ephemeris(unittest.TestCase):
    """The gate has to find the dips in years of data from a period measured in two months."""
    period, epoch, days = 3.0, 3508.2, .12

    def stretches(self, starts, depth=.004):
        rng, out = np.random.default_rng(1), []
        for a in starts:
            t = np.arange(a, a + 26, 1 / 72); f = 1 + rng.normal(0, .001, len(t))
            f[self.off(t, self.period, self.epoch) < self.days / 2] -= depth
            out.append((t, f))
        return out

    def off(self, t, p, e):
        return np.abs((t - e + p / 2) % p - p / 2)

    def test_follows_a_rough_period(self):
        starts = [1330, 2070, 2800, 3480, 3507]
        p, e, moved = gate.refine_ephemeris(self.stretches(starts), 3.0012, 3508.21, self.days)
        self.assertTrue(moved)
        n = np.arange(-720, 9)
        self.assertLess(self.off(self.epoch + n * self.period, p, e).max(), .25 * self.days)

    def test_keeps_a_good_period(self):
        self.assertEqual(gate.refine_ephemeris(self.stretches([1330, 3507]), 3.0, 3508.2, self.days), (3.0, 3508.2, False))

    def test_no_data(self):
        self.assertEqual(gate.refine_ephemeris([], 3.0, 3508.2, .1), (3.0, 3508.2, False))


if __name__ == "__main__":
    unittest.main()
