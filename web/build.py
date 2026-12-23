"""Put the page together: python build.py [launch day, like 2027-01-05]

Night 1 of the game is a Tuesday. A launch day sets the game's calendar to that week, so
launching on a Tuesday starts at night 1, on a Wednesday at night 2, and so on.
"""
import datetime, json, os, sys
d = os.path.dirname(os.path.abspath(__file__))
def r(f):
    with open(f"{d}/src/{f}", encoding="utf-8") as h:
        return h.read()
f = f"{d}/src/day0.json"
if len(sys.argv) > 1:
    day = datetime.date.fromisoformat(sys.argv[1]); m = day - datetime.timedelta(day.weekday() or 7)
    with open(f, "w") as h:
        json.dump([m.year, m.month - 1, m.day], h)      # months count from 0, as in JavaScript
data = r("data.json").rstrip()
assert data[0] == "{"
data = '{"day0":' + r("day0.json").strip() + "," + data[1:]
out = r("template.html").replace("/*FONTS*/", r("fonts.css")).replace("/*DATA*/", data).replace("/*APP*/", r("app.js"))
where = f"{d}/index.html" if os.path.exists(f"{d}/all.sh") else f"{d}/../index.html"
with open(where, "w", encoding="utf-8") as h:
    h.write(out)
print(len(out) // 1024, "KB")
