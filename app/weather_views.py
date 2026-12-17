"""Weather stations: the public pages, the addresses stations send readings to, the owner's pages and the admin page. The logic is in weather.py."""
import math
import json
from datetime import datetime, timedelta, timezone
from urllib.parse import quote, unquote
from zoneinfo import ZoneInfo

from flask import Blueprint, abort, jsonify, make_response, redirect, render_template, request, url_for, flash
from flask_login import current_user, login_required

from . import geo
from . import weather as wx
from . import stations as st
from . import csrf
from .action_response import action_response
from .admin import permission_required
from .audit import audit
from .cache import cached
from .clientip import client_ip
from .db import get_db
from .settings import cfg, cfg_int

bp = Blueprint("wx", __name__)
SOURCE_CREDIT = {"ecowitt_cloud": ("Data from Ecowitt", "https://www.ecowitt.net/"), "tempest_cloud": ("Tempest by WeatherFlow", "https://tempestwx.com/")}


def _units():
    return wx.units_for(request.args.get("units") if request.args.get("units") in ("imperial", "metric") else None)


def _need_service():
    if not wx.enabled():
        abort(404)


def _who(r):
    return r["owner_display"] or r["owner_name"] or ""


# ------------------------------------------------------------------ readings arrive here

def _ingest(token, read):
    """Common to every upload address: known token, the service on, a sane rate, a small body, a reading that makes sense. Unknown and switched-off stations look the same."""
    if not wx.enabled():
        abort(404)
    row = wx.by_token(token)
    if row is None or row["disabled"] or row["kind"] not in wx.PUSH_KINDS:
        if wx.too_many_bad_tokens(client_ip(), note=True):   # a run of unknown addresses from one place: stop answering for a while (guessing)
            return "slow down", 429
        abort(404)
    if (request.content_length or 0) > 16384:
        return "too large", 413
    gap = cfg_int("wx_push_min_seconds")
    if gap and row["last_report"] and (datetime.now(timezone.utc) - row["last_report"]).total_seconds() < gap:
        return "slow down", 429
    from . import guard
    held = guard.gate("weather", row["id"])
    if held:
        return held
    reading = read()
    if reading is None:
        return "no usable readings", 400
    wx.store(get_db(), row["id"], reading)
    return "success", 200


@bp.route("/wx/push/<token>", methods=["POST", "GET"])
@csrf.exempt
def push(token):
    """An Ecowitt gateway or console set to a custom server (Ecowitt protocol): it posts a form."""
    return _ingest(token, lambda: wx.parse_pws(request.values))


@bp.route("/wx/wu/<token>", methods=["POST", "GET"])
@csrf.exempt
def push_wu(token):
    """The Weather Underground upload format (Ambient, Davis, and many others): the station sends a query. Its own ID and password fields are ignored."""
    return _ingest(token, lambda: wx.parse_pws(request.values))


@bp.route("/wx/relay/<token>", methods=["POST"])
@csrf.exempt
def relay(token):
    """Home Assistant or a script posting a JSON object."""
    return _ingest(token, lambda: wx.parse_relay(request.get_json(silent=True)))


# ------------------------------------------------------------------ public pages

def _summary(stations, units):
    rows = []
    for s in stations:
        la = s["latest"]
        rows.append({"sid": s["sid"], "name": s["name"], "online": s["online"], "approx": s["approx"], "owner": _who(s["row"]), "latest": la,
                     "temp": wx.show("temp_f", la.get("temp_f"), units), "hum": wx.show("hum", la.get("hum"), units), "press": wx.show("press_in", la.get("press_in"), units),
                     "wind": wx.show("wind_mph", la.get("wind_mph"), units), "dir": wx.compass(la.get("wind_dir")), "gust": wx.show("gust_mph", la.get("gust_mph"), units),
                     "rain": wx.show("rain_day_in", la.get("rain_day_in"), units), "last": s["row"]["last_report"], "kind": s["row"]["kind"], "loc": s["loc"]})
    return rows


@bp.route("/weather/")
def weather_page():
    _need_service()
    units = _units()
    stations = wx.public_stations()
    rows = _summary(stations, units)
    live = [r for r in rows if r["online"]]

    def best(key, big=True):
        c = [r for r in live if r["latest"].get(key) is not None]
        if not c:
            return None
        r = (max if big else min)(c, key=lambda x: x["latest"][key])
        return r
    extremes = [("Hottest", best("temp_f"), "temp_f"), ("Coldest", best("temp_f", False), "temp_f"), ("Windiest", best("gust_mph"), "gust_mph"), ("Wettest Today", best("rain_day_in"), "rain_day_in")]
    extremes = [(label, r, wx.show(k, r["latest"][k], units)) for label, r, k in extremes if r and (k != "rain_day_in" or r["latest"][k] > 0)]
    listed, place = geo.apply(rows, lambda r: r["loc"])
    ar = int(0.5 * 10 ** -cfg_int("general_precision_decimals") * 111320)
    points = [{"id": r["sid"], "title": r["sid"], "sub": r["name"] if r["name"] and r["name"] != r["sid"] else "", "lat": r["loc"][0], "lon": r["loc"][1], "online": bool(r["online"]),
               "radius_m": ar if r["approx"] else 0, "links": [["Weather page", "/weather/" + r["sid"]]]} for r in listed if r["loc"]]
    return render_template("weather.html", points=points, listed=listed, place=place, space_on=cfg("spaceweather_enabled") == "1", sonde_on=cfg("sonde_enabled") == "1", wx_live=cfg_int("wx_live_seconds"), rows=rows, live=len(live), extremes=extremes, units=units, wx_metric=cfg("wx_map_metric"), wx_arrows=cfg("wx_map_arrows") == "1",
                           map_lat=cfg("map_lat"), map_lon=cfg("map_lon"), map_zoom=cfg("map_zoom"))


@bp.route("/weather/place")
def place_page():
    """Weather for any place a visitor names (ZIP code, city, airport, address) or a point (?lat=&lon=): current conditions worked out from the stations near it, a forecast, history charts and the stations used."""
    _need_service()
    from . import wxplace
    units = _units()
    q = " ".join(request.args.get("q", "").split())[:120]
    place, choices, asked, auto_here = None, [], False, False
    mine = q == "My location"   # their own place (their station, or the position their browser gave): the page is headed My Weather
    try:
        la, lo = float(request.args.get("lat", "")), float(request.args.get("lon", ""))
        if -90 <= la <= 90 and -180 <= lo <= 180:
            place = {"label": q or f"{la:.3f}, {lo:.3f}", "lat": la, "lon": lo, "kind": "point"}
    except ValueError:
        pass
    if place is None and q:
        choices = wxplace.resolve(q)
        if choices:
            place = choices[0]
    asked = place is not None   # the visitor chose it (searched, a link, their position): it is remembered as the last one
    station = _own_station()
    if place is None and not q:   # opened with nothing asked for: the place chosen to open first, else the last one used, else a member's own station, else the site's default
        place = _start_place() or _last_place()
        if place:
            mine = place["label"] == "My location" or place["label"].startswith("Your station")
        elif station:
            place, mine = dict(station), True
        else:
            found = wxplace.resolve(cfg("wx_default_place"))
            place = found[0] if found else {"label": "Arkansas", "lat": float(cfg("map_lat")), "lon": float(cfg("map_lon")), "kind": "point"}
            auto_here = True   # the page also asks the browser where they are, once a visit
    saved = [dict(r) for r in get_db().execute("SELECT id, label, lat, lon, opens FROM wx_places WHERE user_id=%s ORDER BY pos, lower(label)", (current_user.id,)).fetchall()] if current_user.is_authenticated else []
    here = next((s for s in saved if place and abs(s["lat"] - place["lat"]) < 0.0006 and abs(s["lon"] - place["lon"]) < 0.0006), None)
    ctx = {"q": q, "place": place, "choices": choices[1:5], "units": units, "mine": mine, "auto_here": auto_here, "saved": saved, "here": here, "station": station,
           "quick": [x.strip() for x in cfg("wx_quick_places").split(";") if x.strip()], "max_places": cfg_int("wx_places_max")}
    if place:
        near, comb, widened, radius = _conditions(place)
        la_ = wx.Reading(comb["readings"])
        gfs = None
        if cfg("wx_model_forecast") == "1":
            from . import sonde_predict as _sp
            gfs = _sp.gfs_forecast(place["lat"], place["lon"]) if _sp.enabled() else None
        fc = wxplace.forecast(place["lat"], place["lon"])
        from . import maplayers
        over = maplayers.for_map()
        keep = ("url", "opacity", "attribution", "options", "kind", "max_zoom")
        radar = next(({k: x[k] for k in keep} for x in over if x["kind"] == "rainviewer"), None)
        sat = next(({k: x[k] for k in keep} for x in over if x["wx_group"] == "Satellite" and x["kind"] in ("wms", "tile")), None)
        from . import airquality, astro
        tz = timezone(timedelta(minutes=fc["tzmin"])) if fc and fc.get("tzmin") is not None else ZoneInfo(cfg("timezone"))
        periods = (fc or {}).get("periods") or []
        hi = next((p for p in periods[:2] if p["daytime"]), None)
        lo = next((p for p in periods[:3] if not p["daytime"]), None)
        ctx.update(radar=radar, satellite=sat, wx_live=cfg_int("wx_live_seconds"), sky=astro.day(place["lat"], place["lon"], datetime.now(timezone.utc), tz), hi=hi, lo=lo,
                   air=airquality.for_place(place["lat"], place["lon"]), air_on=airquality.configured(), almanac_on=cfg("almanac_enabled") == "1", map_metric=cfg("wx_map_metric"), map_arrows=cfg("wx_map_arrows") == "1", cos=lambda d: math.cos(math.radians(d)))
        ctx.update(week=_week(fc, units), deg=lambda f: _degrees(f, units))
        ctx.update(radius=radius, widened=widened, near=near[:40], n_live=comb["n"], la=la_, cond=comb["cond"] or wx.condition(la_, place["lat"], place["lon"]) or (wxplace.icon_from_text(fc["periods"][0]["short"], fc["periods"][0]["daytime"]) if fc and fc.get("periods") else None), show=lambda k: wx.show(k, la_.get(k), units),
                   compass=wx.compass(la_.get("wind_dir")), trend=wxplace.trend(place["lat"], place["lon"], radius), forecast=fc, conv=wx.show, gfs=gfs, compass_of=wx.compass)
    resp = make_response(render_template("weather_place.html", **ctx))
    if asked:
        _remember(place, resp)
    return resp


def _conditions(place):
    """The stations near a place and their readings combined: (stations, combined, the radius first tried if it had to widen else 0, the radius used)."""
    from . import wxplace
    radius = cfg_int("wx_place_radius_mi")
    near = wxplace.nearby(place["lat"], place["lon"], radius)
    comb = wxplace.combine(near)
    if comb["n"] < 2:   # too few reporting stations close by: look further, and say so
        radius2 = min(radius * 2.5, 40)
        near2 = wxplace.nearby(place["lat"], place["lon"], radius2)
        c2 = wxplace.combine(near2)
        if c2["n"] > comb["n"]:
            return near2, c2, round(radius), round(radius2)
    return near, comb, 0, radius


@bp.route("/weather/widgets.json")
def widgets_json():
    """What the Kiosk Display's weather widgets show for one place: conditions now, the next days, air quality, sun and moon, and the alerts covering it."""
    _need_service()
    from .clientip import client_ip
    from .drivetimes import allowed
    if not allowed(client_ip()):
        return jsonify({"error": "Too many requests; trying again shortly."}), 429
    units = _units()
    q = " ".join(request.args.get("q", "").split())[:120] or cfg("kiosk_widget_place").strip() or cfg("wx_default_place")
    return jsonify(cached(("wxwidgets", q.lower(), units), lambda: _widgets(q, units), 60))


def _widgets(q, units):
    from . import airquality, astro, wxalerts, wxplace
    found = cached(("wxwidget_place", q.lower()), lambda: wxplace.resolve(q), 6 * 3600)
    if not found:
        return {"error": f"Nothing was found for {q}."}
    place = found[0]
    comb = _conditions(place)[1]
    la = wx.Reading(comb["readings"])
    fc = wxplace.forecast(place["lat"], place["lon"])
    periods = (fc or {}).get("periods") or []
    cond = comb["cond"] or wx.condition(la, place["lat"], place["lon"]) or (wxplace.icon_from_text(periods[0]["short"], periods[0]["daytime"]) if periods else None)

    def text(key, space=""):
        if la.get(key) is None:
            return None
        value, unit = wx.show(key, la.get(key), units)
        return f"{value}{space}{unit}"
    hi = next((p for p in periods[:2] if p["daytime"]), None)
    lo = next((p for p in periods[:3] if not p["daytime"]), None)
    week = _week(fc, units)
    tz = timezone(timedelta(minutes=fc["tzmin"])) if fc and fc.get("tzmin") is not None else ZoneInfo(cfg("timezone"))
    sky = astro.day(place["lat"], place["lon"], datetime.now(timezone.utc), tz)
    air = airquality.for_place(place["lat"], place["lon"])
    wind = text("wind_mph", " ")
    today = week["days"][0] if week else None
    return {"rain": text("rain_day_in", " "), "rain_rate": text("rain_rate_in", " ") if la.get("rain_rate_in") else None, "chance": today["rain"] if today else None,
            "dew": text("dew_f"), "speed": wind, "from": wx.compass(la.get("wind_dir")) if la.get("wind_dir") is not None else None, "deg": la.get("wind_dir"), "gust": text("gust_mph", " ") if (la.get("gust_mph") or 0) > (la.get("wind_mph") or 0) else None,   # a gust below the steady wind (different stations) says nothing
            "place": place["label"], "temp": text("temp_f") or "-", "words": cond[1] if cond else "", "icon": cond[0] if cond else "",
            "feels": text("feels_f"), "hum": text("hum"), "wind": f"{wx.compass(la.get('wind_dir'))} {wind}" if wind and la.get("wind_dir") is not None else wind,
            "high": _degrees(hi["temp"], units) if hi else None, "low": _degrees(lo["temp"], units) if lo else None,
            "days": [{k: d[k] for k in ("name", "icon", "hi", "lo", "rain")} for d in week["days"][:5]] if week else [],
            "air": {k: air[k] for k in ("aqi", "name", "color", "ink", "area", "agency")} if air else None,
            "sun": {"rise": sky["sun"][0][1], "set": sky["sun"][0][2], "daylight": sky["daylight"], "phase": sky["phase"], "lit": sky["lit"]},
            "alerts": [{"event": f["properties"]["event"], "ends": f["properties"]["ends"]} for f in wxalerts.geojson()["features"] if _covers(f["geometry"], place["lat"], place["lon"])][:4]}


def _covers(geometry, lat, lon):
    """Whether a GeoJSON Polygon or MultiPolygon holds the point (holes left out)."""
    polys = [geometry["coordinates"]] if geometry.get("type") == "Polygon" else geometry.get("coordinates", []) if geometry.get("type") == "MultiPolygon" else []
    for poly in polys:
        inside = False
        for ring in poly:
            for (x1, y1, *_), (x2, y2, *_) in zip(ring, ring[1:] + ring[:1]):
                if (y1 > lat) != (y2 > lat) and lon < x1 + (lat - y1) * (x2 - x1) / (y2 - y1):
                    inside = not inside
        if inside:
            return True
    return False


def _week(fc, units):
    """The NWS forecast shaped for My Weather: a row a day (its low and high placed on the week's own scale) and the hours ready to draw, in the visitor's units. None without a forecast."""
    periods = (fc or {}).get("periods") or []
    if not periods:
        return None

    def amounts(a, least, skip_melt=False):
        out = []
        for key, word in (("liq", "rain"), ("snowmm", "snow"), ("icemm", "ice")):
            if a.get(key, 0) < least or (skip_melt and key == "liq" and a.get("snowmm", 0) > 0 and a["liq"] <= a["snowmm"] / 5):
                continue
            value, unit = wx.show("rain_day_in", a[key] / 25.4, units)
            out.append(f"{value} {unit} {word}")
        return ", ".join(out)
    def qty(mm, least):   # one amount in the visitor's units, "" when it is too small to matter
        if not mm or mm < least:
            return ""
        return wx.show("rain_day_in", mm / 25.4, units)[0]
    unit = wx.show("rain_day_in", 0, units)[1]
    days = {}
    for p in periods:
        days.setdefault(p["date"], []).append(p)
    rows = []
    for i, (date, ps) in enumerate(days.items()):
        day = next((p for p in ps if p["daytime"]), None)
        night = next((p for p in reversed(ps) if not p["daytime"]), None)
        main = day or night
        try:
            name = datetime.strptime(date, "%Y-%m-%d").strftime("%a")
        except ValueError:
            name = main["name"]
        total = (fc.get("totals") or {}).get(date)
        fell = amounts(total, 0.1) if total else ""
        melt = bool(total) and total.get("snowmm", 0) > 0 and total.get("liq", 0) <= total["snowmm"] / 5
        rain_q, snow_q = (qty(total.get("liq"), 0.1) if not melt else "") if total else "", qty(total.get("snowmm"), 0.1) if total else ""
        rows.append({"date": date, "name": name if i else ("Today" if day else "Tonight"), "icon": main["icon"], "short": main["short"],
                     "hi": _degrees(day["temp"], units) if day else None, "lo": _degrees(night["temp"], units) if night else None,
                     "rain": max((p["rain"] or 0 for p in ps), default=0), "q": rain_q, "qs": snow_q, "texts": [(p["name"], p["detail"]) for p in ps],
                     "total": None if total is None else ("Expected: " + fell if fell else "No measurable precipitation expected")})
    temps = [v for r in rows for v in (r["hi"], r["lo"]) if v is not None]
    low, span = min(temps, default=0), max(max(temps, default=1) - min(temps, default=0), 1)
    for r in rows:
        have = [v for v in (r["lo"], r["hi"]) if v is not None] or [low]
        r["left"] = round(min((min(have) - low) / span * 100, 94), 1)
        r["width"] = round(max((max(have) - min(have)) / span * 100, 6), 1)
    hours = [{"sun": h["sun"], "l": h["label"]} if h.get("sun") else
             {"d": h["date"], "l": h["label"], "t": _degrees(h["temp"], units), "i": h["icon"], "s": h["short"], "w": h["wind"], "r": h["rain"] or 0, "snow": h["snow"], "a": amounts(h, 0.25, True),
              "q": "" if h.get("snowmm", 0) > 0 and h.get("liq", 0) <= h["snowmm"] / 5 else qty(h.get("liq"), 0.13), "qs": qty(h.get("snowmm"), 0.13)}
             for h in fc.get("hours") or []]
    return {"days": rows, "hours": hours, "unit": unit}


def _degrees(f, units):
    """A National Weather Service temperature (Fahrenheit) as a whole number in the visitor's units."""
    return None if f is None else int(round((f - 32) * 5 / 9 if units == "metric" else f))


def _own_station():
    """The position of a signed-in member's own feeder, as a place."""
    if not current_user.is_authenticated:
        return None
    row = get_db().execute("SELECT lat, lon, station_id FROM feeders WHERE owner_id=%s AND lat IS NOT NULL AND lon IS NOT NULL AND NOT banned ORDER BY online DESC, last_seen DESC NULLS LAST LIMIT 1", (current_user.id,)).fetchone()
    return {"label": ("Your station " + (row["station_id"] or "")).strip(), "lat": row["lat"], "lon": row["lon"], "kind": "point"} if row else None


def _point(label, lat, lon):
    """A clean place from text, or None."""
    try:
        la, lo = round(float(lat), 4), round(float(lon), 4)
    except (TypeError, ValueError):
        return None
    label = " ".join(str(label or "").split())[:80]
    if not (label and -90 <= la <= 90 and -180 <= lo <= 180):
        return None
    return {"label": label, "lat": la, "lon": lo, "kind": "point"}


def _start_place():
    """The saved place a member chose to open first (a guest's choice is applied in their browser)."""
    if not current_user.is_authenticated:
        return None
    r = get_db().execute("SELECT label, lat, lon FROM wx_places WHERE user_id=%s AND opens LIMIT 1", (current_user.id,)).fetchone()
    return _point(r["label"], r["lat"], r["lon"]) if r else None


def _last_place():
    """The place looked at last: kept with the account for a member (so it follows them between devices), in a cookie for a guest."""
    if current_user.is_authenticated:
        r = get_db().execute("SELECT label, lat, lon FROM wx_last_place WHERE user_id=%s", (current_user.id,)).fetchone()
        return _point(r["label"], r["lat"], r["lon"]) if r else None
    parts = unquote(request.cookies.get("wxlast", "")).split("|", 2)
    return _point(parts[2], parts[0], parts[1]) if len(parts) == 3 else None


def _remember(place, resp):
    p = _point(place["label"], place["lat"], place["lon"])
    if p is None:
        return
    if current_user.is_authenticated:
        d = get_db()
        d.execute("INSERT INTO wx_last_place (user_id, label, lat, lon) VALUES (%s,%s,%s,%s) ON CONFLICT (user_id) DO UPDATE SET label=EXCLUDED.label, lat=EXCLUDED.lat, lon=EXCLUDED.lon, updated=now()", (current_user.id, p["label"], p["lat"], p["lon"]))
        d.commit()
    else:
        resp.set_cookie("wxlast", quote(f"{p['lat']}|{p['lon']}|{p['label']}"), max_age=31536000, path="/weather", samesite="Lax", httponly=True, secure=request.is_secure)


def _back():
    from urllib.parse import urlsplit
    u = urlsplit(request.form.get("back", "").replace("\\", ""))
    ok = not u.scheme and not u.netloc and u.path.startswith("/weather/place")   # only this site's own weather place pages: nothing with a host in it
    return redirect(u.path + ("?" + u.query if u.query else "") if ok else url_for("wx.place_page"))


@bp.route("/weather/place/almanac")
def place_almanac():
    """The almanac card's contents, asked for by the page after it is drawn (the climate service can take a few seconds the first time)."""
    _need_service()
    from . import almanac, wxplace
    p = _point("place", request.args.get("lat"), request.args.get("lon"))
    if p is None:
        abort(400)
    units = _units()
    fc = wxplace.forecast(p["lat"], p["lon"])
    tz = timezone(timedelta(minutes=fc["tzmin"])) if fc and fc.get("tzmin") is not None else ZoneInfo(cfg("timezone"))
    a = almanac.for_place(p["lat"], p["lon"], datetime.now(tz).date())
    if a:
        a = dict(a, days=[dict(d) for d in a["days"]])
        for d in a["days"]:   # what the forecast says for the same date
            per = [x for x in (fc or {}).get("periods", []) if x["date"] == d["date"]]
            d["fc_high"] = next((x["temp"] for x in per if x["daytime"]), None)
            d["fc_low"] = next((x["temp"] for x in reversed(per) if not x["daytime"]), None)

    def temp(v):
        return "-" if v is None else wx.show("temp_f", float(v), units)[0].replace(".0", "") + "°"

    def rain(v):
        return "-" if v is None else " ".join(wx.show("rain_day_in", v, units))
    return render_template("partials/_almanac.html", a=a, temp=temp, rain=rain)


@bp.route("/weather/place/save", methods=["POST"])
@login_required
def place_save():
    _need_service()
    p = _point(request.form.get("label"), request.form.get("lat"), request.form.get("lon"))
    if p is None:
        flash("Give the place a name to save it.", "error")
        return _back()
    d = get_db()
    n = d.execute("SELECT COUNT(*) AS n FROM wx_places WHERE user_id=%s", (current_user.id,)).fetchone()["n"]
    if n >= cfg_int("wx_places_max") and not d.execute("SELECT 1 FROM wx_places WHERE user_id=%s AND lat=%s AND lon=%s", (current_user.id, p["lat"], p["lon"])).fetchone():
        flash(f"You can save up to {cfg_int('wx_places_max')} places. Remove one first.", "error")
        return _back()
    d.execute("INSERT INTO wx_places (user_id, label, lat, lon, pos) VALUES (%s,%s,%s,%s,(SELECT COALESCE(MAX(pos), 0) + 1 FROM wx_places WHERE user_id=%s)) ON CONFLICT (user_id, lat, lon) DO UPDATE SET label=EXCLUDED.label",
              (current_user.id, p["label"], p["lat"], p["lon"], current_user.id))
    d.commit()
    audit("weather place saved", current_user.username)   # the name and position are the member's own business: not written down
    return _back()


@bp.route("/weather/place/manage", methods=["POST"])
@login_required
def place_manage():
    """Rename a saved place, move it up or down the row, or choose (or stop choosing) it as the one My Weather opens on."""
    _need_service()
    d = get_db()
    ids = [r["id"] for r in d.execute("SELECT id FROM wx_places WHERE user_id=%s ORDER BY pos, lower(label)", (current_user.id,)).fetchall()]
    pid, what = request.form.get("id", type=int), request.form.get("do", "")
    if pid not in ids:
        abort(404)
    if what == "rename":
        name = " ".join(request.form.get("label", "").split())[:80]
        if not name:
            flash("A saved place needs a name.", "error")
            return _back()
        d.execute("UPDATE wx_places SET label=%s WHERE id=%s AND user_id=%s", (name, pid, current_user.id))
    elif what in ("up", "down"):
        i = ids.index(pid)
        j = max(0, min(len(ids) - 1, i + (-1 if what == "up" else 1)))
        ids[i], ids[j] = ids[j], ids[i]
        for n, x in enumerate(ids, 1):
            d.execute("UPDATE wx_places SET pos=%s WHERE id=%s AND user_id=%s", (n, x, current_user.id))
    elif what in ("open", "unopen"):
        d.execute("UPDATE wx_places SET opens = (id=%s AND %s) WHERE user_id=%s", (pid, what == "open", current_user.id))
    else:
        abort(400)
    d.commit()
    audit("weather place changed", current_user.username, what)
    return _back()


@bp.route("/weather/place/forget", methods=["POST"])
@login_required
def place_forget():
    _need_service()
    d = get_db()
    gone = d.execute("DELETE FROM wx_places WHERE user_id=%s AND id=%s RETURNING id", (current_user.id, request.form.get("id", type=int))).fetchone()
    d.commit()
    if gone:
        audit("weather place removed", current_user.username)
    return _back()


def station_charts(pts, la, period, units):
    """The charts of a weather station's page (member stations and APRS ones): points in imperial units, `la` the latest values."""
    imp = units != "metric"
    cvt = {"temp": (lambda v: v) if imp else (lambda v: (v - 32) * 5 / 9), "press": (lambda v: v) if imp else (lambda v: v / 0.0295300), "speed": (lambda v: v) if imp else (lambda v: v * 1.609344),
           "rain": (lambda v: v) if imp else (lambda v: v * 25.4)}
    charts = [
        ("Temperature", wx.chart_svg(pts, [("temp", "#ff9f43", "Temperature"), ("dew", "#4fb3ff", "Dew point")], period, cvt["temp"], unit=wx.show("temp_f", 0, units)[1]), "Temperature and dew point (" + wx.show("temp_f", 0, units)[1] + ")", [("#ff9f43", "Temperature"), ("#4fb3ff", "Dew point")]),
        ("Humidity", wx.chart_svg(pts, [("hum", "#6fb3ff", "Humidity")], period, lambda v: v, unit="%", zero=True), "Relative humidity (%)", []),
        ("Pressure", wx.chart_svg(pts, [("press", "#c79bff", "Pressure")], period, cvt["press"], unit=wx.show("press_in", 0, units)[1]), "Pressure (" + wx.show("press_in", 0, units)[1] + ")", []),
        ("Wind", wx.chart_svg(pts, [("gust", "#ff9f43", "Gust"), ("wind", "#3ee6a8", "Wind")], period, cvt["speed"], unit=wx.show("wind_mph", 0, units)[1], zero=True), "Wind and gust (" + wx.show("wind_mph", 0, units)[1] + ")", [("#3ee6a8", "Wind"), ("#ff9f43", "Gust")]),
        ("Rain", wx.chart_svg(pts, [("rain", "#4fb3ff", "Rain today")], period, cvt["rain"], unit=wx.show("rain_day_in", 0, units)[1], zero=True, bars=period != "24h"), "Rain so far that day (" + wx.show("rain_day_in", 0, units)[1] + ")", []),
        ("Sun", wx.chart_svg(pts, [("solar", "#ffd24f", "Solar radiation")], period, lambda v: v, unit="W/m²", zero=True), "Solar radiation (W/m²) and UV index", []),
    ]
    if not any(la.get(k) is not None for k in ("solar", "uv")):
        charts = [c for c in charts if c[0] != "Sun"]
    if not any(la.get(k) is not None for k in ("rain_day_in", "rain_rate_in")):
        charts = [c for c in charts if c[0] != "Rain"]
    return charts


@bp.route("/weather/<sid>")
def station_page(sid):
    _need_service()
    row = wx.get_public(sid)
    if row is None:
        abort(404)
    units = _units()
    period = request.args.get("period", "24h")
    if period not in wx.PERIODS:
        period = "24h"
    la = wx.latest_of(row)
    show = lambda k: wx.show(k, la.get(k), units)
    pts = wx.series(row["id"], period)
    charts = station_charts(pts, la, period, units)
    live_seconds = cfg_int("wx_live_seconds")
    days = wx.daily(row["id"], 30)
    rec = wx.records(row["id"])
    loc = wx.public_loc(row)
    extra = la.get("extra") or {}
    return render_template("weather_station.html", day=pts if period == "24h" else wx.series(row["id"], "24h"), cond=wx.condition(la, row["plat"], row["plon"]), r=row, la=la, show=show, units=units, period=period, periods=wx.PERIODS, charts=charts, days=days, rec=rec, loc=loc,
                           approx=row["pprivacy"] != "exact", online=wx.is_online(row), trend=wx.pressure_trend(row["id"]), compass=wx.compass(la.get("wind_dir")), who=_who(row),
                           credit=SOURCE_CREDIT.get(row["kind"]), extra=extra, live_seconds=live_seconds, kinds=wx.KINDS, conv=wx.show, stale=cfg_int("wx_stale_minutes"), name=row["name"] or row["fname"] or row["sid"],
                           map_zoom=cfg("map_zoom"))


@bp.route("/weather/map")
def weather_map():
    """The full weather map: the stations on a full-window map with the layers, filters and a station list, like the aircraft map."""
    _need_service()
    from . import maplayers
    return render_template("weather_map.html", layers=maplayers.for_map(), wx_units=wx.units_for(request.args.get("units") if request.args.get("units") in ("imperial", "metric") else None),
                           wx_metric=cfg("wx_map_metric"), wx_arrows=cfg("wx_map_arrows") == "1", label_scale=cfg("live_label_scale"), label_bg=cfg("live_label_bg"), map_lat=cfg("map_lat"), map_lon=cfg("map_lon"), map_zoom=cfg("map_zoom"), wx_refresh=cfg_int("weather_refresh_minutes"), wx_live=cfg_int("wx_live_seconds"),
                           stale=cfg_int("wx_stale_minutes"))


@bp.route("/api/weather/<sid>/series.json")
def api_weather_series(sid):
    """A public station's recent readings for small charts (stored, imperial units): ?period=24h, 7d, 30d or 1y."""
    _need_service()
    row = wx.get_public(sid)
    if row is None:
        abort(404)
    period = request.args.get("period", "24h")
    if period not in wx.PERIODS:
        period = "24h"
    pts = [dict(p, t=int(p["t"].timestamp())) for p in wx.series(row["id"], period)]
    resp = jsonify({"station": row["sid"], "period": period, "points": [{k: (None if v is None else round(v, 2) if isinstance(v, float) else v) for k, v in p.items()} for p in pts]})
    resp.headers["Cache-Control"] = "public, max-age=60"
    return resp


@bp.route("/weather/<sid>/live.json")
def station_live(sid):
    """The two parts of a station page that change with every reading (the status line and the current conditions), as ready-made HTML for the page to swap in."""
    _need_service()
    row = wx.get_public(sid)
    if row is None:
        abort(404)
    units = _units()
    la = wx.latest_of(row)
    loc = wx.public_loc(row)
    ctx = dict(r=row, la=la, show=lambda k: wx.show(k, la.get(k), units), units=units, cond=wx.condition(la, row["plat"], row["plon"]), compass=wx.compass(la.get("wind_dir")), trend=wx.pressure_trend(row["id"]), day=wx.series(row["id"], "24h"),
               online=wx.is_online(row), who=_who(row), loc=loc, approx=row["pprivacy"] != "exact")
    resp = jsonify({"sub": render_template("partials/_wx_sub.html", **ctx), "now": render_template("partials/_wx_now.html", **ctx), "online": ctx["online"],
                    "last": row["last_report"].isoformat() if row["last_report"] else None})
    resp.headers["Cache-Control"] = "no-store"
    return resp


@bp.route("/api/weather.json")
def api_weather():
    _need_service()
    units = _units()
    from . import wxsources
    chosen = tuple(sorted({s for s in request.args.get("sources", "members").split(",") if s in dict(wxsources.SOURCES)} or {"members"}))
    bbox = None   # ?bbox=south,west,north,east: only what is in that view (the Weather Map asks for its view and again when it moves out of it)
    try:
        b = [float(x) for x in request.args.get("bbox", "").split(",")]
        if len(b) == 4 and -90 <= b[0] < b[2] <= 90 and -180 <= b[1] < b[3] <= 180:
            bbox = (math.floor(b[0]), math.floor(b[1]), math.ceil(b[2]), math.ceil(b[3]))
    except ValueError:
        pass
    if chosen == ("members",) and not bbox:
        stations = cached(("wx_points", units), lambda: wx.map_points(units))
    else:   # members, APRS and airport weather in one list, each station tagged with its source (an airport APRS carries is shown once, as airport weather)
        info = {}
        stations = cached(("wx_points_src", units, chosen, bbox), lambda: wxsources.points(chosen, units, bbox, info), 30) if not bbox else wxsources.points(chosen, units, bbox, info)
        pending = info.get("pending", 0)
    resp = jsonify({"pending": locals().get("pending", 0), "stations": stations, "stale_minutes": cfg_int("wx_stale_minutes"), "sources": [k for k, _l in wxsources.SOURCES if k in chosen],
                    "cluster": {"px": cfg_int("wx_cluster_px"), "max_zoom": cfg_int("wx_cluster_max_zoom")}})
    resp.headers["Cache-Control"] = f"public, max-age={cfg_int('public_cache_seconds')}"
    return resp


@bp.route("/weather/statistics")
def statistics_page():
    """Charts and tables of every weather source with filters: sources, counties, cities, ZIP codes, stations and the period."""
    _need_service()
    from . import wxstats
    return render_template("weather_stats.html", metrics=wxstats.METRICS, periods=wxstats.PERIODS, cover=wxstats.coverage(), enabled=cfg("wx_stats_enabled") == "1")


@bp.route("/api/weather/stats.json")
def api_stats():
    _need_service()
    from . import wxstats
    from .clientip import client_ip
    from .drivetimes import allowed
    if not allowed(client_ip()):
        return jsonify({"error": "slow down"}), 429
    resp = jsonify(cached(("wxstats", tuple(sorted(request.args.items()))), lambda: wxstats.stats(request.args), 30))
    return resp


@bp.route("/api/weather/stats-areas.json")
def api_stats_areas():
    _need_service()
    from . import wxstats
    return jsonify(cached(("wxstats_areas",), wxstats.areas, 120))


@bp.route("/api/weather/stats-stations.json")
def api_stats_stations():
    _need_service()
    from . import wxstats
    q = request.args.get("q", "").strip()[:40]
    return jsonify({"stations": wxstats.find_stations(q) if len(q) >= 2 else []})


@bp.route("/api/weather/<sid>.json")
def api_weather_station(sid):
    """One public station's latest reading in the stored (imperial) units, for other software."""
    _need_service()
    row = wx.get_public(sid)
    if row is None:
        abort(404)
    la = wx.latest_of(row)
    la.pop("extra", None)
    return jsonify({"station": row["sid"], "name": row["name"] or row["fname"] or row["sid"], "online": wx.is_online(row), "last_report": row["last_report"].isoformat() if row["last_report"] else None,
                    "units": "imperial: F, mph, inHg, inches, miles, W/m2", "reading": la})


@bp.route("/feed/weather")
def feed_weather():
    _need_service()
    from .public import _feed_context
    return render_template("feed_weather.html", fsub="weather", push_host=cfg("wx_push_host") or cfg("feed_host") or cfg("main_address"), push_port=cfg("wx_push_port"),
                           relay_base=(f"https://{cfg('feed_host') or cfg('main_address') or request.host}" if not cfg("wx_push_host") else "http://" + cfg("wx_push_host") + ("" if cfg("wx_push_port") == "80" else ":" + cfg("wx_push_port"))),
                           ecowitt_pull=cfg("wx_ecowitt_pull_enabled") == "1", tempest_pull=cfg("wx_tempest_pull_enabled") == "1",
                           ha_repo=cfg("wx_ha_repo_url"), bridge_url=cfg("wx_bridge_url"), **_feed_context())


# ------------------------------------------------------------------ the owner's pages

def _owned(wid):
    """The member's own station; an administrator who may manage feeders can open anyone's with the same pages (to help someone); what they do is in the audit log under their name."""
    r = wx.get_owned(wid, current_user)
    if r is None and current_user.has_permission("manage_weather"):
        r = get_db().execute(wx.SELECT + "WHERE w.id=%s", (wid,)).fetchone()
    if r is None:
        abort(404)
    return r


def _managing(row):
    """The owner's name when an administrator looks at someone else's station, else empty."""
    if row["owner_id"] == current_user.id:
        return ""
    return _who(row) or "another member"


def _address(row):
    """What the owner types into the gateway or script, from the token and the host name and port in Settings."""
    host = cfg("wx_push_host") or cfg("feed_host") or cfg("main_address") or request.host
    port = cfg("wx_push_port")
    tok = wx.push_token(row)
    base = f"http://{host}" + ("" if port == "80" else f":{port}")
    # Home Assistant, the Tempest bridge and scripts can use https, which every proper site answers (port 80 usually only redirects to it, and a redirected post can be refused):
    # when no separate plain-http name is set in Settings, the relay address shown is the https one. Gateways that only speak plain http keep the http host, path and port.
    secure = f"https://{cfg('feed_host') or cfg('main_address') or request.host}" if not cfg("wx_push_host") else base
    return {"host": host, "port": port, "token": tok, "ecowitt_path": f"/wx/push/{tok}", "wu_path": f"/wx/wu/{tok}?", "relay_url": f"{secure}/wx/relay/{tok}", "ecowitt_url": f"{base}/wx/push/{tok}"}


def _cloud_fields(kind, form):
    if kind == "ecowitt_cloud":
        sec = {k: form.get(k, "").strip()[:80] for k in ("application_key", "api_key", "mac")}
        if not all(sec.values()):
            return None, "Enter the application key, the API key and the device's MAC address from your Ecowitt.net account."
        return sec, None
    if kind == "tempest_cloud":
        sec = {"station_id": form.get("tempest_station", "").strip()[:20], "token": form.get("token", "").strip()[:80]}
        if not sec["station_id"].isdigit() or not sec["token"]:
            return None, "Enter your Tempest station number and your personal access token."
        return sec, None
    return None, None


@bp.route("/my/weather")
@login_required
def my_weather():
    rows = wx.mine(current_user.id)
    feeders = [f for f in st.my_feeders(current_user.id) if not any(r["feeder_uuid"] == f["uuid"] for r in rows)]
    return render_template("my_weather.html", rows=rows, feeders=feeders, kinds=wx.KINDS, pull={"ecowitt_cloud": cfg("wx_ecowitt_pull_enabled") == "1", "tempest_cloud": cfg("wx_tempest_pull_enabled") == "1"},
                           privacy=wx.PRIVACY, online=wx.is_online, want=request.args.get("feeder", ""), full=len(rows) >= cfg_int("wx_max_per_user"), limit=cfg_int("wx_max_per_user"))


@bp.route("/my/weather/add", methods=["POST"])
@login_required
def my_weather_add():
    f = request.form
    kind = f.get("kind", "")
    feeder_uuid = f.get("feeder", "").strip().lower() or None
    sec, err = _cloud_fields(kind, f)
    if err:
        return action_response(False, err, redirect_endpoint="wx.my_weather")
    lat = lon = None
    privacy = f.get("privacy", "general")
    if not feeder_uuid:
        try:
            lat = st._num(f.get("lat"), -90, 90, "Latitude", True)
            lon = st._num(f.get("lon"), -180, 180, "Longitude", True)
        except ValueError as e:
            return action_response(False, str(e), redirect_endpoint="wx.my_weather")
    wid, err = wx.create(current_user, kind, f.get("name", ""), feeder_uuid, f.get("station_id"), lat, lon, privacy, f.get("hardware", ""), f.get("description", ""), bool(f.get("public")), sec)
    if err:
        return action_response(False, err, redirect_endpoint="wx.my_weather")
    audit("wx.create", target=str(wid), detail=kind)
    flash("Weather station added.", "success")
    return redirect(url_for("wx.my_weather_station", wid=wid))


@bp.route("/my/weather/<int:wid>")
@login_required
def my_weather_station(wid):
    row = _owned(wid)
    la = wx.latest_of(row)
    from . import aprspush
    return render_template("my_weather_station.html", day=wx.series(row["id"], "24h"), cond=wx.condition(la, row.get("plat") or row.get("lat"), row.get("plon") or row.get("lon")), compass=wx.compass(la.get("wind_dir")), trend=wx.pressure_trend(row["id"]), aprs=aprspush.context(row), r=row, la=la, addr=_address(row) if row["kind"] in wx.PUSH_KINDS else None, ha_repo=cfg("wx_ha_repo_url"), bridge_url=cfg("wx_bridge_url"), kinds=wx.KINDS, privacy=wx.PRIVACY, online=wx.is_online(row),
                           sec=wx.cloud_secrets(row) if row["kind"] in wx.CLOUD_KINDS else {}, show=lambda k: wx.show(k, la.get(k), wx.units_for()), pull_on=row["kind"] in wx.CLOUD_KINDS and cfg("wx_%s_pull_enabled" % row["kind"].split("_")[0]) == "1",
                           credit=SOURCE_CREDIT.get(row["kind"]), poll=cfg_int("wx_poll_minutes"), stale=cfg_int("wx_stale_minutes"), managing=_managing(row))


@bp.route("/my/weather/<int:wid>/save", methods=["POST"])
@login_required
def my_weather_save(wid):
    row = _owned(wid)
    f = request.form
    vals = {"name": f.get("name", "").strip()[:60], "description": f.get("description", "").strip()[:500], "hardware": f.get("hardware", "").strip()[:200], "public": bool(f.get("public"))}
    if row["feeder_uuid"] is None:
        try:
            vals["lat"] = st._num(f.get("lat"), -90, 90, "Latitude", True)
            vals["lon"] = st._num(f.get("lon"), -180, 180, "Longitude", True)
        except ValueError as e:
            return action_response(False, str(e), redirect_endpoint="wx.my_weather_station", redirect_kwargs={"wid": wid})
        if f.get("privacy") not in wx.PRIVACY:
            return action_response(False, "Choose a location privacy option.", redirect_endpoint="wx.my_weather_station", redirect_kwargs={"wid": wid})
        vals["privacy"] = f["privacy"]
    d = get_db()
    if row["kind"] in wx.CLOUD_KINDS and any(f.get(k) for k in ("application_key", "api_key", "mac", "token", "tempest_station")):
        sec, err = _cloud_fields(row["kind"], f)
        if err:
            return action_response(False, err, redirect_endpoint="wx.my_weather_station", redirect_kwargs={"wid": wid})
        from . import vault
        vals["secrets"] = vault.seal(json.dumps(sec))
        vals["fail_count"] = 0
        vals["last_poll"] = None
    d.execute("UPDATE wx_stations SET " + ", ".join(f"{k}=%s" for k in vals) + " WHERE id=%s", list(vals.values()) + [wid])
    d.commit()
    audit("wx.update", target=str(wid))
    return action_response(True, "Weather station saved.", redirect_endpoint="wx.my_weather_station", redirect_kwargs={"wid": wid})


@bp.route("/my/weather/<int:wid>/new-address", methods=["POST"])
@login_required
def my_weather_new_address(wid):
    row = _owned(wid)
    if row["kind"] not in wx.PUSH_KINDS:
        abort(400)
    from . import vault
    tok = wx.new_token()
    d = get_db()
    d.execute("UPDATE wx_stations SET token_hash=%s, token_sealed=%s WHERE id=%s", (wx.token_hash(tok), vault.seal(tok), wid))
    d.commit()
    audit("wx.new_address", target=str(wid))
    return action_response(True, "A new upload address was made. The old one no longer works: update your station.", redirect_endpoint="wx.my_weather_station", redirect_kwargs={"wid": wid})


@bp.route("/my/weather/<int:wid>/pull", methods=["POST"])
@login_required
def my_weather_pull(wid):
    row = _owned(wid)
    if row["kind"] not in wx.CLOUD_KINDS:
        abort(400)
    ok, msg = wx.pull(row)
    return action_response(ok, ("Reading received from your account." if ok else "Could not read your account: " + msg), redirect_endpoint="wx.my_weather_station", redirect_kwargs={"wid": wid})


@bp.route("/my/weather/<int:wid>/delete", methods=["POST"])
@login_required
def my_weather_delete(wid):
    row = _owned(wid)
    d = get_db()
    d.execute("DELETE FROM wx_stations WHERE id=%s", (wid,))
    d.commit()
    audit("wx.delete", target=str(wid))
    flash("Weather station deleted, with its readings.", "success")
    return redirect(url_for("wx.my_weather") if row["owner_id"] == current_user.id else url_for("wx.admin_weather"))


# ------------------------------------------------------------------ admin

@bp.route("/admin/weather")
@permission_required("manage_weather")
def admin_weather():
    rows = wx.all_stations()
    now = datetime.now(timezone.utc)
    return render_template("admin_weather.html", active="weather", pull={"ecowitt_cloud": cfg("wx_ecowitt_pull_enabled") == "1", "tempest_cloud": cfg("wx_tempest_pull_enabled") == "1"}, privacy=wx.PRIVACY, rows=rows, online=lambda r: wx.is_online(r, now), kinds=wx.KINDS, counts=wx.counts(), kinds_n={k: sum(1 for r in rows if r["kind"] == k) for k in wx.KINDS},
                           enabled=wx.enabled())


@bp.route("/admin/weather/add", methods=["POST"])
@permission_required("manage_weather")
def admin_weather_add():
    """Add a weather station for a member (to help them): it is created under their account and opened with their own page, where the upload address is ready to copy."""
    f = request.form
    from types import SimpleNamespace
    q = f.get("username", "").strip()
    u = get_db().execute("SELECT id, username FROM users WHERE lower(username) = lower(%s) OR lower(email) = lower(%s)", (q, q)).fetchone()
    if u is None:
        return action_response(False, "No member has that user name or email address. Pick one from the list that appears as you type.", redirect_endpoint="wx.admin_weather")
    kind = f.get("kind", "")
    feeder_uuid = f.get("feeder", "").strip().lower() or None
    sec, err = _cloud_fields(kind, f)
    if err:
        return action_response(False, err, redirect_endpoint="wx.admin_weather")
    lat = lon = None
    if not feeder_uuid:
        try:
            lat = st._num(f.get("lat"), -90, 90, "Latitude", True)
            lon = st._num(f.get("lon"), -180, 180, "Longitude", True)
        except ValueError as e:
            return action_response(False, str(e), redirect_endpoint="wx.admin_weather")
    wid, err = wx.create(SimpleNamespace(id=u["id"]), kind, f.get("name", ""), feeder_uuid, f.get("station_id"), lat, lon, f.get("privacy", "general"), f.get("hardware", ""), f.get("description", ""), bool(f.get("public")), sec, by_admin=True)
    if err:
        return action_response(False, err, redirect_endpoint="wx.admin_weather")
    audit("wx.create", target=str(wid), detail=f"{kind} for {u['username']}{' on feeder ' + feeder_uuid if feeder_uuid else ''}, added by an administrator")
    flash(f"Weather station added for {u['username']}. This is their page: copy the upload address from it and give it to them, or set up their gateway with it.", "success")
    return redirect(url_for("wx.my_weather_station", wid=wid))


@bp.route("/admin/weather/<int:wid>/<action>", methods=["POST"])
@permission_required("manage_weather")
def admin_weather_action(wid, action):
    d = get_db()
    row = d.execute("SELECT id, COALESCE(station_id, '') AS sid FROM wx_stations WHERE id=%s", (wid,)).fetchone()
    if row is None or action not in ("disable", "enable", "delete"):
        abort(404)
    if action == "delete":
        d.execute("DELETE FROM wx_stations WHERE id=%s", (wid,))
    else:
        d.execute("UPDATE wx_stations SET disabled=%s WHERE id=%s", (action == "disable", wid))
    d.commit()
    audit("wx." + action, target=str(wid), detail=row["sid"])
    return action_response(True, {"disable": "Station switched off.", "enable": "Station switched on.", "delete": "Station deleted."}[action], redirect_endpoint="wx.admin_weather")
