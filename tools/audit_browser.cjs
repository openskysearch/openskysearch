// Search a few stars of a browser log again with the page's own search code and compare.
//   node tools/audit_browser.cjs LOG.json BATCH.json [how many]
// Exit code 0: all match. 1: something does not match. 3: the archive could not be reached.
const fs = require("fs"), path = require("path");
const src = fs.readFileSync(path.join(__dirname, "..", "web", "src", "app.js"), "utf8");
const a = src.indexOf("const Sweep = (() => {"), b = src.indexOf("return {read, clean, search, nearby, url, med};", a);
if (a < 0 || b < 0) throw Error("could not find the search code in web/src/app.js");
const Sweep = new Function(src.slice(a, src.indexOf("})();", b) + 5) + "; return Sweep;")();
const [log, batch] = process.argv.slice(2, 4).map(f => JSON.parse(fs.readFileSync(f, "utf8"))), want = +process.argv[4] || 3;

async function get(url) {
  for (let k = 0; k < 4; k++) {
    try { const r = await fetch(url, {signal: AbortSignal.timeout(60000)}); if (r.ok) return await r.arrayBuffer(); if (r.status === 404) return null; } catch (_) { /* try again */ }
    await new Promise(r => setTimeout(r, 2000 * 2 ** k));
  }
  console.log("The archive could not be reached."); process.exit(3);
}

(async () => {
  const rows = new Map(log.stars.map(r => [r.tic, r])), left = [...batch.stars], pick = [];
  while (left.length && pick.length < want) pick.push(left.splice(Math.floor(Math.random() * left.length), 1)[0]);
  let bad = 0;
  for (const s of pick) {
    const T = [], F = [];
    for (const n of Sweep.nearby(s.sectors)) { const d = await get(Sweep.url(s, n)); if (!d) continue; const c = Sweep.read(d); T.push(...c.t); F.push(...c.f); }
    const row = rows.get(s.tic); let ok;
    if (T.length < 600) ok = row && row.status === "no_data";
    else {
      const g = Sweep.search(T, F, !!s.gaia); let v; do v = g.next(); while (!v.done);
      const x = v.value, y = row && row.best;
      ok = !!y && Math.abs(y.period_days / x.P - 1) < 1e-3 && Math.abs(y.snr - x.snr) < .02 * Math.max(1, x.snr);
    }
    if (!ok) bad++; console.log(`TIC ${s.tic}: ${ok ? "matches" : "DOES NOT MATCH"}`);
  }
  process.exit(bad ? 1 : 0);
})();
