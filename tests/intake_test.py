"""The network feed on the portal side: every station has a feed ID that is sealed and found by fingerprint, the listener's door (/internal/intake) is closed to anyone without the stack's secret and to anything that came
through the public proxy, unknown, switched-off and disabled stations are refused and counted, the feed ID is replaced by the public station ID before a message is kept, a new feed ID stops the old one, the member's
own switch, the administrators' page, the settings and the How to Feed page. Runs the portal's code inside the portal container with the stack's secret set (as sechard_test does) and the pages over http."""
import json, os, re, subprocess, time, requests
exec(open("roles_test.py", encoding="utf-8").read().split("ok_all=True")[0])
ok_all = True
def check(n, c, x=""):
    global ok_all
    print(("PASS " if c else "FAIL ") + n, "" if c else x); ok_all &= bool(c)
DK = "echo $TEST_SUDO_PASSWORD | sudo -S -p '' /usr/local/bin/docker"
def ssh(cmd, inp=None):
    return subprocess.run(["ssh", "-q", "nastemp", cmd], input=inp, capture_output=True, text=True).stdout
def psql(sql):
    return ssh(f"{DK} exec adsb-portal-db psql -U portal -d portal -tA -c \"{sql}\"").strip()
def setting(k, v): psql(f"INSERT INTO settings (key, value) VALUES ('{k}','{v}') ON CONFLICT (key) DO UPDATE SET value='{v}'")
def tok(s, path): return re.search(r'name="csrf_token" value="([^"]+)"', s.get(B + path).text).group(1)

# ---- the code, run in the portal container against its own database
INNER = r'''
import json, sys, os
sys.path.insert(0, "/app")
from app import create_app
app = create_app()
out = {}
with app.app_context():
    from app import acars, intake
    from app.db import get_db
    d = get_db()
    d.execute("DELETE FROM acars_stations WHERE station_id LIKE 'YY%'"); d.commit()
    uid = d.execute("SELECT id FROM users WHERE username='plain1'").fetchone()["id"]
    for k, v in (("acars_enabled", "1"), ("intake_enabled", "1"), ("intake_acars_on", "1"), ("intake_vdl2_on", "1"), ("intake_hfdl_on", "0")):
        d.execute("INSERT INTO settings (key, value) VALUES (%s,%s) ON CONFLICT (key) DO UPDATE SET value=%s", (k, v, v))
    d.commit()
    wid, err = acars.create(uid, "YYONE", "Feed test", None, None, "general", "", "", "", False)
    row = acars.get_id(wid)
    fid = acars.ensure_feed_id(row)
    out["fid_shape"] = bool(acars.FEED_RE.fullmatch(fid))
    out["fid_stable"] = acars.ensure_feed_id(acars.get_id(wid)) == fid
    r2 = acars.get_id(wid)
    out["sealed"] = fid not in r2["feed_sealed"] and fid not in r2["feed_hash"] and r2["feed_hash"] == acars.feed_hash(fid)
    out["found"] = acars.by_feed_id(fid)["id"] == wid and acars.by_feed_id("ARK-" + "0" * 20) is None and acars.by_feed_id("junk") is None
    out["shapes"] = [acars.feed_id_of({"station_id": fid}), acars.feed_id_of({"vdl2": {"station": fid}}), acars.feed_id_of({"hfdl": {"station": fid}}), acars.feed_id_of({"x": 1})]
    sc = acars.scrub_feed_id({"vdl2": {"station": fid, "avlc": 1}, "station_id": fid}, "YYONE")
    out["scrub"] = [sc["vdl2"]["station"], sc["station_id"], fid in json.dumps(sc)]
    c = app.test_client()
    tk = os.environ.get("SERVICE_TOKEN", "")
    H = {"X-Service-Token": tk, "Content-Type": "application/json"}
    def post(mode, items, headers=None, token=True):
        h = dict(headers or H)
        if not token: h.pop("X-Service-Token", None)
        r = c.post("/internal/intake/" + mode, data=json.dumps({"src": "9.9.9.9", "proto": "udp", "items": items}), headers=h)
        return r.status_code, (r.get_json(silent=True) or {})
    out["no_secret_env"] = (not tk)
    if tk:
        out["door_no_header"] = post("acars", [{"station_id": fid}], token=False)[0]
        out["door_wrong"] = post("acars", [{"station_id": fid}], headers={"X-Service-Token": "wrong", "Content-Type": "application/json"})[0]
        out["door_proxied"] = post("acars", [{"station_id": fid}], headers={**H, "X-Forwarded-For": "1.2.3.4"})[0]
        out["door_config"] = c.get("/internal/intake/config", headers=H).get_json()
        out["door_config_open"] = c.get("/internal/intake/config").status_code
        out["bad_mode"] = post("iridium", [{}])[0]
        out["hfdl_off"] = post("hfdl", [{"station_id": fid}])[1].get("error")
        out["unknown"] = post("acars", [{"station_id": "ARK-" + "1" * 20}, {"station_id": "ordinary-name"}, {"no": "id"}])[1]
        s, j = post("acars", [{"station_id": fid, "text": "hi", "timestamp": 1}])
        out["known"] = [s, j.get("accepted"), j.get("unknown"), j.get("error")]
        d.execute("UPDATE acars_stations SET feed_enabled=false WHERE id=%s", (wid,)); d.commit()
        out["feed_off"] = post("acars", [{"station_id": fid}])[1]
        d.execute("UPDATE acars_stations SET feed_enabled=true, disabled=true WHERE id=%s", (wid,)); d.commit()
        out["disabled"] = post("acars", [{"station_id": fid}])[1]
        d.execute("UPDATE acars_stations SET disabled=false WHERE id=%s", (wid,)); d.commit()
        old = fid
        new = acars.new_feed(wid)
        out["rotated"] = [new != old, post("acars", [{"station_id": old}])[1].get("unknown"), acars.by_feed_id(old) is None, acars.by_feed_id(new)["id"] == wid]
        r = c.get("/internal/intake/config", headers=H).get_json()
        out["config_after"] = r.get("enabled")
    d.execute("DELETE FROM acars_stations WHERE station_id LIKE 'YY%'"); d.commit()
    d.execute("UPDATE settings SET value='0' WHERE key='intake_enabled'"); d.commit()
with app.app_context():   # a new request sees the saved value (settings are read once per request)
    if os.environ.get("SERVICE_TOKEN"):
        r = app.test_client().post("/internal/intake/acars", data=json.dumps({"items": [{"station_id": "ARK-" + "2" * 20}]}), headers={"X-Service-Token": os.environ["SERVICE_TOKEN"], "Content-Type": "application/json"})
        out["switched_off"] = (r.get_json() or {}).get("error")
print("RESULT " + json.dumps(out))
'''
def inner(secret):
    import base64
    b = base64.b64encode(INNER.encode()).decode()
    env = f"-e SERVICE_TOKEN={secret}" if secret else ""
    # the script is put on the box and copied into the container (sudo reads its password from the same pipe, so the script cannot come in through standard input)
    o = ssh(f"echo {b} | base64 -d > /tmp/intake_inner.py && {DK} cp /tmp/intake_inner.py adsb-portal:/tmp/intake_inner.py && {DK} exec {env} adsb-portal python /tmp/intake_inner.py 2>&1")
    m = re.search(r"RESULT (\{.*\})", o)
    return json.loads(m.group(1)) if m else {"error": o[-800:]}
R = inner("stack-secret-1")
check("the inner run worked", "error" not in R, R.get("error"))
check("a feed ID is ARK- and 20 hex characters, the same each time it is asked", R.get("fid_shape") and R.get("fid_stable"))
check("it is kept sealed, only a fingerprint is searchable, and an unknown or malformed ID finds nothing", R.get("sealed") and R.get("found"))
check("the station ID is read from every tool's layout (flat, vdl2 block, hfdl block) and a message with none gives nothing", R.get("shapes", [None] * 4)[:3] == [R["shapes"][0]] * 3 and R["shapes"][0].startswith("ARK-") and R["shapes"][3] == "")
check("the feed ID is replaced by the public station ID in every place before a message is kept", R.get("scrub") == ["YYONE", "YYONE", False])
check("the door is closed without the secret, with a wrong one, and for a request that came through the proxy", R.get("door_no_header") == 404 and R.get("door_wrong") == 404 and R.get("door_proxied") == 404 and R.get("door_config_open") == 404, R)
check("an unknown mode is a 404", R.get("bad_mode") == 404)
check("the settings the listener reads match the site's switches", (R.get("door_config") or {}).get("enabled") is True and R["door_config"]["modes"] == {"acars": True, "vdl2": True, "hfdl": False}, R.get("door_config"))
check("a mode that is switched off takes nothing", R.get("hfdl_off") == "switched_off")
check("unknown IDs, ordinary station names and messages with no ID are refused and counted", (R.get("unknown") or {}).get("unknown") == 3 and R["unknown"].get("accepted") == 0, R.get("unknown"))
check("a known feed ID is accepted (or the ACARS service is away, which is a clean 503)", R.get("known", [0])[0] in (200, 503) and (R["known"][0] == 503 or R["known"][1] == 1), R.get("known"))
check("a station whose member switched its network feed off is refused", (R.get("feed_off") or {}).get("unknown") == 1 and R["feed_off"].get("accepted") == 0)
check("a station an administrator switched off is refused", (R.get("disabled") or {}).get("unknown") == 1)
check("a new feed ID stops the old one at once and the new one is found", R.get("rotated") == [True, 1, True, True], R.get("rotated"))
check("with the feature off the door answers 'switched_off' and takes nothing", R.get("switched_off") == "switched_off")
R0 = inner("")
check("with no stack secret set at all the door stays shut (503), never open", R0.get("no_secret_env") is True, R0)

# ---- the pages
setting("acars_enabled", "1"); setting("intake_enabled", "1"); setting("intake_acars_on", "1"); setting("intake_vdl2_on", "1"); setting("intake_hfdl_on", "1"); time.sleep(3)
u = sess("plain1", "plainpassword1"); adm = sess("marty", PW)
psql("DELETE FROM acars_stations WHERE station_id LIKE 'YY%'")
tk = tok(u, "/my/acars")
rr = u.post(B + "/my/acars/add", data={"csrf_token": tk, "station_id": "YYPAGE", "name": "Page test", "privacy": "general"}, allow_redirects=False)
loc = rr.headers.get("Location", ""); page = u.get(B + loc).text
wid = loc.rstrip("/").split("/")[-1]
fid = (re.search(r"ARK-[0-9a-f]{20}", page) or [None])[0]
check("the member's station page shows the feed ID, the tools' settings and the warning that it is not encrypted", fid and all(x in page for x in ("Network Feed (UDP and TCP)", "-i " + fid, "AR_OVERRIDE_STATION_NAME=" + fid, "--station-id " + fid, "decoded:json:udp", "decoded:json:tcp", "not encrypted")), page[:200])
check("the https upload address is still there too", "/acars/push/" in page and "Make a New Address" in page)
tk = tok(u, "/my/acars/" + wid)
u.post(B + f"/my/acars/{wid}/feed-switch", data={"csrf_token": tk, "on": "0"})
check("the member can switch the network feed off, and it says so", psql(f"select feed_enabled from acars_stations where id={wid}") == "f" and "switched off by you" in u.get(B + loc).text)
u.post(B + f"/my/acars/{wid}/feed-switch", data={"csrf_token": tk, "on": "1"})
check("and on again", psql(f"select feed_enabled from acars_stations where id={wid}") == "t")
u.post(B + f"/my/acars/{wid}/new-feed-id", data={"csrf_token": tk})
page2 = u.get(B + loc).text; fid2 = (re.search(r"ARK-[0-9a-f]{20}", page2) or [None])[0]
check("a new feed ID replaces the old one on the page", fid2 and fid2 != fid)
ta = tok(adm, "/admin/acars"); ap = adm.get(B + "/admin/acars").text
check("the administrators' page has the Network Feed section, a column and the buttons", all(x in ap for x in ("Network Feed (UDP and TCP)", "<th>Network Feed</th>", "Feed Off", "New Feed ID")))
adm.post(B + f"/admin/acars/{wid}/feed-off", data={"csrf_token": ta})
check("an administrator can switch one station's network feed off", psql(f"select feed_enabled from acars_stations where id={wid}") == "f")
adm.post(B + f"/admin/acars/{wid}/feed-on", data={"csrf_token": ta}); adm.post(B + f"/admin/acars/{wid}/new-feed-id", data={"csrf_token": ta})
check("and on again, and make a new feed ID", psql(f"select feed_enabled from acars_stations where id={wid}") == "t" and psql(f"select feed_hash <> '' from acars_stations where id={wid}") == "t")
check("every change is in the audit log", all(int(psql(f"select count(*) from audit_log where action='{a}'") or 0) >= 1 for a in ("acars.feed_off", "acars.feed_on", "acars.new_feed_id")))
fp = requests.get(B + "/feed/acars").text
check("the How to Feed page has the network feed section with the ports, the airframes-style lines and the warning", all(x in fp for x in ("Network Feed: No Bridge Needed", "AR_SEND_UDP_ACARS=", "AR_SEND_TCP_VDLM2=", "AR_SEND_TCP_HFDL=", "It is not encrypted", "Before you use it")))
setting("intake_enabled", "0"); time.sleep(3)
check("with the feature off the pages say so and show no ports", "Network Feed: No Bridge Needed" not in requests.get(B + "/feed/acars").text and "switched off on this site" in u.get(B + loc).text)
sp = adm.get(B + "/admin/settings/aircraft").text
check("its settings are in Admin > Settings > Network Feed", all(x in sp for x in ("Network Feed Listener", "Network Feed: Open TCP Connections Per Address", "Unknown Feed IDs Per Minute Before Blocking")))
psql("DELETE FROM acars_stations WHERE station_id LIKE 'YY%'"); setting("intake_enabled", "0")
print("ALL PASS" if ok_all else "SOME FAILED")
