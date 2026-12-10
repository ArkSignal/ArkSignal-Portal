"""Satellite passes: when the satellites people listen to (the space station, weather satellites, amateur radio satellites) rise above the horizon of a chosen place, how high they get and which way to look.

Orbits come from CelesTrak's public element sets (two-line elements, derived from US Space Force tracking; see DATA_SOURCES_TERMS.md), kept in the database and refreshed by Data Updates. A satellite's position is
worked out with the `sgp4` library (the standard propagator those elements are made for) and turned into the direction and height above the horizon for the observer with plain WGS-84 geometry. Nothing is
drawn from the network when a page opens: only the stored elements are read."""
import csv
import io
import json
import math
import re
import urllib.request
from datetime import datetime, timedelta, timezone

from flask import Blueprint, abort, render_template, request

from .db import get_db
from .settings import cfg, cfg_int, user_home

bp = Blueprint("satpass", __name__)

WGS_A = 6378.137            # km
WGS_F = 1 / 298.257223563
E2 = WGS_F * (2 - WGS_F)
STEP = 20                   # seconds between positions while looking for passes

# how each satellite is worked: kind, uplink and downlink in MHz (None = receive only), mode, an access tone, whether a license is needed to transmit, what equipment it takes, and a note
# (a guide, not a promise: satellites and their radios change, see amsat.org/status)
FM_NEED = "A dual-band handheld or mobile radio (5 W is plenty) and, ideally, a handheld directional antenna (an Arrow or small Yagi). Retune the receiver during the pass for Doppler."
LIN_NEED = "An all-mode radio for 2 m and 70 cm (SSB and CW), a beam antenna for each band, and a steady hand tuning for Doppler. You hear your own signal in the downlink."
APRS_NEED = "A 2 m FM radio or handheld with a small directional antenna and an APRS-capable radio or TNC (1200 baud AX.25). Retune for Doppler during the pass."
GOES_NEED = "Receive only, and more than the low-orbit weather satellites: a 1.7 GHz dish (about 1 m, or a smaller one with a good feed), a 1.7 GHz LNA and filter, an SDR (an RTL-SDR works) and a decoder such as goestools or SatDump. It points at one fixed spot and never moves. No license is needed."
WX_NEED = "Receive only: an RTL-SDR dongle, a V-dipole or turnstile antenna pointed at the sky and decoding software. No license is needed."
# The space station has several radios, each on its own frequency and each switched on or off on its own (a guide from ARISS, the Amateur Radio on the International Space Station program: ariss.org/current-status-of-iss-stations.html).
# `amsat` is the name AMSAT's status page uses for it, so the operators' reports can be shown next to it.
ISS_RADIOS = [
    {"name": "Voice Repeater (Columbus, NA1SS)", "amsat": "ISS_[FM]", "up": 145.990, "down": 437.800, "mode": "FM crossband repeater", "tone": "67.0 Hz", "lic": True,
     "note": "The Kenwood D710GA radio in the Columbus module hears you on 2 m and repeats you on 70 cm. Crew sometimes use it for casual contacts; it is switched off during spacewalks and other station work."},
    {"name": "APRS Digipeater (VHF)", "amsat": "ISS_[VHF_Digi]", "up": 145.825, "down": 145.825, "mode": "FM, 1200 baud AX.25 packets", "tone": "", "lic": True,
     "note": "Packet radio: position reports and short messages repeated by the station (call sign ARISS). The same frequency is used both ways."},
    {"name": "APRS Digipeater (UHF, Zvezda, RS0ISS)", "amsat": "ISS_[UHF_Digi]", "up": 437.825, "down": 437.825, "mode": "FM, 1200 baud AX.25 packets", "tone": "", "lic": True,
     "note": "The Kenwood D710GA radio in the Zvezda module. ARISS says this radio is still being tested, so its settings can change."},
    {"name": "Crew Voice Contacts with Schools", "amsat": "ISS_[Crew]", "up": 144.490, "down": 145.800, "mode": "FM voice", "tone": "", "lic": True,
     "note": "Scheduled ARISS school contacts: anyone can listen on 145.800 MHz. The uplink is 144.490 MHz in the Americas and Asia-Pacific and 145.200 MHz in Europe and Africa."},
    {"name": "SSTV Picture Events (Zvezda)", "amsat": "ISS_[SSTV]", "up": None, "down": 145.800, "mode": "FM, slow-scan TV (usually PD120)", "tone": "", "lic": False,
     "note": "Pictures are sent on announced event days (a few times a year). Receive only: a radio and an SSTV decoder program."},
    {"name": "Ham TV (Columbus)", "amsat": "ISS_[DATV]", "up": None, "down": 2395.000, "mode": "Digital amateur TV, 2.4 GHz", "tone": "", "lic": False,
     "note": "Transmits a test signal now and then. Needs a 2.4 GHz dish with a DVB-S receiver."},
]
RADIO = {
    25544: {"kind": "Space station: APRS, voice, SSTV, Ham TV", "up": 145.825, "down": 145.825, "mode": "FM, 1200 baud APRS packets", "tone": "", "lic": True, "need": FM_NEED, "radios": ISS_RADIOS,
            "note": "International Space Station: it carries several amateur radios, each with its own frequency, and each is switched on or off on its own (ARISS turns them off for spacewalks and station work). The table lists them all; the reports of operators who tried them lately are from AMSAT."},
    25338: {"kind": "Weather pictures (APT)", "up": None, "down": 137.620, "mode": "APT, FM", "tone": "", "lic": False, "need": WX_NEED, "note": "NOAA 15: weather pictures near 137.620 MHz while it is still in service."},
    28654: {"kind": "Weather pictures (APT)", "up": None, "down": 137.9125, "mode": "APT, FM", "tone": "", "lic": False, "need": WX_NEED, "note": "NOAA 18: weather pictures near 137.9125 MHz while it is still in service."},
    33591: {"kind": "Weather pictures (APT)", "up": None, "down": 137.100, "mode": "APT, FM", "tone": "", "lic": False, "need": WX_NEED, "note": "NOAA 19: weather pictures near 137.100 MHz while it is still in service."},
    57166: {"kind": "Weather pictures (LRPT)", "up": None, "down": 137.900, "mode": "LRPT, digital QPSK", "tone": "", "lic": False, "need": WX_NEED, "note": "METEOR-M2 3: digital weather pictures around 137.9 MHz."},
    59051: {"kind": "Weather pictures (LRPT)", "up": None, "down": 137.100, "mode": "LRPT, digital QPSK", "tone": "", "lic": False, "need": WX_NEED, "note": "METEOR-M2 4: digital weather pictures around 137.1 MHz."},
    27607: {"kind": "FM voice repeater", "up": 145.850, "down": 436.795, "mode": "FM", "tone": "67.0 Hz", "lic": True, "need": FM_NEED, "note": "SO-50: FM voice repeater; the uplink needs a 67 Hz tone to switch it on."},
    43017: {"kind": "FM voice repeater", "up": 435.250, "down": 145.960, "mode": "FM", "tone": "67.0 Hz", "lic": True, "need": FM_NEED, "note": "AO-91 (Fox-1B): FM voice repeater; uplink 435.250 MHz, downlink 145.960 MHz."},
    43137: {"kind": "FM voice repeater", "up": 435.350, "down": 145.880, "mode": "FM", "tone": "67.0 Hz", "lic": True, "need": FM_NEED, "note": "AO-92 (Fox-1D): FM voice repeater; uplink 435.350 MHz, downlink 145.880 MHz."},
    44909: {"kind": "Linear transponder", "up": 435.640, "down": 145.935, "mode": "SSB and CW, inverting", "tone": "", "lic": True, "need": LIN_NEED, "note": "RS-44: linear transponder; the band is about 20 kHz wide around these frequencies, and tuning up on the downlink means tuning down on the uplink."},
    24278: {"kind": "Linear transponder", "up": 145.900, "down": 435.800, "mode": "SSB and CW, inverting", "tone": "", "lic": True, "need": LIN_NEED, "note": "FO-29: linear transponder, often switched to digital mode; check AMSAT's status page."},
    7530: {"kind": "Linear transponder", "up": 432.125, "down": 145.925, "mode": "SSB and CW (mode B), inverting", "tone": "", "lic": True, "need": LIN_NEED, "note": "AO-7: linear transponder; works only in sunlight, and mode B is on certain days."},
    61781: {"kind": "FM voice repeater", "up": 145.850, "down": 435.400, "mode": "FM", "tone": "67.0 Hz", "lic": True, "need": FM_NEED, "note": "AO-123 (ASRTU-1): FM voice repeater; the uplink needs a 67 Hz tone. It also sends pictures (SSDV) on 436.210 MHz."},
    40908: {"kind": "FM voice repeater", "up": 144.350, "down": 437.200, "mode": "FM", "tone": "", "lic": True, "need": FM_NEED, "note": "CAS-3H (LilacSat-2): FM voice repeater with no set schedule; when it is off, a telemetry beacon is on 437.200 MHz. The satellite also carries an APRS digipeater on 144.390 MHz."},
    43803: {"kind": "Linear transponder", "up": 435.100, "down": 145.865, "mode": "SSB and CW, inverting", "tone": "", "lic": True, "need": LIN_NEED, "note": "JO-97 (JY1SAT): linear transponder; the downlink band runs 145.855 to 145.875 MHz. It also sends telemetry on 145.840 MHz."},
    39444: {"kind": "Linear transponder", "up": 435.130, "down": 145.960, "mode": "SSB and CW, inverting", "tone": "", "lic": True, "need": LIN_NEED, "note": "AO-73 (FUNcube-1): linear transponder, usually on only while the satellite is in eclipse; the downlink band runs 145.950 to 145.970 MHz. The CW beacon is on 145.815 MHz."},
    59112: {"kind": "APRS digipeater", "up": 145.825, "down": 145.825, "mode": "FM, 1200 baud APRS packets", "tone": "", "lic": True, "need": APRS_NEED, "note": "SONATE-2: APRS digipeater on 145.825 MHz both ways. It also sends slow-scan TV pictures on 145.880 MHz and telemetry on 437.025 MHz."},
    26931: {"kind": "APRS digipeater", "up": 145.825, "down": 145.825, "mode": "FM, 1200 baud APRS packets", "tone": "", "lic": True, "need": APRS_NEED, "note": "NO-44 (PCSAT): APRS digipeater on 145.825 MHz both ways, with a backup downlink on 144.390 MHz."},
    # the GOES weather satellites hang over one spot on the equator, so they never rise or set: they have a fixed place in the sky (`geo`) instead of passes
    60133: {"kind": "Weather pictures (GOES-East, fixed in the sky)", "geo": True, "up": None, "down": 1694.100, "mode": "HRIT/EMWIN, BPSK", "tone": "", "lic": False, "need": GOES_NEED,
            "note": "GOES-19, the eastern weather satellite (75.2° W): full-disk pictures and weather text from HRIT/EMWIN on 1694.1 MHz. GRB, the full-rate feed, is on 1686.6 MHz."},
    51850: {"kind": "Weather pictures (GOES-West, fixed in the sky)", "geo": True, "up": None, "down": 1694.100, "mode": "HRIT/EMWIN, BPSK", "tone": "", "lic": False, "need": GOES_NEED,
            "note": "GOES-18, the western weather satellite (137.2° W): full-disk pictures and weather text from HRIT/EMWIN on 1694.1 MHz. It sits low over the western sky from Arkansas, so a clear view that way matters."},
}
for _n, _a in ((27607, ["SO-50_[FM]"]), (43017, ["AO-91_[FM]"]), (44909, ["RS-44_[V/u]"]), (24278, ["FO-29_[V/u]"]), (7530, ["AO-7_[U/v]", "AO-7_[V/a]"]),
               (61781, ["AO-123_[FM]"]), (40908, ["CAS-3H_[FM]"]), (43803, ["JO-97_[U/v]"]), (39444, ["AO-73_[U/v]"]), (59112, ["SONATE-2_[VHF_Digi]"]), (26931, ["NO-44_[VHF_Digi]"])):
    RADIO[_n]["amsat"] = _a

# ---- satellites added 2026-12 (frequencies from AMSAT's live satellite pages and the SatNOGS database). `title` is the name shown, where the catalog name does not carry the OSCAR number.
PACKET_NEED = "An FM radio with a data port for 9600 baud (or an SDR to receive), a TNC or sound-card modem and a directional antenna. Check the satellite's own pages for its packet format. Retune for Doppler during the pass."
SSTV_NEED = "Receive only: a 70 cm radio or SDR, a directional antenna and an SSTV or telemetry decoder. No license is needed."


def _fm(title, up, down, tone, amsat, note, mode="FM", need=FM_NEED):
    return {"title": title, "kind": "FM voice repeater", "up": up, "down": down, "mode": mode, "tone": tone, "lic": True, "need": need, "amsat": amsat, "note": note}


def _packet(title, freqs, speed, amsat, note):
    return {"title": title, "kind": "Packet digipeater", "fast": True, "up": freqs[0], "down": freqs[0], "mode": speed, "tone": "", "lic": True, "need": PACKET_NEED, "amsat": amsat, "note": note}


RADIO.update({
    101101: _fm("SO-131 (UNNE-1B)", 145.925, 436.888, "", ["SO-131_[V/u_FM]"], "SO-131 (UNNE-1B, HADES-E2): FM voice repeater, 2 m up and 70 cm down. On Wednesdays it repeats 1200 baud packets instead of voice."),
    101102: _fm("SO-132 (HADES-L)", 29.472, 436.665, "", ["SO-132_[A/u_FM]"], "SO-132 (HADES-L): the uplink is on 10 meters (29.472 MHz, USB or FM) and the FM downlink on 70 cm.",
                need="A 10 m transmitter (SSB or FM) with an antenna for it, and a 70 cm receiver with a directional antenna."),
    43678: _fm("PO-101 (DIWATA-2B)", 437.500, 145.900, "141.3 Hz", ["PO-101_[FM]"], "PO-101 (Diwata-2B): FM voice repeater, 70 cm up and 2 m down, switched on to a published schedule."),
    67291: _fm("RS95S (QMR-KWT-2)", 145.920, 436.950, "67.0 Hz", ["RS95S_[FM]"], "RS95S: FM voice repeater, 2 m up and 70 cm down. It also sends slow-scan TV pictures and telemetry on 436.950 MHz."),
    100470: _fm("JAMX01", 145.950, 435.500, "", ["JAMX01_[SSTV]"], "JAMX01: FM voice repeater, 2 m up and 70 cm down. It also has a digipeater and slow-scan TV pictures on 435.175 MHz."),
    68446: {"title": "SO-127 (HADES-SA)", "kind": "Digital voice, pictures and messages", "fast": True, "up": 145.875, "down": 436.875, "mode": "FSK data: Codec 2 voice, SSDV pictures, mailbox", "tone": "", "lic": True, "need": PACKET_NEED,
            "amsat": ["SO-127_[CODEC2]", "SO-127_[FSK]", "SO-127_[SSDV]"], "note": "SO-127 (HADES-SA, SpinnyONE): sends digital voice, pictures and telemetry, with 2 m up and 70 cm down. It needs its own decoder software."},
    101098: _packet("AO-129 (ERMINAZ-2U)", [435.900], "9600 baud GMSK packets (its own frame format)", ["AO-129_[U/u_Digi]"], "AO-129 (Erminaz-2U): digipeater on 70 cm with its own frame format; see amsat-dl.org/en/erminaz."),
    69912: _packet("CO-128 (MARMOTSAT)", [145.875], "FSK packets (AX.100)", ["CO-128_[TLM]"], "CO-128 (MarmotSat): digipeater and beacons on 145.875 MHz; it also transmits on 436.125 MHz and near 29.41 MHz."),
    69920: _packet("MARINA", [145.925], "9600 baud GFSK AX.25 packets", ["Marina_[VHF_Digi]", "Marina_[UHF_Digi]"], "Marina: digipeater on 145.925 MHz and on 436.680 MHz (OM9MAR)."),
    69935: _packet("KOSTKA", [436.870], "9600 baud GFSK AX.25 packets", ["KOSTKA_[UHF_Digi]"], "KOSTKA: digipeater on 436.870 MHz (OK0KST)."),
    60237: _packet("GRBBeta", [145.935], "9600 baud GFSK AX.25 packets", ["GRBBeta_[VHF_Digi]", "GRBBeta_[UHF_Digi]"], "GRBBeta: digipeater on 145.935 MHz and on 436.785 MHz (HA2GRB)."),
    67683: _packet("KNACKSAT-2", [145.825], "9600 baud FSK APRS packets", ["KNACKSAT-2_[VHF_Digi]"], "KNACKSAT-2: APRS digipeater on 145.825 MHz at 9600 baud, not the usual 1200."),
    66778: _packet("FORESAIL-1 PRIME", [437.125], "9600 baud GMSK packets (Skylink)", ["Foresail-1p_[UHF_Digi]"], "Foresail-1p: digipeater on 437.125 MHz using the Skylink protocol."),
    68796: _packet("ARICA-2", [436.830], "4800 baud GMSK AX.25 packets", ["ARICA-2_[UHF_Digi]"], "ARICA-2: message exchange and pictures on 436.830 MHz."),
    62394: _packet("CroCube", [436.775], "9600 baud GFSK AX.25 packets", ["CroCube_[UHF_Digi]"], "CroCube: digipeater on 436.775 MHz (9A0CC)."),
    62391: _packet("LASARsat", [436.925], "9600 baud GFSK AX.25 packets", ["LASARsat_[UHF_Digi]"], "LASARsat: digipeater on 436.925 MHz (OK0LSR)."),
    57172: {"title": "RS40S (UmKA-1)", "kind": "SSTV pictures and telemetry", "up": None, "down": 437.625, "mode": "FM slow-scan TV and telemetry", "tone": "", "lic": False, "need": SSTV_NEED, "amsat": ["RS40S_[SSTV]"], "note": "RS40S (UmKA-1): slow-scan TV pictures and telemetry on 437.625 MHz."},
    57189: {"title": "RS38S (VIZARD-meteo)", "kind": "SSTV pictures and telemetry", "up": None, "down": 437.825, "mode": "FM slow-scan TV and telemetry", "tone": "", "lic": False, "need": SSTV_NEED, "amsat": ["RS38S_[SSTV]"], "note": "RS38S (VIZARD-meteo): slow-scan TV pictures and telemetry on 437.825 MHz."},
})
INFO = {k: v["note"] for k, v in RADIO.items()}
# when a satellite can be used, where that depends on more than being above the horizon: `light` "sun" means its radio works only while the satellite is in sunlight
# (old batteries that no longer hold a charge), "shadow" means it is usually switched on only in the earth's shadow; `op` is a short note for the pass list.
for _n, _l, _o in ((26931, "sun", "Works only while in sunlight: its batteries no longer hold a charge."),
                   (7530, "sun", "Works only while in sunlight: its batteries failed in 1981, and mode B is on certain days only."),
                   (39444, "shadow", "The transponder is usually on only while the satellite is in the earth's shadow."),
                   (24278, None, "Often switched to digital mode: check AMSAT's status before a pass."),
                   (40908, None, "No set schedule: when the repeater is off, only the telemetry beacon is heard."),
                   (25544, None, "Each radio is switched on and off on its own; the voice repeater is off during spacewalks, and SSTV pictures come only on event days.")):
    if _n in RADIO:
        RADIO[_n]["op"] = _o
        if _l:
            RADIO[_n]["light"] = _l
# what each satellite can be used for, for the filters on the passes page: (key, label), worked out from the kind and the modes of its radios
TAGS = [("aprs", "APRS"), ("data", "Packet data"), ("fm", "FM voice"), ("linear", "Linear (SSB and CW)"), ("wx", "Weather pictures"), ("sstv", "SSTV pictures"), ("rx", "Receive only, no license")]


def tags(norad):
    r = RADIO.get(norad) or {}
    texts = [r.get("kind", ""), r.get("mode", "")] + [x["name"] + " " + x["mode"] for x in r.get("radios", [])]
    t = " ".join(texts).lower()
    out = []
    if r.get("fast"):   # faster or unusual packet formats: an ordinary 1200 baud APRS radio cannot use them
        out.append("data")
    elif "aprs" in t or "ax.25" in t or "digipeater" in t or "aprs digipeater" in r.get("note", "").lower():   # a second radio named only in the note (CAS-3H)
        out.append("aprs")
    if "fm voice" in t or "fm crossband" in t or ("voice repeater" in t):
        out.append("fm")
    if "ssb" in t or "linear" in t:
        out.append("linear")
    if "weather" in t:
        out.append("wx")
    if "sstv" in t or "slow-scan" in t:
        out.append("sstv")
    if r and not r.get("lic", True) or (r.get("radios") and any(not x.get("lic", True) for x in r["radios"])):
        out.append("rx")
    return out


def activity(norad, st):
    """('heard' | 'quiet' | 'unknown', label) from the newest AMSAT reports of the satellite's radios: heard when any radio's newest report is Heard or Crew active."""
    r = RADIO.get(norad) or {}
    names = [x["amsat"] for x in r.get("radios", [])] if r.get("radios") else r.get("amsat", [])
    got = [st[n] for n in names if n in st]
    if not got:
        return "unknown", "No recent reports"
    if any(g["level"] == "ok" for g in got):
        return "heard", "Heard recently"
    newest = max(got, key=lambda g: g["when"])
    return "quiet", newest["label"]


def _sun_dir(jd):
    """Unit vector toward the sun in the earth-centered inertial frame (the Astronomical Almanac's low-precision formula, about 0.01 degree: plenty for the earth's shadow)."""
    n = jd - 2451545.0
    L = math.radians((280.460 + 0.9856474 * n) % 360)
    g = math.radians((357.528 + 0.9856003 * n) % 360)
    lam = L + math.radians(1.915) * math.sin(g) + math.radians(0.020) * math.sin(2 * g)
    eps = math.radians(23.439 - 0.0000004 * n)
    return math.cos(lam), math.cos(eps) * math.sin(lam), math.sin(eps) * math.sin(lam)


def sunlit(sat, t):
    """True when the satellite is in sunlight at time t (UTC), False in the earth's shadow (a cylindrical shadow), None when the propagator gives up."""
    jd, fr = _jd(t)
    err, r, _v = sat.sgp4(jd, fr)
    if err != 0:
        return None
    sx, sy, sz = _sun_dir(jd + fr)
    d = r[0] * sx + r[1] * sy + r[2] * sz
    if d >= 0:
        return True
    px, py, pz = r[0] - d * sx, r[1] - d * sy, r[2] - d * sz
    return math.sqrt(px * px + py * py + pz * pz) > R_EARTH


def light_note(sat, p, need):
    """For a satellite that works only in sunlight (need 'sun') or only in shadow ('shadow'): (level, text) for this pass, or None."""
    if not need:
        return None
    pts, t = [], p["aos"]
    while t <= p["los"]:
        pts.append((t, sunlit(sat, t)))
        t += timedelta(seconds=30)
    pts.append((p["los"], sunlit(sat, p["los"])))
    pts = [(a, b) for a, b in pts if b is not None]
    if not pts:
        return None
    want = need == "sun"
    good = [a for a, b in pts if b == want]
    part = "first" if pts[0][1] == want else "last"
    pct = round(100 * len(good) / len(pts))
    if want:
        if len(good) == len(pts):
            return "ok", "In sunlight the whole pass: it should work."
        if not good:
            return "bad", "In the earth's shadow the whole pass: it will not work."
        return "warn", f"In sunlight for about {pct}% of this pass (the {part} part): it works only then."
    if len(good) == len(pts):
        return "ok", "In the earth's shadow the whole pass: the transponder is usually on."
    if not good:
        return "bad", "In sunlight the whole pass: the transponder is usually off."
    return "warn", f"In the earth's shadow for about {pct}% of this pass (the {part} part): the transponder is usually on only then."


STATUS_WORDS = {"Heard": ("Heard", "ok"), "Crew Active": ("Crew active", "ok"), "Telemetry Only": ("Telemetry only", "warn"), "Not Heard": ("Not heard", "bad")}


def radio_status():
    """{AMSAT name: {label, level, when, text}} from the reports operators send to AMSAT's status service (kept a few minutes; {} when switched off or the service does not answer).
    The label is the newest report (Heard, Not heard, Telemetry only, Crew active); the text counts the reports of the last few days."""
    if cfg("satstatus_enabled") != "1":
        return {}
    from .cache import cached
    hours = max(6, cfg_int("satstatus_hours"))

    def load():
        try:
            req = urllib.request.Request(cfg("satstatus_url").rstrip("/") + f"/summary.php?hours={hours}", headers={"User-Agent": cfg("lookup_user_agent"), "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=cfg_int("lookup_timeout_seconds") + 4) as r:
                rows = json.loads(r.read(2_000_000).decode("utf-8", "replace")).get("data", [])
        except Exception:
            return {}
        out = {}
        for x in rows:
            d = out.setdefault(x["name"], {"counts": {}, "when": "", "report": ""})
            d["counts"][x["report"]] = d["counts"].get(x["report"], 0) + int(x.get("report_count") or 0)
            if (x.get("latest_observation_time") or "") > d["when"]:
                d["when"], d["report"] = x["latest_observation_time"], x["report"]
        for d in out.values():
            d["label"], d["level"] = STATUS_WORDS.get(d["report"], (d["report"], "dim"))
            span = f"{hours // 24} day{'s' if hours // 24 != 1 else ''}" if hours % 24 == 0 and hours >= 24 else f"{hours} hours"
            d["text"] = f"{sum(d['counts'].values())} report{'s' if sum(d['counts'].values()) != 1 else ''} in {span}: " + ", ".join(f"{n} {STATUS_WORDS.get(k, (k.lower(), ''))[0].lower()}" for k, n in sorted(d["counts"].items(), key=lambda kv: -kv[1]) if n)
        return out
    return cached(("satstatus", hours), load, max(1, cfg_int("satstatus_cache_minutes")) * 60) or {}


def status_line(r, st):
    """One short text for a satellite's card on the map: the radios' newest reports ('Heard 12 minutes ago'), or ''."""
    names = [x["amsat"] for x in r.get("radios", [])] if r.get("radios") else r.get("amsat", [])
    now = datetime.now(timezone.utc)
    bits = []
    for n in names:
        s = st.get(n)
        if not s:
            continue
        try:
            mins = max(0, int((now - datetime.fromisoformat(s["when"].replace("Z", "+00:00"))).total_seconds() // 60))
        except ValueError:
            continue
        ago = f"{mins} min ago" if mins < 90 else f"{mins // 60} hours ago" if mins < 2880 else f"{mins // 1440} days ago"
        label = next((x["name"] for x in r.get("radios", []) if x["amsat"] == n), n)
        bits.append(f"{label}: {s['label'].lower()} {ago}")
    return "; ".join(bits)
COMPASS = ["N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE", "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW"]


def compass(deg):
    return COMPASS[int((deg % 360) / 22.5 + 0.5) % 16]


# ------------------------------------------------------------------ the geometry

def observer(lat, lon, alt_m=0.0):
    """An observer's ECEF position (km) and the matrices' ingredients."""
    la, lo = math.radians(lat), math.radians(lon)
    n = WGS_A / math.sqrt(1 - E2 * math.sin(la) ** 2)
    h = alt_m / 1000.0
    x = (n + h) * math.cos(la) * math.cos(lo)
    y = (n + h) * math.cos(la) * math.sin(lo)
    z = (n * (1 - E2) + h) * math.sin(la)
    return {"lat": la, "lon": lo, "ecef": (x, y, z)}


def gmst(jd_ut1):
    """Greenwich mean sidereal time in radians (the IAU 1982 formula, from a Julian date)."""
    t = (jd_ut1 - 2451545.0) / 36525.0
    sec = 67310.54841 + (876600 * 3600 + 8640184.812866) * t + 0.093104 * t * t - 6.2e-6 * t ** 3
    return math.radians((sec % 86400.0) / 240.0) % (2 * math.pi)


def _jd(t):
    from sgp4.api import jday
    return jday(t.year, t.month, t.day, t.hour, t.minute, t.second + t.microsecond / 1e6)


def look(sat, obs, t):
    """(azimuth degrees, elevation degrees, range km, sub-satellite latitude, longitude, height km) of a satellite for an observer at time t (UTC); None when the propagator gives up."""
    jd, fr = _jd(t)
    err, r, _v = sat.sgp4(jd, fr)
    if err != 0:
        return None
    th = gmst(jd + fr)
    c, s = math.cos(th), math.sin(th)
    x, y, z = c * r[0] + s * r[1], -s * r[0] + c * r[1], r[2]   # TEME to ECEF (the small polar motion is ignored)
    ox, oy, oz = obs["ecef"]
    dx, dy, dz = x - ox, y - oy, z - oz
    la, lo = obs["lat"], obs["lon"]
    east = -math.sin(lo) * dx + math.cos(lo) * dy
    north = -math.sin(la) * math.cos(lo) * dx - math.sin(la) * math.sin(lo) * dy + math.cos(la) * dz
    up = math.cos(la) * math.cos(lo) * dx + math.cos(la) * math.sin(lo) * dy + math.sin(la) * dz
    rng = math.sqrt(dx * dx + dy * dy + dz * dz)
    el = math.degrees(math.asin(max(-1.0, min(1.0, up / rng))))
    az = math.degrees(math.atan2(east, north)) % 360
    p = math.sqrt(x * x + y * y)
    glat = math.atan2(z, p * (1 - E2))
    for _ in range(4):   # geodetic latitude of the point under the satellite
        n = WGS_A / math.sqrt(1 - E2 * math.sin(glat) ** 2)
        glat = math.atan2(z + E2 * n * math.sin(glat), p)
    n = WGS_A / math.sqrt(1 - E2 * math.sin(glat) ** 2)
    height = p / math.cos(glat) - n if abs(math.cos(glat)) > 1e-6 else abs(z) / math.sin(glat) - n * (1 - E2)
    return az, el, rng, math.degrees(glat), (math.degrees(math.atan2(y, x)) + 180) % 360 - 180, height


def satrec(line1, line2):
    from sgp4.api import Satrec
    return Satrec.twoline2rv(line1, line2)


def _refine(sat, obs, t_lo, t_hi, rising):
    """The time between t_lo and t_hi when the elevation crosses zero (bisection to about a second)."""
    for _ in range(7):
        mid = t_lo + (t_hi - t_lo) / 2
        st = look(sat, obs, mid)
        up = st is not None and st[1] > 0
        if up == rising:
            t_hi = mid
        else:
            t_lo = mid
    return t_hi if rising else t_lo


def passes(sat, obs, start, hours, min_elev):
    """The passes of one satellite over the next `hours`: [{aos, los, max_el, tca, az_aos, az_los, az_max, track}] with the track as [(seconds from rise, azimuth, elevation)]. A pass counts when it climbs to min_elev."""
    out, end = [], start + timedelta(hours=hours)
    t = start
    prev = look(sat, obs, t)
    cur = None
    while t < end or (cur is not None and t < end + timedelta(hours=1)):   # a pass that has risen inside the window is followed until it sets
        nt = t + timedelta(seconds=STEP)
        st = look(sat, obs, nt)
        if prev is not None and st is not None:
            if cur is None and t < end and prev[1] <= 0 < st[1]:
                aos = _refine(sat, obs, t, nt, True)
                a = look(sat, obs, aos)
                cur = {"aos": aos, "az_aos": a[0] if a else st[0], "max_el": st[1], "tca": nt, "az_max": st[0], "pts": [(aos, a[0] if a else st[0], 0.0)]}
            if cur is not None:
                cur["pts"].append((nt, st[0], st[1]))
                if st[1] > cur["max_el"]:
                    cur["max_el"], cur["tca"], cur["az_max"] = st[1], nt, st[0]
                if st[1] <= 0:
                    los = _refine(sat, obs, t, nt, False)
                    b = look(sat, obs, los)
                    cur["los"], cur["az_los"] = los, b[0] if b else st[0]
                    if cur["max_el"] >= min_elev:
                        out.append(_finish(cur))
                    cur = None
        elif cur is not None and st is None:
            cur = None
        prev, t = st, nt
    if cur is not None and cur["max_el"] >= min_elev:   # still up an hour past the window (a high orbit)
        cur["los"], cur["az_los"] = t, cur["pts"][-1][1]
        out.append(_finish(cur))
    return out


def doppler(sat, obs, t, mhz):
    """The shift of a downlink on mhz as heard at time t, in kHz (positive while the satellite comes toward you), from how fast the range is changing."""
    a, b = look(sat, obs, t - timedelta(seconds=5)), look(sat, obs, t + timedelta(seconds=5))
    if a is None or b is None:
        return None
    return -mhz * 1000.0 * ((b[2] - a[2]) / 10.0) / 299792.458


def _range_rate(sat, obs, t):
    """How fast the distance to the satellite is changing at time t, in km/s (positive while it moves away); None when the propagator gives up."""
    a, b = look(sat, obs, t - timedelta(seconds=5)), look(sat, obs, t + timedelta(seconds=5))
    if a is None or b is None:
        return None
    return (b[2] - a[2]) / 10.0


TUNE_POINTS = 8   # tuning steps through a pass (the rise and the set included: one more row than this)


def tuning(sat, obs, p, radios):
    """What to dial in through one pass for each radio: [{name, rows: [(seconds from rise, elevation, downlink MHz, uplink MHz or None)]}]. The downlink is the nominal frequency moved by the shift you hear; the uplink is moved the opposite way, so
    that the satellite receives you on its own frequency. Times are spread evenly from rise to set."""
    dur = (p["los"] - p["aos"]).total_seconds()
    if dur <= 0:
        return []
    steps = []
    for i in range(TUNE_POINTS + 1):
        t = p["aos"] + timedelta(seconds=dur * i / TUNE_POINTS)
        rr, st = _range_rate(sat, obs, t), look(sat, obs, t)
        if rr is None or st is None:
            return []
        steps.append((round(dur * i / TUNE_POINTS), max(0.0, st[1]), rr))
    out = []
    for r in radios:
        if not r.get("down") and not r.get("up"):
            continue
        rows = []
        for sec, el, rr in steps:
            dn = r["down"] * (1 - rr / 299792.458) if r.get("down") else None
            up = r["up"] * (1 + rr / 299792.458) if r.get("up") else None
            rows.append((sec, el, dn, up))
        out.append({"name": r.get("name", ""), "rows": rows})
    return out


def _finish(c):
    pts = c.pop("pts")
    t0 = c["aos"]
    step = max(1, len(pts) // 24)   # about two dozen points are enough for the sky chart
    c["track"] = [(round((p[0] - t0).total_seconds()), round(p[1], 1), round(p[2], 1)) for p in pts[::step]]
    c["duration"] = round((c["los"] - c["aos"]).total_seconds())
    return c


def polar_svg(track, size=150):
    """A sky chart (zenith in the middle, horizon at the rim, north up) of one pass as an inline SVG string."""
    r = size / 2 - 14
    cx = cy = size / 2

    def xy(az, el):
        rad = (90 - max(0, el)) / 90 * r
        a = math.radians(az)
        return cx + rad * math.sin(a), cy - rad * math.cos(a)
    pts = [xy(az, el) for _t, az, el in track]
    if not pts:
        return ""
    d = "M" + " L".join(f"{x:.1f},{y:.1f}" for x, y in pts)
    ring = "".join(f'<circle cx="{cx}" cy="{cy}" r="{r * k / 3:.1f}" fill="none" stroke="var(--line)" stroke-width="1"/>' for k in (1, 2, 3))
    lab = "".join(f'<text x="{cx + (r + 8) * math.sin(math.radians(a)):.1f}" y="{cy - (r + 8) * math.cos(math.radians(a)) + 3:.1f}" text-anchor="middle" font-size="9" fill="var(--dim)">{n}</text>' for n, a in (("N", 0), ("E", 90), ("S", 180), ("W", 270)))
    return (f'<svg viewBox="0 0 {size} {size}" width="{size}" height="{size}" role="img" aria-label="Where the satellite crosses the sky: from {compass(track[0][1])} to {compass(track[-1][1])}">{ring}{lab}'
            f'<path d="{d}" fill="none" stroke="var(--acc)" stroke-width="2"/><circle cx="{pts[0][0]:.1f}" cy="{pts[0][1]:.1f}" r="3.5" fill="var(--acc2)"/><circle cx="{pts[-1][0]:.1f}" cy="{pts[-1][1]:.1f}" r="3.5" fill="var(--dim)"/></svg>')


# ------------------------------------------------------------------ the element sets

def tracked():
    return [int(x) for x in re.split(r"[,\s]+", cfg("satpass_tracked").strip()) if x.isdigit()]


def _keep(d, norad, name, l1, l2, epoch, group):
    name = (RADIO.get(norad) or {}).get("title") or name
    d.execute("INSERT INTO sat_tle (norad, name, line1, line2, epoch, fetched, group_name) VALUES (%s,%s,%s,%s,%s,now(),%s) ON CONFLICT (norad) DO UPDATE SET name=EXCLUDED.name, line1=EXCLUDED.line1, "
              "line2=EXCLUDED.line2, epoch=EXCLUDED.epoch, fetched=now(), group_name=EXCLUDED.group_name", (norad, name, l1, l2, epoch, group))


def _by_number(base, norad):
    """(name, line 1, line 2, epoch) of one satellite from CelesTrak's JSON form, or None. The two lines are written by sgp4, which spells large numbers the Alpha-5 way."""
    from sgp4 import exporter, omm
    from sgp4.api import Satrec
    req = urllib.request.Request(f"{base}?CATNR={norad}&FORMAT=json", headers={"User-Agent": cfg("lookup_user_agent")})
    with urllib.request.urlopen(req, timeout=20) as r:
        rows = json.loads(r.read(100_000).decode("utf-8", "replace"))
    fields = next((x for x in rows if int(x.get("NORAD_CAT_ID", 0)) == norad), None)
    if not fields:
        return None
    sat = Satrec()
    omm.initialize(sat, fields)
    l1, l2 = exporter.export_tle(sat)
    epoch = datetime.fromisoformat(fields["EPOCH"]).replace(tzinfo=timezone.utc)
    return str(fields.get("OBJECT_NAME") or norad)[:60], l1, l2, epoch


def refresh():
    """Read the element sets of the chosen groups from CelesTrak and keep those of the tracked satellites. Returns the number kept."""
    want = set(tracked())
    base = cfg("satpass_source_url").rstrip("/")
    d = get_db()
    kept, found = 0, set()
    for g in [x.strip() for x in cfg("satpass_groups").split(",") if x.strip()]:
        req = urllib.request.Request(f"{base}?GROUP={g}&FORMAT=tle", headers={"User-Agent": cfg("lookup_user_agent")})
        with urllib.request.urlopen(req, timeout=30) as r:
            lines = [ln.rstrip() for ln in r.read().decode("utf-8", "replace").splitlines() if ln.strip()]
        for i in range(0, len(lines) - 2, 3):
            name, l1, l2 = lines[i].strip(), lines[i + 1], lines[i + 2]
            if not (l1.startswith("1 ") and l2.startswith("2 ")):
                continue
            try:
                norad = int(l1[2:7])
                yy, day = int(l1[18:20]), float(l1[20:32])
            except ValueError:
                continue
            if norad not in want:
                continue
            epoch = datetime(2000 + yy if yy < 57 else 1900 + yy, 1, 1, tzinfo=timezone.utc) + timedelta(days=day - 1)
            _keep(d, norad, name, l1, l2, epoch, g)
            found.add(norad)
            kept += 1
    # A satellite that is in none of the groups is asked for by itself. Catalog numbers above 99999 are only published this way (JSON), because the two-line format has no room for them.
    for norad in sorted(want - found):
        try:
            one = _by_number(base, norad)
        except Exception:
            one = None      # no longer in the catalog, or CelesTrak did not answer: what is stored stays
        if one:
            _keep(d, norad, *one, "single")
            kept += 1
    d.execute("DELETE FROM sat_tle WHERE NOT (norad = ANY(%s))", (sorted(want) or [0],))
    d.commit()
    try:
        refresh_catalog(base)
    except Exception:
        pass    # the catalog is an extra: the tracked satellites above are already kept
    return kept


def refresh_catalog(base=None):
    """Read the catalog groups (Settings > Satellites) into sat_catalog: every satellite there is findable on the page. One request per group. Returns the number of satellites kept."""
    base = base or cfg("satpass_source_url").rstrip("/")
    d = get_db()
    seen = {}
    max_age = max(0, cfg_int("satpass_catalog_max_age_days"))
    satcat = base.rsplit("/NORAD/", 1)[0] + "/satcat/records.php"
    for g in [x.strip() for x in cfg("satpass_catalog_groups").split(",") if x.strip()]:
        dead = set()
        try:    # CelesTrak's catalog says which satellites are finished: "-" is non-operational, "D" decayed, "?" unknown
            rq = urllib.request.Request(f"{satcat}?GROUP={g}&FORMAT=csv", headers={"User-Agent": cfg("lookup_user_agent")})
            with urllib.request.urlopen(rq, timeout=60) as r:
                for row in csv.DictReader(io.StringIO(r.read(5_000_000).decode("utf-8", "replace"))):
                    if (row.get("OPS_STATUS_CODE") or "") in ("-", "D", "?") and (row.get("NORAD_CAT_ID") or "").isdigit():
                        dead.add(int(row["NORAD_CAT_ID"]))
        except Exception:
            dead = set()     # without the catalog the age limit below still drops the silent ones
        req = urllib.request.Request(f"{base}?GROUP={g}&FORMAT=tle", headers={"User-Agent": cfg("lookup_user_agent")})
        with urllib.request.urlopen(req, timeout=60) as r:
            lines = [ln.rstrip() for ln in r.read(30_000_000).decode("utf-8", "replace").splitlines() if ln.strip()]
        for i in range(0, len(lines) - 2, 3):
            name, l1, l2 = lines[i].strip(), lines[i + 1], lines[i + 2]
            if not (l1.startswith("1 ") and l2.startswith("2 ")):
                continue
            try:
                norad = int(l1[2:7])
                yy, day = int(l1[18:20]), float(l1[20:32])
            except ValueError:
                continue
            epoch = datetime(2000 + yy if yy < 57 else 1900 + yy, 1, 1, tzinfo=timezone.utc) + timedelta(days=day - 1)
            if norad in dead or (max_age and (datetime.now(timezone.utc) - epoch).days > max_age):
                continue
            seen[norad] = (norad, name[:60], l1, l2, epoch, g)
    if not seen:
        return 0
    with d.cursor() as cur:
        cur.executemany("INSERT INTO sat_catalog (norad, name, line1, line2, epoch, fetched, group_name) VALUES (%s,%s,%s,%s,%s,now(),%s) ON CONFLICT (norad) DO UPDATE SET name=EXCLUDED.name, "
                        "line1=EXCLUDED.line1, line2=EXCLUDED.line2, epoch=EXCLUDED.epoch, fetched=now(), group_name=EXCLUDED.group_name", [v[:5] + (v[5],) for v in seen.values()])
    d.execute("DELETE FROM sat_catalog WHERE fetched < now() - interval '1 hour'")   # whatever this read did not list any more (finished or decayed) goes
    d.commit()
    return len(seen)


def catalog_find(text, limit=30):
    """Catalog satellites whose name or NORAD number contains the text (never the tracked ones: they are on the page already)."""
    t = " ".join((text or "").split())[:60]
    if len(t) < 2:
        return []
    d = get_db()
    return d.execute("SELECT norad, name, group_name FROM sat_catalog WHERE (name ILIKE %s OR norad::text = %s) AND NOT (norad = ANY(%s)) ORDER BY name LIMIT %s", ("%" + t.replace("%", "").replace("_", "") + "%", t, tracked() or [0], limit)).fetchall()


def catalog_rows(ids):
    ids = [i for i in ids if i not in tracked()]
    if not ids:
        return []
    return get_db().execute("SELECT * FROM sat_catalog WHERE norad = ANY(%s) ORDER BY name", (ids,)).fetchall()


def catalog_count():
    try:
        return get_db().execute("SELECT count(*) AS n FROM sat_catalog").fetchone()["n"]
    except Exception:
        return 0


def elements():
    return get_db().execute("SELECT * FROM sat_tle ORDER BY name").fetchall()


# ------------------------------------------------------------------ the map layer

R_EARTH = 6371.0


def _dest(lat, lon, bearing, ang):
    """The point `ang` radians away from (lat, lon) degrees along `bearing` radians (a sphere is exact enough for a drawn circle). Longitude is not wrapped, so a circle across the date line stays one piece."""
    la, lo = math.radians(lat), math.radians(lon)
    la2 = math.asin(math.sin(la) * math.cos(ang) + math.cos(la) * math.sin(ang) * math.cos(bearing))
    lo2 = lo + math.atan2(math.sin(bearing) * math.sin(ang) * math.cos(la), math.cos(ang) - math.sin(la) * math.sin(la2))
    return math.degrees(la2), math.degrees(lo2)


def _kind(norad):
    r = RADIO.get(norad) or {}
    if r.get("up") is None and r.get("down"):
        return "wx"
    return "iss" if norad == 25544 else "ham"


def _next_pass(e, obs, now):
    from .cache import cached

    def load():
        try:
            ps = passes(satrec(e["line1"], e["line2"]), obs, now, max(48, cfg_int("satpass_hours")), cfg_int("satpass_min_elev"))
        except Exception:
            return None
        return {"aos": ps[0]["aos"].isoformat(), "max_el": ps[0]["max_el"], "az": compass(ps[0]["az_aos"])} if ps else None
    return cached(("satmap_pass", e["norad"]), load, 600)


AHEAD = [(45, "45 minutes"), (95, "1 orbit"), (190, "2 orbits"), (380, "4 orbits")]   # the path lengths a visitor of the Satellite Map can choose


def map_geojson(ahead=None, extra=()):
    """The Satellites map layer: each tracked satellite's place right now with a card of what it is and how to work it, the path it takes over the next minutes and (when on) the part of the earth it can see."""
    from .cache import cached
    minutes = cfg_int("satmap_track_minutes")
    if minutes > 0 and ahead in dict(AHEAD):   # only the offered lengths, so an address cannot ask for endless work; a site with paths switched off stays without
        minutes = ahead
    data = cached(("satmap", minutes), lambda: _build_map(minutes), max(5, cfg_int("satmap_cache_seconds")))
    ids = tuple(sorted(set(int(x) for x in extra if str(x).isdigit()))[:25])
    if ids:    # satellites added from the full catalog: worked out on their own (a few at most) and kept as long as the others
        more = cached(("satmap_x", minutes, ids), lambda: _build_map(minutes, catalog_rows(list(ids))), max(5, cfg_int("satmap_cache_seconds")))
        data = {"type": "FeatureCollection", "features": data["features"] + more["features"]}
    return data


def _build_map(minutes, els=None):
    feats = []
    now = datetime.now(timezone.utc).replace(microsecond=0)
    obs = observer(float(cfg("map_lat")), float(cfg("map_lon")))
    foot = cfg("satmap_footprints") == "1"
    status = radio_status()
    for e in (elements() if els is None else els):
        try:
            sat = satrec(e["line1"], e["line2"])
        except Exception:
            continue
        st = look(sat, obs, now)
        if st is None:
            continue
        az, el, rng, la, lo, h = st
        kind = _kind(e["norad"])
        r = RADIO.get(e["norad"]) or {}
        speed = math.sqrt(398600.4418 / (WGS_A + h))
        rows = [["Height", f"{h:,.0f} km ({h * 0.621371:,.0f} miles) above the earth"], ["Speed", f"{speed:.1f} km/s ({speed * 2236.94:,.0f} mph)"], ["Over", f"{abs(la):.1f}\u00b0 {'N' if la >= 0 else 'S'}, {abs(lo):.1f}\u00b0 {'E' if lo >= 0 else 'W'}"],
                ["From the map's center", f"{el:.0f}\u00b0 above the horizon, to the {compass(az)}" if el > 0 else "below the horizon"]]
        np_ = None if r.get("geo") else _next_pass(e, obs, now)
        if np_:
            rows.append(["Next pass there", np_["aos"], "t"])
            rows.append(["It climbs to", f"{np_['max_el']:.0f}\u00b0, rising in the {np_['az']}"])
        if r:
            rows.append(["Type", r["kind"]])
            if r.get("radios"):   # the station has several radios, each on its own frequency, with the newest report of operators who tried it
                for x in r["radios"]:
                    s = status.get(x["amsat"])
                    rows.append([x["name"], (f"up {x['up']:.3f}" + (f" ({x['tone']} tone)" if x.get("tone") else "") + ", " if x.get("up") else "") + f"down {x['down']:.3f} MHz, {x['mode']}" + (f". {s['label']}, last report {s['when'][:16].replace('T', ' ')} UTC" if s else "")])
            else:
                if r.get("up"):
                    rows.append(["Uplink", f"{r['up']:.3f} MHz" + (f" with a {r['tone']} tone" if r.get("tone") else "")])
                rows.append(["Downlink", f"{r['down']:.3f} MHz, {r['mode']}"])
                sl = status_line(r, status)
                if sl:
                    rows.append(["Operators report", sl])
            rows.append(["To transmit", "A license is needed" if r["lic"] else "Receive only: no license needed"])
            rows.append(["What you need", r["need"]])
        feats.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [round(lo, 3), round(la, 3)]}, "properties": {
            "norad": e["norad"], "KIND": kind, "size": 8, "event": e["name"], "headline": f"{h:,.0f} km up, over {abs(la):.0f}\u00b0{'N' if la >= 0 else 'S'} {abs(lo):.0f}\u00b0{'E' if lo >= 0 else 'W'}",
            "rows": rows, "link": f"/radio/satellites?sat={e['norad']}", "linkText": "Pass Times"}})
        if minutes > 0:
            line, last = [], lo
            for k in range(0, minutes + 1):
                p = look(sat, obs, now + timedelta(minutes=k))
                if p is None:
                    continue
                x = p[4]
                while x - last > 180:
                    x -= 360
                while x - last < -180:
                    x += 360
                last = x
                line.append([round(x, 3), round(p[3], 3)])
            if len(line) > 1:
                feats.append({"type": "Feature", "geometry": {"type": "LineString", "coordinates": line}, "properties": {"norad": e["norad"], "KIND": kind, "passive": True, "weight": 2, "lineOpacity": .75, "dash": "6 6"}})
        if foot:
            ang = math.acos(R_EARTH / (R_EARTH + h))
            ring = [[round(q[1], 3), round(q[0], 3)] for q in (_dest(la, lo, math.radians(b * 7.5), ang) for b in range(0, 49))]
            feats.append({"type": "Feature", "geometry": {"type": "Polygon", "coordinates": [ring]}, "properties": {"norad": e["norad"], "KIND": kind, "passive": True, "weight": 1, "fillOpacity": .05, "lineOpacity": .5}})
    return {"type": "FeatureCollection", "features": feats}


@bp.route("/api/satellites.geojson")
def api_map():
    from flask import Response
    import json as _json
    if cfg("satpass_enabled") != "1" or cfg("satmap_enabled") != "1":
        return Response('{"type":"FeatureCollection","features":[]}', mimetype="application/geo+json")
    want = {x for x in (request.args.get("sat") or "").replace(" ", "").split(",") if x.isdigit()} | set(request.args.getlist("sat"))   # ?sat=25544,7530 shows only those satellites
    data = map_geojson(request.args.get("ahead", type=int), extra=want)
    if want:
        data = {"type": "FeatureCollection", "features": [f for f in data["features"] if str(f["properties"].get("norad")) in want]}
    resp = Response(_json.dumps(data, separators=(",", ":")), mimetype="application/geo+json")
    resp.headers["Cache-Control"] = "public, max-age=15"
    return resp


# ------------------------------------------------------------------ the page

def _place():
    """(lat, lon, label, choices) from the form: a typed place, or latitude and longitude, or the site's own map center."""
    from . import wxplace
    q = " ".join(request.args.get("q", "").split())[:120]
    try:
        la, lo = float(request.args.get("lat", "")), float(request.args.get("lon", ""))
        if -90 <= la <= 90 and -180 <= lo <= 180:
            return la, lo, q or f"{la:.3f}, {lo:.3f}", []
    except ValueError:
        pass
    if q:
        choices = wxplace.resolve(q)
        if choices:
            return choices[0]["lat"], choices[0]["lon"], choices[0]["label"], choices[1:4]
    h = user_home()   # a member's own feeder or claimed station; a browser's saved position is added by the page script
    if h:
        return h[0], h[1], "your home (your feeder or station)", []
    return float(cfg("map_lat")), float(cfg("map_lon")), "the middle of this site's map", []


@bp.route("/radio/satellites/map")
def sat_map():
    """The satellites on a map: the ones ticked on the Satellite Passes page and nothing else (every satellite when none were chosen)."""
    if cfg("satpass_enabled") != "1":
        abort(404)
    from . import maplayers
    want = {x.strip() for v in request.args.getlist("sat") for x in v.split(",") if x.strip().isdigit()}
    els = list(elements()) + catalog_rows([int(x) for x in sorted(want)][:25])   # a satellite added from the full catalog is drawn too
    known = {str(e["norad"]) for e in els}
    chosen = sorted(want & known) if want else sorted(known)
    # the place and choices of the passes page: the passes of the chosen satellites over that place in the look-ahead, as drawn paths with their times
    lat, lon, label, _others = _place()
    try:
        hours = max(1, min(cfg_int("satpass_max_hours"), int(request.args.get("hours", cfg_int("satpass_hours")))))
        min_el = max(0, min(80, int(request.args.get("min", cfg_int("satpass_min_elev")))))
    except ValueError:
        hours, min_el = cfg_int("satpass_hours"), cfg_int("satpass_min_elev")
    now = datetime.now(timezone.utc).replace(microsecond=0)
    obs = observer(lat, lon)
    plist = []
    for e in els:
        if str(e["norad"]) not in chosen:
            continue
        try:
            sat = satrec(e["line1"], e["line2"])
            ps = passes(sat, obs, now, hours, min_el)
        except Exception:
            continue
        for p in ps:
            path, last, t = [], None, p["aos"]
            while t <= p["los"] and len(path) < 80:
                st = look(sat, obs, t)
                if st is not None:
                    x = st[4]
                    if last is not None:
                        while x - last > 180:
                            x -= 360
                        while x - last < -180:
                            x += 360
                    last = x
                    path.append([round(st[3], 3), round(x, 3)])
                t += timedelta(seconds=30)
            if len(path) > 1:
                plist.append({"norad": str(e["norad"]), "name": e["name"], "aos": p["aos"].isoformat(), "tca": p["tca"].isoformat(), "los": p["los"].isoformat(), "max_el": round(p["max_el"]), "az_aos": compass(p["az_aos"]), "az_los": compass(p["az_los"]), "path": path})
    plist.sort(key=lambda x: x["aos"])
    return render_template("satellites_map.html", ahead_list=AHEAD, ahead=cfg_int("satmap_track_minutes"), layers=[c for c in maplayers.for_map() if c["is_base"]], chosen=chosen, total=len(known), place={"lat": lat, "lon": lon, "label": label}, hours=hours, min_el=min_el, pass_list=plist[:120], label_scale=cfg("live_label_scale"), label_bg=cfg("live_label_bg"),
                           map_lat=cfg("map_lat"), map_lon=cfg("map_lon"), map_zoom=cfg("map_zoom"), wx_refresh=cfg_int("weather_refresh_minutes"), refresh=max(5, cfg_int("satmap_cache_seconds")),
                           names={str(e["norad"]): e["name"] for e in els})


@bp.route("/radio/satellites")
def page():
    if cfg("satpass_enabled") != "1":
        abort(404)
    lat, lon, label, others = _place()
    try:
        hours = max(1, min(cfg_int("satpass_max_hours"), int(request.args.get("hours", cfg_int("satpass_hours")))))
        min_el = max(0, min(80, int(request.args.get("min", cfg_int("satpass_min_elev")))))
    except ValueError:
        hours, min_el = cfg_int("satpass_hours"), cfg_int("satpass_min_elev")
    els = list(elements())
    extra_ids = []
    for v in request.args.getlist("extra") + request.args.getlist("addextra"):
        if v.strip().isdigit() and int(v) not in extra_ids and len(extra_ids) < 25:
            extra_ids.append(int(v))
    extras = catalog_rows(extra_ids)   # satellites from the full catalog that were added for a look
    found = catalog_find(request.args.get("find", ""))
    chosen = request.args.getlist("sat")
    picked = set(chosen) if (chosen or request.args.get("sel")) else {str(e["norad"]) for e in els}   # sel=1 comes from the form: nothing ticked means no satellites, not all of them
    picked |= {str(e["norad"]) for e in extras if str(e["norad"]) in set(chosen) or str(e["norad"]) in request.args.getlist("addextra") or not request.args.get("sel")}
    els += extras
    narrowed = len(picked) < len(els)   # some satellites are left out: list how to work the ones that are in
    groups = {}
    for e in els:
        k = (RADIO.get(e["norad"]) or {}).get("kind", "")
        g = "Added From The Full Catalog" if e["norad"] in {x["norad"] for x in extras} else "Space Station" if k.startswith("Space station") else "Weather Satellites" if k.startswith("Weather") else "Amateur Radio Satellites" if k else "Other Satellites"
        groups.setdefault(g, []).append(e)
    order = [g for g in ("Space Station", "Weather Satellites", "Amateur Radio Satellites", "Other Satellites", "Added From The Full Catalog") if g in groups]
    now = datetime.now(timezone.utc).replace(microsecond=0)
    obs = observer(lat, lon)
    rows, up_now, fixed = [], [], []
    for e in els:
        if str(e["norad"]) not in picked:
            continue
        try:
            sat = satrec(e["line1"], e["line2"])
        except Exception:
            continue
        st = look(sat, obs, now)
        if (RADIO.get(e["norad"]) or {}).get("geo"):   # a fixed satellite: one place in the sky, no passes
            if st is not None:
                fixed.append({"name": e["name"], "norad": e["norad"], "el": st[1], "az": st[0], "range": st[2], "lon": st[4], "down": RADIO[e["norad"]]["down"], "mode": RADIO[e["norad"]]["mode"]})
            continue
        if st is not None and st[1] > 0:
            up_now.append({"name": e["name"], "norad": e["norad"], "el": st[1], "az": st[0], "range": st[2]})
        for p in passes(sat, obs, now, hours, min_el):
            r = RADIO.get(e["norad"]) or {}
            dn = r.get("down")
            more = sorted({x["down"] for x in r.get("radios", []) if x["down"] and x["down"] != dn})
            rows.append(dict(p, name=e["name"], norad=e["norad"], op=r.get("op", ""), light=light_note(sat, p, r.get("light")), svg=polar_svg(p["track"]), age=(now - e["epoch"]).days, down=dn, mode=r.get("mode", ""), more=more, tune=tuning(sat, obs, p, r.get("radios") or [dict(name="", up=r.get("up"), down=dn)]),
                             dop_aos=doppler(sat, obs, p["aos"], dn) if dn else None, dop_los=doppler(sat, obs, p["los"], dn) if dn else None))
    rows.sort(key=lambda r: r["aos"])
    st_all = radio_status()
    meta = {str(e["norad"]): {"tags": tags(e["norad"]), "act": activity(e["norad"], st_all)} for e in els}
    tag_list = [t for t in TAGS if any(t[0] in m["tags"] for m in meta.values())]
    return render_template("satellites.html", meta=meta, tag_list=tag_list, rows=rows, up_now=up_now, fixed=fixed, els=els, picked=picked, lat=lat, lon=lon, label=label, others=others, hours=hours, min_el=min_el, now=now, info=INFO, radio=RADIO, compass=compass,
                           max_hours=cfg_int("satpass_max_hours"), groups=[(g, groups[g]) for g in order], narrowed=narrowed, status=st_all, status_on=cfg("satstatus_enabled") == "1", status_hours=max(6, cfg_int("satstatus_hours")),
                           extra_ids=[e["norad"] for e in extras], found=found, find_text=" ".join(request.args.get("find", "").split())[:60], catalog_total=catalog_count())


# ------------------------------------------------------------------ the same data as JSON, for the API (api_radio.py): the passes page, the satellite list and the map's positions

GROUP_NAMES = (("Space Station", "Space station"), ("Weather Satellites", "Weather"), ("Amateur Radio Satellites", ""), ("Other Satellites", ""))


def _group_of(norad):
    k = (RADIO.get(norad) or {}).get("kind", "")
    return "Space Station" if k.startswith("Space station") else "Weather Satellites" if k.startswith("Weather") else "Amateur Radio Satellites" if k else "Other Satellites"


def _radio_json(r, st):
    """One satellite's radios as the passes page lists them (frequencies in MHz), each with the newest operator report from AMSAT where there is one."""
    radios = r.get("radios") or ([{"name": "", "up": r.get("up"), "down": r.get("down"), "mode": r.get("mode", ""), "tone": r.get("tone"), "lic": r.get("lic")}] if (r.get("up") or r.get("down")) else [])
    out = []
    for x in radios:
        s = st.get(x.get("amsat")) if x.get("amsat") else None
        out.append({"name": x.get("name", ""), "uplink_mhz": x.get("up"), "downlink_mhz": x.get("down"), "mode": x.get("mode", ""), "tone_hz": x.get("tone"), "license_needed": x.get("lic", r.get("lic")),
                    "amsat_name": x.get("amsat"), "report": ({"label": s["label"], "level": s["level"], "when": s["when"], "text": s.get("text", "")} if s else None)})
    return out


def api_catalog():
    """Every tracked satellite with what it is, how to work it, what it is used for, how recently operators heard it and how old its orbit data is."""
    st = radio_status()
    now = datetime.now(timezone.utc)
    sats = []
    for e in elements():
        r = RADIO.get(e["norad"]) or {}
        state, label = activity(e["norad"], st)
        sats.append({"norad": e["norad"], "name": e["name"], "group": _group_of(e["norad"]), "kind": r.get("kind", ""), "map_kind": _kind(e["norad"]), "fixed_in_sky": bool(r.get("geo")), "tags": tags(e["norad"]),
                     "activity": {"state": state, "label": label}, "notes": INFO.get(e["norad"], ""), "operating_note": r.get("op", ""), "works_when": {"sun": "sunlight only", "shadow": "earth's shadow only"}.get(r.get("light"), "any time"),
                     "what_you_need": r.get("need", ""), "license_needed": r.get("lic"), "radios": _radio_json(r, st),
                     "orbit_data": {"epoch": e["epoch"].isoformat() if e["epoch"] else None, "age_days": (now - e["epoch"]).days if e["epoch"] else None, "fetched": e["fetched"].isoformat() if e.get("fetched") else None, "source_group": e.get("group_name")},
                     "pass_page": f"/radio/satellites?sat={e['norad']}"})
    return {"satellites": sats, "groups": [g for g, _k in GROUP_NAMES if any(s["group"] == g for s in sats)], "tag_labels": dict(TAGS), "status_checked": cfg("satstatus_enabled") == "1",
            "status_credit": "Operator reports: AMSAT status service (amsat.org)", "orbit_credit": "Orbit data: CelesTrak"}


def _iso(t):
    return t.isoformat() if t else None


def api_passes():
    """The Satellite Passes page as data: the passes over a place (typed place, ?lat= and ?lon=, or the site's map center) in the look-ahead, with the sky track, the light note, what to dial in and the Doppler shift; the satellites above the horizon now;
    and the fixed satellites with where they stand in the sky. ?sat= (repeat or comma) narrows to some satellites."""
    lat, lon, label, others = _place()
    try:
        hours = max(1, min(cfg_int("satpass_max_hours"), int(request.args.get("hours", cfg_int("satpass_hours")))))
        min_el = max(0, min(80, int(request.args.get("min", cfg_int("satpass_min_elev")))))
    except ValueError:
        hours, min_el = cfg_int("satpass_hours"), cfg_int("satpass_min_elev")
    els = elements()
    want = {x for v in request.args.getlist("sat") for x in v.replace(" ", "").split(",") if x.isdigit()}
    picked = want if want else {str(e["norad"]) for e in els}
    now = datetime.now(timezone.utc).replace(microsecond=0)
    obs = observer(lat, lon)
    st_all = radio_status()
    rows, up_now, fixed = [], [], []
    for e in els:
        if str(e["norad"]) not in picked:
            continue
        try:
            sat = satrec(e["line1"], e["line2"])
        except Exception:
            continue
        r = RADIO.get(e["norad"]) or {}
        look_now = look(sat, obs, now)
        if r.get("geo"):
            if look_now is not None:
                fixed.append({"norad": e["norad"], "name": e["name"], "azimuth": round(look_now[0], 1), "compass": compass(look_now[0]), "elevation": round(look_now[1], 1), "range_km": round(look_now[2]), "longitude": round(look_now[4], 2),
                              "downlink_mhz": r.get("down"), "mode": r.get("mode", "")})
            continue
        if look_now is not None and look_now[1] > 0:
            up_now.append({"norad": e["norad"], "name": e["name"], "azimuth": round(look_now[0], 1), "compass": compass(look_now[0]), "elevation": round(look_now[1], 1), "range_km": round(look_now[2])})
        dn = r.get("down")
        radios = r.get("radios") or [dict(name="", up=r.get("up"), down=dn)]
        for p in passes(sat, obs, now, hours, min_el):
            ln = light_note(sat, p, r.get("light"))
            rows.append({"norad": e["norad"], "name": e["name"], "group": _group_of(e["norad"]), "rise": _iso(p["aos"]), "peak": _iso(p["tca"]), "set": _iso(p["los"]), "duration_seconds": p["duration"],
                         "max_elevation": round(p["max_el"], 1), "rise_azimuth": round(p["az_aos"], 1), "rise_compass": compass(p["az_aos"]), "peak_azimuth": round(p["az_max"], 1), "set_azimuth": round(p["az_los"], 1), "set_compass": compass(p["az_los"]),
                         "sky_track": [{"seconds": s, "azimuth": a, "elevation": el} for s, a, el in p["track"]],
                         "downlink_mhz": dn, "mode": r.get("mode", ""), "other_downlinks_mhz": sorted({x["down"] for x in r.get("radios", []) if x["down"] and x["down"] != dn}),
                         "doppler_at_rise_khz": round(doppler(sat, obs, p["aos"], dn), 2) if dn else None, "doppler_at_set_khz": round(doppler(sat, obs, p["los"], dn), 2) if dn else None,
                         "tuning": [{"radio": t["name"], "steps": [{"seconds": s, "elevation": round(el, 1), "downlink_mhz": round(d, 5) if d else None, "uplink_mhz": round(u, 5) if u else None} for s, el, d, u in t["rows"]]}
                                    for t in tuning(sat, obs, p, radios)],
                         "light": ({"level": ln[0], "text": ln[1]} if ln else None), "operating_note": r.get("op", ""), "orbit_data_age_days": (now - e["epoch"]).days})
    rows.sort(key=lambda x: x["rise"])
    meta = {str(e["norad"]): {"tags": tags(e["norad"]), "activity": dict(zip(("state", "label"), activity(e["norad"], st_all)))} for e in els if str(e["norad"]) in picked}
    return {"place": {"lat": lat, "lon": lon, "label": label, "other_matches": [{"label": o["label"], "lat": o["lat"], "lon": o["lon"]} for o in others]}, "generated": _iso(now), "hours": hours, "min_elevation": min_el,
            "passes": rows, "above_horizon_now": up_now, "fixed_in_sky": fixed, "satellites": meta, "credit": "Orbit data: CelesTrak. Operator reports: AMSAT."}
