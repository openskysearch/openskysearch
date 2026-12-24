#!/usr/bin/env python3
"""Open Sky Search exoplanet vetting gate.

Runs one transit-like signal on one TESS target through three stages and
writes a JSON verdict. With --gaia it reads TGLC light curves, for stars too
faint for the usual ones, and runs the extra tests in faint.py after stage 1.

  1. LEO-Vetter flux-level tests (false alarm "FA" and false positive "FP"
     checks), plus pixel-level centroid tests when transit-diffImage is
     installed.
  2. TRICERATOPS false positive probability (FPP) and nearby false positive
     probability (NFPP).
  3. Cross-match against the ExoFOP TOI and CTOI lists.

A signal is listed as a "candidate" only if it passes every stage and is not
already a TOI or CTOI. Nothing here calls anything a planet: the gate only
says whether a signal is worth a human sending to ExoFOP.

Example (TOI-270 c, a known planet):
  python exoplanet_gate.py --tic 259377017 --period 5.66 --epoch 1461.01 \
      --duration 2.1 --out results/
Epoch is in BTJD (BJD - 2457000). Duration is in hours.
"""

import argparse
import io
import json
import os
import sys
import time
import traceback
from datetime import datetime, timezone

import numpy as np
import pandas as pd
import requests

import faint

GATE_VERSION = "0.5.0"

# Defaults. These are Open Sky Search policy, not physics: change them only after
# the benchmark says to, and record the change in the output.
DEFAULTS = {
    # Giacalone et al. 2021: FPP < 0.5 and NFPP < 1e-3 is a "likely planet";
    # FPP < 0.015 and NFPP < 1e-3 is "validated". Open Sky Search lists candidates,
    # never validations, so the looser line is the listing bar.
    "max_fpp": 0.5,
    "max_nfpp": 1e-3,
    # Period match tolerance for the TOI/CTOI cross-match (fractional).
    "period_tol": 0.01,
    "triceratops_draws": 1_000_000,  # 1e5 gave runs that disagreed on TOI-132.01
    "triceratops_runs": 5,
    # Pixel tests and TRICERATOPS download a TessCut cutout per sector. Stars
    # near the ecliptic poles have 30+ sectors, so use only the latest few.
    "max_pixel_sectors": 4,
    # Wall-clock budget for all TRICERATOPS runs of one signal. Benchmark
    # (2026-12-14): some stars took >2 h for 5 x 1e6 draws, on SPOC and FFI
    # stars alike. Past the budget the gate stops and rejects, never guesses.
    "triceratops_budget_min": 75,
    # Hard wall-clock limit for the whole TRICERATOPS stage. It runs in a
    # child process that is killed at this limit, because the budget above is
    # only checked between runs and one run hung for 2 h (TOI-1584.01).
    "triceratops_hard_limit_min": 100,
    # Light curves for LEO-Vetter: use only the latest N sectors. Stars with
    # 35+ sectors (TOI-1347.01, TOI-804.01) stalled LEO-Vetter for 2 h.
    "max_lc_sectors": 12,
    # The verdict uses the MEDIAN of the TRICERATOPS runs. On bright signals a
    # single rare simulated scenario can swing one run's FPP to ~1 (seen on
    # confirmed planets); the median ignores that one outlier. Benchmark
    # (2026-12-13): median rule passed 22/44 planets vs 18/44 for the old
    # mean + std<0.1 rule, with the same 1/30 false positives let through.
}

TOI_URL = "https://exofop.ipac.caltech.edu/tess/download_toi.php?sort=toi&output=csv"
CTOI_URL = "https://exofop.ipac.caltech.edu/tess/download_ctoi.php?sort=ctoi&output=csv"


def _https_mast_resolver():
    """astroquery 0.4.12 calls MAST's name resolver over plain http. Some
    networks (proxies, CI runners) only pass https, so upgrade the scheme.
    Harmless where http works too."""
    try:
        from astroquery.mast import utils as mu
        orig = mu._simple_request

        def _req(url, params=None):
            if url.startswith("http://"):
                url = "https://" + url[len("http://"):]
            return orig(url, params)

        mu._simple_request = _req
    except Exception:
        pass


_https_mast_resolver()


def log(msg):
    print(f"[gate] {msg}", file=sys.stderr, flush=True)


# --------------------------------------------------------------------------
# Data
# --------------------------------------------------------------------------

def tic_params(tic):
    """Stellar parameters from TIC v8.2 at MAST."""
    from astroquery.mast import Catalogs

    row = Catalogs.query_criteria(catalog="Tic", ID=int(tic)).to_pandas().iloc[0]

    def val(key, default=np.nan):
        v = row.get(key, default)
        try:
            v = float(v)
        except (TypeError, ValueError):
            return default
        return default if not np.isfinite(v) else v

    teff, logg = val("Teff"), val("logg")
    rad, mass = val("rad"), val("mass")
    star = {
        "tic": int(tic),
        "ra": val("ra"),
        "dec": val("dec"),
        "Tmag": val("Tmag"),
        "Teff": teff,
        "e_Teff": val("e_Teff", 100.0),
        "logg": logg,
        "rad": rad,
        "e_rad": val("e_rad", 0.1 * rad if np.isfinite(rad) else np.nan),
        "mass": mass,
        "e_mass": val("e_mass", 0.1 * mass if np.isfinite(mass) else np.nan),
        "rho": val("rho"),
        "lumclass": str(row.get("lumclass", "")),
    }
    if not np.isfinite(star["rho"]) and np.isfinite(rad) and np.isfinite(mass):
        star["rho"] = mass / rad**3  # solar units, as TIC uses
    missing = [k for k in ("Teff", "logg", "rad", "mass") if not np.isfinite(star[k])]
    # TIC leaves these blank for many binaries and giants. Fall back to a
    # Sun-like star so the flux tests still run; the report records it, and
    # derived radius/density tests should be read with care.
    fallback = {"Teff": 5778.0, "e_Teff": 500.0, "logg": 4.44, "rad": 1.0,
                "e_rad": 0.3, "mass": 1.0, "e_mass": 0.3}
    for k, v in fallback.items():
        if not np.isfinite(star[k]):
            star[k] = v
    if not np.isfinite(star["rho"]):
        star["rho"] = star["mass"] / star["rad"] ** 3
    return star, missing


def _binned(lc, width=1 / 72):
    """20-minute points, each stretch between data gaps divided by a running 1.2-day median."""
    t, f = np.asarray(lc.time.value, float), np.asarray(lc.flux.value, float)
    k, inv = np.unique(np.floor(t / width).astype(int), return_inverse=True)
    n = np.bincount(inv)
    t, f = np.bincount(inv, t) / n, np.bincount(inv, f) / n
    out = []
    for seg in np.split(np.arange(len(t)), np.where(np.diff(t) > 0.5)[0] + 1):
        if len(seg) >= 36:
            b = f[seg]
            out.append((t[seg], b / [np.median(b[max(0, i - 43):i + 44]) for i in range(len(b))]))
    return [np.concatenate(x) for x in zip(*out)] if out else [np.empty(0), np.empty(0)]


def _dip_snr(t, f, period, epoch, dur_days):
    """How strongly the box at this period and epoch stands out, in units of the scatter."""
    away = np.abs((t - epoch + period / 2) % period - period / 2)
    inside = away < dur_days / 2
    n = inside.sum()
    return -np.inf if n < 3 else (1 - f[inside].mean()) * np.sqrt(n)


def refine_ephemeris(parts, period, epoch, dur_days):
    """Follow the signal from the data nearest its epoch out to all other sectors.

    A period measured in one or two months of data is a little off. Added up over
    years that puts the dips in the wrong place, and every later test then looks
    at the wrong moments. So period and epoch are fitted to the nearest data
    first, and again each time data further away is added. If the ephemeris that
    was given already explains all the data (nearly) as well, it is kept as it is.
    Returns period, epoch and whether they were changed.
    """
    parts = sorted((p for p in parts if len(p[0])), key=lambda p: max(p[0].min() - epoch, epoch - p[0].max(), 0))
    if not parts:
        return period, epoch, False
    P, E = period, epoch
    t, f, slack = np.empty(0), np.empty(0), 0.0
    while parts:
        first = not len(t)
        gap = lambda p: 0 if first else max(p[0].min() - t.max(), t.min() - p[0].max(), 0)
        parts.sort(key=lambda p: gap(p) if not first else max(p[0].min() - epoch, epoch - p[0].max(), 0))
        nt, nf = np.concatenate([t, parts[0][0]]), np.concatenate([f, parts[0][1]])
        parts = parts[1:]
        mid = E + P * np.round(((nt if first else t).mean() - E) / P)
        cycles = max(1.0, np.abs(nt - mid).max() / P)
        if first:
            slack = 0.5 * dur_days / cycles
        reach = min(slack, 0.5 * P / cycles)           # beyond half a period the phases repeat
        step = 0.1 * dur_days / cycles
        n = int(np.ceil(reach / step))
        best = (-np.inf, P, mid)
        for k in sorted(range(-n, n + 1), key=abs):    # nearest first, so a tie keeps the smaller change
            for e in mid + np.arange(-5, 6) * 0.1 * dur_days:
                s = _dip_snr(nt, nf, P + k * step, e, dur_days)
                if s > best[0] * (1 + 1e-9) or best[0] == -np.inf:
                    best = (s, P + k * step, e)
        _, P, E = best
        t, f = nt, nf
        slack = 0.3 * dur_days / max(1.0, np.ptp(t) / 2 / P)
    if _dip_snr(t, f, period, epoch, dur_days) >= 0.9 * _dip_snr(t, f, P, E, dur_days):
        return period, epoch, False
    return float(P), float(E + P * np.round((epoch - E) / P)), True


def light_curve(tic, epoch, period, dur_days, author="SPOC"):
    """Download and detrend TESS light curves; returns time, raw, flux, err,
    sectors, author, and the period and epoch that fit these sectors best.

    Tries SPOC 2-min first, then TESS-SPOC and QLP FFI light curves, which is
    where stars skipped by the 2-min pipeline live. A source that covers the
    epoch comes first, because that is where the signal was seen.
    """
    import lightkurve as lk

    def off(res):
        """Days between the epoch and each light curve, 0 if it lies inside."""
        a, b = (np.asarray(res.table[k], dtype=float) - 56999.5 for k in ("t_min", "t_max"))
        return np.maximum(np.maximum(a - epoch, epoch - b), 0)

    authors = [author] + [a for a in ("SPOC", "TESS-SPOC", "QLP") if a != author]
    found = [(a, lk.search_lightcurve(f"TIC {tic}", mission="TESS", author=a)) for a in authors]
    found = [(a, r) for a, r in found if len(r)]
    found.sort(key=lambda x: off(x[1]).min() > 1)      # stable: the usual order otherwise
    for auth, res in found:
        if auth == "SPOC":
            # Keep one cadence per sector (prefer 120 s) to avoid duplicates.
            two_min = res[np.isclose(res.exptime.value, 120)]
            res = two_min if len(two_min) else res
        cap = DEFAULTS["max_lc_sectors"]
        if len(res) > cap:
            try:
                if off(res).min() < off(res[np.argsort(np.asarray(res.table["sequence_number"], dtype=float))[-cap:]]).min():
                    res = res[np.sort(np.argsort(off(res), kind="stable")[:cap])]
                    log(f"the epoch is not in the latest {cap} sectors, using the nearest ones")
                seq = np.asarray(res.table["sequence_number"], dtype=float)
                res = res[np.argsort(seq)[-cap:]]
            except Exception:
                res = res[-cap:]
            log(f"using latest {cap} sectors only")
        log(f"{len(res)} {auth} light curve(s) found")
        lcc = res.download_all(quality_bitmask="default")
        if lcc is None or len(lcc) == 0:
            continue
        times, raws, fluxes, errs, sectors = [], [], [], [], []
        lcs = [lc.remove_nans().normalize() for lc in lcc]
        lcs = [lc for lc in lcs if len(lc) >= 100]
        given = period, epoch
        period, epoch, moved = refine_ephemeris([_binned(lc) for lc in lcs], period, epoch, dur_days)
        if moved:
            log(f"ephemeris refined: period {given[0]} -> {period:.6f} d, epoch {given[1]} -> {epoch:.4f}")
        for lc in lcs:
            sectors.append(int(lc.meta.get("SECTOR")))
            mask = lc.create_transit_mask(period=period, transit_time=epoch,
                                          duration=3 * dur_days)
            # Window ~3x the duration, at least 0.5 d, odd number of cadences.
            cad = np.nanmedian(np.diff(lc.time.value))
            wl = int(max(0.5, 3 * 3 * dur_days) / cad) | 1
            flat = lc.flatten(window_length=wl, mask=mask)
            times.append(lc.time.value)
            raws.append(lc.flux.value)
            fluxes.append(flat.flux.value)
            errs.append(flat.flux_err.value)
        if times:
            t = np.concatenate(times)
            order = np.argsort(t)
            out = [np.asarray(np.concatenate(x), dtype=float)[order]
                   for x in (times, raws, fluxes, errs)]
            good = np.all([np.isfinite(x) for x in out], axis=0)
            return (*[x[good] for x in out], sorted(set(sectors)), auth, period, epoch)
    raise RuntimeError(f"No usable TESS light curves for TIC {tic}")


# --------------------------------------------------------------------------
# Stage 1: LEO-Vetter
# --------------------------------------------------------------------------

def run_leo(tic, t, raw, flux, err, period, epoch, dur_days, star, sectors,
            run_pixel, workdir):
    from leo_vetter.main import TCELightCurve
    from leo_vetter.stellar import quadratic_ldc
    from leo_vetter import thresholds as th

    u1, u2 = quadratic_ldc(star["Teff"], star["logg"])
    leo_star = dict(star, u1=float(u1), u2=float(u2))
    tlc = TCELightCurve(tic, t, raw, flux, err, period, epoch, dur_days)
    tlc.compute_flux_metrics(leo_star, verbose=False)

    pixel_status = "not run"
    if run_pixel:
        try:
            import transitDiffImage  # noqa: F401
            from leo_vetter.pixel import pixel_vetting
            tdi_dir = os.path.join(workdir, "tdi")
            os.makedirs(tdi_dir, exist_ok=True)  # transitDiffImage does not create it
            pixel_vetting(tlc, star, sectors[-DEFAULTS["max_pixel_sectors"]:],
                          tdi_dir=tdi_dir)
            pixel_status = ("ran" if np.isfinite(tlc.metrics.get("offset_qual", np.nan))
                            else "ran, no usable difference image")
        except ImportError as e:
            pixel_status = f"skipped: pixel-test dependency missing ({e.name})"
        except Exception as e:  # pixel stage failure is recorded, not fatal
            pixel_status = f"failed: {e!r}"

    def failures(case):
        tests = {"FA": [th.weak, th.invalid_transits, th.bad_shape, th.non_unique,
                        th.chases, th.dmm, th.single_event, th.bad_fit,
                        th.sinusoidal, th.unphysical_duration, th.asymmetric,
                        th.chi, th.data_gapped],
                 "FP": [th.odd_even, th.vshaped, th.large, th.secondary]}[case]
        if case == "FP" and np.isfinite(tlc.metrics.get("offset_qual", np.nan)):
            tests.append(th.offset)
        out = []
        for test in tests:
            flag, message = test(tlc.metrics, th._default_thresholds)
            if bool(flag):
                out.append(message)
        return out

    fa, fp = failures("FA"), failures("FP")
    keep = ["MES", "N_transit", "SHP", "dep", "transit_per", "transit_epo",
            "transit_dur", "transit_RpRs", "transit_b", "Rp", "offset_qual",
            "offset_mean"]
    metrics = {k: _num(tlc.metrics.get(k)) for k in keep if k in tlc.metrics}
    return {
        "passed": not fa and not fp,
        "false_alarm_failures": fa,
        "false_positive_failures": fp,
        "pixel_tests": pixel_status,
        "metrics": metrics,
        "depth": float(tlc.metrics["dep"]),
    }


# --------------------------------------------------------------------------
# Stage 2: TRICERATOPS
# --------------------------------------------------------------------------

def run_triceratops(tic, t, flux, err, period, epoch, dur_days, depth,
                    sectors, draws, runs, cache_dir, max_fpp, max_nfpp,
                    budget_min):
    import triceratops.triceratops as tr

    target = tr.target(ID=int(tic),
                       sectors=np.array(sectors[-DEFAULTS["max_pixel_sectors"]:]),
                       lightkurve_cache_dir=cache_dir)
    # SPOC apertures where they exist; otherwise TRICERATOPS default.
    try:
        aps = target.get_spoc_apertures()
    except Exception:
        aps = None
    # FFI-only stars (QLP, TESS-SPOC) have no SPOC aperture for some or all
    # sectors; get_spoc_apertures() returns None entries for those, which
    # calc_depths() rejects. Fall back to TRICERATOPS' default apertures.
    if aps is not None and any(ap is None for ap in aps):
        aps = None
    td = time.time()
    target.calc_depths(tdepth=depth, all_ap_pixels=aps)
    depths_s = round(time.time() - td, 1)

    phase = (t - epoch + 0.5 * period) % period - 0.5 * period
    win = np.abs(phase) < 2 * dur_days
    ft, ff = phase[win], flux[win]
    # Bin to ~10 min to keep the fit fast and the noise estimate honest.
    nb = max(50, int((ft.max() - ft.min()) / (10 / 1440)))
    edges = np.linspace(ft.min(), ft.max(), nb + 1)
    idx = np.digitize(ft, edges) - 1
    bt = np.array([ft[idx == i].mean() for i in range(nb) if np.any(idx == i)])
    bf = np.array([ff[idx == i].mean() for i in range(nb) if np.any(idx == i)])
    oot = np.abs(bt) > 0.75 * dur_days
    sig = float(np.std(bf[oot])) if oot.sum() > 5 else float(np.median(err))

    # TRICERATOPS is a Monte Carlo calculation and a single run can put all
    # the probability on whichever scenario got the luckiest draw. Its authors
    # recommend repeating it, so run it several times and use the mean.
    # Early stop: the verdict only needs to know which side of each threshold
    # the median lies on. Once a strict majority of the planned runs fall on
    # one side for BOTH FPP and NFPP, further runs cannot change the verdict.
    need = runs // 2 + 1
    def decided():
        for vals, lim in ((fpps, max_fpp), (nfpps, max_nfpp)):
            below = sum(v < lim for v in vals)
            if below < need and len(vals) - below < need:
                return False
        return True

    fpps, nfpps, scen, run_s = [], [], [], []
    stop_reason = "all runs"
    t0 = time.time()
    for i in range(runs):
        if fpps and decided():
            stop_reason = "verdict decided"
            break
        if (time.time() - t0) / 60 > budget_min:
            stop_reason = "time budget"
            break
        ts = time.time()
        target.calc_probs(time=bt, flux_0=bf, flux_err_0=sig, P_orb=period,
                          N=draws, parallel=True, verbose=0)
        fpps.append(float(target.FPP))
        nfpps.append(float(target.NFPP))
        probs = target.probs[["scenario", "prob"]].groupby("scenario").prob.sum()
        scen.append(probs)
        run_s.append(round(time.time() - ts, 1))
        log(f"TRICERATOPS run {i + 1}/{runs}: FPP={fpps[-1]:.3g} NFPP={nfpps[-1]:.3g}")
    if stop_reason == "time budget" and not decided():
        raise RuntimeError(f"TRICERATOPS exceeded {budget_min} min budget after "
                           f"{len(fpps)} runs without a decided verdict")
    mean_probs = pd.concat(scen, axis=1).mean(axis=1)
    return {
        "FPP": float(np.median(fpps)),
        "FPP_mean": float(np.mean(fpps)),
        "FPP_std": float(np.std(fpps)),
        "NFPP": float(np.median(nfpps)),
        "NFPP_mean": float(np.mean(nfpps)),
        "NFPP_std": float(np.std(nfpps)),
        "FPP_runs": fpps,
        "NFPP_runs": nfpps,
        "scenario_probs_mean": {k: round(float(v), 6) for k, v in mean_probs.items()},
        "n_draws": draws,
        "n_runs_planned": runs,
        "n_runs": len(fpps),
        "stop_reason": stop_reason,
        "depths_s": depths_s,
        "run_s": run_s,
        "flux_err_used": sig,
        "apertures": "default" if aps is None else "spoc",
    }


def _tri_worker(q, args):
    try:
        q.put(("ok", run_triceratops(*args)))
    except Exception as e:
        q.put(("err", repr(e)))


def _kill_tree(pid):
    try:
        import psutil
        parent = psutil.Process(pid)
        for c in parent.children(recursive=True):
            c.kill()
        parent.kill()
        return
    except Exception:
        pass
    if os.name == "nt":
        import subprocess
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)],
                       capture_output=True)
    else:
        try:
            os.kill(pid, 9)
        except Exception:
            pass


def run_triceratops_limited(args, limit_min):
    """Run TRICERATOPS in a child process and kill it at limit_min."""
    import multiprocessing as mp
    import queue
    ctx = mp.get_context("spawn")
    q = ctx.Queue()
    p = ctx.Process(target=_tri_worker, args=(q, args))
    p.start()
    deadline = time.time() + 60 * limit_min
    res = None
    while time.time() < deadline:
        try:
            res = q.get(timeout=10)
            break
        except queue.Empty:
            if not p.is_alive():
                break
    if res is None:
        if p.is_alive():
            _kill_tree(p.pid)
            p.join(10)
            raise RuntimeError(f"TRICERATOPS killed at hard limit {limit_min} min")
        raise RuntimeError(f"TRICERATOPS child exited with code {p.exitcode}")
    p.join(30)
    if res[0] == "err":
        raise RuntimeError(res[1])
    return res[1]


# --------------------------------------------------------------------------
# Stage 3: TOI / CTOI cross-match
# --------------------------------------------------------------------------

def load_list(url, cache_path, max_age_h=24):
    if os.path.exists(cache_path) and time.time() - os.path.getmtime(cache_path) < max_age_h * 3600:
        return pd.read_csv(cache_path, comment="#")
    r = requests.get(url, timeout=120)
    r.raise_for_status()
    with open(cache_path, "w", encoding="utf-8") as f:
        f.write(r.text)
    return pd.read_csv(io.StringIO(r.text), comment="#")


def crossmatch(tic, period, tol, cache_dir):
    os.makedirs(cache_dir, exist_ok=True)
    out = {"toi_matches": [], "ctoi_matches": [], "same_star_other_period": []}
    for name, url, idcol in (("toi", TOI_URL, "TOI"), ("ctoi", CTOI_URL, "CTOI")):
        df = load_list(url, os.path.join(cache_dir, f"{name}.csv"))
        ticcol = "TIC ID" if "TIC ID" in df.columns else "TIC"
        pcol = next(c for c in df.columns if c.lower().startswith("period (days)"))
        rows = df[df[ticcol].astype("Int64") == int(tic)]
        for _, r in rows.iterrows():
            p = float(r[pcol]) if pd.notna(r[pcol]) else np.nan
            rec = {"list": name.upper(), "id": str(r[idcol]), "period": p,
                   "disposition": str(r.get("TFOPWG Disposition", r.get("User Disposition", "")))}
            # Match the period or a simple harmonic (x2, x1/2).
            if np.isfinite(p) and any(abs(period * k / p - 1) < tol for k in (1, 2, 0.5)):
                out[f"{name}_matches"].append(rec)
            else:
                out["same_star_other_period"].append(rec)
    out["is_known"] = bool(out["toi_matches"] or out["ctoi_matches"])
    return out


# --------------------------------------------------------------------------

def _num(v):
    try:
        v = float(v)
        return v if np.isfinite(v) else None
    except (TypeError, ValueError):
        return None


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--tic", type=int, required=True)
    ap.add_argument("--period", type=float, required=True, help="days")
    ap.add_argument("--epoch", type=float, required=True, help="BTJD")
    ap.add_argument("--duration", type=float, required=True, help="hours")
    ap.add_argument("--gaia", type=int, help="Gaia DR3 number: use TGLC light curves and the extra tests for faint stars")
    ap.add_argument("--out", default="results")
    ap.add_argument("--cache", default=os.path.expanduser("~/.openskysearch_cache"))
    ap.add_argument("--max-fpp", type=float, default=DEFAULTS["max_fpp"])
    ap.add_argument("--max-nfpp", type=float, default=DEFAULTS["max_nfpp"])
    ap.add_argument("--draws", type=int, default=DEFAULTS["triceratops_draws"])
    ap.add_argument("--runs", type=int, default=DEFAULTS["triceratops_runs"],
                    help="independent TRICERATOPS runs to average")
    ap.add_argument("--tri-budget", type=float,
                    default=DEFAULTS["triceratops_budget_min"],
                    help="minutes allowed for all TRICERATOPS runs")
    ap.add_argument("--no-pixel", action="store_true", help="skip pixel-level tests")
    ap.add_argument("--no-triceratops", action="store_true",
                    help="debug only: the verdict is then never 'candidate'")
    a = ap.parse_args()

    os.makedirs(a.out, exist_ok=True)
    dur_days = a.duration / 24
    report = {
        "gate_version": GATE_VERSION,
        "run_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "input": {"tic": a.tic, "period_days": a.period, "epoch_btjd": a.epoch,
                  "duration_hours": a.duration, **({"gaia": str(a.gaia)} if a.gaia else {})},
        "policy": {"max_fpp": a.max_fpp, "max_nfpp": a.max_nfpp,
                   "fpp_statistic": "median", "triceratops_runs": a.runs,
                   "triceratops_early_stop": True,
                   "triceratops_budget_min": a.tri_budget,
                   "triceratops_hard_limit_min": DEFAULTS["triceratops_hard_limit_min"],
                   "max_lc_sectors": DEFAULTS["max_lc_sectors"],
                   "max_pixel_sectors": DEFAULTS["max_pixel_sectors"],
                   "period_tol": DEFAULTS["period_tol"]},
        "stages": {},
        "errors": [],
    }

    def stage(name, fn):
        log(f"stage: {name}")
        try:
            report["stages"][name] = fn()
        except Exception as e:
            report["stages"][name] = {"error": repr(e)}
            report["errors"].append(f"{name}: {e!r}")
            log(traceback.format_exc())
        return report["stages"][name]

    star, missing = tic_params(a.tic)
    report["star"] = {k: (_num(v) if k != "lumclass" else v) for k, v in star.items()}
    if missing:
        report["errors"].append(f"TIC is missing {missing}; used Sun-like fallback values, so derived-parameter tests are unreliable")

    noisy = None
    if a.gaia:
        t, raw, flux, err, sectors, author, period, epoch, noisy = faint.light_curve(
            a.tic, a.gaia, star["ra"], star["dec"], a.epoch, a.period, dur_days, refine_ephemeris, _binned,
            DEFAULTS["max_lc_sectors"], log)
    else:
        t, raw, flux, err, sectors, author, period, epoch = light_curve(a.tic, a.epoch, a.period, dur_days)
    report["data"] = {"author": author, "sectors": sectors, "n_cadences": int(len(t)),
                      "period_days": period, "epoch_btjd": epoch, "ephemeris_refined": (period, epoch) != (a.period, a.epoch),
                      **({} if noisy is None else {"noisy_days_left_out": noisy})}

    leo = stage("leo_vetter", lambda: run_leo(a.tic, t, raw, flux, err, period,
                                              epoch, dur_days, star, sectors,
                                              not a.no_pixel, a.out))
    extra = None
    if a.gaia and "depth" in leo:
        extra = stage("faint_star_tests", lambda: faint.run(a.tic, a.gaia, star["ra"], star["dec"], star["Tmag"], t, flux,
                                                            period, epoch, dur_days, leo["metrics"].get("Rp")))
    # On faint stars most signals fail here, and nothing after this can save them.
    done = extra is not None and "error" not in extra and not (leo["passed"] and extra["passed"])
    if done:
        log("already rejected, so TRICERATOPS is not needed")
    elif not a.no_triceratops and "depth" in leo:
        stage("triceratops", lambda: run_triceratops_limited(
            (a.tic, t, flux, err, period, epoch, dur_days, max(leo["depth"], 1e-6),
             sectors, a.draws, a.runs, a.cache, a.max_fpp, a.max_nfpp,
             a.tri_budget), DEFAULTS["triceratops_hard_limit_min"]))
    xm = stage("crossmatch", lambda: crossmatch(a.tic, a.period, DEFAULTS["period_tol"],
                                                a.cache))

    # Verdict. Any stage that errored or did not run blocks listing.
    tri = report["stages"].get("triceratops", {})
    reasons = []
    if not leo.get("passed", False):
        reasons += leo.get("false_alarm_failures", []) + leo.get("false_positive_failures", [])
        if "error" in leo:
            reasons.append("LEO-Vetter stage errored")
    if extra is not None:
        reasons += extra.get("failures", ["faint-star tests errored"])
    if done:
        pass
    elif "FPP" not in tri:
        reasons.append("TRICERATOPS did not run")
    else:
        if tri["FPP"] >= a.max_fpp:
            reasons.append(f"FPP {tri['FPP']:.3f} >= {a.max_fpp}")
        if tri["NFPP"] >= a.max_nfpp:
            reasons.append(f"NFPP {tri['NFPP']:.2e} >= {a.max_nfpp}")
    if not str(leo.get("pixel_tests", "")).startswith("ran"):
        report["errors"].append(f"pixel tests {leo.get('pixel_tests')}")

    if reasons:
        verdict = "rejected"
    elif "error" in xm:
        verdict = "rejected"
        reasons.append("cross-match errored")
    elif xm["is_known"]:
        verdict = "known"  # passes the gate but is already a TOI/CTOI
    else:
        verdict = "candidate"
    report["verdict"] = verdict
    report["reasons"] = reasons

    path = os.path.join(a.out, f"TIC{a.tic}_P{a.period:.4f}.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2, default=str)
    log(f"verdict: {verdict} {reasons} -> {path}")
    print(json.dumps({"verdict": verdict, "reasons": reasons, "file": path}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
