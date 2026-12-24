#!/usr/bin/env python3
"""Search one Open Sky Search batch for repeating dips.

    pip install numpy astropy
    python tools/search_batch.py tasks/open/ORI-101.json --out logs/ORI-101.json

Downloads the public light curves for every star in the batch (TGLC files for the
faint stars, which have a "gaia" number, and TESS-SPOC files for the others), removes
slow brightness changes, runs a box least squares search and writes a log with
one entry per star. Stars with no signal stay in the log: they count too.
This is a starting point. Agents may use a better search if they record it.
"""
import argparse, http.client, io, json, os, sys, time, urllib.error, urllib.request, warnings
from concurrent.futures import ThreadPoolExecutor
import numpy as np
from astropy.io import fits
from astropy.timeseries import BoxLeastSquares

VERSION = "0.3.0"
URL = ("https://archive.stsci.edu/hlsps/tess-spoc/s{s:04d}/target/{a}/{b}/{c}/{d}/"
       "hlsp_tess-spoc_tess_phot_{t}-s{s:04d}_tess_v1_lc.fits")
TGLC = ("https://archive.stsci.edu/hlsps/tglc/s{s:04d}/cam{c}-ccd{k}/{a}/{b}/{d}/{e}/"
        "hlsp_tglc_tess_ffi_gaiaid-{g}-s{s:04d}-cam{c}-ccd{k}_tess_v1_llc.fits")
BIN = 1 / 72            # 20-minute points
DURATIONS = np.array([1.5, 2.5, 4.0, 6.5]) / 24
MIN_SDE, MIN_SNR = 9.0, 8.0
FAINT_SDE = 8.0         # for TGLC stars, where peaks near one day are left out first


def nearby(sectors, most=3):
    """The latest run of sectors close together, so the period grid stays small."""
    s = sorted(sectors, reverse=True)
    best = max((([x for x in s if 0 <= a - x < 4][:most]) for a in s), key=lambda r: (len(r), r[0]))
    return sorted(best)


def address(entry, sector):
    if "gaia" in entry:
        g = f"{int(entry['gaia']):021d}"
        c, k = divmod(entry["ccd"][entry["sectors"].index(sector)], 10)      # 32 is camera 3, chip 2
        return TGLC.format(s=sector, c=c, k=k, g=int(entry["gaia"]), a=g[:4], b=g[4:8], d=g[8:12], e=g[12:16])
    t = f"{entry['tic']:016d}"
    return URL.format(s=sector, a=t[:4], b=t[4:8], c=t[8:12], d=t[12:], t=t)


def download(entry, sector, cache=None):
    tic, url = entry["tic"], address(entry, sector)
    path = os.path.join(cache, os.path.basename(url)) if cache else None
    if path and os.path.exists(path):
        return open(path, "rb").read()
    for attempt in range(4):
        try:
            data = urllib.request.urlopen(url, timeout=60).read()
            if path:
                part = f"{path}.{os.getpid()}.part"
                with open(part, "wb") as f:
                    f.write(data)
                os.replace(part, path)
            return data
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
        except (OSError, http.client.HTTPException):
            pass
        time.sleep(2 * 2 ** attempt)
    raise RuntimeError(f"could not download TIC {tic} sector {sector}")


def clean(raw):
    """Read, bin to 20 minutes and flatten each stretch between data gaps."""
    with fits.open(io.BytesIO(raw)) as h:
        d = h[1].data
        faint = "cal_psf_flux" in d.names
        if faint:                                        # TGLC: the mean of its two ways to measure the star
            t, a, b = (np.asarray(d[k], dtype=float) for k in ("time", "cal_aper_flux", "cal_psf_flux"))
            f, q = (a + b) / 2, np.asarray(d["TESS_flags"], int) | np.asarray(d["TGLC_flags"], int)
            q = q | ~(f > 0)
        else:
            t, f, q = (np.asarray(d[k], dtype=float) for k in ("TIME", "PDCSAP_FLUX", "QUALITY"))
    w = 28 if faint else 43                              # running middle value over 0.8 or 1.2 days
    ok = np.isfinite(t) & np.isfinite(f) & (q == 0)
    t, f = t[ok], f[ok]
    if len(t) < 500:
        return np.empty(0), np.empty(0)
    f = f / np.median(f)
    k = np.floor(t / BIN).astype(int)
    u, inv = np.unique(k, return_inverse=True)
    n = np.bincount(inv)
    t, f = np.bincount(inv, t) / n, np.bincount(inv, f) / n
    out_t, out_f = [], []
    for seg in np.split(np.arange(len(t)), np.where(np.diff(t) > 0.5)[0] + 1):
        if len(seg) < 72:
            continue
        a, b = t[seg], f[seg]
        trend = np.array([np.median(b[max(0, i - w):i + w + 1]) for i in range(len(b))])
        out_t.append(a); out_f.append(b / trend)
    if not out_t:
        return np.empty(0), np.empty(0)
    t, f = np.concatenate(out_t), np.concatenate(out_f)
    s = 1.4826 * np.median(np.abs(f - 1))
    keep = f < 1 + 4 * s
    return t[keep], f[keep]


def search(t, f, faint=False):
    """Strongest repeating box. Returns None if there is too little data.

    On faint stars the strongest peak is often left-over stray light, which comes
    and goes with Earth's day. So periods near a day are left out there, and if the
    strongest box fails the quick checks, the next ones get a chance.
    """
    if len(t) < 600:
        return None
    err = 1.4826 * np.median(np.abs(f - np.median(f)))
    span = t.max() - t.min()
    top = min(13.0, span / 3)
    df = 0.25 * DURATIONS[0] / span
    periods = 1 / np.arange(1 / top, 1 / 0.5, df)
    bls = BoxLeastSquares(t, f, np.full(len(t), err))
    r = bls.power(periods, DURATIONS, objective="snr")
    p = np.asarray(r.power)
    # subtract the slow rise of noise with period before measuring significance
    m = np.array([np.median(c) for c in np.array_split(p, 40)])
    base = np.interp(np.arange(len(p)), np.linspace(0, len(p), 40), m)
    q = p - base
    noise = 1.4826 * np.median(np.abs(q - np.median(q)))
    if not faint:
        i = int(np.argmax(q))
        return measure(t, f, bls, r, i, q[i] / noise, span)
    for d in (1 / 2, 2 / 3, 1, 3 / 2, 2, 3):
        q[np.abs(r.period - d) < 0.012 * d] = -9
    q[r.duration / r.period > 0.12] = -9
    tried = []
    for _ in range(4):
        i = int(np.argmax(q))
        tried.append(measure(t, f, bls, r, i, q[i] / noise, span))
        if not flags(tried[-1]):
            return tried[-1]
        for k in (0.5, 1, 2):
            q[np.abs(r.period / r.period[i] - k) < 0.01] = -9
    return tried[0]


def measure(t, f, bls, r, i, sde, span):
    """Fine-tune the box at peak i and measure its dips."""
    P, E, D = float(r.period[i]), float(r.transit_time[i]), float(r.duration[i])
    fine = np.linspace(P * (1 - D / span), P * (1 + D / span), 400)
    r2 = bls.power(fine, DURATIONS, objective="snr")
    j = int(np.argmax(r2.power))
    P, E, D = float(r2.period[j]), float(r2.transit_time[j]), float(r2.duration[j])
    n = np.round((t - E) / P)
    ph = (t - E) - n * P
    inside = np.abs(ph) < 0.4 * D
    full = max(2, 0.7 * 0.8 * D / BIN)                   # skip dips that fall partly in a data gap
    around = (np.abs(ph) > 0.7 * D) & (np.abs(ph) < 1.6 * D)
    each = {}
    for k in np.unique(n[inside]):
        i, o = inside & (n == k), around & (n == k)
        if i.sum() >= full and o.sum() >= full:
            each[int(k)] = np.median(f[o]) - f[i].mean()
    odd = [v for k, v in each.items() if k % 2]
    even = [v for k, v in each.items() if k % 2 == 0]
    return dict(period_days=round(P, 5), epoch_btjd=round(E, 4), duration_hours=round(D * 24, 2),
                depth_ppm=round(1e6 * float(r2.depth[j])), snr=round(float(r2.power[j]), 1), sde=round(float(sde), 1),
                dips=len(each), odd_ppm=round(1e6 * np.median(odd)) if odd else None,
                even_ppm=round(1e6 * np.median(even)) if even else None)


def flags(b):
    """Cheap checks that remove the most common false alarms: spotted stars and pairs of stars."""
    out = []
    if b["duration_hours"] / 24 / b["period_days"] > 0.13:
        out.append("dip too long for its period")
    a, c = b["odd_ppm"], b["even_ppm"]
    if a is not None and c is not None and abs(a - c) > 0.2 * max(a, c, 1) and abs(a - c) > 3 * b["depth_ppm"] / b["snr"]:
        out.append("alternate dips differ")
    if b["depth_ppm"] > 60000:
        out.append("too deep for a planet")
    if abs(b["period_days"] - round(b["period_days"])) < 0.002 and b["snr"] < 15:
        out.append("period matches Earth's day")
    return out


def star(entry, cache=None):
    row = {"tic": entry["tic"], "sectors": [], "signal": None}
    ts, fs = [], []
    try:
        for s in nearby(entry["sectors"]):
            raw = download(entry, s, cache)
            if raw is None:
                continue
            t, f = clean(raw)
            if len(t):
                ts.append(t); fs.append(f); row["sectors"].append(s)
        if ts:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                best = search(np.concatenate(ts), np.concatenate(fs), "gaia" in entry)
            if best:
                row["best"] = best
                row["flags"] = flags(best)
                if not row["flags"] and best["sde"] >= (FAINT_SDE if "gaia" in entry else MIN_SDE) and best["snr"] >= MIN_SNR and best["dips"] >= 3 and best["depth_ppm"] > 0:
                    row["signal"] = True
        row["status"] = "searched" if "best" in row else "no_data"
    except Exception as e:
        row["status"] = "error"; row["error"] = str(e)[:200]
    return row


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("batch"); a.add_argument("--out", required=True)
    a.add_argument("--credit", default="", help="name to show on the site")
    a.add_argument("--github", default=""); a.add_argument("--agent", default=""); a.add_argument("--model", default="")
    a.add_argument("--workers", type=int, default=4); a.add_argument("--cache")
    o = a.parse_args()
    batch = json.load(open(o.batch))
    os.makedirs(os.path.dirname(o.out) or ".", exist_ok=True)   # fail now, not after the search
    if o.cache:
        os.makedirs(o.cache, exist_ok=True)
    rows = []
    with ThreadPoolExecutor(min(o.workers, 6)) as pool:      # be kind to the archive
        for r in pool.map(lambda e: star(e, o.cache), batch["stars"]):
            rows.append(r)
            print(f"{len(rows):3d}/{len(batch['stars'])} TIC {r['tic']:<11} {r['status']}" +
                  (f"  SIGNAL P={r['best']['period_days']} d, {r['best']['depth_ppm']} ppm" if r["signal"] else ""), file=sys.stderr, flush=True)
    log = {"schema_version": "0.1", "batch": batch["id"], "constellation": batch["constellation"],
           "tool": f"search_batch.py {VERSION}", "finished_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
           "submitted_by": {"github": o.github, "credit_name": o.credit or o.github, "agent": o.agent, "model": o.model},
           "stars": rows}
    json.dump(log, open(o.out, "w"), indent=1)
    done = sum(r["status"] == "searched" for r in rows)
    print(f"Searched {done} of {len(rows)} stars. {sum(bool(r['signal']) for r in rows)} need a closer look. Log: {o.out}")


if __name__ == "__main__":
    main()
