"""In-container checks of guard.py (Feeder Protection): strikes, the pause and the ban, release, the rate limit, jumps, and what the hub heard from ADS-B stations.
docker cp this file to /tmp and run: docker exec -w /app -e PYTHONPATH=/app adsb-portal python /tmp/guard_unit.py"""
import os
os.environ["DISABLE_BACKUP_SCHEDULER"] = "1"; os.environ["HUB_URL"] = ""
import time, uuid
from app import create_app
from app import guard
from app.receivers import receiver_key
from app.settings import set_setting

app = create_app()
ok_all = True
def check(n, c, x=""):
    global ok_all; print(("PASS " if c else "FAIL ") + n, "" if c else x); ok_all &= bool(c)

with app.test_request_context("/"):
    from app.db import get_db
    d = get_db()
    keys = ("guard_strikes_to_pause", "guard_pauses_to_ban", "guard_strike_gap_seconds", "guard_requests_per_minute", "guard_items_per_minute")
    d.execute("DELETE FROM guard_stations")
    for k, v in zip(keys, ("3", "2", "0", "3", "1000")):
        set_setting(k, v)
    got = [guard.strike("ais", 7, "test") for _ in range(3)]
    check("the third strike pauses the station", got == ["strike", "strike", "paused"] and guard.blocked("ais", 7) == "paused", got)
    check("a paused station is refused", guard.gate("ais", 7)[1] == 429)
    d.execute("UPDATE guard_stations SET paused_until=now() - interval '1 second' WHERE station='7'"); d.commit()
    check("when the pause runs out it may send again", guard.blocked("ais", 7) == "" and guard.gate("ais", 7) is None)
    got = [guard.strike("ais", 7, "test") for _ in range(3)]
    check("the second pause is a ban", got[-1] == "banned" and guard.gate("ais", 7)[1] == 403, got)
    guard.set_state("ais", 7, "release")
    check("release lets it send again", guard.blocked("ais", 7) == "")
    d.execute("DELETE FROM guard_stations"); d.commit()
    check("the uploads-per-minute limit", [guard.gate("drones", 1) is None for _ in range(4)] == [True, True, True, False])
    check("the messages-per-minute limit", guard.gate("drones", 2, 5000)[1] == 429)
    check("a little bad data in a big upload is no strike", guard.check_batch("ais", 9, 100, 6, "x") == "")
    check("mostly bad data is", guard.check_batch("ais", 9, 10, 8, "x") == "strike")
    check("a jump no ship can make", guard.jumped(34.0, -92.0, 1000.0, 36.0, -92.0, 1060.0, 220) and not guard.jumped(34.0, -92.0, 1000.0, 34.001, -92.0, 1001.0, 220) and not guard.jumped(34.0, -92.0, 1000.0, 36.0, -92.0, 1000.0 + 7200, 220))

    # ADS-B: one station hears only believable aircraft, one hears aircraft on three continents, one claimed station is where it says
    good, bad = str(uuid.uuid4()), str(uuid.uuid4())
    for u in (good, bad):
        d.execute("INSERT INTO feeders (uuid, online) VALUES (%s, TRUE)", (u,))
    d.commit()
    where = {f"a{i:05x}": (34.5 + i * 0.05, -92.5) for i in range(15)}
    far = {f"b{i:05x}": ((-60 + i * 8), (-170 + i * 23)) for i in range(15)}
    where.update(far)
    heard = {receiver_key(good): {k for k in where if k.startswith("a")}, receiver_key(bad): set(far)}
    for _ in range(3):
        guard.check_adsb(heard, where)
    row = d.execute("SELECT banned FROM feeders WHERE uuid=%s", (bad,)).fetchone()
    check("the station with impossible positions is paused and leaves the public pages", guard.blocked("adsb", bad) == "paused" and row["banned"], guard.listing())
    check("the believable station is left alone", guard.blocked("adsb", good) == "" and not d.execute("SELECT banned FROM feeders WHERE uuid=%s", (good,)).fetchone()["banned"])
    guard.set_state("adsb", bad, "release")
    check("release puts it back", not d.execute("SELECT banned FROM feeders WHERE uuid=%s", (bad,)).fetchone()["banned"])
    d.execute("INSERT INTO feeder_samples (feeder_uuid, ts, msg_per_s) VALUES (%s, now(), 9000)", (good,)); d.commit()
    guard.check_adsb({}, {})
    check("an unclaimed station sending far too many messages is struck", d.execute("SELECT strikes FROM guard_stations WHERE kind='adsb' AND station=%s", (good,)).fetchone()["strikes"] == 1)
    d.execute("UPDATE feeders SET banned=TRUE WHERE uuid=%s", (good,)); d.commit()
    guard.set_state("adsb", good, "pause"); guard.set_state("adsb", good, "release")
    check("a ban made on the Feeders page is not undone by a release here", d.execute("SELECT banned FROM feeders WHERE uuid=%s", (good,)).fetchone()["banned"])
    d.execute("DELETE FROM feeders WHERE uuid IN (%s,%s)", (good, bad)); d.execute("DELETE FROM guard_stations")
    d.execute("DELETE FROM settings WHERE key = ANY(%s)", (list(keys),)); d.commit()
print("ALL PASS" if ok_all else "SOME FAILED")
