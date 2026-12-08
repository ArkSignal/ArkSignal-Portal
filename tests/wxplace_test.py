"""Weather for any place: a ZIP code, a city, an airport code or an address becomes a weather page made from the stations near it (current conditions, forecast, history charts, the stations used)."""
import re, requests
exec(open("roles_test.py", encoding="utf-8").read().split("ok_all=True")[0])
ok_all = True
def check(name, cond, extra=""):
    global ok_all
    print(("PASS " if cond else "FAIL ") + name, "" if cond else extra); ok_all &= bool(cond)
def page(q, **kw):
    return requests.get(B + "/weather/place", params=dict(q=q, **kw))
g = requests.get(B + "/weather/place").text
check("opened with nothing asked for, a guest gets the site's default place, not a blank page", "ZIP code, city, airport or address" in g and 'id="sec-now"' in g and "Little Rock" in re.findall(r"<h1>(.*?)</h1>", g, re.S)[0])
check("and quick picks, and a button to save the place", 'id="pl-quick"' in g and "Fayetteville" in g and 'id="pl-add"' in g)
gs = requests.Session()
gs.get(B + "/weather/place", params={"q": "Conway, AR"})
check("a guest comes back to the last place they looked at", "Conway" in re.findall(r"<h1>(.*?)</h1>", gs.get(B + "/weather/place").text, re.S)[0])
m = sess("marty", PW)
m.get(B + "/weather/place", params={"q": "72201"})
check("a member comes back to the last place too, on any device (a second sign-in)", "ZIP 72201" in sess("marty", PW).get(B + "/weather/place").text)
tk = re.search(r'name="csrf_token" value="([^"]+)"', m.get(B + "/weather/place").text).group(1)
r = m.post(B + "/weather/place/save", data={"csrf_token": tk, "label": "Test Spot", "lat": "35.1234", "lon": "-92.4321", "back": "/weather/place?lat=35.1234&lon=-92.4321&q=Test+Spot"})
check("a member saves a place and it is offered as a favorite", r.status_code == 200 and "&#9733; Test Spot" in r.text and 'id="pl-add"' not in r.text)
check("someone else does not see it", "Test Spot" not in requests.get(B + "/weather/place").text)
pid = re.search(r'name="id" value="(\d+)"', r.text).group(1)
def manage(**data): return m.post(B + "/weather/place/manage", data=dict(data, csrf_token=tk, back="/weather/place?manage=1"))
r1 = m.post(B + "/weather/place/save", data={"csrf_token": tk, "label": "Second Spot", "lat": "36.1111", "lon": "-94.2222", "back": "/weather/place?manage=1"})
pid2 = re.findall(r'name="id" value="(\d+)"', r1.text)
pid2 = max(pid2, key=int)
check("a member has a Manage Places panel with rename, reorder, open first and remove", all(x in r1.text for x in ('id="pl-manage"', ">Rename</button>", 'value="up"', 'value="open"', ">Remove</button>")))
t3 = manage(id=pid2, do="up").text
check("moving a place up reorders the row", t3.index("&#9733; Second Spot") < t3.index("&#9733; Test Spot"))
check("renaming works", "&#9733; Lake House" in manage(id=pid2, do="rename", label="Lake House").text)
manage(id=pid2, do="open")
m.get(B + "/weather/place", params={"q": "Conway, AR"})
check("the place chosen to open first wins over the last one looked at", "Lake House" in re.findall(r"<h1>(.*?)</h1>", m.get(B + "/weather/place").text, re.S)[0])
manage(id=pid2, do="unopen")
check("and stops when unchosen", "Conway" in re.findall(r"<h1>(.*?)</h1>", m.get(B + "/weather/place").text, re.S)[0])
check("another place's number is refused", manage(id="999999", do="up").status_code == 404)
m.post(B + "/weather/place/forget", data={"csrf_token": tk, "id": pid2, "back": "/weather/place"})
r2 = m.post(B + "/weather/place/forget", data={"csrf_token": tk, "id": pid, "back": "/weather/place"})
check("and removes it", r2.status_code == 200 and "&#9733; Test Spot" not in r2.text)
check("a guest cannot post to the saved places", requests.post(B + "/weather/place/save", data={"label": "x", "lat": "1", "lon": "1"}, allow_redirects=False).status_code in (302, 400, 401, 403))
for q, want in (("Little Rock AR", "Little Rock, AR"), ("72201", "ZIP 72201"), ("KLIT", "(KLIT)"), ("Conway, AR", "Conway, AR")):
    t = page(q).text
    h1 = re.findall(r"<h1>(.*?)</h1>", t, re.S)
    check(f"{q}: a page for the place with its sections", h1 and want in h1[0] and all(x in t for x in ('id="sec-now"', 'id="sec-history"', 'id="sec-stations"', 'id="pl-charts"')), h1[:1])
check("the stations used say how far away they are", "Distance" in page("Little Rock, AR").text)
check("nothing found says so", "Nothing was found" in page("zzzzqqqqxx").text)
t = requests.get(B + "/weather/place", params={"lat": "34.75", "lon": "-92.29", "q": "Downtown"}).text
check("a point (from the map search) works too", "Downtown" in t and 'id="sec-now"' in t)
check("the page has a small weather map with a pin on the place", 'id="sec-map"' in t and 'id="pl-map"' in t and "pl-pin" in requests.get(B + "/static/myweather.js").text and "wxmap.js" in t and "worldwrap.js" in t)
mt = requests.get(B + "/weather/place", params={"lat": "34.75", "lon": "-92.29", "q": "My location"}).text
check("your own location is headed My Weather, a named place by its name", "My <span>Weather</span>" in mt and "Downtown <span>Weather</span>" in t)
check("the page is a dashboard: the right-now band, the map beside the week ahead, then hour by hour, history, sun and moon and stations", all(x in t for x in ('class="dash"', 'setsec c12" id="sec-now"', 'setsec c7" id="sec-map"', 'setsec c5" id="sec-forecast"', 'id="sec-hours"', 'id="sec-astro"', 'id="sec-stations"')))
check("the week has a row a day and the hours are one drawing", t.count('class="day" data-date=') >= 6 and 'id="mg-scroll"' in t and 'data-spark="temp_f"' in t and 'class="daybar"' in t)
check("the map has radar, satellite, play, a time slider and station choices", all(x in t for x in ('data-o="radar"', 'data-o="sat"', 'data-o="off"', 'id="pl-play"', 'id="pl-time"', 'id="pl-src"', "myweather.js")))
check("astronomy shows the twilights, the moon and the next four phases", all(x in t for x in ("Civil Twilight", "Astronomical Twilight", "Length of day", "of the moon is lit", "New Moon", "First Quarter", "Full Moon", "Last Quarter")))
# the sun and moon arithmetic against published figures for Sheridan, Arkansas on 2026-12-07
import datetime as _d, importlib.util as _u
_s = _u.spec_from_file_location("astro", "../app/astro.py"); _a = _u.module_from_spec(_s); _s.loader.exec_module(_a)
_tz = _d.timezone(_d.timedelta(hours=-6)); k = _a.day(34.315, -92.41, _d.datetime(2026, 12, 7, 9, 32, tzinfo=_tz), _tz)
check("sunrise, sunset and moon times match the published ones", [tuple(x[1:]) for x in k["sun"][:2]] == [("7:02 AM", "4:59 PM"), ("6:35 AM", "5:27 PM")] and (k["moonrise"], k["moonset"], k["lit"]) == ("5:57 AM", "3:46 PM", 2) and [x["date"] for x in k["next"]] == ["Dec 8", "Dec 16", "Dec 23", "Dec 30"], k)
check("units can be switched", "&deg;C, km/h, mm" in page("72201", units="metric").text and "°C" in page("72201", units="metric").text or "&deg;C" in page("72201", units="metric").text)
check("odd text is escaped", "<script>alert" not in page("<script>alert(1)</script>").text)
home = requests.get(B + "/").text
check("My Weather is in the Weather menu (the old name is gone)", "/weather/place" in home and ">My Weather<" in home and "Weather for a Place" not in home)
sp = sess("marty", PW).get(B + "/admin/settings").text
check("its settings are in Settings", all(f'name="{k}"' in sp for k in ("wx_place_radius_mi", "place_forecast_enabled", "nws_api_url", "wx_default_place", "wx_quick_places", "wx_places_max")))
j = requests.get(B + "/api/weather/stats.json", params={"metric": "temp_f", "period": "24h", "near": "34.75,-92.29,25"}).json()
check("the history charts' data comes from the statistics file with a center and radius", "series" in j and "stations" in j)
print("ALL PASS" if ok_all else "SOME FAILED")
