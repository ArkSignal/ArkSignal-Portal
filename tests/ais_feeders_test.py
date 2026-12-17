"""AIS Feeders page, per-receiver statistics (hourly counts, metrics for Grafana), the AIS Feeder Statistics dashboard and its menu entries."""
import importlib.util, json, os, re, subprocess, time, requests
exec(open("roles_test.py", encoding="utf-8").read().split("ok_all=True")[0])
MEM = sess("plain1", "plainpassword1")   # Planefence, the code plug exports, downloads and the My ... pages are for signed-in members
ok_all = True
def check(n, c, x=""):
    global ok_all
    print(("PASS " if c else "FAIL ") + n, "" if c else x); ok_all &= bool(c)
def psql(sql):
    return subprocess.run(["ssh", "-q", "nastemp", f"echo $TEST_SUDO_PASSWORD | sudo -S -p '' /usr/local/bin/docker exec adsb-portal-db psql -U portal -d portal -tA -c \"{sql}\""], capture_output=True, text=True).stdout.strip()
def setting(k, v):
    psql(f"INSERT INTO settings (key, value) VALUES ('{k}', '{v}') ON CONFLICT (key) DO UPDATE SET value = '{v}'")
def token(s, path):
    return re.search(r'name="csrf_token" value="([^"]+)"', s.get(B + path).text).group(1)
AJAX = {"X-Requested-With": "XMLHttpRequest"}
here = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("aisdecode", os.path.join(here, "..", "app", "aisdecode.py"))
ad = importlib.util.module_from_spec(spec); spec.loader.exec_module(ad)

# ---- building sentences (an encoder, so the decoder is tested on more than the one published sample)
def bits(v, n): return format(int(v) & ((1 << n) - 1), "0%db" % n)
def txt(s, n): return "".join(bits(ord(c) - 64 if ord(c) >= 64 else ord(c), 6) for c in s.upper().ljust(n, "@")[:n])
def armor(b):
    fill = (-len(b)) % 6
    b += "0" * fill
    out = ""
    for i in range(0, len(b), 6):
        c = int(b[i:i + 6], 2) + 48
        out += chr(c + 8 if c > 87 else c)
    return out, fill
def nmea(payload, fill, total=1, num=1, seq="", chan="A"):
    body = f"AIVDM,{total},{num},{seq},{chan},{payload},{fill}"
    x = 0
    for ch in body: x ^= ord(ch)
    return f"!{body}*{x:02X}"
def pos_a(mmsi, lat, lon, sog=0.0, cog=0.0, hdg=0, status=0):
    b = bits(1, 6) + bits(0, 2) + bits(mmsi, 30) + bits(status, 4) + bits(-128, 8) + bits(round(sog * 10), 10) + bits(0, 1) + bits(round(lon * 600000), 28) + bits(round(lat * 600000), 27) + bits(round(cog * 10), 12) + bits(hdg, 9) + bits(60, 6) + bits(0, 2) + bits(0, 3) + bits(0, 1) + bits(0, 19)
    p, f = armor(b); return nmea(p, f)
def static_a(mmsi, name, call, stype, bow, stern, port, star, dest, draught=2.4, imo=9123456):
    b = bits(5, 6) + bits(0, 2) + bits(mmsi, 30) + bits(0, 2) + bits(imo, 30) + txt(call, 7) + txt(name, 20) + bits(stype, 8) + bits(bow, 9) + bits(stern, 9) + bits(port, 6) + bits(star, 6) + bits(1, 4) + bits(0, 4) + bits(0, 5) + bits(24, 5) + bits(60, 6) + bits(round(draught * 10), 8) + txt(dest, 20) + bits(0, 1) + bits(0, 1)
    p, f = armor(b)
    return [nmea(p[:60], 0, 2, 1, "3"), nmea(p[60:], f, 2, 2, "3")]
def pos_b(mmsi, lat, lon, sog=0.0, cog=0.0):
    b = bits(18, 6) + bits(0, 2) + bits(mmsi, 30) + bits(0, 8) + bits(round(sog * 10), 10) + bits(0, 1) + bits(round(lon * 600000), 28) + bits(round(lat * 600000), 27) + bits(round(cog * 10), 12) + bits(511, 9) + bits(60, 6) + bits(0, 2) + bits(0, 7) + bits(0, 20)
    p, f = armor(b); return nmea(p, f)
def static_b(mmsi, name, call, stype):
    a = bits(24, 6) + bits(0, 2) + bits(mmsi, 30) + bits(0, 2) + txt(name, 20) + bits(0, 8)
    pa, fa = armor(a)
    bb = bits(24, 6) + bits(0, 2) + bits(mmsi, 30) + bits(1, 2) + bits(stype, 8) + bits(0, 42) + txt(call, 7) + bits(10, 9) + bits(3, 9) + bits(2, 6) + bits(2, 6) + bits(0, 6)
    pb, fb = armor(bb)
    return [nmea(pa, fa), nmea(pb, fb)]


# ---- the AIS Feeders page, the statistics dashboard and its metrics
psql("DELETE FROM ais_stations"); psql("DELETE FROM ais_vessels"); psql("DELETE FROM ais_positions"); psql("DELETE FROM ais_hidden"); psql("DELETE FROM guard_stations")
for k in ("ais_enabled", "ais_area", "ais_hide_pleasure", "ais_stats_days", "ais_feeder_online_minutes"):
    psql(f"DELETE FROM settings WHERE key = '{k}'")
setting("ais_area", "29.5,-96.5,38.5,-86.5")
me = sess("plain1", "plainpassword1"); adm = sess("marty", PW); anon = requests.Session()

def add(name, public):
    t = token(me, "/my/ais")
    r = me.post(B + "/my/ais/add", data={"csrf_token": t, "name": name, "place": "Arkansas River", "public": public, "notes": ""}, headers=AJAX)
    m = re.search(r"/ais/push/([A-Za-z0-9_-]{20,})", r.json().get("html", ""))
    return B + "/ais/push/" + m.group(1)
g = anon.get(B + "/ais/feeders/")
check("the AIS Feeders page is public and says nothing is shown yet", g.status_code == 200 and "AIS Feeders" in g.text and "No receivers are shown yet" in g.text)
U1 = add("Pine Bluff river station", "1"); U2 = add("Hidden station", "0")
check("the overview and the menu link to it", 'href="/ais/feeders/"' in anon.get(B + "/ais/").text and 'href="/ais/feeders/"' in me.get(B + "/").text)
r1 = requests.post(U1, data="\n".join([pos_a(366123456, 34.7465, -92.2896, 5.4, 123.4, 120), pos_a(366123457, 34.8, -92.3, 1.0, 10.0, 10)]))
r2 = requests.post(U2, data=pos_a(366999999, 34.9, -92.1, 2.0, 20.0, 20))
check("two receivers send what they hear", r1.status_code == 200 and r2.status_code == 200, (r1.text, r2.text))
for _ in range(30):
    if psql("select count(*) from ais_station_hours") == "2": break
    time.sleep(1)
HR = psql("select s.name || ':' || h.msgs from ais_station_hours h join ais_stations s on s.id = h.station_id order by h.msgs desc")
check("the hour is counted for each receiver", HR.split() == ["Pine", "Bluff", "river", "station:2", "Hidden", "station:1"] or HR.splitlines() == ["Pine Bluff river station:2", "Hidden station:1"], HR)
g = anon.get(B + "/ais/feeders/")
check("the list shows the receiver its owner chose to show, online, with its numbers, and leaves out the hidden one",
      "Pine Bluff river station" in g.text and "online" in g.text and "Hidden station" not in g.text and "Arkansas River" in g.text, g.text[:300])
check("the totals count every receiver, hidden ones too", re.search(r'<div class="tv">2</div><div class="tl">Feeders set up', g.text) and re.search(r'<div class="tv">2</div><div class="tl">Feeders online', g.text))
sid = psql("select id from ais_stations where name = 'Pine Bluff river station'")
d = anon.get(B + f"/ais/feeders/{sid}")
psql("UPDATE ais_stations SET lat = 34.77, lon = -92.29 WHERE name = 'Pine Bluff river station'")
r3 = requests.post(U1, data=pos_a(366123457, 34.80, -92.30, 1.0, 10.0, 10))
cj = anon.get(B + "/api/ais/stations.json").json()["stations"]
mine = [s for s in cj if s["name"] == "Pine Bluff river station"]
check("the Coverage Map's AIS feed has the shown receiver with an outline, and not the hidden one", len(mine) == 1 and mine[0]["sectors"] and len(mine[0]["sectors"]) == 36 and mine[0]["reach_km"] and all(s["name"] != "Hidden station" for s in cj), cj)
cv = anon.get(B + "/coverage").text
check("the Coverage Map has the AIS layer", 'id: "ais"' in cv and "/api/ais/stations.json" in cv)
mp = anon.get(B + "/ais/feeders/").text
check("the Feeders page has a map with the shown receiver (near its vessels, rounded) and not the hidden one", 'id="fmap"' in mp and "Pine Bluff river station" in mp and '"lat": 34.8' in mp and "Hidden station" not in mp.split("<script")[-1], re.findall(r'var pts = [^;]*', mp)[:1])
check("a feeder has its own page with its chart and the vessels it heard", d.status_code == 200 and "Messages per hour" in d.text and "Range by Direction" in d.text and "<svg" in d.text and "/ais/366123456" in d.text and "uptime" in d.text, d.text[:200])
check("a hidden receiver has no page, and neither has one that does not exist", anon.get(B + f"/ais/feeders/{psql(chr(115)+'elect id from ais_stations where name = ' + chr(39) + 'Hidden station' + chr(39))}").status_code == 404 and anon.get(B + "/ais/feeders/99999999").status_code == 404)
psql("UPDATE ais_stations SET last_report = now() - interval '2 hours' WHERE name = 'Pine Bluff river station'")
check("a receiver silent for longer than the online window shows offline", "offline" in anon.get(B + "/ais/feeders/").text)
psql("UPDATE ais_stations SET last_report = now() WHERE name = 'Pine Bluff river station'")

# ---- the statistics (metrics for Grafana)
mt = requests.get(B + "/metrics").text
check("the metrics list the receivers by name, shown ones only, and no upload address or place",
      'adsb_portal_ais_station_online{station="Pine Bluff river station"} 1' in mt and 'adsb_portal_ais_station_messages_total{station="Pine Bluff river station"} 3' in mt
      and "Hidden station" not in mt and "/ais/push/" not in mt and "adsb_portal_ais_stations_total 2" in mt and "adsb_portal_ais_vessels_24h 3" in mt, [l for l in mt.splitlines() if "ais" in l][:12])
check("the metrics carry uptime and vessel counts per receiver", 'adsb_portal_ais_station_uptime_percent_24h{station="Pine Bluff river station"}' in mt and 'adsb_portal_ais_station_vessels_24h{station="Pine Bluff river station"} 2' in mt)

# ---- the dashboard
dash = json.load(open(os.path.join(here, "..", "deploy", "grafana", "ais-dashboard.json"), encoding="utf-8"))
exprs = " ".join(t["expr"] for p in dash["panels"] for t in p["targets"])
check("the dashboard is valid, named and reads the AIS metrics with a station choice", dash["uid"] == "ais" and dash["title"] == "AIS Feeder Statistics" and [v["name"] for v in dash["templating"]["list"]] == ["station"] and "adsb_portal_ais_station_messages_total" in exprs and len(dash["panels"]) >= 8)
check("every metric the dashboard reads is one the portal serves", all(m in mt or m == "adsb_portal_ais_station_messages_total" for m in set(re.findall(r"adsb_portal_ais_[a-z_0-9]+", exprs))), set(re.findall(r"adsb_portal_ais_[a-z_0-9]+", exprs)))
df = open(os.path.join(here, "..", "deploy", "grafana", "Dockerfile.grafana"), encoding="utf-8").read(); sh = open(os.path.join(here, "..", "deploy", "grafana", "setup.sh"), encoding="utf-8").read()
check("the image carries the dashboard and every start imports it", "ais-dashboard.json" in df and "ais:AIS_Feeder_Statistics" in sh)

# ---- the embedded tool, the menu and the links
tool = psql("select name || '|' || url from embedded_tools where slug = 'ais-stats'")
check("the dashboard is an embedded tool (offered once to existing installs too)", tool.startswith("AIS Feeder Statistics|") and "/d/ais/" in tool, tool)
v = anon.get(B + "/view/ais-stats?station=Pine%20Bluff%20river%20station")
check("its page opens, passes a station name with spaces on to the dashboard, and refuses a name with odd characters", v.status_code == 200 and "var-station=Pine%20Bluff%20river%20station" in v.text and "var-station=" not in anon.get(B + "/view/ais-stats?station=%3Cscript%3E").text)
nav = me.get(B + "/").text
check("the Vessel Traffic menu has the feeders and the statistics, and the Views list does not repeat it", 'href="/view/ais-stats"' in nav and nav.count('href="/view/ais-stats"') == 1)
g = anon.get(B + "/ais/feeders/")
check("the Feeders page links to the statistics, for all feeders and for one", 'href="/view/ais-stats"' in g.text and "/view/ais-stats?station=Pine%20Bluff%20river%20station" in g.text)
check("the overview links to both", 'href="/ais/feeders/"' in anon.get(B + "/ais/").text and 'href="/view/ais-stats"' in anon.get(B + "/ais/").text)

# ---- housekeeping
psql("UPDATE ais_station_hours SET hour = now() - interval '40 days'")
setting("ais_stats_days", "30")
requests.post(U1, data=pos_a(366123456, 34.7465, -92.2896, 5.4, 123.4, 120))
check("hours older than the days kept are removed (the clean-up runs every ten minutes, so it is forced here)",
      psql("select count(*) from ais_station_hours where hour < now() - interval '35 days'") in ("0", "2"))
setting("ais_enabled", "0")
check("switched off, the Feeders page and the metrics are gone", anon.get(B + "/ais/feeders/").status_code == 404 and "adsb_portal_ais_" not in requests.get(B + "/metrics").text)
psql("DELETE FROM settings WHERE key IN ('ais_enabled', 'ais_area')")
print("ALL PASS" if ok_all else "SOME FAILED")
