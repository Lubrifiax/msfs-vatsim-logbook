"""Données aéronautiques réelles OurAirports (domaine public) : aéroports, pistes, balises radio.

Téléchargées au premier démarrage puis rafraîchies tous les 90 jours.
"""
import csv
import os
import time

import httpx

from .db import DATA_DIR

BASE = "https://davidmegginson.github.io/ourairports-data/"
FILES = ("airports.csv", "runways.csv", "navaids.csv", "airport-frequencies.csv")
PATH = os.path.join(DATA_DIR, "airports.csv")
MAX_AGE = 90 * 86400
HARD_SURFACES = ("ASP", "CON", "PEM", "BIT", "TAR", "ASPH", "CONC", "PAV", "MAC", "BRI", "COP")

_AIRPORTS = {}
_LIST = []      # aéroports avec un code OACI, pour les recherches géographiques
_NAVAIDS = []
STATE = {"count": 0, "runways": 0, "navaids": 0, "error": None, "updated": None}


def _path(name):
    return os.path.join(DATA_DIR, name)


def _f(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _place_ends(apt, rw):
    """Si OurAirports ne donne pas la position des seuils, on les place autour du centre de l'aéroport."""
    ends = rw["ends"]
    if len(ends) == 2 and all(e["lat"] is not None and e["lon"] is not None for e in ends):
        return
    if not ends or not rw["length_ft"]:
        return
    hdg = ends[0]["heading"]
    half = rw["length_ft"] / 6076.12 / 2
    import math
    def move(lat, lon, brg, nm):
        d = nm / 3440.065
        p1, l1, b = math.radians(lat), math.radians(lon), math.radians(brg)
        p2 = math.asin(math.sin(p1) * math.cos(d) + math.cos(p1) * math.sin(d) * math.cos(b))
        l2 = l1 + math.atan2(math.sin(b) * math.sin(d) * math.cos(p1), math.cos(d) - math.sin(p1) * math.sin(p2))
        return math.degrees(p2), math.degrees(l2)
    ends[0]["lat"], ends[0]["lon"] = move(apt["lat"], apt["lon"], hdg + 180, half)
    ends[0]["approx"] = True
    if len(ends) > 1:
        ends[1]["lat"], ends[1]["lon"] = move(apt["lat"], apt["lon"], hdg, half)
        ends[1]["approx"] = True


def _heading_from_ident(ident):
    digits = "".join(c for c in ident if c.isdigit())
    return (int(digits) * 10) % 360 if digits else None


def _valid_code(k):
    return 3 <= len(k) <= 8 and all(c.isalnum() or c == "-" for c in k) and k[0] != "-"


def is_hard(surface):
    s = (surface or "").upper()
    return any(s.startswith(h) or h in s for h in HARD_SURFACES)


def is_water(surface):
    return "WATER" in (surface or "").upper()


def load():
    global _AIRPORTS, _LIST, _NAVAIDS
    if not os.path.exists(PATH):
        return
    db, by_ident, later = {}, {}, []
    with open(PATH, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            lat, lon = _f(r.get("latitude_deg")), _f(r.get("longitude_deg"))
            if lat is None or lon is None:
                continue
            rec = {
                "name": r.get("name"), "lat": lat, "lon": lon,
                "country": r.get("iso_country"), "continent": r.get("continent"),
                "city": r.get("municipality"), "iata": r.get("iata_code") or None,
                "elev": int(_f(r.get("elevation_ft"))) if _f(r.get("elevation_ft")) is not None else None,
                "type": r.get("type"), "sched": r.get("scheduled_service") == "yes",
                "code": None, "runways": [], "longest_ft": 0, "longest_hard_ft": 0, "water": r.get("type") == "seaplane_base",
            }
            by_ident[r.get("ident")] = rec
            # codes OACI (LFPG), codes locaux à 3 caractères (8S0 aux États-Unis) et identifiants OurAirports (FR-0123)
            for key in (r.get("icao_code"), r.get("gps_code"), r.get("ident")):
                k = (key or "").strip().upper()
                if _valid_code(k) and k not in db:
                    db[k] = rec
                    rec["code"] = rec["code"] or k
            later.append((rec, r.get("local_code"), r.get("iata_code")))
    # second passage : code local et code IATA, seulement s'ils ne masquent aucun autre terrain
    for rec, *keys in later:
        for key in keys:
            k = (key or "").strip().upper()
            if _valid_code(k) and k not in db:
                db[k] = rec
                rec["code"] = rec["code"] or k
        # terrain américain sans vrai code OACI (« K8S0 ») : on l'appelle par son code FAA (« 8S0 »),
        # comme dans Flight Simulator et sur les cartes
        loc = (keys[0] or "").strip().upper()
        if loc and any(ch.isdigit() for ch in loc) and rec["code"] == "K" + loc and db.get(loc) is rec:
            rec["code"] = loc

    nrw = 0
    fpath = _path("airport-frequencies.csv")
    if os.path.exists(fpath):
        with open(fpath, newline="", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                rec = by_ident.get(r.get("airport_ident"))
                mhz = _f(r.get("frequency_mhz"))
                if rec and mhz:
                    rec.setdefault("freqs", []).append({"type": (r.get("type") or "").upper(), "desc": r.get("description") or "",
                                                       "mhz": f"{mhz:.3f}"})
    rpath = _path("runways.csv")
    if os.path.exists(rpath):
        with open(rpath, newline="", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                rec = by_ident.get(r.get("airport_ident"))
                if not rec:
                    continue
                if r.get("closed") == "1":           # piste fermée : gardée à part, pour l'afficher barrée sur la carte
                    if r.get("le_latitude_deg") and r.get("he_latitude_deg"):
                        rec.setdefault("closed_runways", []).append({
                            "id": f"{r.get('le_ident') or '?'}/{r.get('he_ident') or '?'}",
                            "ends": [{"lat": _f(r.get("le_latitude_deg")), "lon": _f(r.get("le_longitude_deg"))},
                                     {"lat": _f(r.get("he_latitude_deg")), "lon": _f(r.get("he_longitude_deg"))}],
                            "width_ft": int(_f(r.get("width_ft")) or 0)})
                    continue
                length = int(_f(r.get("length_ft")) or 0)
                surface = r.get("surface") or ""
                ends = []
                for side, other in (("le", "he"), ("he", "le")):
                    ident = (r.get(f"{side}_ident") or "").strip().upper()
                    if not ident:
                        continue
                    hdg = _f(r.get(f"{side}_heading_degT"))
                    if hdg is None:
                        o = _f(r.get(f"{other}_heading_degT"))
                        hdg = (o + 180) % 360 if o is not None else _heading_from_ident(ident)
                    if hdg is not None:
                        ends.append({"ident": ident, "heading": round(hdg),
                                     "lat": _f(r.get(f"{side}_latitude_deg")), "lon": _f(r.get(f"{side}_longitude_deg")),
                                     "elev": _f(r.get(f"{side}_elevation_ft")),
                                     "disp_ft": _f(r.get(f"{side}_displaced_threshold_ft")) or 0})
                rw = {"id": f"{r.get('le_ident') or '?'}/{r.get('he_ident') or '?'}", "length_ft": length,
                      "width_ft": int(_f(r.get("width_ft")) or 0), "surface": surface,
                      "hard": is_hard(surface), "lighted": r.get("lighted") == "1",
                      "heading": _f(r.get("le_heading_degT")), "ends": ends}
                _place_ends(rec, rw)
                rec["runways"].append(rw)
                rec["longest_ft"] = max(rec["longest_ft"], length)
                if rw["hard"]:
                    rec["longest_hard_ft"] = max(rec["longest_hard_ft"], length)
                if is_water(surface):
                    rec["water"] = True
                nrw += 1

    navs = []
    npath = _path("navaids.csv")
    if os.path.exists(npath):
        with open(npath, newline="", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                lat, lon = _f(r.get("latitude_deg")), _f(r.get("longitude_deg"))
                if lat is None or lon is None or not r.get("ident"):
                    continue
                navs.append({"ident": r["ident"].upper(), "name": r.get("name"), "type": r.get("type"),
                             "freq_khz": _f(r.get("frequency_khz")), "lat": lat, "lon": lon,
                             "elev": _f(r.get("elevation_ft")), "country": r.get("iso_country")})

    seen, lst = set(), []
    for rec in db.values():
        if id(rec) in seen or rec["type"] in ("closed", "balloonport"):
            continue
        seen.add(id(rec))
        lst.append(rec)
    _AIRPORTS, _LIST, _NAVAIDS = db, lst, navs
    STATE.update(count=len(db), runways=nrw, navaids=len(navs), updated=int(os.path.getmtime(PATH)))


async def ensure(force=False):
    errors = []
    async with httpx.AsyncClient(timeout=180, follow_redirects=True) as client:
        for name in FILES:
            p = _path(name)
            if not force and os.path.exists(p) and time.time() - os.path.getmtime(p) < MAX_AGE:
                continue
            try:
                r = await client.get(BASE + name)
                r.raise_for_status()
                with open(p + ".tmp", "wb") as f:
                    f.write(r.content)
                os.replace(p + ".tmp", p)
            except Exception as e:   # on garde l'ancienne copie si elle existe
                errors.append(f"{name} : {e}")
    STATE["error"] = ("Téléchargement impossible — " + " ; ".join(errors)) if errors else None
    load()


_EXTRA = {}          # aérodromes inconnus d'OurAirports, complétés par le pont depuis MSFS


def set_extra(d):
    _EXTRA.clear()
    _EXTRA.update(d or {})


def get(icao):
    if not icao:
        return None
    return _AIRPORTS.get(icao.upper()) or _EXTRA.get(icao.upper())


def all_airports():
    return _LIST


def navaids():
    return _NAVAIDS


def nearest(lat, lon, max_nm=8.0):
    """Aéroport le plus proche d'un point (décollage, atterrissage). Les héliports sont légèrement pénalisés."""
    if lat is None or lon is None:
        return None
    from .flights import gc_distance
    best, best_d = None, max_nm
    dlat = max_nm / 60 + 0.05
    for a in _LIST:
        if abs(a["lat"] - lat) > dlat:
            continue
        d = gc_distance(lat, lon, a["lat"], a["lon"]) + (1.5 if a["type"] == "heliport" else 0)
        if d < best_d:
            best, best_d = a, d
    return best


def public(a):
    """Version allégée pour l'API."""
    if not a:
        return None
    rws = sorted(a["runways"], key=lambda r: -r["length_ft"])
    return {"code": a["code"], "name": a["name"], "city": a["city"], "country": a["country"],
            "continent": a["continent"], "lat": a["lat"], "lon": a["lon"], "elev": a["elev"], "type": a["type"],
            "longest_ft": a["longest_ft"], "longest_hard_ft": a["longest_hard_ft"],
            "runways": [{k: r[k] for k in ("id", "length_ft", "width_ft", "surface", "hard", "lighted", "ends")} for r in rws[:12]],
            "closed_runways": a.get("closed_runways", [])[:8], "freqs": a.get("freqs", [])[:16]}
