"""Vessel history: trips, the history list, track downloads, the Replay, the vessel photograph, and who heard an aircraft."""
import json, re, subprocess, requests
exec(open("roles_test.py", encoding="utf-8").read().split("ok_all=True")[0])
ok_all = True
def check(n, c, x=""):
    global ok_all
    print(("PASS " if c else "FAIL ") + n, "" if c else x); ok_all &= bool(c)
def psql(sql):
    return subprocess.run(["ssh", "-q", "nastemp", f"echo $TEST_SUDO_PASSWORD | sudo -S -p '' /usr/local/bin/docker exec adsb-portal-db psql -U portal -d portal -tA -c \"{sql}\""], capture_output=True, text=True).stdout.strip()
def setting(k, v):
    psql(f"INSERT INTO settings (key, value) VALUES ('{k}', '{v}') ON CONFLICT (key) DO UPDATE SET value = '{v}'")
for k in ("ais_enabled", "export_enabled", "ais_photos_enabled", "ais_keep_hours"):
    psql(f"DELETE FROM settings WHERE key = '{k}'")
setting("ais_enabled", "1"); setting("export_enabled", "1")
anon = requests.Session(); me = sess("plain1", "plainpassword1")
M = 366999001
psql("DELETE FROM ais_positions WHERE mmsi = %d" % M); psql("DELETE FROM ais_vessels WHERE mmsi = %d" % M); psql("DELETE FROM ais_photos WHERE imo = 9777001")
psql(f"INSERT INTO ais_vessels (mmsi, name, imo, ship_type, lat, lon, last_seen) VALUES ({M}, 'HIST TEST', 9777001, 70, 34.8, -92.3, now())")
# two trips: three positions an hour ago, and two more ten hours before them (a gap longer than the trip gap)
for mins, lat, lon in ((60, 34.80, -92.30), (50, 34.82, -92.31), (40, 34.84, -92.32), (660, 34.70, -92.20), (650, 34.71, -92.21)):
    psql(f"INSERT INTO ais_positions (mmsi, ts, lat, lon, speed, course) VALUES ({M}, now() - interval '{mins} minutes', {lat}, {lon}, 5.5, 90)")
psql("INSERT INTO ais_photos (imo, file, url, thumb, author, license, license_url, page, checked) VALUES (9777001, 'x.jpg', 'https://example.org/x.jpg', 'https://example.org/t.jpg', 'A Photographer', 'CC BY-SA 4.0', 'https://example.org/l', 'https://example.org/p', now())")
v = anon.get(B + f"/ais/{M}")
check("the vessel page shows two trips", v.status_code == 200 and v.text.count("/ais/replay?mmsi=%d" % M) >= 3 and ">Trips<" in v.text, v.status_code)
check("the vessel page shows the photograph with its credit", "https://example.org/t.jpg" in v.text and "A Photographer" in v.text and "CC BY-SA 4.0" in v.text)
check("the trail has period tabs", "?hours=24" in v.text and "?hours=72" in v.text)
check("downloads are for signed-in members only", "/ais/%d/track.csv" % M not in v.text and "Sign in" in v.text)
check("an anonymous visitor cannot download a track", anon.get(B + f"/ais/{M}/track.csv", allow_redirects=False).status_code in (302, 401))
vm = me.get(B + f"/ais/{M}").text
check("a member sees the download links", "/ais/%d/track.gpx" % M in vm)
t = me.get(B + f"/ais/{M}/track.csv")
check("the CSV has the five positions", t.status_code == 200 and t.text.count("\n") >= 6 and "time_utc,latitude,longitude" in t.text, t.text[:200])
g = me.get(B + f"/ais/{M}/track.geojson").json()
check("the GeoJSON is a line of five points", len(g["features"][0]["geometry"]["coordinates"]) == 5)
check("KML and GPX are served", me.get(B + f"/ais/{M}/track.kml").status_code == 200 and "<trkpt" in me.get(B + f"/ais/{M}/track.gpx").text)
check("an unknown format is a 404", me.get(B + f"/ais/{M}/track.xls").status_code == 404)
import time
now = time.time()
t2 = me.get(B + f"/ais/{M}/track.csv?from={now - 3900}&to={now}")
check("a trip's download holds only its own three positions", t2.text.count("\n") == 5, t2.text)   # header + 3 + credit line + trailing
h = anon.get(B + "/ais/history?hours=24&q=hist")
check("the history list has the vessel with its positions", h.status_code == 200 and "HIST TEST" in h.text and ">5<" in h.text.replace(" ", ""), h.status_code)
check("the history CSV needs a sign-in and lists the vessel", me.get(B + "/ais/history/export.csv?hours=24").text.count(str(M)) == 1)
r = anon.get(B + f"/api/ais/replay.json?start={now - 7200}&hours=2&mmsi={M}").json()
check("the replay window holds the vessel's positions in time order", len(r["pts"]) == 3 and r["pts"] == sorted(r["pts"], key=lambda p: p[1]) and r["vessels"][str(M)][0] == "HIST TEST", r)
check("the replay window is limited to the site's longest", anon.get(B + f"/api/ais/replay.json?start={now - 9e6}&hours=99").json()["end"] - anon.get(B + f"/api/ais/replay.json?start={now - 9e6}&hours=99").json()["start"] <= 6 * 3600 + 1)
check("the replay page loads", anon.get(B + "/ais/replay").status_code == 200)
_rp = anon.get(B + "/ais/replay?start=%d&mmsi=%d" % (now - 7200, M), allow_redirects=False)
check("the old Replay address opens the map in its Replay, on that vessel", _rp.status_code == 302 and _rp.headers["Location"].startswith("/ais/map?") and "replay=" in _rp.headers["Location"] and "mmsi=%d" % M in _rp.headers["Location"], _rp.headers.get("Location"))
_mp = anon.get(B + "/ais/map").text
check("the vessel map has Tools with Replay and Heat map, and the Replay bar, like the aircraft map", all(x in _mp for x in ('id="lv-tools"', 'data-k="past"', 'id="h-heat"', 'id="h-replay"', 'id="lv-replay"', "/static/aisreplay.js", "/static/pasttraffic.js", "/static/heatlayer.js")))
_day = time.strftime("%Y-%m-%d", time.gmtime(now - 3600))
_ht = anon.get(B + "/api/ais/heat.json?day=%s&z=8" % _day).json()
check("the vessel heat map adds the day's positions up on a grid", _ht["found"] == 1 and any(c[2] >= 1 for c in _ht["cells"]) and all(len(c) == 3 for c in _ht["cells"]), _ht)
psql(f"INSERT INTO ais_hidden (mmsi, reason, hidden_by) VALUES ({M}, 't', 't')")
check("a hidden vessel is gone from the track, history and replay", me.get(B + f"/ais/{M}/track.csv").status_code == 404 and "HIST TEST" not in anon.get(B + "/ais/history?hours=24").text and not anon.get(B + f"/api/ais/replay.json?start={now - 7200}&hours=2&mmsi={M}").json()["pts"])
psql(f"DELETE FROM ais_hidden WHERE mmsi = {M}")
setting("export_enabled", "0")
check("switched off, downloads are gone", me.get(B + f"/ais/{M}/track.csv").status_code == 404 and "/track.csv" not in me.get(B + f"/ais/{M}").text)
setting("export_enabled", "1"); setting("ais_photos_enabled", "0")
check("with photographs off none is shown", "example.org/t.jpg" not in anon.get(B + f"/ais/{M}").text)
hd = anon.get(B + "/api/aircraft/abc123/heard.json")
check("an aircraft's heard-by data has its fields", hd.status_code == 200 and set(hd.json()) >= {"hex", "messages", "stations", "other_stations", "window_seconds"}, hd.text[:200])
check("a bad address is refused", anon.get(B + "/api/aircraft/zzz/heard.json").status_code in (400, 404))
check("the flight page has the Messages Heard panel", "Messages Heard" in anon.get(B + "/flight/abc123").text)
psql("DELETE FROM ais_positions WHERE mmsi = %d" % M); psql("DELETE FROM ais_vessels WHERE mmsi = %d" % M); psql("DELETE FROM ais_photos WHERE imo = 9777001")
for k in ("ais_enabled", "export_enabled", "ais_photos_enabled"):
    psql(f"DELETE FROM settings WHERE key = '{k}'")
# a vessel that is not underway is stored far less often
src = open("../app/ais.py", encoding="utf-8").read()
check("a vessel not underway has a long trail gap and its old points are thinned", "_trail_gap" in src and "ais_still_seconds" in src and "rn > 1" in src)
check("the not-underway settings are in Admin > Settings", all(k in open("../app/setting_specs.py", encoding="utf-8").read() for k in ("ais_still_knots", "ais_still_meters", "ais_still_seconds")))
psql("DELETE FROM ais_positions WHERE mmsi=999000222")
psql("INSERT INTO ais_vessels (mmsi, name, ship_type, lat, lon) VALUES (999000222,'MOORED',70,34.7,-92.3) ON CONFLICT DO NOTHING")
psql("INSERT INTO ais_positions (mmsi, ts, lat, lon, speed, course) SELECT 999000222, now() - interval '2 hours' + (g || ' minutes')::interval, 34.7, -92.3, 0.0, 10 FROM generate_series(0, 40) g")
before = psql("SELECT count(*) FROM ais_positions WHERE mmsi=999000222")
check("41 once-a-minute points of a moored vessel exist to be thinned", before == "41", before)
src_sql = open("../app/ais.py", encoding="utf-8").read().split('d.execute("DELETE FROM ais_positions WHERE id IN (')[1].split('",   #')[0]
sql = ("DELETE FROM ais_positions WHERE id IN (" + src_sql.replace('" "', "").replace('"\n              "', "")).replace("%s", "1800", 1).replace("%s", "0.5", 1)
sql = re.sub(r'"\s*"', "", sql)
sql = sql.replace("now() - interval '3 hours' AND now() - interval '1 hour'", "now() - interval '3 hours' AND now() - interval '1 hour'")
psql(sql)
after = psql("SELECT count(*) FROM ais_positions WHERE mmsi=999000222")
check("thinning keeps about one point per half hour for a moored vessel (and its first point)", after.isdigit() and 2 <= int(after) <= 6, after)
psql("DELETE FROM ais_positions WHERE mmsi=999000222"); psql("DELETE FROM ais_vessels WHERE mmsi=999000222")
print("ALL PASS" if ok_all else "SOME FAILED")
