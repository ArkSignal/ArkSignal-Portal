"""Maps open on where the stations and the traffic are (Settings > Public Pages > Maps Open on the Data), the home page follows a place that is known without asking, and neither changes a visitor who is in the home area."""
import re, subprocess, time, requests
exec(open("roles_test.py", encoding="utf-8").read().split("ok_all=True")[0])
ok_all = True
def check(n, c, x=""):
    global ok_all
    print(("PASS " if c else "FAIL ") + n, "" if c else x); ok_all &= bool(c)
def psql(sql):
    return subprocess.run(["ssh", "-q", "nastemp", f"echo $TEST_SUDO_PASSWORD | sudo -S -p '' /usr/local/bin/docker exec adsb-portal-db psql -U portal -d portal -tA -c \"{sql}\""], capture_output=True, text=True).stdout.strip()
def setting(k, v): psql(f"INSERT INTO settings (key, value) VALUES ('{k}','{v}') ON CONFLICT (key) DO UPDATE SET value='{v}'")
setting("home_limit_ar", "1"); setting("visitor_region_enabled", "1"); setting("map_fit_data", "1"); setting("public_cache_seconds", "0"); setting("home_region_radius_miles", "600"); time.sleep(6)
def home(h=None, cookies=None):
    return requests.get(B + "/", headers=h or {}, cookies=cookies or {}, timeout=60).text
def circle(t):
    m = re.search(r'"circle": ?\[([-0-9., ]+)\]', t)
    return [float(x) for x in m.group(1).split(",")] if m else None
plain = home()
check("a plain visitor sees the home area (the state outline, no circle)", circle(plain) is None and "in Arkansas" in plain)
tx = home({"CF-IPLatitude": "32.78", "CF-IPLongitude": "-96.80"})
c = circle(tx)
check("a visitor in Texas (visitor-location headers) sees the area around them", c is not None and abs(c[0] - 32.78) < .05 and c[2] == 600, c)
check("the page says near you, not in Arkansas", "near you" in tx and "Worth a Look Right Now <small>&middot; in Arkansas" not in tx)
ar = home({"CF-IPLatitude": "34.74", "CF-IPLongitude": "-92.29"})
check("a visitor in Arkansas changes nothing", circle(ar) is None)
ck = home(None, {"ark_region": "40.71,-74.01"})
check("a place with no stations near it is taken to the closest area with data (here the state, so no circle) and says so", circle(ck) is None and "closest area that has some" in ck, circle(ck))
setting("home_region_radius_miles", "3000"); time.sleep(6)
ck = home(None, {"ark_region": "40.71,-74.01"})
check("a place the browser shared earlier (cookie) is used when stations are within reach", circle(ck) is not None and abs(circle(ck)[0] - 40.71) < .05 and "closest area that has some" not in ck, circle(ck))
setting("home_region_radius_miles", "600"); time.sleep(6)
bad = home({"CF-IPLatitude": "999", "CF-IPLongitude": "x"})
check("nonsense headers are ignored", circle(bad) is None)
setting("visitor_region_enabled", "0"); time.sleep(6)
check("switched off, the headers change nothing", circle(home({"CF-IPLatitude": "32.78", "CF-IPLongitude": "-96.80"})) is None)
setting("visitor_region_enabled", "1")
# the maps open on the data
spec = open("../app/setting_specs.py", encoding="utf-8").read()
check("the settings are in Admin > Settings", all(k in spec for k in ("map_fit_data", "visitor_region_enabled", "home_region_radius_miles")))
a = re.search(r"\[(3\d\.\d+), (-\d+\.\d+), (3\d\.\d+), (-\d+\.\d+)\]", requests.get(B + "/feeders/").text)
check("the feeders map opens on a box around the feeders", a is not None, "")
setting("map_fit_data", "0"); time.sleep(6)
check("with the setting off the feeders map opens on the Map Areas box", re.search(r"\[33(\.0)?, -94\.62, 36\.5, -89\.64\]", requests.get(B + "/feeders/").text) is not None)
for k in ("map_fit_data", "visitor_region_enabled", "home_limit_ar", "public_cache_seconds", "home_region_radius_miles"): psql(f"DELETE FROM settings WHERE key='{k}'")
print("ALL PASS" if ok_all else "SOME FAILED")
