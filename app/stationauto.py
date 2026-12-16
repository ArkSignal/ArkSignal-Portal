"""What the site fills in for an ADS-B station its owner has not: the location, estimated from the aircraft the station hears, and a station ID and name from the nearest airport.

The estimate is a weighted middle of the aircraft positions a station delivered, where low aircraft count far more than high ones: radio reaches an aircraft near the ground only from close by.
Positions are added up as points on the globe, so it works across the date line. It never replaces a location, ID or name that a person entered.
"""
import math

from .db import get_db
from .settings import cfg, cfg_int

LOW_FT = 2000          # anything at or below this height counts the same (the most)
MOVE_KM = 1.0          # an estimate is saved again only when it moved this far


def weight(alt_ft):
    """1 for an aircraft at or below LOW_FT, falling with the square of the height above that."""
    return (LOW_FT / max(float(alt_ft), LOW_FT)) ** 2


def _km(a, b, c, d):
    p1, p2 = math.radians(a), math.radians(c)
    x = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(d - b) / 2) ** 2
    return 12742 * math.asin(min(1.0, math.sqrt(x)))


def observe(heard, aircraft):
    """heard: {receiver key: aircraft addresses it delivered a position for}; aircraft: {address: (lat, lon, height in feet or 0 on the ground)}.
    Adds what each station without a location of its own just heard. Returns how many stations were added to."""
    if cfg("station_auto_location") != "1" or not heard:
        return 0
    from .receivers import receiver_key
    d = get_db()
    n = 0
    for r in d.execute("SELECT uuid FROM feeders WHERE NOT banned AND (lat IS NULL OR loc_source = 'estimated')").fetchall():
        x = y = z = total = 0.0
        count = 0
        for icao in heard.get(receiver_key(r["uuid"]), ()):
            a = aircraft.get(icao)
            if not a or a[0] is None or a[1] is None or a[2] is None:
                continue
            w, la, lo = weight(a[2]), math.radians(a[0]), math.radians(a[1])
            x += w * math.cos(la) * math.cos(lo)
            y += w * math.cos(la) * math.sin(lo)
            z += w * math.sin(la)
            total += w
            count += 1
        if not count:
            continue
        d.execute("INSERT INTO feeder_estimate (feeder_uuid, x, y, z, w, n) VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT (feeder_uuid) DO UPDATE SET "
                  "x = feeder_estimate.x + EXCLUDED.x, y = feeder_estimate.y + EXCLUDED.y, z = feeder_estimate.z + EXCLUDED.z, w = feeder_estimate.w + EXCLUDED.w, "
                  "n = feeder_estimate.n + EXCLUDED.n, last_at = now()", (r["uuid"], x, y, z, total, count))
        n += 1
    d.commit()
    return n


def position(x, y, z):
    """(lat, lon) of a sum of points on the globe."""
    return math.degrees(math.atan2(z, math.hypot(x, y))), math.degrees(math.atan2(y, x))


def apply_locations():
    """Give every station without a location of its own the estimate, once enough has been heard over long enough."""
    if cfg("station_auto_location") != "1":
        return 0
    d = get_db()
    rows = d.execute("SELECT f.uuid, f.lat, f.lon, e.x, e.y, e.z FROM feeders f JOIN feeder_estimate e ON e.feeder_uuid = f.uuid "
                     "WHERE NOT f.banned AND (f.lat IS NULL OR f.loc_source = 'estimated') AND e.n >= %s AND e.last_at - e.first_at >= make_interval(mins => %s)",
                     (cfg_int("station_estimate_min_sightings"), cfg_int("station_estimate_min_minutes"))).fetchall()
    n = 0
    for r in rows:
        lat, lon = (round(v, 3) for v in position(r["x"], r["y"], r["z"]))
        first = r["lat"] is None
        if not first and _km(r["lat"], r["lon"], lat, lon) < MOVE_KM:
            continue
        done = d.execute("UPDATE feeders SET lat=%s, lon=%s, loc_source='estimated' WHERE uuid=%s AND (lat IS NULL OR loc_source = 'estimated')", (lat, lon, r["uuid"])).rowcount
        if done and first:
            d.execute("INSERT INTO feeder_events (feeder_uuid, event, detail) VALUES (%s,'location','estimated from the aircraft heard')", (r["uuid"],))
        n += done
    d.commit()
    return n


def name_station(uuid, force=False):
    """A station ID from the nearest airport, for what is still automatic: an ID nobody chose (or the automatic one, when `force` or while the estimate is young).
    The station name and MLAT user name take the ID where nobody typed their own (stations.fill_from_id). A station whose location is set to Hidden gets no airport ID,
    because it would give the area away. True when the ID changed."""
    from . import stations as st
    d = get_db()
    f = d.execute("SELECT f.*, e.first_at AS estimate_since FROM feeders f LEFT JOIN feeder_estimate e ON e.feeder_uuid = f.uuid WHERE f.uuid=%s", (uuid,)).fetchone()
    if cfg("station_auto_name") != "1" or f is None or f["banned"]:
        return False
    if f["station_id"] and (not (f["name"] or "").strip() or not (f["mlat_user"] or "").strip()):
        st.fill_from_id(uuid)
    if f["lat"] is None or (f["privacy"] or cfg("default_privacy")) == "hidden":
        return False
    settling = f["loc_source"] == "estimated" and f["estimate_since"] is not None and d.execute(
        "SELECT %s > now() - make_interval(hours => %s) AS young", (f["estimate_since"], cfg_int("station_auto_settle_hours"))).fetchone()["young"]
    if not ((not f["station_id"] and f["station_id_kind"] != "none") or (f["station_id_kind"] == "auto" and (force or settling))):
        return False
    sid, airport = st.airport_candidate(f["lat"], f["lon"], uuid)
    if sid is None or airport["miles"] > cfg_int("station_auto_airport_miles") or (f["station_id"] or "").upper().rsplit("-", 1)[0] == airport["ident"].upper():
        return False
    ok, _msg = st.set_station_id(uuid, sid, "auto")
    return ok


def apply_names():
    if cfg("station_auto_name") != "1":
        return 0
    rows = get_db().execute(
        "SELECT f.uuid FROM feeders f LEFT JOIN feeder_estimate e ON e.feeder_uuid = f.uuid WHERE NOT f.banned AND ("
        "(f.station_id IS NOT NULL AND (COALESCE(f.name, '') = '' OR COALESCE(f.mlat_user, '') = '')) OR "
        "(f.lat IS NOT NULL AND f.station_id IS NULL AND f.station_id_kind IS DISTINCT FROM 'none') OR "
        "(f.lat IS NOT NULL AND f.station_id_kind = 'auto' AND f.loc_source = 'estimated' AND e.first_at > now() - make_interval(hours => %s)))",
        (cfg_int("station_auto_settle_hours"),)).fetchall()
    return sum(1 for r in rows if name_station(r["uuid"]))


def run(heard, aircraft):
    """One pass (one web worker, about once a minute)."""
    observe(heard, aircraft)
    apply_locations()
    apply_names()


def owner_saved(old, values):
    """Called with the station as it was and the checked details form, before they are saved. A blank location keeps an estimate; a typed one replaces it; an unchanged automatic name or MLAT user name stays automatic."""
    if old["loc_source"] == "estimated" and values.get("lat") is None:
        values.pop("lat", None)
        values.pop("lon", None)
    else:
        values["loc_source"] = None
    values["name_auto"] = bool(old["name_auto"] and (values.get("name") or "") == (old["name"] or ""))
    values["mlat_auto"] = bool(old["mlat_auto"] and (values.get("mlat_user") or "") == (old["mlat_user"] or ""))
