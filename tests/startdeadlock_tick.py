"""Runs inside the container (tests/startdeadlock_test.py): makes the portal's start-up collide with another database session the way a running web worker's insert can, then prints how the start went."""
import json
import os
import threading
import time

os.environ["DISABLE_BACKUP_SCHEDULER"] = "1"
os.environ["DISABLE_MESH_SYNC"] = "1"
import psycopg
from app import create_app

url = os.environ["DATABASE_URL"]
other = psycopg.connect(url)
other.execute("LOCK TABLE users IN ACCESS SHARE MODE")   # what an insert that points at a member holds
res = {"started": False, "error": "", "waited": False}


def boot():
    try:
        create_app()
        res["started"] = True
    except Exception as e:
        res["error"] = type(e).__name__


t = threading.Thread(target=boot)
t.start()
watch = psycopg.connect(url, autocommit=True)
for _ in range(300):
    if watch.execute("SELECT COUNT(*) FROM pg_locks WHERE relation = 'users'::regclass AND NOT granted").fetchone()[0]:
        res["waited"] = True
        break
    time.sleep(0.1)
try:
    other.execute("LOCK TABLE alert_events IN ROW EXCLUSIVE MODE")   # start-up already holds this one: a deadlock
    other.commit()
    res["other"] = "went through"
except psycopg.errors.DeadlockDetected:
    other.rollback()
    res["other"] = "was the one stopped"
t.join(90)
print(json.dumps(res))
