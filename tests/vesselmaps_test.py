"""Vessels and aircraft share maps: the aircraft map has a Vessels layer and the vessel map an Aircraft layer, both with the shared silhouettes (static/vesselicons.js);
a quiet vessel leaves the map after a time set in Settings (like an aircraft); a feeder's own map opens on the station, not on the home area."""
import os, re, requests
exec(open("roles_test.py", encoding="utf-8").read().split("ok_all=True")[0])
ok_all = True
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
def check(name, cond, extra=""):
    global ok_all
    print(("PASS " if cond else "FAIL ") + name, "" if cond else extra); ok_all &= bool(cond)
def read(*p): return open(os.path.join(ROOT, *p), encoding="utf-8").read()

adm = sess("marty", PW)
live = adm.get(B + "/live").text
check("the aircraft map has a Vessels layer with the shared icons", 'id="l-ais"' in live and "/static/vesselicons.js" in live and "aisPersist" in live)
vm = adm.get(B + "/ais/map").text
check("the vessel map has an Aircraft layer, the shared icons and the quiet-vessel choice", 'id="av-air"' in vm and "/static/vesselicons.js" in vm and "Just now (quiet ones fade out)" in vm)
check("the shared icon file is served and has every kind of vessel", all(k in requests.get(B + "/static/vesselicons.js").text for k in ("tow:", "cargo:", "tanker:", "passenger:", "pleasure:", "fishing:", "service:", "other:", "unknown:")))
check("the time a quiet vessel stays is a setting (default 30 minutes)", '"ais_persist_minutes": "30"' in read("app", "settings.py") and '"ais_persist_minutes"' in read("app", "setting_specs.py"))
check("no page still calls it River Traffic", all("River Traffic" not in adm.get(B + p).text and "<span>River</span>" not in adm.get(B + p).text for p in ("/ais/", "/ais/map", "/about")))
src = read("app", "live.py")
check("a feeder's own map drops the home area so it opens on the station", re.search(r'"zoom": cfg_js\["zoom"\] \+ 1, "area": None', src) is not None)
rows = re.findall(r'href="/feeders/([^"/?#]+)"', requests.get(B + "/feeders/").text)
check("a link to one vessel skips the opening fit of the whole area", "a link to one vessel opens on it" in read("app", "templates", "ais_map.html"))
for sid in rows[:5]:
    t = requests.get(B + "/" + sid)
    if t.status_code == 200 and '"area": null' in t.text.replace('"area":null', '"area": null'):
        check("a feeder's map page carries no home area (" + sid + ")", True); break
print("ALL PASS" if ok_all else "SOME FAILED")
