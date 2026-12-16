"""The v1 API for APRS, satellites and mesh: every address answers with a key, has the shape the website's pages show, pages its lists, respects the switch, and is in the docs."""
import re, subprocess, requests
exec(open("roles_test.py", encoding="utf-8").read().split("ok_all=True")[0])
ok_all = True
def check(n, c, x=""):
    global ok_all
    print(("PASS " if c else "FAIL ") + n, "" if c else x); ok_all &= bool(c)
def psql(sql):
    return subprocess.run(["ssh", "-q", "nastemp", f"echo $TEST_SUDO_PASSWORD | sudo -S -p '' /usr/local/bin/docker exec adsb-portal-db psql -U portal -d portal -tA -c \"{sql}\""], capture_output=True, text=True).stdout.strip()
AJAX = {"X-Requested-With": "XMLHttpRequest"}
adm = sess("marty", PW)
t = re.search(r'name="csrf_token" value="([^"]+)"', adm.get(B + "/admin/api-keys").text).group(1)
r = adm.post(B + "/admin/api-keys/create", data={"csrf_token": t, "username": "marty", "name": "radio test", "note": ""}, headers=AJAX)
key = (re.search(r"(ask_[A-Za-z0-9_-]{20,})", r.json().get("html", "")) or [None, None])[1]
check("a key for the test", bool(key), r.text[:200])
H = {"Authorization": "Bearer " + key}
def get(path, **kw):
    return requests.get(B + path, headers=H, timeout=90, **kw)
for p in ("/api/v1/aprs/stations", "/api/v1/mesh/nodes", "/api/v1/satellites"):
    check(p + " needs a key", requests.get(B + p).status_code == 401)

# APRS
r = get("/api/v1/aprs/stations?limit=3")
j = r.json() if r.status_code == 200 else {}
check("APRS stations: a page with a total and the kinds", r.status_code == 200 and "stations" in j and "total" in j and j["limit"] == 3 and len(j["stations"]) <= 3 and "kinds" in j, r.text[:200])
if j.get("stations"):
    s0 = j["stations"][0]
    check("a station carries more than the map's list does", {"call", "lat", "lon", "kind", "last_heard", "airport"} <= set(s0), list(s0))
    one = get("/api/v1/aprs/stations/" + s0["call"].replace("/", "~"))
    check("one station: station, trail and weather", one.status_code == 200 and {"station", "trail", "weather"} <= set(one.json()), one.status_code)
check("APRS weather and overview answer", get("/api/v1/aprs/weather").status_code == 200 and "heard_last_hour" in get("/api/v1/aprs/overview").json())
check("an unknown station is 404", get("/api/v1/aprs/stations/ZZ9ZZZ-99").status_code == 404)

# satellites
r = get("/api/v1/satellites")
j = r.json() if r.status_code == 200 else {}
check("satellites: the list with radios, tags, activity and orbit age", r.status_code == 200 and j.get("satellites") and all(k in j["satellites"][0] for k in ("norad", "name", "group", "tags", "activity", "radios", "orbit_data", "what_you_need")), r.text[:200])
r = get("/api/v1/satellites/passes?lat=34.75&lon=-92.3&hours=24&min=10")
j = r.json() if r.status_code == 200 else {}
check("passes: times, sky track, tuning and light for a place", r.status_code == 200 and "passes" in j and j["place"]["lat"] == 34.75 and "above_horizon_now" in j and "fixed_in_sky" in j, r.text[:200])
if j.get("passes"):
    p0 = j["passes"][0]
    check("a pass has what the page shows", all(k in p0 for k in ("rise", "peak", "set", "max_elevation", "sky_track", "tuning", "light", "name", "norad")) and p0["sky_track"] and p0["sky_track"][0]["azimuth"] is not None, list(p0))
    only = get("/api/v1/satellites/passes?lat=34.75&lon=-92.3&hours=48&min=5&sat=" + str(p0["norad"])).json()
    check("?sat= narrows to that satellite", only["passes"] and all(x["norad"] == p0["norad"] for x in only["passes"]))
g = get("/api/v1/satellites/positions")
check("positions: GeoJSON", g.status_code == 200 and g.json().get("type") == "FeatureCollection")
im = get("/api/v1/satellites/images?limit=5")
check("images: pictures, loops and filter choices", im.status_code in (200, 404) and (im.status_code == 404 or {"images", "loops", "filters", "total"} <= set(im.json())), im.status_code)

# mesh
r = get("/api/v1/mesh/nodes?limit=5&placed=1")
j = r.json() if r.status_code == 200 else {}
check("mesh nodes: a page with a total", r.status_code in (200, 404) and (r.status_code == 404 or ("nodes" in j and "total" in j and len(j["nodes"]) <= 5 and all("community" not in n for n in j["nodes"]))), r.text[:200])
if j.get("nodes"):
    nid = j["nodes"][0]["id"]
    one = get("/api/v1/mesh/nodes/" + nid.lstrip("!"))
    check("one node: node, heard by, neighbors, owners", one.status_code == 200 and {"node", "heard_by", "neighbors", "owners"} <= set(one.json()), one.text[:200])
    check("its history answers", get("/api/v1/mesh/nodes/" + nid.lstrip("!") + "/history?hours=24").status_code in (200, 404))
for p in ("overview", "links", "coverage", "health", "weather", "planning", "communities"):
    rr = get("/api/v1/mesh/" + p)
    check(f"mesh {p} answers", rr.status_code in (200, 404) and (rr.status_code == 404 or isinstance(rr.json(), dict)), rr.status_code)
check("a bad node id is 404", get("/api/v1/mesh/nodes/nothex").status_code == 404)

# switch and docs
docs = requests.get(B + "/api/docs").text
check("the docs list the new addresses", all(x in docs for x in ("/api/v1/aprs/stations", "/api/v1/satellites/passes", "/api/v1/mesh/nodes/&lt;id&gt;", "APRS, Satellites and Mesh")), "")
check("the index lists the three", all(x in [e["path"] for e in get("/api/v1/").json()["endpoints"]] for x in ("/api/v1/aprs/stations", "/api/v1/satellites", "/api/v1/mesh/nodes")))
st = adm.get(B + "/admin/settings").text
check("their switches are in Admin > Settings", all(x in st for x in ("API: APRS Endpoint", "API: Satellites Endpoint", "API: Mesh Endpoint")))
psql("INSERT INTO settings (key, value) VALUES ('api_ep_mesh', '0') ON CONFLICT (key) DO UPDATE SET value = '0'")
rr = get("/api/v1/mesh/nodes")
check("a switched-off mesh answers 403 for every mesh address", rr.status_code == 403 and get("/api/v1/mesh/health").status_code == 403 and rr.json()["error"] == "endpoint_disabled")
psql("INSERT INTO settings (key, value) VALUES ('api_ep_mesh', '1') ON CONFLICT (key) DO UPDATE SET value = '1'")
psql("DELETE FROM api_keys WHERE name = 'radio test'")
print("ALL PASS" if ok_all else "SOME FAILED")
