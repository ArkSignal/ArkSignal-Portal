"""The almanac on My Weather: the average (1991 to 2020 normal) and record high and low for today and tomorrow, and this year's rain against the average, from the climate station nearest the place.
Source: ACIS, the Applied Climate Information System of NOAA's Regional Climate Centers (no key; US places only). See DATA_SOURCES_TERMS.md."""
import json
import math
import urllib.request
from datetime import date, timedelta

from .cache import cached
from .settings import cfg, cfg_int


def _post(path, body):
    req = urllib.request.Request(cfg("acis_url").rstrip("/") + "/" + path, data=json.dumps(body).encode(), headers={"Content-Type": "application/json", "User-Agent": cfg("lookup_user_agent")})
    with urllib.request.urlopen(req, timeout=cfg_int("lookup_timeout_seconds") + 6) as r:
        return json.loads(r.read(1_000_000).decode("utf-8", "replace"))


def pick_stations(meta, lat, lon, today):
    """The climate stations worth asking, best first: still reporting, at least 30 years of record, nearest first. [(sid, name, miles)]"""
    out = []
    for m in meta:
        try:
            first, last = date.fromisoformat(m["valid_daterange"][0][0]), date.fromisoformat(m["valid_daterange"][0][1])
            lo, la = m["ll"]
            sid = m["sids"][0]
        except (KeyError, IndexError, TypeError, ValueError):
            continue
        if (today - last).days > 45 or (last - first).days < 30 * 365:
            continue
        miles = math.hypot((la - lat) * 69.0, (lo - lon) * 69.17 * math.cos(math.radians(lat)))
        out.append((sid, str(m.get("name", "")).title(), miles))
    return sorted(out, key=lambda s: s[2])


def _num(v):
    """A value as ACIS writes it: 'M' is missing, 'T' a trace."""
    if v == "T":
        return 0.0
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def record(pair):
    """(value, year) from a summary [value, 'YYYY-MM-DD']."""
    try:
        return _num(pair[0]), int(str(pair[1])[:4])
    except (IndexError, TypeError, ValueError):
        return None, None


def _station_day(sid, day):
    """Normals and records for one calendar day at one station."""
    iso = day.isoformat()
    normal = _post("StnData", {"sid": sid, "sdate": iso, "edate": iso, "elems": [{"name": n, "interval": "dly", "duration": "dly", "normal": "91"} for n in ("maxt", "mint")]})
    row = (normal.get("data") or [[iso, "M", "M"]])[0]
    md = iso[5:]
    if md == "02-29":
        md = "02-28"
    smry = _post("StnData", {"sid": sid, "sdate": "por-" + md, "edate": f"{day.year - 1}-{md}",
                             "elems": [{"name": n, "interval": [1, 0, 0], "duration": 1, "smry": {"reduce": r, "add": "date"}, "smry_only": 1} for n, r in (("maxt", "max"), ("mint", "min"))]}).get("smry") or []
    rh, rl = record(smry[0] if len(smry) > 0 else None), record(smry[1] if len(smry) > 1 else None)
    return {"avg_high": _num(row[1]), "avg_low": _num(row[2]), "rec_high": rh[0], "rec_high_year": rh[1], "rec_low": rl[0], "rec_low_year": rl[1]}


def _year_rain(sid, day):
    """(fallen since January 1, the average by that day) in inches, up to yesterday."""
    iso = (day - timedelta(days=1)).isoformat()
    if day.month == 1 and day.day == 1:
        return None, None
    base = {"name": "pcpn", "interval": "dly", "duration": "std", "season_start": "01-01", "reduce": "sum"}
    d = _post("StnData", {"sid": sid, "sdate": iso, "edate": iso, "elems": [base, dict(base, normal="91")]}).get("data") or []
    return (_num(d[0][1]), _num(d[0][2])) if d else (None, None)


def for_place(lat, lon, today):
    """{station, miles, days: [{date, ...}], rain, rain_avg} for today and tomorrow at the place's own date, or None (switched off, outside the US, no station near, or the service did not answer)."""
    if cfg("almanac_enabled") != "1":
        return None
    la, lo = round(lat, 2), round(lon, 2)

    def build():
        try:
            meta = _post("StnMeta", {"bbox": f"{lo - 0.6},{la - 0.5},{lo + 0.6},{la + 0.5}", "elems": "maxt", "meta": "name,sids,ll,valid_daterange"}).get("meta") or []
            for sid, name, miles in pick_stations(meta, la, lo, today)[:4]:   # not every station has the 30-year averages
                first = _station_day(sid, today)
                if first["avg_high"] is None:
                    continue
                rain, avg = _year_rain(sid, today)
                nxt = today + timedelta(days=1)
                return {"station": name, "miles": round(miles), "rain": rain, "rain_avg": avg,
                        "days": [dict(first, date=today.isoformat(), label=f"{today.strftime('%B')} {today.day}"), dict(_station_day(sid, nxt), date=nxt.isoformat(), label=f"{nxt.strftime('%B')} {nxt.day}")]}
        except Exception:
            return None
        return None
    return cached(("almanac", la, lo, today.isoformat()), build, 6 * 3600)
