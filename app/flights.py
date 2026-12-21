"""Assemblage du journal de bord (VATSIM + SimBrief + trajectoires) et statistiques."""
import json
import math
import re
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone

from . import airports, db
from .vatsim import aircraft_type

EARTH_NM = 3440.065
CONTINENTS = {"AF", "AS", "EU", "NA", "OC", "SA"}


# ---------------------------------------------------------------- géographie
def gc_distance(lat1, lon1, lat2, lon2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_NM * math.asin(min(1, math.sqrt(a)))


def gc_path(lat1, lon1, lat2, lon2, n=48):
    p1, l1, p2, l2 = map(math.radians, (lat1, lon1, lat2, lon2))
    d = 2 * math.asin(min(1, math.sqrt(math.sin((p2 - p1) / 2) ** 2
                                     + math.cos(p1) * math.cos(p2) * math.sin((l2 - l1) / 2) ** 2)))
    if d < 1e-9:
        return [[lat1, lon1], [lat2, lon2]]
    pts = []
    for i in range(n + 1):
        f = i / n
        a, b = math.sin((1 - f) * d) / math.sin(d), math.sin(f * d) / math.sin(d)
        x = a * math.cos(p1) * math.cos(l1) + b * math.cos(p2) * math.cos(l2)
        y = a * math.cos(p1) * math.sin(l1) + b * math.cos(p2) * math.sin(l2)
        z = a * math.sin(p1) + b * math.sin(p2)
        pts.append([math.degrees(math.atan2(z, math.hypot(x, y))), math.degrees(math.atan2(y, x))])
    return pts


def unwrap(pts):
    """Rend les longitudes continues pour que Leaflet trace bien les vols qui franchissent l'antiméridien."""
    out, prev = [], None
    for p in pts:
        lat, lon = p[0], p[1]
        if prev is not None:
            while lon - prev > 180:
                lon -= 360
            while lon - prev < -180:
                lon += 360
        out.append([round(lat, 4), round(lon, 4)] + list(p[2:]))
        prev = lon
    return out


def thin(pts, maxn):
    if len(pts) <= maxn:
        return pts
    step = len(pts) / maxn
    out = [pts[int(i * step)] for i in range(maxn)]
    out.append(pts[-1])
    return out


# ---------------------------------------------------------------- assemblage
def _airport_info(icao, fallback):
    a = airports.get(icao)
    if a:
        return a
    return fallback.get(icao)


_TRACK_NM = {}


def _track_nm(f):
    """Distance réellement parcourue d'après la trace enregistrée (simulateur ou suivi VATSIM)."""
    if f.get("sim_session"):
        key, sql, arg = ("s", f["sim_session"]), "SELECT lat, lon FROM sim_points WHERE session_id=? ORDER BY ts", f["sim_session"]
    elif f.get("live_logon") and f.get("has_track"):
        key, sql, arg = ("l", f["live_logon"]), "SELECT lat, lon FROM track_points WHERE logon=? ORDER BY ts", f["live_logon"]
    else:
        return None
    stamp = (key, f.get("end"))
    if stamp in _TRACK_NM:
        return _TRACK_NM[stamp]
    pts = db.query(sql, (arg,))
    tot = 0.0
    for a, b in zip(pts, pts[1:]):
        d = gc_distance(a["lat"], a["lon"], b["lat"], b["lon"])
        if d < 60:                      # saut de position (chargement, téléportation) : ignoré
            tot += d
    _TRACK_NM[stamp] = tot if tot >= 0.5 else None
    return _TRACK_NM[stamp]


def _airline_from_callsign(cs):
    m = re.match(r"^([A-Z]{3})\d", cs or "")
    return m.group(1) if m else None


def _base(fid, kind):
    return {
        "id": fid, "kind": kind, "date": None, "end": None,
        "dep": None, "arr": None, "callsign": None, "aircraft": None, "aircraft_name": None,
        "airline": None, "flight_number": None, "registration": None,
        "duration_s": None, "planned_ete_s": None, "distance_nm": None, "planned_distance_nm": None,
        "route": None, "cruise_alt": None, "block_fuel": None, "trip_fuel": None, "fuel_units": None,
        "pax": None, "ofp_id": None, "session_id": None, "live_logon": None, "sim_session": None, "has_track": False,
        "status": "flown", "hidden": False, "notes": None,
    }


def _finish_sim(sm):
    """Vol du simulateur terminé sans atterrissage détecté (simulateur quitté au sol, coupure…) :
    si le dernier point connu est au sol près d'un aérodrome, c'est l'arrivée."""
    last = db.query("SELECT * FROM sim_points WHERE session_id=? ORDER BY ts DESC LIMIT 1", (sm["id"],))
    if not last:
        return sm
    p = last[0]
    low = p["on_ground"] or (p["alt"] is not None and p["gs"] is not None and p["gs"] < 40)
    if not low or p["ts"] <= (sm["takeoff_ts"] or 0) + 60:
        return sm
    a = airports.nearest(p["lat"], p["lon"])
    if not a:
        return sm
    sm = dict(sm)
    sm.update(landing_ts=p["ts"], landing_lat=p["lat"], landing_lon=p["lon"], arr=a["code"])
    db.execute("UPDATE sim_sessions SET landing_ts=?, landing_lat=?, landing_lon=?, arr=? WHERE id=? AND landing_ts IS NULL",
               (p["ts"], p["lat"], p["lon"], a["code"], sm["id"]))
    return sm


def build(include_hidden=False):
    settings = db.get_settings()
    min_s = int(float(settings.get("min_session_min") or 5)) * 60
    sessions = db.query("SELECT * FROM sessions ORDER BY start")
    lives = db.query("SELECT * FROM live_sessions ORDER BY logon")
    ofps = db.query("SELECT * FROM ofps ORDER BY generated_at")
    overrides = {r["flight_id"]: r for r in db.query("SELECT * FROM overrides")}
    tracked = {r["logon"] for r in db.query("SELECT DISTINCT logon FROM track_points")}
    sims = db.query("SELECT * FROM sim_sessions WHERE takeoff_ts IS NOT NULL ORDER BY start")
    gen = db.query("SELECT * FROM generated_fpl ORDER BY ts")
    from .fpl import real_codes
    for row in sessions + lives:
        # ZZZZ = terrain sans code OACI : vrai code dans les remarques, sinon inconnu (complété plus bas)
        row["dep"], row["arr"] = real_codes(row["dep"], row["arr"], row.get("remarks"))
    now = int(time.time())

    fallback = {}
    for o in ofps:
        for k in ("origin", "dest"):
            icao, lat, lon = o[k], o[f"{k}_lat"], o[f"{k}_lon"]
            if icao and lat is not None and icao not in fallback:
                fallback[icao] = {"name": o[f"{k}_name"], "lat": lat, "lon": lon,
                                  "country": None, "continent": None, "city": None}

    flights, used_live = [], set()
    for s in sessions:
        dur = (s["end"] - s["start"]) if s["end"] else None
        if dur is not None and dur < min_s:
            continue
        live = next((l for l in lives if l["logon"] not in used_live
                     and abs(l["logon"] - s["start"]) <= 600
                     and (l["callsign"] or "").upper() == (s["callsign"] or "").upper()), None)
        f = _base(f"v-{s['id']}", "vatsim")
        f.update(date=s["start"], end=s["end"], callsign=s["callsign"], session_id=s["id"],
                 dep=s["dep"], arr=s["arr"], aircraft=aircraft_type(s["aircraft"]),
                 route=s["route"], duration_s=dur)
        if live:
            used_live.add(live["logon"])
            f["live_logon"] = live["logon"]
            f["has_track"] = live["logon"] in tracked
            f["dep"] = f["dep"] or live["dep"]
            f["arr"] = f["arr"] or live["arr"]
            f["aircraft"] = f["aircraft"] or aircraft_type(live["aircraft"])
            f["route"] = f["route"] or live["route"]
            if f["duration_s"] is None:
                f["duration_s"] = live["last_seen"] - live["logon"]
        flights.append(f)

    for l in lives:
        if l["logon"] in used_live:
            continue
        dur = (l["last_seen"] or l["logon"]) - l["logon"]
        f = _base(f"l-{l['logon']}", "vatsim")
        f.update(date=l["logon"], end=l["last_seen"], callsign=l["callsign"], dep=l["dep"], arr=l["arr"],
                 aircraft=aircraft_type(l["aircraft"]), route=l["route"], duration_s=dur,
                 live_logon=l["logon"], has_track=l["logon"] in tracked)
        flights.append(f)

    # vols enregistrés par le pont Flight Simulator
    for sm in sims:
        s_end = sm["landing_ts"] or sm["last_seen"]
        twin = None
        for f in flights:
            if f["kind"] != "vatsim" or f["sim_session"]:
                continue
            f_end = f["end"] or ((f["date"] or 0) + (f["duration_s"] or 0))
            if (f["date"] or 0) <= s_end and sm["takeoff_ts"] <= f_end:
                twin = f
                break
        if twin and not sm["landing_ts"] and now - sm["last_seen"] >= 180:
            sm = _finish_sim(sm)
        if twin:
            twin["sim_session"] = sm["id"]
            twin["has_track"] = True
            # déconnexion / reconnexion VATSIM pendant le vol : les autres sessions du même vol rejoignent celle-ci
            cs = (twin["callsign"] or "").upper()
            for o in [o for o in flights if o is not twin and o["kind"] == "vatsim" and not o["sim_session"]
                      and (o["callsign"] or "").upper() == cs
                      and (o["date"] or 0) <= s_end and sm["takeoff_ts"] <= (o["end"] or (o["date"] or 0) + (o["duration_s"] or 0))]:
                flights.remove(o)
                twin.setdefault("extra", []).append({"session_id": o["session_id"], "live_logon": o["live_logon"]})
                twin["end"] = max(twin["end"] or 0, o["end"] or 0) or None
                twin["date"] = min(twin["date"], o["date"])
                twin["dep"] = twin["dep"] or o["dep"]
                twin["arr"] = o["arr"] or twin["arr"]
                twin["has_track"] = True
            # durée réelle du vol (décollage → atterrissage vus par le simulateur), pas celle de la connexion
            if sm["landing_ts"] and sm["takeoff_ts"]:
                twin["duration_s"] = sm["landing_ts"] - sm["takeoff_ts"]
            twin["dep"] = twin["dep"] or sm["dep"]
            twin["arr"] = twin["arr"] or sm["arr"]
            twin["aircraft"] = twin["aircraft"] or guess_aircraft(sm["title"])
            continue
        f = _base(f"s-{sm['id']}", "sim")
        if sm["landing_ts"]:
            status = "flown"
        elif now - sm["last_seen"] < 180:
            status = "inflight"
        else:
            status = "incomplete"
            sm = _finish_sim(sm)
            if sm["landing_ts"]:
                status, s_end = "flown", sm["landing_ts"]
        f.update(date=sm["takeoff_ts"], end=s_end, dep=sm["dep"], arr=sm["arr"], callsign=sm["atc_id"],
                 aircraft=guess_aircraft(sm["title"]), aircraft_name=sm["title"], duration_s=s_end - sm["takeoff_ts"],
                 sim_session=sm["id"], has_track=True, status=status)
        f["_tko"] = (sm["takeoff_lat"], sm["takeoff_lon"]) if sm["takeoff_lat"] is not None else None
        f["_ldg"] = (sm["landing_lat"], sm["landing_lon"]) if sm["landing_lat"] is not None else None
        flights.append(f)

    # terrains encore inconnus : plan généré par le carnet (même indicatif, dans les 12 h avant le vol)
    for f in flights:
        if f["dep"] and f["arr"]:
            continue
        start = f["date"] or 0
        cs = (f["callsign"] or "").upper()
        cand = [g for g in gen if start - 12 * 3600 <= g["ts"] <= start + 1800
                and (not cs or not g["callsign"] or g["callsign"] == cs)
                and (not f["dep"] or g["dep"] == f["dep"]) and (not f["arr"] or g["arr"] == f["arr"])]
        if cand:
            g = cand[-1]
            f["dep"], f["arr"] = f["dep"] or g["dep"], f["arr"] or g["arr"]

    # rapprochement avec les OFP SimBrief
    flights.sort(key=lambda f: f["date"] or 0)
    used_ofp = set()
    for f in flights:
        start = f["date"] or 0
        best = None
        for o in ofps:
            if o["id"] in used_ofp or not (start - 36 * 3600 <= o["generated_at"] <= start + 2 * 3600):
                continue
            same_route = f["dep"] and f["arr"] and o["origin"] == f["dep"] and o["dest"] == f["arr"]
            same_cs = not f["dep"] and o["callsign"] and o["callsign"].upper() == (f["callsign"] or "").upper()
            if same_route or same_cs:
                if best is None or abs(o["generated_at"] - start) < abs(best["generated_at"] - start):
                    best = o
        if best:
            used_ofp.add(best["id"])
            _apply_ofp(f, best)
            f["dep"] = f["dep"] or (best["origin"] if best["origin"] != "ZZZZ" else None)
            f["arr"] = f["arr"] or (best["dest"] if best["dest"] != "ZZZZ" else None)

    for o in ofps:
        if o["id"] in used_ofp:
            continue
        f = _base(f"o-{o['id']}", "simbrief")
        f["date"] = o["sched_out"] or o["generated_at"]
        f["status"] = "planned"
        _apply_ofp(f, o)
        f["dep"], f["arr"], f["callsign"] = o["origin"], o["dest"], o["callsign"]
        flights.append(f)

    # informations aéroports, distance, réglages manuels
    for f in flights:
        ov = overrides.get(f["id"])
        f["override_status"] = ov["status"] if ov else None
        if ov:
            f["notes"] = ov["notes"]
            if ov["status"] == "hidden":
                f["hidden"] = True
            elif ov["status"] == "flown" and f["kind"] == "simbrief":
                f["status"] = "offline"
            elif ov["status"] == "flown" and f["kind"] == "sim" and f["status"] == "incomplete":
                f["status"] = "flown"
        if f["kind"] == "simbrief" and f["status"] == "offline":
            f["duration_s"] = f["planned_ete_s"]
        for side in ("dep", "arr"):
            info = _airport_info(f[side], fallback) if f[side] else None
            f[f"{side}_name"] = info.get("name") if info else None
            f[f"{side}_city"] = info.get("city") if info else None
            f[f"{side}_country"] = info.get("country") if info else None
            f[f"{side}_continent"] = info.get("continent") if info else None
            f[f"{side}_lat"] = info.get("lat") if info else None
            f[f"{side}_lon"] = info.get("lon") if info else None
        f["distance_src"] = None
        f["local"] = bool(f["dep"] and f["dep"] == f["arr"])
        if f["dep_lat"] is not None and f["arr_lat"] is not None and not f["local"]:
            f["distance_nm"] = round(gc_distance(f["dep_lat"], f["dep_lon"], f["arr_lat"], f["arr_lon"]))
            f["distance_src"] = "direct"
        tko, ldg = f.pop("_tko", None), f.pop("_ldg", None)
        if not f["distance_nm"] and not f["local"]:
            # aérodrome absent de la base : position réelle du décollage ou de l'atterrissage
            a = (f["dep_lat"], f["dep_lon"]) if f["dep_lat"] is not None else tko
            b = (f["arr_lat"], f["arr_lon"]) if f["arr_lat"] is not None else ldg
            if a and b:
                f["distance_nm"], f["distance_src"] = round(gc_distance(a[0], a[1], b[0], b[1])), "direct"
        if not f["distance_nm"]:
            # aérodrome inconnu de la base, ou vol local (départ = arrivée) : distance du plan, sinon de la trace
            if not f["local"] and f["planned_distance_nm"]:
                f["distance_nm"], f["distance_src"] = round(f["planned_distance_nm"]), "plan"
            else:
                t = _track_nm(f)
                if t:
                    f["distance_nm"], f["distance_src"] = round(t), "trace"
        f["airline"] = f["airline"] or _airline_from_callsign(f["callsign"])
        # ni départ ni arrivée connus (« ???? → ???? ») : session vide du simulateur ou de VATSIM, rangée
        # dans les vols masqués, sauf vol en cours ou vol que l'utilisateur a choisi de compter
        if not f["dep"] and not f["arr"] and f["status"] != "inflight" and not (ov and ov["status"] == "flown"):
            f["hidden"] = True
        f["counted"] = (not f["hidden"]) and f["status"] in ("flown", "offline")

    flights.sort(key=lambda f: f["date"] or 0, reverse=True)
    if not include_hidden:
        flights = [f for f in flights if not f["hidden"]]
    return flights


def _apply_ofp(f, o):
    f["ofp_id"] = o["id"]
    f["aircraft"] = o["aircraft_icao"] or f["aircraft"]
    f["aircraft_name"] = o["aircraft_name"]
    f["airline"] = o["airline"]
    f["flight_number"] = o["flight_number"]
    f["registration"] = o["registration"]
    f["planned_ete_s"] = o["ete_s"]
    f["planned_distance_nm"] = o["distance_nm"]
    f["route"] = o["route"] or f["route"]
    f["cruise_alt"] = o["cruise_alt"]
    f["block_fuel"] = o["block_fuel"]
    f["trip_fuel"] = o["trip_fuel"]
    f["fuel_units"] = o["fuel_units"]
    f["pax"] = o["pax"]
    f["callsign"] = f["callsign"] or o["callsign"]
    try:
        f["downloads"] = json.loads(o.get("downloads") or "[]")
    except ValueError:
        f["downloads"] = []
    f["dep_rwy"], f["arr_rwy"] = o.get("dep_rwy"), o.get("arr_rwy")


AIRCRAFT_PATTERNS = [
    (r"a320\s*neo|a20n", "A20N"), (r"a321\s*neo|a21n|a321lr", "A21N"), (r"a319", "A319"), (r"a320", "A320"),
    (r"a321", "A321"), (r"a310", "A310"), (r"a330.?900|a339", "A339"), (r"a330", "A333"),
    (r"a350.?1000|a35k", "A35K"), (r"a350", "A359"), (r"a380", "A388"),
    (r"737.?max.?8|b38m", "B38M"), (r"737.?900|b739", "B739"), (r"737.?700|b737", "B737"), (r"737", "B738"),
    (r"747.?8", "B748"), (r"747", "B744"), (r"787.?10", "B78X"), (r"787.?8", "B788"), (r"787", "B789"),
    (r"777.?300|77w", "B77W"), (r"777.?f", "B77L"), (r"777", "B772"), (r"757", "B752"), (r"767", "B763"),
    (r"md.?11", "MD11"), (r"crj.?900", "CRJ9"), (r"crj", "CRJ7"), (r"e17[05]|e-jet", "E175"), (r"e19[05]", "E190"),
    (r"atr.?42", "AT45"), (r"atr", "AT76"), (r"q400|dash.?8", "DH8D"),
    (r"152", "C152"), (r"172|skyhawk", "C172"), (r"182|skylane", "C182"), (r"208|caravan", "C208"),
    (r"tbm.?9", "TBM9"), (r"tbm", "TBM8"), (r"pc.?12", "PC12"), (r"kodiak", "KODI"), (r"twin otter|dhc.?6", "DHC6"),
    (r"king air.?350", "B350"), (r"king air", "BE20"), (r"baron", "BE58"), (r"bonanza", "BE36"),
    (r"da.?40", "DA40"), (r"da.?62", "DA62"), (r"sr.?22", "SR22"), (r"longitude", "C700"), (r"cj4", "C25C"),
    (r"pa.?28|warrior|archer", "PA28"), (r"cub", "J3"), (r"extra", "E330"),
]


def guess_aircraft(title):
    """Devine le code OACI à partir du nom de l'avion dans le simulateur."""
    if not title:
        return None
    t = title.lower()
    for pat, code in AIRCRAFT_PATTERNS:
        if re.search(pat, t):
            return code
    return None


def find(fid):
    return next((f for f in build(include_hidden=True) if f["id"] == fid), None)


def paths_for(f, detail=False):
    """Route prévue (OFP) et trajectoire réelle (suivi en direct) d'un vol."""
    planned, track = None, None
    if f.get("ofp_id"):
        rows = db.query("SELECT fixes FROM ofps WHERE id=?", (f["ofp_id"],))
        if rows and rows[0]["fixes"]:
            fixes = json.loads(rows[0]["fixes"])
            if len(fixes) >= 2:
                planned = fixes if detail else [p[:2] for p in fixes]
    rows = []
    if f.get("sim_session"):
        rows = db.query("SELECT ts, lat, lon, alt, gs, hdg FROM sim_points WHERE session_id=? ORDER BY ts",
                        (f["sim_session"],))
    if len(rows) < 2 and f.get("live_logon"):
        rows = db.query("SELECT ts, lat, lon, alt, gs, hdg FROM track_points WHERE logon=? ORDER BY ts",
                        (f["live_logon"],))
    if rows:
        if len(rows) >= 2:
            pts = [[r["lat"], r["lon"], r["alt"], r["gs"], r["ts"]] for r in rows]
            track = thin(pts, 1500 if detail else 150)
            if not detail:
                track = [p[:2] for p in track]
    gc = None
    if f.get("dep_lat") is not None and f.get("arr_lat") is not None:
        gc = gc_path(f["dep_lat"], f["dep_lon"], f["arr_lat"], f["arr_lon"])
    if planned and len(planned) > 2 and not detail:
        planned = thin(planned, 120)
    return {
        "planned": unwrap(planned) if planned else None,
        "track": unwrap(track) if track else None,
        "gc": unwrap(gc) if gc else None,
    }


# ---------------------------------------------------------------- statistiques
def _month(ts):
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m")


def stats(year=None):
    all_f = build()
    if year:
        all_f = [f for f in all_f if f["date"] and datetime.fromtimestamp(f["date"], timezone.utc).year == year]
    fl = [f for f in all_f if f["counted"]]
    hours = sum((f["duration_s"] or 0) for f in fl) / 3600
    dist = sum((f["distance_nm"] or 0) for f in fl)
    airports_c, countries, continents = Counter(), Counter(), set()
    aircraft_c, aircraft_h, airline_c, route_c = Counter(), Counter(), Counter(), Counter()
    weekday, hour = [0] * 7, [0] * 24
    monthly = defaultdict(lambda: {"flights": 0, "hours": 0.0, "distance": 0})
    diffs = []

    for f in fl:
        for side in ("dep", "arr"):
            if f[side]:
                airports_c[f[side]] += 1
            if f[f"{side}_country"]:
                countries[f[f"{side}_country"]] += 1
            if f[f"{side}_continent"] in CONTINENTS:
                continents.add(f[f"{side}_continent"])
        if f["aircraft"]:
            aircraft_c[f["aircraft"]] += 1
            aircraft_h[f["aircraft"]] += (f["duration_s"] or 0) / 3600
        if f["airline"]:
            airline_c[f["airline"]] += 1
        if f["dep"] and f["arr"]:
            route_c[f"{f['dep']}-{f['arr']}"] += 1
        if f["date"]:
            dt = datetime.fromtimestamp(f["date"], timezone.utc)
            weekday[dt.weekday()] += 1
            hour[dt.hour] += 1
            m = monthly[_month(f["date"])]
            m["flights"] += 1
            m["hours"] += (f["duration_s"] or 0) / 3600
            m["distance"] += f["distance_nm"] or 0
        if f["kind"] == "vatsim" and f["ofp_id"] and f["duration_s"] and f["planned_ete_s"]:
            diffs.append((f["duration_s"] - f["planned_ete_s"]) / 60)

    # 24 derniers mois, y compris ceux sans vol
    now = datetime.now(timezone.utc)
    months = []
    y, mo = (year, 12) if year and year < now.year else (now.year, now.month)
    for _ in range(12 if year else 24):
        months.append(f"{y:04d}-{mo:02d}")
        mo -= 1
        if mo == 0:
            y, mo = y - 1, 12
    months.reverse()
    monthly_list = [{"month": k, "flights": monthly[k]["flights"], "hours": round(monthly[k]["hours"], 1),
                     "distance": round(monthly[k]["distance"])} for k in months]

    def slim(f):
        if not f:
            return None
        return {k: f[k] for k in ("id", "date", "dep", "arr", "callsign", "aircraft", "distance_nm", "duration_s")}

    with_dist = [f for f in fl if f["distance_nm"]]
    with_dur = [f for f in fl if f["duration_s"]]
    airport_names = {}
    for f in fl:
        for side in ("dep", "arr"):
            if f[side]:
                airport_names[f[side]] = f[f"{side}_name"]

    totals = {
        "flights": len(fl),
        "hours": round(hours, 1),
        "distance_nm": round(dist),
        "airports": len(airports_c),
        "countries": len(countries),
        "continents": len(continents),
        "aircraft_types": len(aircraft_c),
        "airlines": len(airline_c),
        "vatsim_flights": sum(1 for f in fl if f["kind"] == "vatsim"),
        "sim_flights": sum(1 for f in fl if f["kind"] == "sim" or f["sim_session"]),
        "offline_flights": sum(1 for f in fl if f["status"] == "offline"),
        "planned_only": sum(1 for f in all_f if f["status"] == "planned"),
        "avg_duration_min": round(hours * 60 / len(fl)) if fl else 0,
        "avg_distance_nm": round(dist / len(fl)) if fl else 0,
    }
    return {
        "totals": totals,
        "monthly": monthly_list,
        "top_aircraft": [{"code": k, "count": v, "hours": round(aircraft_h[k], 1)} for k, v in aircraft_c.most_common(10)],
        "top_airports": [{"code": k, "count": v, "name": airport_names.get(k)} for k, v in airports_c.most_common(10)],
        "top_airlines": [{"code": k, "count": v} for k, v in airline_c.most_common(10)],
        "top_routes": [{"route": k, "count": v} for k, v in route_c.most_common(8)],
        "countries": [{"code": k, "count": v} for k, v in countries.most_common()],
        "continents": sorted(continents),
        "weekday": weekday,
        "hour": hour,
        "records": {
            "longest_distance": slim(max(with_dist, key=lambda f: f["distance_nm"], default=None)),
            "longest_duration": slim(max(with_dur, key=lambda f: f["duration_s"], default=None)),
            "shortest_distance": slim(min([f for f in with_dist if not f.get("local")], key=lambda f: f["distance_nm"], default=None)),
        },
        "planned_vs_actual": {
            "count": len(diffs),
            "avg_diff_min": round(sum(diffs) / len(diffs), 1) if diffs else None,
        },
        "badges": badges(totals, fl),
    }


def badges(t, fl):
    max_dist = max((f["distance_nm"] or 0 for f in fl), default=0)
    night = sum(1 for f in fl if f["date"] and datetime.fromtimestamp(f["date"], timezone.utc).hour in (22, 23, 0, 1, 2, 3, 4))
    defs = [
        ("first", "Premier envol", "Enregistrer un premier vol", t["flights"], 1),
        ("f10", "Habitué des pistes", "10 vols", t["flights"], 10),
        ("f50", "Pilote de ligne", "50 vols", t["flights"], 50),
        ("f100", "Centurion", "100 vols", t["flights"], 100),
        ("f250", "Vieux briscard", "250 vols", t["flights"], 250),
        ("h10", "Lâché solo", "10 heures de vol", t["hours"], 10),
        ("h100", "Cent heures", "100 heures de vol", t["hours"], 100),
        ("h500", "Commandant de bord", "500 heures de vol", t["hours"], 500),
        ("h1000", "Mille heures", "1 000 heures de vol", t["hours"], 1000),
        ("c5", "Globe-trotter", "5 pays visités", t["countries"], 5),
        ("c20", "Passeport tamponné", "20 pays visités", t["countries"], 20),
        ("c50", "Citoyen du monde", "50 pays visités", t["countries"], 50),
        ("cont", "Six continents", "Se poser sur les 6 continents habités", t["continents"], 6),
        ("a50", "Collectionneur de pistes", "50 aéroports différents", t["airports"], 50),
        ("ac10", "Qualif multi-types", "10 types d'avions différents", t["aircraft_types"], 10),
        ("long", "Long-courrier", "Un vol de plus de 3 000 NM", max_dist, 3000),
        ("ulr", "Ultra long-courrier", "Un vol de plus de 6 000 NM", max_dist, 6000),
        ("world", "Tour du monde", "21 600 NM cumulés (la circonférence de la Terre)", t["distance_nm"], 21600),
        ("moon", "Direction la Lune", "207 000 NM cumulés", t["distance_nm"], 207000),
        ("night", "Hibou", "10 décollages entre 22 h et 5 h UTC", night, 10),
        ("vatsim", "Sur les ondes", "25 vols en ligne sur VATSIM", t["vatsim_flights"], 25),
    ]
    return [{"id": i, "title": ti, "desc": de, "value": round(v, 1), "goal": g,
             "achieved": v >= g, "progress": min(1, v / g) if g else 1} for i, ti, de, v, g in defs]


def delete(fid):
    """Supprime un vol du carnet avec tout ce qui le compose (session VATSIM, trace, session du
    simulateur, atterrissages, plan SimBrief, notes). Les éléments qui reviendraient à la
    synchronisation (VATSIM, SimBrief) sont notés pour ne pas être réimportés."""
    f = find(fid)
    if not f:
        return None
    now = int(time.time())
    gone = []
    for x in f.get("extra") or []:
        if x.get("session_id") is not None:
            gone.append(f"session:{x['session_id']}")
            db.execute("DELETE FROM sessions WHERE id=?", (x["session_id"],))
        if x.get("live_logon") is not None:
            gone.append(f"live:{x['live_logon']}")
            db.execute("DELETE FROM track_points WHERE logon=?", (x["live_logon"],))
            db.execute("DELETE FROM live_sessions WHERE logon=?", (x["live_logon"],))
    if f.get("session_id") is not None:
        gone.append(f"session:{f['session_id']}")
        db.execute("DELETE FROM sessions WHERE id=?", (f["session_id"],))
    if f.get("live_logon") is not None:
        gone.append(f"live:{f['live_logon']}")
        db.execute("DELETE FROM track_points WHERE logon=?", (f["live_logon"],))
        db.execute("DELETE FROM live_sessions WHERE logon=?", (f["live_logon"],))
    if f.get("ofp_id"):
        gone.append(f"ofp:{f['ofp_id']}")
        db.execute("DELETE FROM ofps WHERE id=?", (f["ofp_id"],))
    if f.get("sim_session") is not None:
        sid = f["sim_session"]
        db.execute("DELETE FROM landings WHERE session_id=?", (sid,))
        db.execute("DELETE FROM sim_points WHERE session_id=?", (sid,))
        db.execute("DELETE FROM sim_sessions WHERE id=?", (sid,))
    for ref in gone:
        db.execute("INSERT OR REPLACE INTO deleted(ref, ts) VALUES(?,?)", (ref, now))
    db.execute("DELETE FROM overrides WHERE flight_id=?", (fid,))
    return f
