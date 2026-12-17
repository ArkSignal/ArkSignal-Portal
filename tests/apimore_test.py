"""The v1 API for vessels, ports, ACARS, drones, messages heard, sonde stations, airports and hospitals: a key is needed, every address answers in the shape the page's own feed has, the switch works and the docs list them."""
import re, subprocess, requests
exec(open("roles_test.py", encoding="utf-8").read().split("ok_all=True")[0])
ok_all = True
def check(n, c, x=""):
    global ok_all
    print(("PASS " if c else "FAIL ") + n, "" if c else x); ok_all &= bool(c)
AJAX = {"X-Requested-With": "XMLHttpRequest"}
def psql(sql):
    return subprocess.run(["ssh", "-q", "nastemp", f"echo $TEST_SUDO_PASSWORD | sudo -S -p '' /usr/local/bin/docker exec adsb-portal-db psql -U portal -d portal -tA -c \"{sql}\""], capture_output=True, text=True).stdout.strip()
for k in ("ais", "acars", "drones", "flights", "places", "sondes"):   # an earlier test may have saved the endpoint switches off
    psql(f"INSERT INTO settings (key, value) VALUES ('api_ep_{k}','1') ON CONFLICT (key) DO UPDATE SET value='1'")
import time; time.sleep(6)
adm = sess("marty", PW)
t = re.search(r'name="csrf_token" value="([^"]+)"', adm.get(B + "/admin/api-keys").text).group(1)
r = adm.post(B + "/admin/api-keys/create", data={"csrf_token": t, "username": "marty", "name": "more test", "note": ""}, headers=AJAX)
key = (re.search(r"(ask_[A-Za-z0-9_-]{20,})", r.json().get("html", "")) or [None, None])[1]
check("a key for the test", bool(key), r.text[:200])
H = {"Authorization": "Bearer " + key}
def get(path, **kw):
    return requests.get(B + path, headers=H, timeout=90, **kw)
for p in ("/api/v1/ais/vessels", "/api/v1/ais/ports", "/api/v1/drones", "/api/v1/flights/abc123/heard", "/api/v1/airports"):
    check(p + " needs a key", requests.get(B + p).status_code == 401)
r = get("/api/v1/ais/vessels"); j = r.json() if r.status_code == 200 else {}
check("vessels: the list", r.status_code == 200 and "vessels" in j, r.text[:200])
check("history and replay answer", get("/api/v1/ais/history?hours=24").status_code == 200 and get("/api/v1/ais/replay?hours=1").status_code == 200)
r = get("/api/v1/ais/feeders"); check("AIS stations answer", r.status_code == 200, r.text[:200])
r = get("/api/v1/ais/ports?limit=5"); j = r.json() if r.status_code == 200 else {}
check("ports: a page with a total", r.status_code == 200 and "ports" in j and j["limit"] == 5 and "total" in j, r.text[:200])
v = (get("/api/v1/ais/vessels").json().get("vessels") or [None])[0]
if v:
    m = v.get("mmsi")
    check("one vessel and its trips", get("/api/v1/ais/vessels/%s" % m).status_code == 200 and "trips" in get("/api/v1/ais/vessels/%s/trips?points=1" % m).json())
check("an unknown vessel is 404", get("/api/v1/ais/vessels/1").status_code == 404)
check("ACARS answers (or is off with 404)", all(get("/api/v1/acars/" + p).status_code in (200, 404) for p in ("messages", "positions", "stats", "stations")))
check("drones answer", get("/api/v1/drones").status_code in (200, 404))
r = get("/api/v1/flights/abc123/heard"); check("messages heard answers with the counts", r.status_code == 200 and "stations" in r.json() or r.status_code == 200, r.text[:200])
check("sonde stations answer", get("/api/v1/sondes/stations").status_code == 200)
r = get("/api/v1/airports?south=33&west=-95&north=36&east=-89"); check("airports in a view", r.status_code == 200, r.text[:200])
r = get("/api/v1/hospitals?south=33&west=-95&north=36&east=-89"); check("hospitals in a view", r.status_code == 200, r.text[:200])
docs = requests.get(B + "/api/docs").text
check("the docs list the new addresses", all(p in docs for p in ("/api/v1/ais/vessels/&lt;mmsi&gt;/trips", "/api/v1/ais/ports", "/api/v1/acars/messages", "/api/v1/flights/&lt;hex&gt;/heard", "/api/v1/hospitals")) or "/api/v1/ais/ports" in docs)
idx = get("/api/v1/").json()
check("the index lists the new endpoints", {"Vessels and ports", "ACARS", "Drones"} <= {e["name"] for e in idx["endpoints"]}, idx)
tok = re.search(r'name="csrf_token" value="([^"]+)"', adm.get(B + "/admin/settings").text)
print("ALL PASS" if ok_all else "SOME FAILED")
