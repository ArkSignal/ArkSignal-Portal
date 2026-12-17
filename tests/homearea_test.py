import re, requests, subprocess
exec(open("roles_test.py", encoding="utf-8").read().split("ok_all=True")[0])
ok_all = True
def check(name, cond, extra=""):
    global ok_all
    print(("PASS " if cond else "FAIL ") + name, "" if cond else extra); ok_all &= bool(cond)
def psql(sql):
    return subprocess.run(["ssh", "-q", "nastemp", f"echo $TEST_SUDO_PASSWORD | sudo -S -p '' /usr/local/bin/docker exec adsb-portal-db psql -U portal -d portal -tA -c \"{sql}\""], capture_output=True, text=True).stdout.strip()
import time
psql("INSERT INTO settings (key, value) VALUES ('map_fit_data','0') ON CONFLICT (key) DO UPDATE SET value='0'"); time.sleep(6)   # these check the member's own area against the site's box
def area(s, path="/ais/map"):
    m = re.search(r"var AR = (\[[^\]]*\]|null)", s.get(B + path).text)
    return [float(x) for x in m.group(1).strip("[]").split(",")] if m and m.group(1) != "null" else None
me = sess("plain1", "plainpassword1")
uid = psql("select id from users where username='plain1'")
guest = area(requests)
check("a guest gets the site's own opening area", guest == [33.0, -94.62, 36.5, -89.64], guest)
check("a member with nothing claimed gets the site's own area", area(me) == guest, area(me))
psql(f"delete from sonde_stations where callsign='HOMETST'")
psql(f"insert into sonde_stations (callsign, lat, lon, owner_id) values ('HOMETST', 41.0, -100.0, {uid})")
a = area(me)
check("a member's own station moves the opening area to it, the same size", a is not None and abs((a[0] + a[2]) / 2 - 41.0) < .01 and abs((a[1] + a[3]) / 2 + 100.0) < .01 and abs((a[2] - a[0]) - 3.5) < .01, a)
check("a guest is not moved by it", area(requests) == guest)
check("the map page of another service opens there too", area(me, "/aprs/map") is not None and abs((area(me, "/aprs/map")[0] + area(me, "/aprs/map")[2]) / 2 - 41.0) < .01)
psql("delete from sonde_stations where callsign='HOMETST'")
check("back to the site's area when it is gone", area(me) == guest, area(me))
src = open("../app/static/mapfit.js", encoding="utf-8").read() + open("../app/static/mylocation.js", encoding="utf-8").read()
check("a shared position is remembered in the browser and used for the opening fit", 'pref("home"' in src and 'getItem("lv.home")' in src)
psql("DELETE FROM settings WHERE key='map_fit_data'")
print("ALL PASS" if ok_all else "SOME FAILED")
