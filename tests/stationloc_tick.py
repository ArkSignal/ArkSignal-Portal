"""Runs inside the container (tests/stationloc_test.py): one pass of app/stationloc.py. Prints one JSON line. `ports` loads a made-up port; `clean` removes it."""
import json
import os
import sys

os.environ["DISABLE_BACKUP_SCHEDULER"] = "1"
os.environ["HUB_URL"] = ""
from app import create_app
from app import ports, stationloc
from app.db import get_db

app = create_app()
with app.app_context():
    arg = sys.argv[1] if len(sys.argv) > 1 else "run"
    out = {}
    if arg == "ports":
        rows = [{"Function": "1-------", "Country": "ZZ", "Location": "THB", "Name": "Test Harbor", "NameWoDiacritics": "Test Harbor", "Subdivision": "", "Coordinates": "2530N 13500W"},
                {"Function": "--3-----", "Country": "ZZ", "Location": "NOP", "Name": "Not a Port", "NameWoDiacritics": "Not a Port", "Subdivision": "", "Coordinates": "2530N 13500W"},
                {"Function": "1-------", "Country": "ZZ", "Location": "NOC", "Name": "No Coordinates", "NameWoDiacritics": "No Coordinates", "Subdivision": "", "Coordinates": ""}]
        out["imported"] = ports.import_ports(rows)
    elif arg == "clean":
        get_db().execute("TRUNCATE ports RESTART IDENTITY")
        get_db().commit()
    else:
        stationloc.run()
    print(json.dumps(out))
