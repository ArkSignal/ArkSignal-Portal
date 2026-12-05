"""Runs inside the container (tests/stationauto_test.py): made-up stations and aircraft go through app/stationauto.py. Prints one JSON line with what happened.
`clean` removes everything it made."""
import json
import os
import sys

os.environ["DISABLE_BACKUP_SCHEDULER"] = "1"
os.environ["HUB_URL"] = ""
from app import create_app
from app import stationauto as sa
from app import stations as st
from app.db import get_db
from app.receivers import receiver_key

EST, MANUAL, HIDDEN, CLEARED = ("7e57a001-0000-4000-8000-000000000001", "7e57a002-0000-4000-8000-000000000002", "7e57a003-0000-4000-8000-000000000003", "7e57a004-0000-4000-8000-000000000004")
ALL = (EST, MANUAL, HIDDEN, CLEARED)
HOME = (25.50, -135.00)   # an empty piece of ocean: no real airport or aircraft is near
IDENTS = ("ZZQA", "ZZQB")


def clean(d):
    d.execute("DELETE FROM feeders WHERE uuid = ANY(%s)", (list(ALL),))
    d.execute("DELETE FROM airports WHERE ident = ANY(%s)", (list(IDENTS),))
    d.execute("DELETE FROM settings WHERE key IN ('station_estimate_min_sightings', 'station_estimate_min_minutes')")
    if sys.argv[1:] == ["clean"]:   # leave automatic filling off again, as run_all.py set it for the other suites
        for k in ("station_auto_location", "station_auto_name"):
            d.execute("INSERT INTO settings (key, value) VALUES (%s,'0') ON CONFLICT (key) DO UPDATE SET value='0'", (k,))
    d.commit()


def row(d, uuid):
    r = d.execute("SELECT lat, lon, loc_source, station_id, station_id_kind, name, name_auto, mlat_user, mlat_auto FROM feeders WHERE uuid=%s", (uuid,)).fetchone()
    return dict(r)


app = create_app()
with app.app_context():
    d = get_db()
    clean(d)
    if sys.argv[1:] == ["clean"]:
        print(json.dumps({"cleaned": True}))
        sys.exit(0)
    for ident, town, lat in (("ZZQA", "Testville", HOME[0] + 0.05), ("ZZQB", "Farburg", HOME[0] - 0.60)):
        d.execute("INSERT INTO airports (id, ident, type, name, municipality, country, region, lat, lon) VALUES (%s,%s,'small_airport',%s,%s,'ZZ','ZZ-ZZ',%s,%s)", (99000000 + len(town), ident, town + " Field", town, lat, HOME[1]))
    owner = d.execute("SELECT id FROM users WHERE username='plain1'").fetchone()
    for uuid, extra in ((EST, {}), (MANUAL, {"lat": HOME[0] - 0.59, "lon": HOME[1], "name": "My Own Name"}), (HIDDEN, {"privacy": "hidden"}), (CLEARED, {"station_id_kind": "none"})):
        cols = dict({"uuid": uuid, "owner_id": owner["id"] if owner else None}, **extra)
        d.execute(f"INSERT INTO feeders ({', '.join(cols)}) VALUES ({', '.join(['%s'] * len(cols))})", list(cols.values()))
    for k, v in (("station_estimate_min_sightings", "3"), ("station_estimate_min_minutes", "60"), ("station_auto_location", "1"), ("station_auto_name", "1")):
        d.execute("INSERT INTO settings (key, value) VALUES (%s,%s) ON CONFLICT (key) DO UPDATE SET value=EXCLUDED.value", (k, v))
    d.commit()
    air = {"aaa001": (HOME[0] + 0.02, HOME[1] + 0.02, 0), "aaa002": (HOME[0] + 1.5, HOME[1] + 2.0, 35000), "aaa003": (HOME[0] - 1.0, HOME[1] - 2.5, 38000), "aaa004": (HOME[0], HOME[1], None)}
    heard = {receiver_key(u): set(air) for u in ALL}
out = {}
with app.app_context():
    d = get_db()
    out["added"] = sa.observe(heard, air)
    sa.apply_locations()
    out["early"] = row(d, EST)                         # listened to for too short a time
    d.execute("UPDATE feeder_estimate SET first_at = now() - interval '2 hours' WHERE feeder_uuid = ANY(%s)", (list(ALL),))
    d.commit()
    sa.apply_locations()
    sa.apply_names()
if sys.argv[1:] == ["page"]:   # leave the estimated station in place for the test to look at its pages
    print(json.dumps(out))
    sys.exit(0)
with app.app_context():
    d = get_db()
    out["est"], out["manual"], out["hidden"], out["cleared"] = (row(d, u) for u in ALL)
    out["candidate"] = st.airport_candidate(HOME[0], HOME[1])[0]
    out["manual_estimated"] = d.execute("SELECT COUNT(*) AS n FROM feeder_estimate WHERE feeder_uuid=%s", (MANUAL,)).fetchone()["n"]
    old = d.execute("SELECT * FROM feeders WHERE uuid=%s", (EST,)).fetchone()
    blank = {"lat": None, "lon": None, "name": old["name"], "mlat_user": old["mlat_user"]}
    sa.owner_saved(old, blank)
    out["blank_save"] = blank
    typed = {"lat": HOME[0] - 0.61, "lon": HOME[1], "name": old["name"], "mlat_user": old["mlat_user"]}
    sa.owner_saved(old, typed)
    st.save_details(EST, typed)
    sa.name_station(EST, force=True)
with app.app_context():
    d = get_db()
    out["moved"] = row(d, EST)
    d.execute("UPDATE feeders SET name='Typed By Hand', name_auto=FALSE, mlat_user='typed.user', mlat_auto=FALSE, station_id='ZZKEEP', station_id_kind='callsign' WHERE uuid=%s", (EST,))
    d.commit()
    sa.name_station(EST, force=True)
    out["kept"] = row(d, EST)
    st.set_station_id(EST, "ZZKEEP-2", "custom")
    out["kept_new_id"] = row(d, EST)
    a, b = sa.position(*(sum(v) for v in zip(*[(__import__("math").cos(__import__("math").radians(lo)), __import__("math").sin(__import__("math").radians(lo)), 0.0) for lo in (179.8, -179.8)])))
    out["dateline"] = [a, b]
    d.execute("UPDATE feeders SET station_id=NULL, station_id_kind=NULL, name=NULL, mlat_user=NULL WHERE uuid=%s", (EST,))
    d.commit()
    sa.name_station(EST)
    out["again"] = row(d, EST)
print(json.dumps(out))
