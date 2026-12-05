"""Runs inside the container (tests/placefilter_test.py): loads the boundaries if they are not there and matches some known positions. Prints one JSON line."""
import json
import os
import sys
import time

os.environ["DISABLE_BACKUP_SCHEDULER"] = "1"
os.environ["HUB_URL"] = ""
from app import create_app
from app import dataupdates, geo
from app.settings import get_setting

STATION = "pubzzgeo-0000-4000-8000-000000000001"   # a made-up public station in Little Rock, so the metrics have one to place; `clean` removes it
app = create_app()
if sys.argv[1:] == ["clean"]:
    with app.app_context():
        from app.db import get_db
        get_db().execute("DELETE FROM feeders WHERE uuid=%s", (STATION,))
        get_db().commit()
    print(json.dumps({"cleaned": True}))
    sys.exit(0)
t = time.time()
with app.app_context():
    have = geo.loaded()
if not have:
    ok, msg = dataupdates.run_job(app, "boundaries")
    if not ok:
        raise SystemExit(msg)
with app.app_context():
    from app.db import get_db
    d = get_db()
    result = {"areas": d.execute("SELECT COUNT(*) AS n FROM (SELECT DISTINCT country, region FROM geo_shapes) x").fetchone()["n"],
              "countries": d.execute("SELECT COUNT(DISTINCT country) AS n FROM geo_shapes").fetchone()["n"]}
    points = [(34.7465, -92.2896), (35.1495, -90.0490), (33.4500, -94.0500), (19.4326, -99.1332), (-33.8688, 151.2093), (25.5, -135.0), None, (43.6532, -79.3832)]
    tags = geo.tag(points)
    d.execute("DELETE FROM feeders WHERE uuid=%s", (STATION,))
    d.execute("INSERT INTO feeders (uuid, owner_id, station_id, station_id_kind, name, lat, lon, privacy, first_seen, last_seen, claimed_at) "
              "SELECT %s, id, 'ZZGEO-1', 'custom', 'ZZGEO-1', 34.75, -92.29, 'general', now(), now(), now() FROM users WHERE username='plain1'", (STATION,))
    d.commit()
print(json.dumps({"result": result, "tags": tags, "seconds": round(time.time() - t)}))
