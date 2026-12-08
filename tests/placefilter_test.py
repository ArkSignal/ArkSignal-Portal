"""The country and state filter on the lists (app/geo.py): boundaries load, positions are matched to an area, and every list that has places offers and applies the choice."""
import json, re, subprocess, requests
exec(open("roles_test.py", encoding="utf-8").read().split("ok_all=True")[0])
ok_all = True
def check(name, cond, extra=""):
    global ok_all
    print(("PASS " if cond else "FAIL ") + name, "" if cond else extra); ok_all &= bool(cond)
DK = "echo $TEST_SUDO_PASSWORD | sudo -S -p '' /usr/local/bin/docker"
subprocess.run(["scp", "-q", "placefilter_tick.py", "nastemp:adsb-portal/placefilter_tick.py"], check=True, capture_output=True)
subprocess.run(["ssh", "-q", "nastemp", f"{DK} cp ~/adsb-portal/placefilter_tick.py adsb-portal:/tmp/placefilter_tick.py"], check=True, capture_output=True)
p = subprocess.run(["ssh", "-q", "nastemp", f"{DK} exec -w /app -e PYTHONPATH=/app adsb-portal python /tmp/placefilter_tick.py 2>&1"], capture_output=True, text=True, timeout=420)
lines = [l for l in p.stdout.splitlines() if l.startswith("{")]
o = json.loads(lines[-1]) if lines else None
check("the boundary file loads", o is not None, p.stdout[-900:])
if o is None:
    raise SystemExit(1)
print("  ", o["result"], "in", o["seconds"], "s")
check("most of the world is there", o["result"]["countries"] > 190 and o["result"]["areas"] > 3000, o["result"])
want = [["US", "US-AR"], ["US", "US-TN"], ["US", "US-TX"], ["MX", None], ["AU", "AU-NSW"], [None, None], [None, None], ["CA", "CA-ON"]]
for label, w, got in zip(["Little Rock", "Memphis, across the river", "Texarkana, Texas side", "Mexico City", "Sydney", "the open ocean", "no position", "Toronto"], want, o["tags"]):
    check(f"{label} is placed correctly", got[0] == w[0] and (w[1] is None or got[1] == w[1]), got)
anon = requests.Session()
for page in ("/feeders/", "/ais/", "/drones/", "/aprs/", "/aprs/weather", "/weather/", "/sondes/flights", "/sondes/stations/", "/acars/stations/", "/mesh/nodes", "/mesh/weather", "/radio/nets", "/radio/winlink", "/history/", "/airports/"):
    r = anon.get(B + page)
    if r.status_code == 404:
        print("   (switched off here:", page, ")"); continue
    ok = r.status_code == 200 and 'name="country"' in r.text
    r2 = anon.get(B + page + "?country=US&region=US-AR")
    check(f"{page} offers the filter and takes a choice", ok and r2.status_code == 200 and 'value="US-AR" selected' in r2.text, (r.status_code, r2.status_code))
r = anon.get(B + "/flight/?country=US&region=US-AR")
check("the live Flights page has the filter and takes a choice", r.status_code == 200 and 'id="pf-country"' in r.text and 'country = "US"' in r.text and 'region = "US-AR"' in r.text, r.status_code)
j = requests.get(B + "/api/aircraft-places.json").json()
check("it can tell which place each aircraft is over", isinstance(j.get("at"), dict) and all(v[0] in j["countries"] for v in j["at"].values()), str(j)[:300])
h = anon.get(B + "/airports/?country=MX").text
check("airports of one country", "MMMX" in h or "Mexico" in h, h[h.find("<table>"):][:500])
h = anon.get(B + "/airports/?country=US&region=US-AR&q=Little").text
check("airports of one state", "KLIT" in h)
r = anon.get(B + "/history/?country=AU&q=ZZNONE")
check("flight history filtered by country answers", r.status_code == 200)
r = anon.get(B + "/airports/?country=%27;drop&region=zz%27")
check("nonsense choices are harmless", r.status_code == 200)
m = requests.get(B + "/metrics").text
for name in ("adsb_portal_station_info", "adsb_portal_wx_station_info", "adsb_portal_wx_place_info"):
    check("the dashboards can tell places apart: " + name, "# HELP " + name in m, m[:200])
check("a station's place is named", 'adsb_portal_station_info{station="ZZGEO-1",country="United States of America",state="Arkansas"} 1' in m, [l for l in m.splitlines() if "_info{" in l][:5])
for path in ("/api/weather/stats.json", "/api/sondes/stats.json"):
    a = requests.get(B + path + "?country=.*&region=.*"); b = requests.get(B + path + "?country=United+States&region=Arkansas"); c = requests.get(B + path + "?country=US&region=US-AR"); z = requests.get(B + path + "?country=Nowhere")
    check(path + " narrows by country and state, by name or code", a.status_code == b.status_code == c.status_code == z.status_code == 200 and b.json().keys() == a.json().keys(), (a.status_code, b.status_code, z.status_code))
z = requests.get(B + "/api/sondes/stats.json?country=Nowhere").json()
check("an unknown country matches nothing", z["summary"]["flights"] == 0, z["summary"])
subprocess.run(["ssh", "-q", "nastemp", f"{DK} exec -w /app -e PYTHONPATH=/app adsb-portal python /tmp/placefilter_tick.py clean"], capture_output=True, timeout=120)
print("ALL PASS" if ok_all else "SOME FAILED")
