"""My Weather's almanac (NOAA ACIS) and air quality (EPA AirNow): the arithmetic with made-up answers of known results (in the portal's container), then the real almanac and the page."""
import base64, subprocess, requests
exec(open("roles_test.py", encoding="utf-8").read().split("ok_all=True")[0])
ok_all = True
def check(name, cond, extra=""):
    global ok_all
    print(("PASS " if cond else "FAIL ") + name, "" if cond else extra); ok_all &= bool(cond)

code = """
from datetime import date
from app import almanac, airquality
meta = [{"name": "OLD", "sids": ["a 1"], "ll": [-92.3, 34.75], "valid_daterange": [["1900-01-01", "1990-01-01"]]},
        {"name": "NEW", "sids": ["b 1"], "ll": [-92.3, 34.75], "valid_daterange": [["2018-01-01", "2026-12-06"]]},
        {"name": "FAR AP", "sids": ["c 1"], "ll": [-92.0, 34.6], "valid_daterange": [["1900-01-01", "2026-12-06"]]},
        {"name": "NEAR AP", "sids": ["d 1"], "ll": [-92.25, 34.73], "valid_daterange": [["1950-01-01", "2026-12-06"]]}]
print("PICK", [s[0] for s in almanac.pick_stations(meta, 34.75, -92.29, date(2026, 12, 7))])
print("REC", almanac.record(["78", "1966-12-07"]), almanac.record(["M", "x"]), almanac._num("T"), almanac._num("M"))
def row(kind, offset, area, lat, lon, pollutant, aqi, name):
    return "|".join(["12/07/26", "12/07/26", "9:00", "CST", offset, kind, "Y", area, "AR", lat, lon, pollutant, aqi, name, "No", "", "Arkansas DEQ"])
text = chr(10).join([row("O", "0", "Little Rock", "34.75", "-92.29", "OZONE", "21", "Good"), row("O", "0", "Little Rock", "34.75", "-92.29", "PM2.5", "62", "Moderate"),
                     row("F", "1", "Little Rock", "34.75", "-92.29", "PM2.5", "40", "Good"), row("Y", "-1", "Little Rock", "34.75", "-92.29", "PM2.5", "180", "Unhealthy"),
                     row("O", "0", "Far Away", "40.0", "-100.0", "OZONE", "200", "Unhealthy"), "short|line"])
a = airquality.nearest(airquality.parse(text), 34.7, -92.3, 50)
print("AIR", a["aqi"], a["name"], a["color"], len(a["items"]), a["tomorrow"]["aqi"], a["agency"], airquality.nearest(airquality.parse(text), 10, 10, 50), airquality.parse(""))
"""
b64 = base64.b64encode(code.encode()).decode()   # the code goes in the command: sudo reads the password from the pipe
r = subprocess.run(["ssh", "-q", "nastemp", f"echo $TEST_SUDO_PASSWORD | sudo -S -p '' /usr/local/bin/docker exec adsb-portal python -c \"import base64;exec(base64.b64decode('{b64}'))\""], capture_output=True, text=True)
out = r.stdout
check("the climate station is the nearest one still reporting with 30 years of record", "PICK ['d 1', 'c 1']" in out, out + r.stderr[-600:])
check("records, traces and missing values are read as ACIS writes them", "REC (78.0, 1966) (None, None) 0.0 None" in out, out)
check("air quality takes the worst pollutant, with the official color", "AIR 62 Moderate #ffff00 2 40 Arkansas DEQ None {}" in out, out)
page = requests.get(B + "/weather/place", params={"lat": "34.75", "lon": "-92.29", "q": "Downtown"}).text
check("the page has the almanac card, and the air quality with its credit", 'id="sec-almanac"' in page and 'id="pl-air"' in page and "EPA AirNow" in page and "Preliminary" in page)
al = requests.get(B + "/weather/place/almanac", params={"lat": "34.75", "lon": "-92.29"}).text
check("the almanac shows averages, records and the climate station", all(x in al for x in ("Forecast", "Average", "Record", "Rain since January 1", "Climate station")), al[:400])
check("a bad position is refused", requests.get(B + "/weather/place/almanac", params={"lat": "x"}).status_code == 400)
st = sess("marty", PW).get(B + "/admin/settings").text
check("the settings are in Settings", all(f'name="{k}"' in st for k in ("almanac_enabled", "acis_url", "airnow_enabled", "airnow_file_url", "airnow_distance_mi")))
check("About credits both sources", all(x in requests.get(B + "/about").text for x in ("Regional Climate Centers", "EPA AirNow")))
print("ALL PASS" if ok_all else "SOME FAILED")
