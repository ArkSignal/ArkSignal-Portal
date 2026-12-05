"""Which country and state or province a position is in, and the filter every list of places offers.

Boundaries are Natural Earth's states and provinces (public domain), downloaded by the "Country and State Boundaries" scheduled update, simplified, and kept as Postgres polygons.
A position at sea, or one that was never given, belongs to no area. Country and region codes are ISO 3166 ("US", "US-AR"), the same as the airport data uses.
"""
import json
import re
import threading
import urllib.request

from flask import request

from .db import get_db
from .settings import cfg, get_setting, set_setting

MIN_ISLAND = 0.0005     # square degrees: smaller extra pieces of an area (rocks, sandbars) are left out
CACHE_MAX = 60000
NOWHERE = "none"        # the picker's value for "at sea or location not given"
REGION_RE = re.compile(r"^[A-Z]{2}-[A-Z0-9]{1,3}$")

_lock = threading.Lock()
_cache = {"stamp": None, "tags": {}, "names": None}


def _simplify(ring, tolerance):
    """Douglas-Peucker, without recursion."""
    if len(ring) < 5 or tolerance <= 0:
        return ring
    keep = {0, len(ring) // 2, len(ring) - 1}
    marks = sorted(keep)
    stack = list(zip(marks, marks[1:]))
    while stack:
        a, b = stack.pop()
        (x1, y1), (x2, y2) = ring[a][:2], ring[b][:2]
        dx, dy = x2 - x1, y2 - y1
        length = dx * dx + dy * dy
        far, best = None, tolerance * tolerance
        for i in range(a + 1, b):
            x, y = ring[i][:2]
            t = max(0.0, min(1.0, ((x - x1) * dx + (y - y1) * dy) / length)) if length else 0.0
            d = (x - x1 - t * dx) ** 2 + (y - y1 - t * dy) ** 2
            if d > best:
                far, best = i, d
        if far is not None:
            keep.add(far)
            stack += [(a, far), (far, b)]
    return [ring[i] for i in sorted(keep)]


def _area(ring):
    return abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(ring, ring[1:] + ring[:1]))) / 2


def _features(text):
    """The features of a GeoJSON file one at a time, so a large file is not held twice in memory."""
    decoder = json.JSONDecoder()
    i = text.index("[", text.index('"features"')) + 1
    while True:
        while text[i] in " \t\r\n,":
            i += 1
        if text[i] == "]":
            return
        feature, i = decoder.raw_decode(text, i)
        yield feature


def _codes(p):
    region = str(p.get("iso_3166_2") or "").strip().upper()
    region = region if REGION_RE.match(region) else ""
    country = str(p.get("iso_a2") or "").strip().upper()
    if not (len(country) == 2 and country.isalpha()):
        country = region[:2]
    if region and not region.startswith(country + "-"):
        region = ""
    return country, region


def _shapes(feature, tolerance):
    """(area, ring) for the outer outlines of one feature: always the largest, and every other that is more than a speck."""
    g = feature.get("geometry") or {}
    polys = [g["coordinates"]] if g.get("type") == "Polygon" else g.get("coordinates", []) if g.get("type") == "MultiPolygon" else []
    rings = []
    for poly in polys:
        if poly and len(poly[0]) >= 4:
            rings.append((_area(poly[0]), poly[0]))
    rings.sort(key=lambda r: -r[0])
    for n, (area, ring) in enumerate(rings):
        if n and area < MIN_ISLAND:
            break
        simple = _simplify(ring, tolerance if area > 0.05 else tolerance / 5)
        if len(simple) >= 4:
            yield area, simple


def import_boundaries(text=None, least=1000):
    """Replace the boundary table with the current file. `text` and `least` are for tests; normally the file is downloaded."""
    if text is None:
        req = urllib.request.Request(cfg("boundaries_source_url"), headers={"User-Agent": cfg("lookup_user_agent")})
        with urllib.request.urlopen(req, timeout=180) as r:
            text = r.read(150_000_000).decode("utf-8-sig")
    tolerance = float(cfg("boundaries_simplify_degrees"))
    d = get_db()
    d.execute("DELETE FROM geo_shapes")
    areas, outlines = set(), 0
    for feature in _features(text):
        p = {str(k).lower(): v for k, v in (feature.get("properties") or {}).items()}
        country, region = _codes(p)
        if not country:
            continue
        name = str(p.get("name") or p.get("name_en") or region or country)[:80]
        country_name = str(p.get("admin") or country)[:80]
        rows = []
        for area, ring in _shapes(feature, tolerance):
            xs, ys = [c[0] for c in ring], [c[1] for c in ring]
            rows.append((country, region, name, country_name, area, f"({min(xs):.4f},{min(ys):.4f}),({max(xs):.4f},{max(ys):.4f})",
                         "(" + ",".join(f"({c[0]:.4f},{c[1]:.4f})" for c in ring) + ")"))
        if rows:
            with d.cursor() as cur:
                cur.executemany("INSERT INTO geo_shapes (country, region, name, country_name, area, bbox, shape) VALUES (%s,%s,%s,%s,%s,%s::box,%s::polygon)", rows)
            areas.add((country, region))
            outlines += len(rows)
    if len(areas) < least:
        d.rollback()
        raise ValueError(f"The boundary file holds only {len(areas)} areas, so the data kept before was left in place.")
    d.commit()
    set_setting("boundaries_stamp", f"{len(areas)}:{outlines}:{get_db().execute('SELECT now() AS t').fetchone()['t'].isoformat()}")
    return {"areas": len(areas), "countries": len({c for c, _r in areas}), "outlines": outlines}


def loaded():
    return bool(get_setting("boundaries_stamp"))


def _fresh():
    stamp = get_setting("boundaries_stamp")
    with _lock:
        if _cache["stamp"] != stamp or len(_cache["tags"]) > CACHE_MAX:
            _cache.update(stamp=stamp, tags={}, names=None)


def tag(points):
    """[(country, region) or (None, None)] for [(lat, lon) or None]."""
    _fresh()
    tags = _cache["tags"]
    keys = []
    for p in points:
        keys.append(None if not p or p[0] is None or p[1] is None else (round(float(p[0]), 3), round(float(p[1]), 3)))
    ask = sorted({k for k in keys if k is not None and k not in tags})
    if ask:
        found = get_db().execute(
            "SELECT t.i, g.country, g.region FROM unnest(%s::float8[], %s::float8[]) WITH ORDINALITY AS t(lat, lon, i) CROSS JOIN LATERAL "
            "(SELECT country, region FROM geo_shapes WHERE bbox @> box(point(t.lon, t.lat), point(t.lon, t.lat)) AND shape @> point(t.lon, t.lat) ORDER BY area LIMIT 1) g",
            ([k[0] for k in ask], [k[1] for k in ask])).fetchall()
        got = {r["i"]: (r["country"], r["region"] or None) for r in found}
        for n, k in enumerate(ask, 1):
            tags[k] = got.get(n, (None, None))
    return [tags.get(k, (None, None)) if k is not None else (None, None) for k in keys]


def names():
    """({country code: name}, {region code: name})."""
    _fresh()
    if _cache["names"] is None:
        countries, regions = {}, {}
        # a country's name is the one most of its areas carry (a few outlying territories are listed under their parent's code)
        for r in get_db().execute("SELECT country, country_name, COUNT(*) AS n FROM geo_shapes GROUP BY country, country_name ORDER BY n").fetchall():
            countries[r["country"]] = r["country_name"]
        for r in get_db().execute("SELECT DISTINCT region, name FROM geo_shapes WHERE region <> ''").fetchall():
            regions[r["region"]] = r["name"]
        _cache["names"] = (countries, regions)
    return _cache["names"]


def home():
    from .airports import home as _home
    return _home()


def chosen():
    """(country, region) asked for on this page, or the default from Settings when the address says nothing. "" means every one."""
    if "country" in request.args or "region" in request.args:
        country = request.args.get("country", "").strip()[:4]
        region = request.args.get("region", "").strip().upper()[:6]
        country = country if country == NOWHERE else country.upper()
        if region and not country:
            country = region[:2]
    else:
        home_country, home_regions = home()
        mode = cfg("list_default_area")
        country = home_country if mode in ("country", "region") else ""
        region = home_regions[0] if mode == "region" and home_regions else ""
    if country in ("", "ALL"):
        return "", ""
    if region and not region.startswith(country + "-"):
        region = ""     # the country was changed: the old state does not belong to it
    return country, region


def _options(counts, labels, first, picked):
    codes = set(counts) | ({picked} if picked else set())
    ordered = sorted(codes, key=lambda c: (c not in first, labels.get(c, c).lower()))
    return [(c, labels.get(c, c), counts.get(c, 0)) for c in ordered]


def apply(rows, position):
    """The rows in the chosen country and state, and what the picker partial needs. `position(row)` gives (lat, lon) or None.
    Without boundary data every row is returned and no picker is shown."""
    rows = list(rows)
    if not loaded():
        return rows, None
    tags = tag([position(r) for r in rows])
    country, region = chosen()
    countries, regions, nowhere = {}, {}, 0
    for c, r in tags:
        if c is None:
            nowhere += 1
            continue
        countries[c] = countries.get(c, 0) + 1
        if c == country and r:
            regions[r] = regions.get(r, 0) + 1
    country_names, region_names = names()
    home_country, home_regions = home()
    if country == NOWHERE:
        kept = [row for row, t in zip(rows, tags) if t[0] is None]
    elif country:
        kept = [row for row, t in zip(rows, tags) if t[0] == country and (not region or t[1] == region)]
    else:
        kept = rows
    picker = {"country": country, "region": region, "total": len(rows), "shown": len(kept), "nowhere": nowhere,
              "countries": _options(countries, country_names, [home_country], country if country != NOWHERE else ""),
              "regions": _options(regions, region_names, home_regions, region) if country and country != NOWHERE else [],
              "keep": [(k, v) for k, v in request.args.items(multi=True) if k not in ("country", "region", "page")]}
    return kept, picker


def _picker_all(country, region):
    """A picker that offers every country, for long lists filtered in the database (no counts)."""
    country_names, region_names = names()
    home_country, home_regions = home()
    regions = {r: None for r in region_names if country and r.startswith(country + "-")}
    return {"country": country, "region": region, "total": None, "shown": None, "nowhere": 0,
            "countries": _options({c: None for c in country_names}, country_names, [home_country], ""),
            "regions": _options(regions, region_names, home_regions, "") if regions else [],
            "keep": [(k, v) for k, v in request.args.items(multi=True) if k not in ("country", "region", "page")]}


def sql(pairs):
    """(condition or None, its parameters, picker or None) for a long table: a row passes when any of its (latitude column, longitude column) pairs is in the chosen area.
    The column names come from the code, never from a request."""
    if not loaded():
        return None, [], None
    country, region = chosen()
    if country == NOWHERE:
        country = region = ""
    picker = _picker_all(country, region)
    if not country:
        return None, [], picker
    clause, params = area_sql(pairs, country, region)
    return clause, params, picker


def resolve(country, region):
    """Codes for a country and state given as codes or names (the statistics addresses and dashboards). "", "all" and ".*" mean every one."""
    if not loaded():
        return "", ""
    country, region = ((v or "").strip() for v in (country, region))
    country, region = ("" if v.lower() in ("all", ".*", "$__all") else v for v in (country, region))
    countries, regions = names()
    if region:
        region = region.upper() if region.upper() in regions else next((c for c, n in sorted(regions.items()) if n.lower() == region.lower() and (not country or c.startswith(country.upper() + "-") or countries.get(c[:2], "").lower() == country.lower())), "??-?")
    if country:
        country = country.upper() if country.upper() in countries else next((c for c, n in countries.items() if n.lower() == country.lower()), "??")
    return country or region[:2], region


def area_sql(pairs, country, region):
    """(condition, parameters) for rows whose position (any of the column pairs) is in the country, or in the state of it."""
    which, values = ("country = %s AND region = %s", [country, region]) if region else ("country = %s", [country])
    box = get_db().execute(f"SELECT MIN((bbox[1])[1]) AS s, MAX((bbox[0])[1]) AS n, MIN((bbox[1])[0]) AS w, MAX((bbox[0])[0]) AS e FROM geo_shapes WHERE {which}", values).fetchone()
    if box["s"] is None:
        return "FALSE", []
    parts, params = [], []
    for la, lo in pairs:
        parts.append(f"({la} BETWEEN %s AND %s AND {lo} BETWEEN %s AND %s AND EXISTS (SELECT 1 FROM geo_shapes g WHERE {which.replace('country', 'g.country').replace('region =', 'g.region =')} "
                     f"AND g.bbox @> box(point({lo}, {la}), point({lo}, {la})) AND g.shape @> point({lo}, {la})))")
        params += [box["s"] - 0.001, box["n"] + 0.001, box["w"] - 0.001, box["e"] + 0.001] + values
    return "(" + " OR ".join(parts) + ")", params


def place_names(points):
    """[(country name, state name), ...] for positions; "" where there is none."""
    if not loaded():
        return [("", "")] * len(points)
    countries, regions = names()
    return [(countries.get(c, c or ""), regions.get(r, "") if r else "") for c, r in tag(points)]
