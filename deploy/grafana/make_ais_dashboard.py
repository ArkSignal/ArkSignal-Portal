"""Builds ais-dashboard.json, the AIS Feeder Statistics dashboard: the portal's own AIS metrics (Prometheus, job adsb-portal) by receiver. Run: python make_ais_dashboard.py"""
import json
PROM = {"type": "prometheus", "uid": "ultrafeeder-prom"}


def target(expr, legend=None, instant=False):
    t = {"expr": expr, "refId": "A", "datasource": PROM}
    if legend:
        t["legendFormat"] = legend
    if instant:
        t["instant"] = True
    return t


def stat(i, title, expr, x, w=6):
    return {"id": i, "type": "stat", "title": title, "datasource": PROM, "gridPos": {"x": x, "y": 0, "w": w, "h": 4}, "targets": [target(expr, instant=True)],
            "fieldConfig": {"defaults": {"unit": "none", "decimals": 0}, "overrides": []}, "options": {"colorMode": "value", "graphMode": "area", "reduceOptions": {"calcs": ["lastNotNull"]}}}


def series(i, title, expr, x, y, w, h, unit="none", legend="{{station}}"):
    return {"id": i, "type": "timeseries", "title": title, "datasource": PROM, "gridPos": {"x": x, "y": y, "w": w, "h": h}, "targets": [target(expr, legend)],
            "fieldConfig": {"defaults": {"unit": unit, "custom": {"lineWidth": 2, "fillOpacity": 10}}, "overrides": []},
            "options": {"legend": {"displayMode": "table", "placement": "bottom", "calcs": ["mean", "lastNotNull"]}}}


def bars(i, title, expr, x, y, w, h, unit="none"):
    return {"id": i, "type": "bargauge", "title": title, "datasource": PROM, "gridPos": {"x": x, "y": y, "w": w, "h": h}, "targets": [{**target(expr, "{{station}}", instant=True)}],
            "fieldConfig": {"defaults": {"unit": unit, "min": 0}, "overrides": []}, "options": {"orientation": "horizontal", "displayMode": "gradient", "reduceOptions": {"calcs": ["lastNotNull"]}}}


station = {"name": "station", "label": "Station", "type": "query", "datasource": PROM, "query": {"query": "label_values(adsb_portal_ais_station_online, station)", "refId": "stations"},
           "definition": "label_values(adsb_portal_ais_station_online, station)", "refresh": 2, "sort": 1, "multi": True, "includeAll": True, "current": {"selected": True, "text": "All", "value": "$__all"}, "hide": 0}
S = '{station=~"$station"}'
panels = [
    stat(1, "Feeders Online", "adsb_portal_ais_stations_online", 0), stat(2, "Feeders Set Up", "adsb_portal_ais_stations_total", 6),
    stat(3, "Vessels Heard Lately", "adsb_portal_ais_vessels_now", 12), stat(4, "Vessels in 24 Hours", "adsb_portal_ais_vessels_24h", 18),
    series(5, "Feeders Online", "adsb_portal_ais_stations_online", 0, 4, 12, 8, legend="online"),
    series(6, "Vessels Heard Lately", "adsb_portal_ais_vessels_now", 12, 4, 12, 8, legend="vessels"),
    series(7, "Messages per Second by Station", f"rate(adsb_portal_ais_station_messages_total{S}[5m])", 0, 12, 12, 8),
    series(8, "Vessels Heard Lately by Station", f"adsb_portal_ais_station_vessels_now{S}", 12, 12, 12, 8),
    series(9, "Station Uptime, Last 24 Hours (%)", f"adsb_portal_ais_station_uptime_percent_24h{S}", 0, 20, 24, 7, unit="percent"),
    bars(10, "Messages by Station, Last 24 Hours", f"sort_desc(adsb_portal_ais_station_messages_24h{S})", 0, 27, 12, 8),
    bars(11, "Vessels by Station, Last 24 Hours", f"sort_desc(adsb_portal_ais_station_vessels_24h{S})", 12, 27, 12, 8),
]
dash = {"uid": "ais", "title": "AIS Feeder Statistics", "tags": ["ais", "portal"], "timezone": "browser", "schemaVersion": 39, "version": 1, "refresh": "1m", "time": {"from": "now-24h", "to": "now"},
        "editable": True, "annotations": {"list": []}, "description": "AIS receiver statistics from the portal. Receiver names only, as the members chose to show them; no locations or upload addresses. Pick a station at the top to look at one.",
        "templating": {"list": [station]}, "panels": panels}
json.dump(dash, open("ais-dashboard.json", "w", encoding="utf-8", newline="\n"), indent=1)
print("written")
