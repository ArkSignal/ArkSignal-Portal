"""What the site fills in for a station its owner has not (app/stationauto.py): a location estimated from the aircraft heard, with low aircraft counting most, a station ID and name from the nearest airport anywhere
in the world, and never over something a person entered, cleared or hid. Made-up stations, airports and aircraft are used, over empty ocean."""
import json, os, re, subprocess, requests
exec(open("roles_test.py", encoding="utf-8").read().split("ok_all=True")[0])
ok_all = True
def check(name, cond, extra=""):
    global ok_all
    print(("PASS " if cond else "FAIL ") + name, "" if cond else extra); ok_all &= bool(cond)
DK = "echo $TEST_SUDO_PASSWORD | sudo -S -p '' /usr/local/bin/docker"
subprocess.run(["scp", "-q", "stationauto_tick.py", "nastemp:adsb-portal/stationauto_tick.py"], check=True, capture_output=True)
subprocess.run(["ssh", "-q", "nastemp", f"{DK} cp ~/adsb-portal/stationauto_tick.py adsb-portal:/tmp/stationauto_tick.py"], check=True, capture_output=True)
def tick(arg=""):
    p = subprocess.run(["ssh", "-q", "nastemp", f"{DK} exec -w /app -e PYTHONPATH=/app adsb-portal python /tmp/stationauto_tick.py {arg} 2>&1"], capture_output=True, text=True, timeout=180)
    lines = [l for l in p.stdout.splitlines() if l.startswith("{")]
    return json.loads(lines[-1]) if lines else {"error": p.stdout[-900:]}
o = tick()
if "error" in o:
    check("the station pass ran", False, o["error"])
    raise SystemExit(1)
near = lambda r: r["lat"] is not None and abs(r["lat"] - 25.52) < 0.15 and abs(r["lon"] - -134.98) < 0.2
check("only stations without a location of their own are listened for", o["added"] == 3 and o["manual_estimated"] == 0, o)
check("nothing is estimated until enough time has passed", o["early"]["lat"] is None, o["early"])
check("the estimate lands by the aircraft heard on the ground, not in the middle of the high ones", near(o["est"]) and o["est"]["loc_source"] == "estimated", o["est"])
check("the station gets an ID from the nearest airport, and its name and MLAT user name take the ID", o["est"]["station_id"] == "ZZQA-01" and o["est"]["station_id_kind"] == "auto" and o["est"]["name"] == "ZZQA-01" and o["est"]["mlat_user"] == "ZZQA-01" and o["est"]["name_auto"] and o["est"]["mlat_auto"], o["est"])
check("a station with a typed location and name keeps both, and gets only an ID", o["manual"]["loc_source"] is None and o["manual"]["name"] == "My Own Name" and o["manual"]["station_id"] == "ZZQB-01" and o["manual"]["mlat_user"] == "ZZQB-01", o["manual"])
check("a station with its location Hidden is not named after the airport", o["hidden"]["station_id"] is None and not o["hidden"]["name"], o["hidden"])
check("an ID an administrator cleared stays cleared", o["cleared"]["station_id"] is None, o["cleared"])
check("the Use Nearest Airport choice finds the nearest airport, wherever it is", o["candidate"] and o["candidate"].startswith("ZZQA-"), o["candidate"])
check("saving the form with the location left empty keeps the estimate", "lat" not in o["blank_save"] and "loc_source" not in o["blank_save"] and o["blank_save"]["name_auto"], o["blank_save"])
check("a typed location replaces the estimate, and the automatic ID and name follow it", o["moved"]["loc_source"] is None and o["moved"]["station_id"] == "ZZQB-02" and o["moved"]["name"] == "ZZQB-02" and o["moved"]["mlat_user"] == "ZZQB-02", o["moved"])
check("an ID and names a person chose are never changed", o["kept"]["station_id"] == "ZZKEEP" and o["kept"]["name"] == "Typed By Hand" and o["kept"]["mlat_user"] == "typed.user", o["kept"])
check("typed names stay when the station ID changes", o["kept_new_id"]["name"] == "Typed By Hand" and o["kept_new_id"]["mlat_user"] == "typed.user", o["kept_new_id"])
check("positions either side of the date line average on it", abs(abs(o["dateline"][1]) - 180) < 0.01, o["dateline"])
adm = sess("marty", PW)
tick("page")
mine = "/my/feeders/7e57a001-0000-4000-8000-000000000001"
pg = adm.get(B + mine)
check("the station page says the location is estimated and the ID automatic, and leaves the location boxes empty", pg.status_code == 200 and "Estimated from the aircraft this station hears" in pg.text and "assigned automatically from the nearest airport" in pg.text and 'name="lat" value=""' in pg.text, pg.status_code)
pub = requests.get(B + "/feeders/ZZQA-01")
check("the public page of a claimed station says its location is estimated", pub.status_code == 200 and "location is estimated from the aircraft" in pub.text, pub.status_code)
r = adm.post(B + mine + "/save", data={"csrf_token": re.search(r'name="csrf_token" value="([^"]+)"', pg.text).group(1), "name": "ZZQA-01", "mlat_user": "ZZQA-01", "lat": "", "lon": "", "privacy": "general"}, headers={"X-Requested-With": "XMLHttpRequest"})
check("saving the station with the location left empty keeps the estimate", r.json().get("ok") and "Estimated from the aircraft this station hears" in adm.get(B + mine).text, r.text[:200])
st = adm.get(B + "/admin/settings").text
check("every part is a setting", all(k in st for k in ("station_auto_location", "station_auto_name", "station_estimate_min_sightings", "station_estimate_min_minutes", "station_auto_settle_hours", "station_auto_airport_miles")))
tick("clean")
print("ALL PASS" if ok_all else "SOME FAILED")
