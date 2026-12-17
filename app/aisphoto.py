"""A photograph of a vessel, found by its IMO number on Wikidata and shown with its Wikimedia Commons credit.
Looked up when a vessel's page is opened, then remembered (a vessel with no photograph is checked again after `ais_photo_recheck_days`)."""
import json
import re
import urllib.parse
import urllib.request

from .db import get_db
from .settings import cfg, cfg_int

UA = {"User-Agent": "adsb-portal (vessel photographs)", "Accept": "application/json"}


def _get(url, timeout=6):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def _strip(s):
    return re.sub(r"<[^>]+>", "", s or "").strip()[:200]


def lookup(imo):
    """The photograph of a vessel from Wikidata and Commons as a dict, or None. Network errors raise."""
    q = 'SELECT ?img WHERE { ?s wdt:P458 "%d"; wdt:P18 ?img } LIMIT 1' % int(imo)
    d = _get(cfg("ais_photo_sparql_url") + "?format=json&query=" + urllib.parse.quote(q))
    rows = d.get("results", {}).get("bindings", [])
    if not rows:
        return None
    name = urllib.parse.unquote(rows[0]["img"]["value"].rsplit("/", 1)[-1])
    info = _get(cfg("ais_photo_api_url") + "?action=query&format=json&prop=imageinfo&iiprop=url|extmetadata&iiurlwidth=900&titles=" + urllib.parse.quote("File:" + name))
    page = next(iter(info.get("query", {}).get("pages", {}).values()), {})
    ii = (page.get("imageinfo") or [{}])[0]
    if not ii.get("thumburl"):
        return None
    m = ii.get("extmetadata") or {}
    val = lambda k: _strip((m.get(k) or {}).get("value"))
    return {"file": name, "url": ii.get("url", ""), "thumb": ii["thumburl"], "author": val("Artist"), "license": val("LicenseShortName"), "license_url": val("LicenseUrl"), "page": ii.get("descriptionurl", "")}


def photo(imo):
    """The remembered or freshly looked-up photograph of a vessel (None when it has no IMO number, none is known, the feature is off, or the lookup failed just now)."""
    if cfg("ais_photos_enabled") != "1" or not imo:
        return None
    d = get_db()
    r = d.execute("SELECT * FROM ais_photos WHERE imo=%s", (imo,)).fetchone()
    if r is not None:
        fresh = d.execute("SELECT %s > now() - make_interval(days => %s) AS ok", (r["checked"], cfg_int("ais_photo_recheck_days"))).fetchone()["ok"]
        if r["thumb"] or fresh:
            return dict(r) if r["thumb"] else None
    try:
        p = lookup(imo)
    except Exception:
        return dict(r) if r is not None and r["thumb"] else None
    d.execute("INSERT INTO ais_photos (imo, file, url, thumb, author, license, license_url, page, checked) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,now()) "
              "ON CONFLICT (imo) DO UPDATE SET file=EXCLUDED.file, url=EXCLUDED.url, thumb=EXCLUDED.thumb, author=EXCLUDED.author, license=EXCLUDED.license, license_url=EXCLUDED.license_url, page=EXCLUDED.page, checked=now()",
              (imo, *(((p or {}).get(k) or "") for k in ("file", "url", "thumb", "author", "license", "license_url", "page"))))
    d.commit()
    return p
