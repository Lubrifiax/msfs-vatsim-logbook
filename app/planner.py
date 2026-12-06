"""Générateur de vols : idées de destinations adaptées à l'avion, lien SimBrief prérempli, plan .pln pour MSFS."""
import random
from urllib.parse import urlencode
from xml.sax.saxutils import escape

from . import aircraft, airports
from .flights import gc_distance

OVERHEAD_H = 0.4  # roulage, montée et descente


def estimate_block_min(dist, spec):
    return round((dist / spec["cruise_kt"] + OVERHEAD_H) * 60) if spec["cruise_kt"] else None


def rough_altitude(dist, spec):
    """Altitude indicative avant analyse du relief."""
    by_distance = dist * (90 if spec["cat"] in ("ligne", "affaires", "militaire") else 70)   # garde un palier de croisière
    alt = min(spec["cruise_ft"], spec["ceiling_ft"], max(by_distance, 3000))
    return int(round(alt / 1000) * 1000)


def simbrief_url(orig, dest, spec, airline=None, fltnum=None, origrwy=None, destrwy=None):
    if spec["icao"] == "ZZZZ":
        return None
    params = {"orig": orig, "dest": dest, "type": spec["icao"]}
    if origrwy:
        params["origrwy"] = origrwy
    if destrwy:
        params["destrwy"] = destrwy
    if airline:
        params["airline"] = airline
    if fltnum:
        params["fltnum"] = fltnum
    return "https://dispatch.simbrief.com/options/custom?" + urlencode(params)


def airport_ok(a, spec, size="auto"):
    """L'avion peut-il raisonnablement utiliser cet aéroport ?"""
    t = a["type"]
    if spec["water_only"]:
        return a["water"]
    if t == "heliport":
        return spec["vertical"]
    if t == "seaplane_base":
        return spec["water"]
    if spec["vertical"]:
        return t in ("small_airport", "medium_airport", "large_airport")
    allowed = {"large": {"large_airport"}, "medium": {"large_airport", "medium_airport"},
               "small": {"large_airport", "medium_airport", "small_airport"}}
    if size == "auto":
        size = "medium" if spec["cat"] in ("ligne",) else "small"
    if t not in allowed[size]:
        return False
    need = spec["runway_ft"] or 0
    if a["runways"]:
        longest = a["longest_hard_ft"] if spec["hard"] else a["longest_ft"]
        return longest >= need
    return t == "large_airport" or not spec["hard"]  # pas de données de piste : on reste prudent


def _out(a, dep, spec, visited_ap, visited_cty):
    dist = round(gc_distance(dep["lat"], dep["lon"], a["lat"], a["lon"]))
    pub = airports.public(a)
    pub.update(distance_nm=dist, block_min=estimate_block_min(dist, spec), cruise_alt=rough_altitude(dist, spec),
               visited=a["code"] in visited_ap, new_country=a["country"] not in visited_cty)
    return pub


def suggest(dep_code, spec, min_h, max_h, size="auto", only_new_airport=False, only_new_country=False,
            same_country=False, continent=None, count=8, visited_ap=(), visited_cty=(), seed=None):
    dep = airports.get(dep_code)
    if not dep:
        raise ValueError(f"Aéroport de départ inconnu : {dep_code}")
    if spec["local"]:
        raise ValueError(f"{spec['name']} se pilote en vol local : décolle et reviens à {dep['code']}.")
    tas = spec["cruise_kt"]
    lo_nm = max(15, (min_h - OVERHEAD_H) * tas)
    hi_nm = max(lo_nm + 20, (max_h - OVERHEAD_H) * tas)
    capped = False
    if spec["range_nm"] and hi_nm > spec["range_nm"] * 0.95:
        hi_nm, capped = spec["range_nm"] * 0.95, True
        lo_nm = min(lo_nm, hi_nm * 0.6)
    visited_ap, visited_cty = set(visited_ap), set(visited_cty)
    dlat = hi_nm / 60 + 1

    cands = []
    for a in airports.all_airports():
        if a["code"] == dep["code"]:
            continue
        if hi_nm < 3000 and abs(a["lat"] - dep["lat"]) > dlat:
            continue
        if spec["cat"] == "ligne" and size in ("auto", "medium", "large") and not a["sched"]:
            continue
        if same_country and a["country"] != dep["country"]:
            continue
        if continent and a["continent"] != continent:
            continue
        if only_new_airport and a["code"] in visited_ap:
            continue
        if only_new_country and a["country"] in visited_cty:
            continue
        if not airport_ok(a, spec, size):
            continue
        d = gc_distance(dep["lat"], dep["lon"], a["lat"], a["lon"])
        if lo_nm <= d <= hi_nm:
            if spec["cat"] in ("ga", "brousse", "historique", "hydro", "heli"):
                w = {"small_airport": 3, "medium_airport": 2}.get(a["type"], 1)
            else:
                w = {"large_airport": 4, "medium_airport": 2}.get(a["type"], 1)
            cands.append((a, w))

    rng = random.Random(seed)
    picked, pool = [], cands[:]
    while pool and len(picked) < count:
        r = rng.uniform(0, sum(w for _, w in pool))
        for i, (a, w) in enumerate(pool):
            r -= w
            if r <= 0:
                picked.append(pool.pop(i)[0])
                break
    out = [_out(a, dep, spec, visited_ap, visited_cty) for a in picked]
    out.sort(key=lambda x: x["distance_nm"])
    return {"departure": airports.public(dep), "aircraft": spec, "range_nm": [round(lo_nm), round(hi_nm)],
            "range_capped": capped, "candidates": len(cands), "suggestions": out}


# ---------------------------------------------------------------- plan .pln pour MSFS
def _dms(v, pos, neg):
    h = pos if v >= 0 else neg
    v = abs(v)
    d = int(v)
    m = int((v - d) * 60)
    s = (v - d - m / 60) * 3600
    return f"{h}{d}° {m}' {s:.2f}\""


def _lla(lat, lon, alt):
    return f"{_dms(lat, 'N', 'S')},{_dms(lon, 'E', 'W')},{alt:+010.2f}"


def _rwy_parts(rwy):
    if not rwy:
        return None, None
    num = "".join(c for c in rwy if c.isdigit())
    des = {"L": "LEFT", "R": "RIGHT", "C": "CENTER"}.get(rwy[-1:].upper(), "NONE")
    return num, des


def make_pln(dep, arr, spec, waypoints=(), cruise_alt=None, proc=None):
    proc = proc or {}
    dist = gc_distance(dep["lat"], dep["lon"], arr["lat"], arr["lon"])
    alt = cruise_alt or rough_altitude(dist, spec)
    title = f"{dep['code']} vers {arr['code']}"

    def apt(a):
        return (f'        <ATCWaypoint id="{escape(a["code"])}">\n'
                f'            <ATCWaypointType>Airport</ATCWaypointType>\n'
                f'            <WorldPosition>{_lla(a["lat"], a["lon"], a.get("elev") or 0)}</WorldPosition>\n'
                f'            <ICAO>\n                <ICAOIdent>{escape(a["code"])}</ICAOIdent>\n            </ICAO>\n'
                f'        </ATCWaypoint>\n')

    def wpt(w):
        t = (w.get("type") or "").upper()
        kind = "VOR" if t.startswith("VOR") else "NDB" if t.startswith("NDB") else \
            "Intersection" if w.get("region") or t in ("SID", "STAR", "AWY") else "User"
        lines = [f'        <ATCWaypoint id="{escape(w["ident"])}">',
                 f'            <ATCWaypointType>{kind}</ATCWaypointType>',
                 f'            <WorldPosition>{_lla(w["lat"], w["lon"], alt)}</WorldPosition>']
        if t == "AWY" and w.get("via") and w["via"] != "DCT":
            lines.append(f'            <ATCAirway>{escape(w["via"])}</ATCAirway>')
        if t == "SID" and proc.get("sid"):
            lines.append(f'            <DepartureFP>{escape(proc["sid"])}</DepartureFP>')
            num, des = _rwy_parts(proc.get("dep_rwy"))
            if num:
                lines += [f'            <RunwayNumberFP>{num}</RunwayNumberFP>',
                          f'            <RunwayDesignatorFP>{des}</RunwayDesignatorFP>']
        if t == "STAR" and proc.get("star"):
            lines.append(f'            <ArrivalFP>{escape(proc["star"])}</ArrivalFP>')
        if kind != "User":
            lines += ['            <ICAO>']
            if w.get("region"):
                lines.append(f'                <ICAORegion>{escape(w["region"])}</ICAORegion>')
            lines += [f'                <ICAOIdent>{escape(w["ident"])}</ICAOIdent>', '            </ICAO>']
        lines.append('        </ATCWaypoint>')
        return "\n".join(lines) + "\n"

    body = apt(dep) + "".join(wpt(w) for w in waypoints) + apt(arr)
    route_type = "HighAlt" if any((w.get("type") or "") == "AWY" for w in waypoints) and alt >= 18000 else \
        "LowAlt" if any((w.get("type") or "") == "AWY" for w in waypoints) else ("VOR" if waypoints else "Direct")
    return f'''<?xml version="1.0" encoding="UTF-8"?>
<SimBase.Document Type="AceXML" version="1,0">
    <Descr>AceXML Document</Descr>
    <FlightPlan.FlightPlan>
        <Title>{escape(title)}</Title>
        <FPType>{"IFR" if spec["ifr"] else "VFR"}</FPType>
        <RouteType>{route_type}</RouteType>
        <CruisingAlt>{alt}</CruisingAlt>
        <DepartureID>{escape(dep["code"])}</DepartureID>
        <DepartureLLA>{_lla(dep["lat"], dep["lon"], dep.get("elev") or 0)}</DepartureLLA>
        <DestinationID>{escape(arr["code"])}</DestinationID>
        <DestinationLLA>{_lla(arr["lat"], arr["lon"], arr.get("elev") or 0)}</DestinationLLA>
        <Descr>{escape(title)} – {escape(spec["name"])} (Carnet de vol)</Descr>
        <DepartureName>{escape(dep["name"] or "")}</DepartureName>
        <DestinationName>{escape(arr["name"] or "")}</DestinationName>
        <AppVersion>
            <AppVersionMajor>11</AppVersionMajor>
            <AppVersionBuild>282174</AppVersionBuild>
        </AppVersion>
{body}    </FlightPlan.FlightPlan>
</SimBase.Document>
'''


def get_spec(key):
    return aircraft.get(key)
