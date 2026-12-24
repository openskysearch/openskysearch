"""Extra parts of the gate for faint stars: TGLC light curves and five more tests.

TGLC (TESS-Gaia Light Curves, Han & Brandt 2023, MAST) covers stars down to
T = 16 that have no SPOC, TESS-SPOC or QLP light curve, in sectors 1 to 55.
Impostors slip through the usual tests more easily on such stars, so a signal
measured on TGLC data also has to pass the tests in `problems`. The limits in
RULES were set on one half of 468 known signals and then checked, unchanged, on
the other half. See gate/README.md for the numbers.
"""
import io
import json
import time
import urllib.error
import urllib.parse
import urllib.request

import numpy as np

SECTORS = range(1, 56)
RULES = {
    "neighbor_ratio": 0.5,      # a neighbour's own dip, as a share of the target's, both in units of light
    "neighbor_sigma": -2.0,     # ... and not clearly smaller than the target's
    "half_snr": 2.5,            # a second dip halfway between two dips
    "second_snr": 4.0,          # a second dip at any other moment
    "month_min": 0.6,           # the shallowest month, as a share of the usual depth
    "flat_min": 0.4,            # flat part of the dip, as a share of its length
    "max_radius": 18.0,         # Earth radii
}
NOISY_DAY = 2.5                 # days with this many times the star's usual scatter are left out


def _get(url, data=None, tries=5):
    """The answer as bytes, None if the file does not exist, or RuntimeError."""
    for k in range(tries):
        try:
            with urllib.request.urlopen(url, data=data, timeout=60) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
        except OSError:
            pass
        time.sleep(2 * 2 ** k)
    raise RuntimeError("the archive did not answer")


def where(tic, ra, dec):
    """[(sector, camera, ccd)] for every sector with TGLC data that covers this position."""
    from tess_stars2px import tess_stars2px_function_entry
    r = tess_stars2px_function_entry(tic, ra, dec)
    return sorted((int(s), int(c), int(k)) for s, c, k in zip(r[3], r[4], r[5]) if int(s) in SECTORS)


def tglc_url(gaia, sector, camera, ccd):
    p = f"{int(gaia):021d}"
    return (f"https://archive.stsci.edu/hlsps/tglc/s{sector:04d}/cam{camera}-ccd{ccd}/{p[:4]}/{p[4:8]}/{p[8:12]}/{p[12:16]}/"
            f"hlsp_tglc_tess_ffi_gaiaid-{int(gaia)}-s{sector:04d}-cam{camera}-ccd{ccd}_tess_v1_llc.fits")


def read(gaia, sector, camera, ccd):
    """time, PSF flux and aperture flux of the good points, or None if there is no file."""
    from astropy.io import fits
    raw = _get(tglc_url(gaia, sector, camera, ccd))
    if raw is None:
        return None
    with fits.open(io.BytesIO(raw)) as h:
        d = h[1].data
        t, p, a = (np.asarray(d[k], float) for k in ("time", "cal_psf_flux", "cal_aper_flux"))
        q = np.asarray(d["TESS_flags"], int) | np.asarray(d["TGLC_flags"], int)
    ok = np.isfinite(t) & np.isfinite(p) & np.isfinite(a) & (q == 0)
    return t[ok], p[ok], a[ok]


def light_curve(tic, gaia, ra, dec, epoch, period, dur_days, refine, binned, most, log):
    """The same output as exoplanet_gate.light_curve, from TGLC files."""
    import lightkurve as lk
    lcs = []
    for s, c, k in where(tic, ra, dec):
        x = read(gaia, s, c, k)
        if x is None:
            continue
        t, f = x[0], (x[1] + x[2]) / 2
        t, f = t[f > 0], f[f > 0]
        if len(t) < 300:
            continue
        f = f / np.median(f)
        e = np.full(len(f), 1.4826 * np.median(np.abs(np.diff(f))) / 2 ** 0.5)
        good = f < 1 + 5 * 1.4826 * np.median(np.abs(f - 1))
        lcs.append((s, lk.LightCurve(time=t[good], flux=f[good], flux_err=e[good])))
    if not lcs:
        raise RuntimeError(f"No TGLC light curves for TIC {tic}")
    log(f"{len(lcs)} TGLC light curve(s) found")
    lcs.sort(key=lambda x: np.abs(x[1].time.value - epoch).min())
    lcs = sorted(lcs[:most], key=lambda x: x[0])
    given = period, epoch
    period, epoch, moved = refine([binned(lc) for _, lc in lcs], period, epoch, dur_days)
    if moved:
        log(f"ephemeris refined: period {given[0]} -> {period:.6f} d, epoch {given[1]} -> {epoch:.4f}")
    out = [[], [], [], []]
    for _, lc in lcs:
        mask = lc.create_transit_mask(period=period, transit_time=epoch, duration=3 * dur_days)
        cad = np.nanmedian(np.diff(lc.time.value))
        flat = lc.flatten(window_length=int(max(0.5, 9 * dur_days) / cad) | 1, mask=mask)
        for a, x in zip(out, (lc.time.value, lc.flux.value, flat.flux.value, flat.flux_err.value)):
            a.append(x)
    out = [np.asarray(np.concatenate(a), float) for a in out]
    order = np.argsort(out[0])
    out = [a[order] for a in out]
    # A few days with stray light can spoil every later test. The same rule holds for
    # every star, and it only looks at the light between the dips.
    day = np.floor(out[0])
    phase = (out[0] - epoch + 0.5 * period) % period - 0.5 * period
    away = np.abs(phase) > 0.75 * dur_days
    days = np.unique(day)
    scatter = np.array([np.std(out[2][(day == v) & away]) if ((day == v) & away).sum() > 5 else np.nan for v in days])
    noisy = days[~(scatter < NOISY_DAY * np.nanmedian(scatter))]
    log(f"left out {len(noisy)} of {len(days)} days as noisy")
    keep = ~np.isin(day, noisy) & np.all([np.isfinite(a) for a in out], axis=0)
    return (*[a[keep] for a in out], [s for s, _ in lcs], "TGLC", period, epoch, len(noisy))


# ----- the tests -----

def _each_dip(t, f, period, epoch, dur):
    """[(middle, number, depth)] of every dip with enough points in it and on both sides."""
    n = np.round((t - epoch) / period)
    ph = t - epoch - n * period
    out = []
    for k in np.unique(n):
        m = n == k
        inside = m & (np.abs(ph) < dur * 0.35)
        near = m & (np.abs(ph) > dur * 0.7) & (np.abs(ph) < dur * 2.5)
        if inside.sum() > 0 and (near & (ph < 0)).sum() > 1 and (near & (ph > 0)).sum() > 1:
            out.append((epoch + k * period, k, np.median(f[near]) - np.mean(f[inside])))
    return np.array(out)


def shape(t, f, period, epoch, dur):
    """Numbers that describe the dips, or None if fewer than three are clean."""
    from scipy.optimize import least_squares
    d = _each_dip(t, f, period, epoch, dur)
    if len(d) < 3:
        return None
    depth = np.median(d[:, 2])
    edge = max(2.2 * dur / period, 0.06)
    phases, other = [], []
    for q in np.arange(edge, 1 - edge, dur / period / 2):    # the same measurement at every other moment of the orbit
        s = _each_dip(t, f, period, epoch + q * period, dur)
        if len(s) >= 3:
            other.append(np.median(s[:, 2])); phases.append(q)
    if len(other) < 4:
        return None
    other, phases = np.array(other), np.array(phases)
    noise = 1.4826 * np.median(np.abs(other - np.median(other))) + 1e-6
    h = int(np.argmin(np.abs(phases - 0.5)))
    out = {"depth": float(depth), "n_dips": len(d), "second_snr": float(other.max() / noise),
           "second_phase": float(phases[np.argmax(other)]), "half_snr": float(other[max(0, h - 1):h + 2].max() / noise)}
    block = np.floor((d[:, 0] - t[0]) / 27.0)
    months = [np.median(d[block == v, 2]) for v in np.unique(block) if (block == v).sum() >= 3]
    if len(months) > 1:
        out["month_min"] = float(min(months) / depth)
    # A trapezoid, smeared by the half hour of one TESS image: how much of the dip is flat?
    n = np.round((t - epoch) / period)
    x = t - epoch - n * period
    m = np.abs(x) < 2.2 * dur
    x, y = x[m], 1 - f[m]
    o = np.argsort(x)
    x, y = x[o], y[o]
    k = len(x) // max(1, len(x) // 120)
    x = np.array([a.mean() for a in np.array_split(x, k)])
    y = np.array([np.median(a) for a in np.array_split(y, k)])
    smear = np.linspace(-0.0104, 0.0104, 7)

    def model(q):
        a, width, flat, t0, c = q
        z = np.abs(x[:, None] + smear - t0)
        return a * np.clip((width / 2 - z) / (width / 2 * (1 - np.clip(flat, 0, 0.99))), 0, 1).mean(1) + c

    fits = [least_squares(lambda q: model(q) - y, (depth, dur * 1.1, s, 0, 0), loss="soft_l1", f_scale=0.002,
                          bounds=([0, 0.02, 0, -dur / 2, -0.05], [1, dur * 2.5, 0.99, dur / 2, 0.05])) for s in (0.1, 0.5, 0.85)]
    out["flat"] = float(min(fits, key=lambda r: r.cost).x[2])
    return out


def _own_dip(gaia, sectors, period, epoch, dur):
    """(depth, error) of the dip in one star's own light curve, or None."""
    out = []
    for s, c, k in sectors:
        r = read(gaia, s, c, k)
        if r is None:
            continue
        t, f = r[0], r[1]
        n = np.round((t - epoch) / period)
        ph = t - epoch - n * period
        for j in np.unique(n):
            m = n == j
            inside = m & (np.abs(ph) < max(dur * 0.35, 0.011))
            near = m & (np.abs(ph) > dur * 0.7) & (np.abs(ph) < max(dur * 2.5, 0.12))
            if inside.sum() > 0 and (near & (ph < 0)).sum() > 1 and (near & (ph > 0)).sum() > 1:
                out.append(np.median(f[near]) - np.mean(f[inside]))
    if len(out) < 3:
        return None
    out = np.array(out)
    depth = np.median(out)
    return float(depth), float(1.25 * 1.4826 * np.median(np.abs(out - depth)) / len(out) ** 0.5)


def neighbors(tic, gaia, ra, dec, tmag, depth, period, epoch, dur):
    """Does a star within 67 arcsec show as big a dip as the target, in units of light?"""
    q = {"service": "Mast.Catalogs.Tic.Cone", "format": "json", "params": {"ra": ra, "dec": dec, "radius": 67 / 3600}}
    raw = _get("https://mast.stsci.edu/api/v0/invoke", urllib.parse.urlencode({"request": json.dumps(q)}).encode())
    rows = json.loads(raw)
    if rows.get("status") != "COMPLETE":
        raise RuntimeError("the star catalogue did not answer")
    near = []
    for x in rows["data"]:
        if int(x["ID"]) == int(tic) or not x["GAIA"] or not x["Tmag"] or x["disposition"] is not None:
            continue
        light = 10 ** (-0.4 * (x["Tmag"] - tmag))
        if x["Tmag"] < 16 and light > depth:         # fainter stars can't make this dip, even in a full eclipse
            sep = 3600 * np.hypot((x["ra"] - ra) * np.cos(np.radians(dec)), x["dec"] - dec)
            near.append((float(sep), int(x["ID"]), int(x["GAIA"]), float(light), x["ra"], x["dec"]))
    sectors = where(tic, ra, dec)
    if len(sectors) > 6:
        sectors = [sectors[int(i)] for i in np.linspace(0, len(sectors) - 1, 6)]
    me = _own_dip(gaia, sectors, period, epoch, dur)
    if me is None:
        return None
    out = []
    for sep, t, g, light, _, _ in sorted(near)[:6]:
        d = _own_dip(g, sectors, period, epoch, dur)
        if d:
            out.append({"tic": t, "arcsec": round(sep, 1), "ratio": d[0] * light / max(me[0], 1e-5),
                        "sigma": float((d[0] * light - me[0]) / max(np.hypot(d[1] * light, me[1]), 1e-9))})
    return sorted(out, key=lambda x: -x["sigma"])


def problems(s, near, radius):
    """Reasons to reject the signal. Empty means it passed."""
    if s is None or near is None:
        return ["TGLC: too few clean dips"]
    out = []
    if near and near[0]["ratio"] > RULES["neighbor_ratio"] and near[0]["sigma"] > RULES["neighbor_sigma"]:
        out.append(f"TGLC: neighbor TIC {near[0]['tic']} shows as big a dip")
    if s["half_snr"] > RULES["half_snr"] or s["second_snr"] > RULES["second_snr"]:
        out.append("TGLC: second dip")
    if s.get("month_min", 1) < RULES["month_min"]:
        out.append("TGLC: dip fades in some months")
    if s["flat"] < RULES["flat_min"]:
        out.append("TGLC: V-shaped dip")
    if (radius or 0) > RULES["max_radius"]:
        out.append(f"TGLC: radius too large ({radius:.1f} Earth radii)")
    return out


def run(tic, gaia, ra, dec, tmag, t, f, period, epoch, dur, radius):
    s = shape(t, f, period, epoch, dur)
    near = neighbors(tic, gaia, ra, dec, tmag, s["depth"], period, epoch, dur) if s else None
    bad = problems(s, near, radius)
    return {"passed": not bad, "failures": bad, "rules": RULES, "dips": s, "neighbors": near}
