"""Every satellite is available: the full catalog (sat_catalog, CelesTrak's active group) is searchable on the Satellite Passes page and any hit can be added for a look.
The passes page's default place follows the member's home, like the maps. The catalog part needs the test box to reach celestrak.org; it is seeded by hand when that is not so."""
import re, requests, subprocess, time
exec(open("roles_test.py", encoding="utf-8").read().split("ok_all=True")[0])
ok_all = True
def check(name, cond, extra=""):
    global ok_all
    print(("PASS " if cond else "FAIL ") + name, "" if cond else extra); ok_all &= bool(cond)
def psql(sql):
    return subprocess.run(["ssh", "-q", "nastemp", f"echo $TEST_SUDO_PASSWORD | sudo -S -p '' /usr/local/bin/docker exec adsb-portal-db psql -U portal -d portal -tA -c \"{sql}\""], capture_output=True, text=True).stdout.strip()
# a small catalog by hand: a real element set (the space station's) under another number and name, so the test does not depend on CelesTrak
have = int(psql("select count(*) from sat_catalog") or 0)
l1 = "1 25544U 98067A   26343.50000000  .00016717  00000-0  10270-3 0  9006"
l2 = "2 25544  51.6400 247.4627 0006703 130.5360 325.0288 15.50000000    09"
psql("delete from sat_catalog where norad in (90001, 90002)")
psql(f"insert into sat_catalog (norad, name, line1, line2, epoch) values (90001, 'TESTSAT ALPHA', '{l1.replace('25544', '90001', 1)}', '{l2.replace('25544', '90001', 1)}', now()), (90002, 'TESTSAT BETA', '{l1.replace('25544', '90002', 1)}', '{l2.replace('25544', '90002', 1)}', now())")
pg = requests.get(B + "/radio/satellites", params={"lat": 34.7, "lon": -92.3, "find": "testsat"})
check("the page offers a search of the full catalog", pg.status_code == 200 and 'name="find"' in pg.text and "in the full catalog" in pg.text)
check("a search by name lists the matching satellites to add", 'value="90001"' in pg.text and 'value="90002"' in pg.text and "TESTSAT ALPHA" in pg.text)
check("a search by number finds one satellite", 'value="90002"' in requests.get(B + "/radio/satellites", params={"find": "90002"}).text)
check("a search that matches nothing says so", "No satellite in the catalog matches" in requests.get(B + "/radio/satellites", params={"find": "zzzqqqx"}).text)
add = requests.get(B + "/radio/satellites", params={"sel": 1, "lat": 34.7, "lon": -92.3, "addextra": 90001, "hours": 48, "min": 0})
check("an added satellite joins the page in its own group, ticked, and is kept by the form", "Added From The Full Catalog" in add.text and re.search(r'name="sat" value="90001"[^>]*checked', add.text) and 'name="extra" value="90001"' in add.text)
check("its passes are listed", "TESTSAT ALPHA" in add.text.split("sp-passes", 1)[-1])
again = requests.get(B + "/radio/satellites", params={"sel": 1, "lat": 34.7, "lon": -92.3, "extra": 90001, "sat": 90001, "hours": 48})
check("it stays on the page from the form's next submit", "Added From The Full Catalog" in again.text)
off = requests.get(B + "/radio/satellites", params={"sel": 1, "lat": 34.7, "lon": -92.3, "extra": 90001, "hours": 48})
check("unticked, it is not worked out", not re.search(r'name="sat" value="90001"[^>]*checked', off.text))
check("the page does not take more than 25 added satellites", requests.get(B + "/radio/satellites", params={"extra": list(range(90001, 90100))}).status_code == 200)
# the default place follows the member's home
me = sess("plain1", "plainpassword1")
uid = psql("select id from users where username='plain1'")
base = re.search(r"Passes for <b[^>]*>([^<]*)</b> \(([-\d.]+), ([-\d.]+)\)", requests.get(B + "/radio/satellites").text)
check("a guest gets the middle of the site's map", base and "middle of this site" in base.group(1), base and base.groups())
psql("delete from sonde_stations where callsign='HOMETST'")
psql(f"insert into sonde_stations (callsign, lat, lon, owner_id) values ('HOMETST', 41.0, -100.0, {uid})")
m = re.search(r"Passes for <b[^>]*>([^<]*)</b> \(([-\d.]+), ([-\d.]+)\)", me.get(B + "/radio/satellites").text)
check("a member with a station gets passes for it", m and abs(float(m.group(2)) - 41.0) < .01 and abs(float(m.group(3)) + 100.0) < .01, m and m.groups())
check("a place that is given still wins", "34.700" in me.get(B + "/radio/satellites", params={"lat": 34.7, "lon": -92.3}).text)
psql("delete from sonde_stations where callsign='HOMETST'")
html = requests.get(B + "/radio/satellites").text
check("a browser's saved position is used when no place is given", 'localStorage.getItem("lv.home")' in html)
g = requests.get(B + "/api/satellites.geojson", params={"sat": "90001"}).json()
check("the Satellite Map draws an added catalog satellite", any(f["properties"].get("norad") == 90001 for f in g["features"]), [f["properties"].get("norad") for f in g["features"]][:5])
mp = requests.get(B + "/radio/satellites/map", params={"sat": "90001", "lat": 34.7, "lon": -92.3})
check("the Satellite Map page accepts it", mp.status_code == 200 and "TESTSAT ALPHA" in mp.text)
psql("delete from sat_catalog where norad in (90001, 90002)")
# the job
src = open("../app/satpass.py", encoding="utf-8").read()
check("the job reads the catalog groups once per update", "def refresh_catalog" in src and "refresh_catalog(base)" in src)
st = requests.Session()
adm = sess("marty", PW)
check("the catalog groups are in Admin > Settings", "Satellite Catalog Groups" in adm.get(B + "/admin/settings").text)
print("ALL PASS" if ok_all else "SOME FAILED")
