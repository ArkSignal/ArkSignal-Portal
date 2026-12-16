"""River Gauges map layer: river and lake gauges with their flood category as points (app/rivers.py, /api/rivers.geojson), a layer on the maps, settings in Admin.
The live part needs the test box to reach api.water.noaa.gov."""
import requests, subprocess, time
def psql(sql):
    return subprocess.run(["ssh", "-q", "nastemp", f"echo $TEST_SUDO_PASSWORD | sudo -S -p '' /usr/local/bin/docker exec adsb-portal-db psql -U portal -d portal -tA -c \"{sql}\""], capture_output=True, text=True).stdout.strip()
exec(open("roles_test.py", encoding="utf-8").read().split("ok_all=True")[0])
ok_all = True
def check(n, c, x=""):
    global ok_all
    print(("PASS " if c else "FAIL ") + n, "" if c else x); ok_all &= bool(c)
psql("INSERT INTO settings (key, value) VALUES ('rivers_area', '32.5,-95,38.5,-88') ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value")   # the default is the whole country, which takes minutes to read: the test reads the Arkansas box
for _ in range(40):   # the first answer is "loading" while the gauges are read in the background
    r = requests.get(B + "/api/rivers.geojson", timeout=90)
    g = r.json()
    if not g.get("loading") and g["features"]:
        break
    time.sleep(3)
check("the gauge data is GeoJSON points", r.status_code == 200 and g.get("type") == "FeatureCollection" and all(f["geometry"]["type"] == "Point" for f in g["features"]), r.status_code)
check("the test box can read the gauges (a few hundred in the box)", len(g["features"]) > 50 and not g.get("stale"), len(g["features"]))
check("each gauge has a name, a flood category step, a size, the stage and a time", all({"event", "KIND", "size", "stage", "headline", "time"} <= set(f["properties"]) and f["properties"]["KIND"] in ("OK", "ACT", "MIN", "MOD", "MAJ") for f in g["features"]))
check("the NOAA link, when there is one, is a NOAA address", all((f["properties"].get("link") or "https://water.noaa.gov/").startswith("https://water.noaa.gov/gauges/") or not f["properties"].get("link") for f in g["features"]))
check("the data is small enough for a map layer (under 1 MB)", len(r.content) < 1_000_000, len(r.content))
adm = sess("marty", PW)
check("the River Gauges layer is on the maps", all("rivers.geojson" in adm.get(B + p).text for p in ("/live", "/weather/map")))
st = adm.get(B + "/admin/settings").text
check("its settings are in Admin > Settings", all(x in st for x in ("River Gauges Layer", "River Gauges: Area", "River Gauges: Refresh Every")))
psql("DELETE FROM settings WHERE key='rivers_area'")
print("ALL PASS" if ok_all else "SOME FAILED")
