# Open Sky Search exoplanet gate (v0.5.0)

One script, `exoplanet_gate.py`, that takes one transit-like signal on one TESS star and returns a JSON verdict:

- `candidate`: passed every stage and is not already a TOI or CTOI. A human may consider sending it to ExoFOP.
- `known`: passed every stage but matches an existing TOI/CTOI (period, or x2 / x1/2).
- `rejected`: failed or could not run a stage. `reasons` says which.

Stages, in order:
1. **Data**: SPOC 2-min light curves from MAST, falling back to TESS-SPOC then QLP FFI light curves. Detrended with a transit-masked flatten. A period measured in two months of data is slightly off, so before folding years of data the script corrects the period and epoch sector by sector. A given ephemeris that already fits is kept unchanged. The values used are in the report under `data`.
2. **LEO-Vetter 1.2.0**: flux-level false alarm and false positive tests with the package's default thresholds, plus pixel-level centroid tests (difference images; fails if the dip sits more than 15 arcsec off the star). Pixel tests need `transit-diffImage` and `spiceypy`; without them the report says they were skipped.
3. **Faint-star tests** (`faint.py`, only with `--gaia`, see below).
4. **TRICERATOPS 1.1.0**: FPP and NFPP, the median of 5 runs of 1,000,000 draws each. The median is used because single runs sometimes disagree. The run stops early once the verdict can't change, and a signal that hits the time limit is rejected. The listing bar is FPP < 0.5 and NFPP < 1e-3 (Giacalone et al. 2021, "likely planet"). Both are flags (`--max-fpp`, `--max-nfpp`).
5. **Cross-match** against the ExoFOP TOI and CTOI CSVs (cached for 24 h).

Any stage that errors blocks a `candidate` verdict.

## Faint stars (new in v0.5.0)

Stars fainter than about T = 13.5 mostly have no SPOC, TESS-SPOC or QLP light curve. With `--gaia` and the star's Gaia DR3 number, the gate reads TGLC light curves instead (TESS-Gaia Light Curves, Han & Brandt 2023, sectors 1 to 55) and uses the mean of their PSF and aperture flux. Two things change:

- **Noisy days are left out.** Days with more than 2.5 times the star's usual scatter between the dips are dropped. The rule is the same for every star, and the report says how many days it dropped.
- **Five more tests.** Known impostors pass the usual tests too easily on faint stars, so a signal is also rejected if
  - a star within 67 arcsec shows as big a dip, in units of light, in its own light curve,
  - there is a second dip, halfway or at any other moment,
  - the dip fades in some months,
  - the dip is V-shaped (less than 40% of it is flat),
  - the object is larger than 18 Earth radii, or fewer than three dips are clean.

If a faint star fails stage 2 or 3, the gate skips TRICERATOPS, because the answer can't change any more. Without `--gaia` nothing is different from v0.4.3.

Accuracy: 468 known signals on stars fainter than T = 12.5 were split in two. The limits were set on one half and tested once, unchanged, on the other.

| Set (second half) | Result |
|---|---|
| Known false positives | 126 of 128 rejected (98%). The usual flux tests alone let 46 through, the new tests left 12 of those, and the full gate 2: TOI-5131.01 and TOI-6486.01 |
| Confirmed and known planets | 39 of 94 passed the flux and faint-star tests. The full gate ran on 12 of those and passed 10, so about 35% pass overall (an estimate) |

In a trial on 17,403 stars (T = 13.3 to 14.8), 357 were flagged and one passed the full gate: TIC 21015230. Another team had published it a month earlier.

## Run

```
pip install -r requirements.txt
python exoplanet_gate.py --tic 89020549 --period 2.10968 --epoch 1326.9 --duration 2.134 --out results/
```
For a faint star, add `--gaia` and its Gaia number. Every star in `tasks/` has one, and `python tools/look.py logs/XXX-000.json` prints the whole command for each flagged star.

Epoch is BTJD (BJD - 2457000); duration is hours. `--draws` (default 1000000) and `--runs` (default 5) control TRICERATOPS. A faint signal that fails an early test is done in about a minute. One that reaches TRICERATOPS takes from ten minutes to over an hour. Downloads are kept in `~/.openskysearch_cache`; `--cache` puts them somewhere else.

Network hosts it needs: mast.stsci.edu, archive.stsci.edu, mastresolver.stsci.edu, gea.esac.esa.int, exofop.ipac.caltech.edu.

## Accuracy on brighter stars (v0.4.2, fresh test, finished 2026-12-23)

This test used precise published periods. v0.4.3 only adds the period correction above; the tests and limits are the same, also in v0.5.0 without `--gaia`.

100 signals from ExoFOP (50 confirmed or known planets, 50 false positives, seed 43), none of them used to tune the rules.

| Set | Result | Couldn't be vetted |
|---|---|---|
| Known false positives | 48 of 49 rejected (98%) | 1 (TOI-775.01) |
| Confirmed planets | 29 of 48 passed (60%) | 2 (TOI-4455.01, TOI-1444.01) |

- The one that slipped through, TOI-623.01, is a spectroscopic binary. A light curve alone can't show that. The gate marks it "known", so it would not be listed as new.
- The first test, on signals also used for tuning, gave 49 of 50 (98%) and 28 of 50 (56%).
- Six signals had no star size, mass or temperature in the TIC and got a placeholder FPP. One of them is a planet (TOI-1267.01), rejected only for that reason.

## Known issues
- TOI-349.01 gave exactly the same FPP (0.833) in all 5 runs. TIC has no stellar parameters for it, so TRICERATOPS likely fell into a degenerate case. Check on the benchmark how often this happens.
- On Linux, `requirements-ci.txt` holds the exact versions that were tested. TRICERATOPS 1.1.0 needs setuptools below 81.
- When TIC lacks Teff/logg/mass/radius (common for binaries), the script uses Sun-like fallback values and records that in `errors`.
- Difference images fail for some sectors; the pixel test uses the sectors that work and records which ran.
- astroquery 0.4.12 calls MAST's name resolver over plain http; the script upgrades that to https so it works behind https-only proxies.
