import os, sys, unittest
import numpy as np
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools"))
import look


class Look(unittest.TestCase):
    def star(self, odd=.01, even=.01, second=0):
        t = np.arange(2000, 2025, 1 / 72); t = t[(t < 2011) | (t > 2013)]
        n = np.round((t - 2001) / 3).astype(int); away = np.abs(t - 2001 - 3 * n)
        f = 1 - np.where(away < .05, np.where(n % 2, odd, even), 0) - np.where(np.abs(away - 1.5) < .05, second, 0)
        return look.measure(t, f, 3, 2001, .1)

    def test_every_dip_and_gaps(self):
        dips, second = self.star(odd=.004)
        self.assertEqual([k for k, _, d in dips if d is None], [4, 8])      # half in a gap, and past the end
        for k, _, d in dips:
            if d is not None:
                self.assertAlmostEqual(d, 4000 if k % 2 else 10000, delta=1)
        self.assertAlmostEqual(second[0], 0, delta=1)

    def test_second_dip(self):
        self.assertAlmostEqual(self.star(second=.003)[1][0], 3000, delta=1)


if __name__ == "__main__":
    unittest.main()
