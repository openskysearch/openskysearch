#!/usr/bin/env python3
"""Draw card.svg, the live picture on the GitHub pages: the sky so far and the numbers.

    python tools/card.py scoreboard.json card.svg

The site workflow runs it after score.py. Text uses system fonts, because GitHub
shows the picture without loading anything else.
"""
import json, os, random, sys

W, H = 1200, 520
SERIF, SANS = "Georgia,'Times New Roman',serif", "-apple-system,'Segoe UI',Helvetica,Arial,sans-serif"


def draw(board, sky):
    done, t, sig = board["constellations"], board["totals"], board.get("signals", [])
    pos = lambda ra, dec: (W - (ra / 10 + 120) % 360 / 360 * W, 60 + (90 - dec / 10) / 180 * (H - 130))   # east is left, as seen from the ground
    faint, lit, dots = [], [], []
    for c in sky:
        n = done.get(c[0], {}).get("batches", 0)
        for line in c[3]:
            p = [pos(*q) for q in line]
            for a, b in zip(p, p[1:]):
                if abs(a[0] - b[0]) < W / 2:          # not the long way round the edge
                    (lit if n else faint).append(f"M{a[0]:.0f} {a[1]:.0f}L{b[0]:.0f} {b[1]:.0f}")
            if n:
                dots += p
    r = random.Random(7)
    stars = "".join(f'<circle cx="{r.random() * W:.0f}" cy="{r.random() * (H - 60):.0f}" r="{.5 + r.random() * .9:.1f}" opacity="{.15 + r.random() * .5:.2f}"/>' for _ in range(170))
    good = sum(s["state"] in ("candidate", "sent", "accepted") for s in sig)
    nums = [(f"{t['stars']:,}", "star searched" if t["stars"] == 1 else "stars searched"), (f"{len(done)} of 88", "constellations started"),
            (f"{len(sig):,}", "signal sent in" if len(sig) == 1 else "signals sent in"), (f"{good:,}", "candidate" if good == 1 else "candidates")]
    x = [56, 330, 640, 1000]
    text = "".join(f'<text x="{a}" y="{H - 62}" font-family="{SERIF}" font-size="44" fill="#f4efe6">{n}</text><text x="{a}" y="{H - 32}" font-family="{SANS}" font-size="18" fill="#b9c4e2">{w}</text>' for a, (n, w) in zip(x, nums))
    alt = "Open Sky Search so far: " + ", ".join(f"{n} {w}" for n, w in nums)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" role="img" aria-label="{alt}"><title>{alt}</title>'
            f'<defs><linearGradient id="g" x2="0" y2="1"><stop stop-color="#060a18"/><stop offset="1" stop-color="#0f1a3c"/></linearGradient><linearGradient id="f" x2="0" y2="1"><stop stop-color="#0b1330" stop-opacity="0"/><stop offset=".35" stop-color="#0b1330"/></linearGradient></defs>'
            f'<rect width="{W}" height="{H}" rx="18" fill="url(#g)"/><g fill="#dfe8ff">{stars}</g>'
            f'<path d="{"".join(faint)}" fill="none" stroke="#5d6fa3" stroke-opacity=".6" stroke-width="1.2"/>'
            f'<path d="{"".join(lit)}" fill="none" stroke="#ffb070" stroke-width="2"/><g fill="#ffe2bd">' + "".join(f'<circle cx="{a:.0f}" cy="{b:.0f}" r="3"/>' for a, b in dots) + "</g>"
            f'<path d="M0 {H - 170}H{W}V{H - 18}a18 18 0 0 1-18 18H18a18 18 0 0 1-18-18Z" fill="url(#f)"/>{text}</svg>')


if __name__ == "__main__":
    here = os.path.dirname(os.path.abspath(__file__))
    with open(sys.argv[1]) as f, open(os.path.join(here, "../web/src/data.json"), encoding="utf-8") as g:
        svg = draw(json.load(f), json.load(g)["con"])
    with open(sys.argv[2], "w", encoding="utf-8") as h:
        h.write(svg)
