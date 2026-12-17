"""Every kind of feeder has a location, a privacy level and an automatic name like ADS-B: AIS and drone stations (forms, estimate from what they hear, automatic name from the nearest port), the Ports list and the Feeders map."""
import json, re, subprocess, requests
exec(open("roles_test.py", encoding="utf-8").read().split("ok_all=True")[0])
ok_all = True
def check(n, c, x=""):
    global ok_all
    print(("PASS " if c else "FAIL ") + n, "" if c else x); ok_all &= bool(c)
DK = "echo $TEST_SUDO_PASSWORD | sudo -S -p '' /usr/local/bin/docker"
def psql(sql):
    return subprocess.run(["ssh", "-q", "nastemp", f"{DK} exec adsb-portal-db psql -U portal -d portal -tA -c \"{sql}\""], capture_output=True, text=True).stdout.strip()
def tick(arg="run"):
    p = subprocess.run(["ssh", "-q", "nastemp", f"{DK} exec -w /app -e PYTHONPATH=/app adsb-portal python /tmp/stationloc_tick.py {arg} 2>&1"], capture_output=True, text=True, timeout=180)
    return json.loads(p.stdout.strip().splitlines()[-1]) if p.stdout.strip().startswith(("{", "[")) or "{" in p.stdout else p.stdout
def setting(k, v):
    psql(f"INSERT INTO settings (key, value) VALUES ('{k}', '{v}') ON CONFLICT (key) DO UPDATE SET value = '{v}'")
def token(s, path):
    return re.search(r'name="csrf_token" value="([^"]+)"', s.get(B + path).text).group(1)
AJAX = {"X-Requested-With": "XMLHttpRequest"}
subprocess.run(["scp", "-q", "stationloc_tick.py", "nastemp:adsb-portal/stationloc_tick.py"], check=True, capture_output=True)
subprocess.run(["ssh", "-q", "nastemp", f"{DK} cp ~/adsb-portal/stationloc_tick.py adsb-portal:/tmp/stationloc_tick.py"], check=True, capture_output=True)
HOME = (25.50, -135.00)   # an empty piece of ocean: no real airport is near
me = sess("plain1", "plainpassword1"); anon = requests.Session(); adm = sess("marty", PW)
for k in ("ais_enabled", "rid_enabled", "station_auto_location", "station_auto_name", "other_station_min_positions"):
    psql(f"DELETE FROM settings WHERE key = '{k}'")
psql("DELETE FROM ais_stations"); psql("DELETE FROM rid_stations"); psql("DELETE FROM ais_vessels"); psql("DELETE FROM rid_drones")
print(tick("ports"))

# ---- the Ports list
pg = anon.get(B + "/ports/")
check("the Ports list is public and has the port, not the places that are not ports or have no position", pg.status_code == 200 and "Test Harbor" in pg.text and "Not a Port" not in pg.text and "No Coordinates" not in pg.text and "25.500, -135.000" in pg.text, pg.text[-600:])
check("it can be searched and filtered by country", "Test Harbor" in anon.get(B + "/ports/?q=harb&country=ZZ").text and "Test Harbor" not in anon.get(B + "/ports/?q=zzzz").text)
check("Data Updates has the Ports source with its address and schedule", all(w in adm.get(B + "/admin/data-updates/").text for w in ('id="du-ports"', 'id="du-purl"', "/admin/data-updates/ports/schedule")))
check("the About page credits the port list", "UN/LOCODE" in anon.get(B + "/about").text)
check("the Vessel Traffic menu links to it", 'href="/ports/"' in anon.get(B + "/ais/").text)

# ---- AIS: the form, an unnamed station without a location
form = me.get(B + "/my/ais").text
check("the AIS form has the location fields and an optional name", 'name="lat"' in form and 'name="lon"' in form and 'name="privacy"' in form and "Name (Optional)" in form)
def add_ais(name, **extra):
    r = me.post(B + "/my/ais/add", data=dict({"csrf_token": token(me, "/my/ais"), "name": name, "place": "", "public": "1", "notes": ""}, **extra), headers=AJAX)
    return r
r = add_ais("")
sid = psql("SELECT id FROM ais_stations ORDER BY id DESC LIMIT 1")
check("a station with no name and no location is added with a placeholder name that stays automatic", r.status_code == 200 and psql(f"SELECT name || '|' || name_auto || '|' || coalesce(lat::text, 'none') FROM ais_stations WHERE id={sid}") == f"AIS Station {sid}|true|none", r.text[:200])
for i in range(6):
    psql(f"INSERT INTO ais_vessels (mmsi, lat, lon, station_id) VALUES ({366900000 + i}, {HOME[0] + i * 0.01}, {HOME[1] + i * 0.01}, {sid})")
tick()
row = psql(f"SELECT name || '|' || loc_source || '|' || round(lat::numeric, 1) || '|' || round(lon::numeric, 1) FROM ais_stations WHERE id={sid}")
check("the site places it from the vessels it heard and names it from the nearest port", row == "Test Harbor AIS Station|estimated|25.5|-135.0", row)
frm = me.get(B + "/my/ais").text
check("the form shows the estimate as a hint and leaves the typed fields empty", "estimated at" in frm and 'placeholder="25.5' in frm)

# ---- a typed location and name are never replaced
r = me.post(B + f"/my/ais/{sid}/save", data={"csrf_token": token(me, "/my/ais"), "name": "My River Station", "place": "", "public": "1", "notes": "", "lat": "40.1", "lon": "-100.2", "privacy": "general"}, headers=AJAX)
tick()
row = psql(f"SELECT name || '|' || name_auto || '|' || coalesce(loc_source, 'typed') || '|' || lat || '|' || lon FROM ais_stations WHERE id={sid}")
check("a location and a name the owner typed stay as typed", row == "My River Station|false|typed|40.1|-100.2", row)
r = me.post(B + f"/my/ais/{sid}/save", data={"csrf_token": token(me, "/my/ais"), "name": "My River Station", "place": "", "public": "1", "notes": "", "lat": "", "lon": "", "privacy": "general"}, headers=AJAX)
check("emptying the location clears it", psql(f"SELECT coalesce(lat::text, 'none') FROM ais_stations WHERE id={sid}") == "none")
tick()
check("and the site estimates it again", psql(f"SELECT loc_source FROM ais_stations WHERE id={sid}") == "estimated")
r = me.post(B + f"/my/ais/{sid}/save", data={"csrf_token": token(me, "/my/ais"), "name": "Range Test", "place": "", "public": "1", "notes": "", "lat": "95", "lon": "0", "privacy": "general"}, headers=AJAX)
check("a location out of range is refused", "-90 to 90" in r.json().get("message", ""), r.text[:300])

# ---- the Feeders map follows the stored location and its privacy
mp = anon.get(B + "/ais/feeders/").text
check("the Feeders map has the station at its location rounded to the privacy level", 'id="feedermap"' in mp and re.search(r'"lat": 25\.[0-9]', mp) is not None, re.findall(r"var pts = [^;]*", mp)[:1])
me.post(B + f"/my/ais/{sid}/save", data={"csrf_token": token(me, "/my/ais"), "name": "My River Station", "place": "", "public": "1", "notes": "", "lat": "", "lon": "", "privacy": "hidden"}, headers=AJAX)
check("a station whose location is hidden is not on the map", 'id="feedermap"' not in anon.get(B + "/ais/feeders/").text)

# ---- a named AIS station added with a location
r = add_ais("Typed Place Station", lat="34.7465", lon="-92.2896", privacy="close")
sid2 = psql("SELECT id FROM ais_stations ORDER BY id DESC LIMIT 1")
check("a station added with a location and a name keeps both", psql(f"SELECT name || '|' || lat || '|' || privacy || '|' || name_auto FROM ais_stations WHERE id={sid2}") == "Typed Place Station|34.7465|close|false")

# ---- drones
rf = me.get(B + "/my/drones").text
check("the Remote ID form has the location fields and an optional name", 'name="lat"' in rf and 'name="privacy"' in rf and "Name (Optional)" in rf)
t = token(me, "/my/drones")
me.post(B + "/my/drones/add", data={"csrf_token": t, "name": "", "place": "", "public": "1", "notes": ""}, headers=AJAX)
rid = psql("SELECT id FROM rid_stations ORDER BY id DESC LIMIT 1")
for i in range(6):
    psql(f"INSERT INTO rid_drones (drone_id, lat, lon, station_id) VALUES ('TESTDRONE{i}', {HOME[0] + i * 0.01}, {HOME[1] + i * 0.01}, {rid})")
tick()
check("a drone station with nothing set is placed from the drones it heard", psql(f"SELECT loc_source || '|' || round(lat::numeric, 1) FROM rid_stations WHERE id={rid}") == "estimated|25.5", psql(f"SELECT * FROM rid_stations WHERE id={rid}"))

# ---- switched off
setting("station_auto_location", "0")
psql("INSERT INTO ais_stations (name, token_hash, token_sealed) VALUES ('Quiet', 'qh', 'qs')")
qid = psql("SELECT id FROM ais_stations WHERE name='Quiet'")
for i in range(6):
    psql(f"INSERT INTO ais_vessels (mmsi, lat, lon, station_id) VALUES ({366800000 + i}, 30.0, -95.0, {qid}) ON CONFLICT DO NOTHING")
tick()
check("with the estimate switched off nothing is placed", psql(f"SELECT coalesce(lat::text, 'none') FROM ais_stations WHERE id={qid}") == "none")

psql("DELETE FROM ais_stations"); psql("DELETE FROM rid_stations"); psql("DELETE FROM ais_vessels"); psql("DELETE FROM rid_drones")
for k in ("station_auto_location", "station_auto_name", "other_station_min_positions"):
    psql(f"DELETE FROM settings WHERE key = '{k}'")
tick("clean")
print("ALL PASS" if ok_all else "SOME FAILED")
