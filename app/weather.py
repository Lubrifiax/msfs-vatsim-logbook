"""Météo réelle pour la planification.

- METAR et TAF : aviationweather.gov (NOAA, public, sans clé). Ce sont les observations que MSFS
  utilise près des aéroports pour sa météo « live ».
- Vents et températures en altitude : modèle de prévision via Open-Meteo (gratuit), pour estimer
  le vent de face ou arrière en croisière.
- En vol, la météo réellement appliquée par le simulateur arrive par le pont SimConnect (voir sim.py).
"""
import math
import time
from datetime import datetime, timezone

import httpx

AWC = "https://aviationweather.gov/api/data"
OPEN_METEO = "https://api.open-meteo.com/v1/forecast"
UA = {"User-Agent": "CarnetDeVol/1.0 (self-hosted)"}
TTL = 300
_cache = {}

# limites de vent de travers indicatives (kt) par catégorie d'avion
CROSSWIND = {"ligne": 33, "affaires": 25, "regional": 25, "militaire": 25, "ga": 15, "brousse": 12,
             "historique": 12, "hydro": 15, "heli": 30, "loisir": 10}
PRESSURE_LEVELS = [(2500, 925), (5000, 850), (7500, 775), (10000, 700), (14000, 600), (18000, 500),
                   (24000, 400), (30000, 300), (34000, 250), (39000, 200), (45000, 150)]


class WeatherError(Exception):
    pass


async def _get(url, params):
    key = url + repr(sorted(params.items()))
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < TTL:
        return hit[1]
    try:
        async with httpx.AsyncClient(timeout=20, headers=UA) as client:
            r = await client.get(url, params=params)
        r.raise_for_status()
        data = r.json() if r.content.strip() else []
    except (httpx.HTTPError, ValueError) as e:
        raise WeatherError(f"Météo indisponible : {e}") from e
    _cache[key] = (time.time(), data)
    return data


# ---------------------------------------------------------------- décodage
def _vis_sm(v):
    if v is None:
        return None
    s = str(v).replace("+", "").strip()
    try:
        return float(s)
    except ValueError:
        return None


def _ceiling(clouds, vert_vis=None):
    bases = [c.get("base") for c in (clouds or []) if c.get("cover") in ("BKN", "OVC", "OVX") and c.get("base") is not None]
    if vert_vis:
        bases.append(int(vert_vis) * (100 if int(vert_vis) < 100 else 1))
    return min(bases) if bases else None


def category(ceiling, vis_sm):
    """Catégorie de vol à la mode américaine (VFR, MVFR, IFR, LIFR)."""
    c = ceiling if ceiling is not None else 99999
    v = vis_sm if vis_sm is not None else 99
    if c < 500 or v < 1:
        return "LIFR"
    if c < 1000 or v < 3:
        return "IFR"
    if c <= 3000 or v <= 5:
        return "MVFR"
    return "VFR"


def decode_metar(m):
    clouds = m.get("clouds") or []
    ceiling = _ceiling(clouds, m.get("vertVis"))
    vis = _vis_sm(m.get("visib"))
    wdir = m.get("wdir")
    return {
        "icao": m.get("icaoId"), "raw": m.get("rawOb"), "time": m.get("obsTime"),
        "wdir": wdir if isinstance(wdir, (int, float)) else None, "variable": wdir == "VRB",
        "wspd": m.get("wspd") or 0, "wgst": m.get("wgst"), "visib_sm": vis,
        "visib_m": round(vis * 1609) if vis is not None else None, "ceiling_ft": ceiling,
        "clouds": [{"cover": c.get("cover"), "base": c.get("base")} for c in clouds],
        "temp": m.get("temp"), "dewp": m.get("dewp"), "qnh": m.get("altim"), "wx": m.get("wxString"),
        "category": m.get("fltCat") or category(ceiling, vis),
    }


def decode_taf(t):
    periods = []
    for f in t.get("fcsts") or []:
        clouds = f.get("clouds") or []
        ceiling = _ceiling(clouds, f.get("vertVis"))
        vis = _vis_sm(f.get("visib"))
        wdir = f.get("wdir")
        periods.append({
            "from": f.get("timeFrom"), "to": f.get("timeTo"), "change": f.get("fcstChange"),
            "prob": f.get("probability"), "wdir": wdir if isinstance(wdir, (int, float)) else None,
            "variable": wdir == "VRB", "wspd": f.get("wspd"), "wgst": f.get("wgst"), "visib_sm": vis,
            "ceiling_ft": ceiling, "wx": f.get("wxString"), "category": category(ceiling, vis),
        })
    return {"icao": t.get("icaoId"), "raw": t.get("rawTAF"), "from": t.get("validTimeFrom"),
            "to": t.get("validTimeTo"), "periods": periods}


def taf_at(taf, ts):
    """Conditions prévues à l'heure ts : période de base + changements temporaires possibles."""
    if not taf or not taf["periods"]:
        return None, []
    base = None
    for p in taf["periods"]:
        if p["change"] in (None, "FM", "BECMG") and (p["from"] or 0) <= ts:
            if p["change"] == "BECMG" and base:
                base = {**base, **{k: v for k, v in p.items() if v is not None}}
            else:
                base = dict(p)
    if base is None:
        base = taf["periods"][0]
    temp = [p for p in taf["periods"] if p["change"] in ("TEMPO", "PROB") and (p["from"] or 0) <= ts <= (p["to"] or 0)]
    return base, temp


async def metars(ids):
    ids = [i.upper() for i in ids if i]
    if not ids:
        return {}
    data = await _get(f"{AWC}/metar", {"ids": ",".join(ids), "format": "json"})
    out = {}
    for m in data if isinstance(data, list) else []:
        d = decode_metar(m)
        if d["icao"] and (d["icao"] not in out or (d["time"] or 0) > (out[d["icao"]]["time"] or 0)):
            out[d["icao"]] = d
    return out


async def tafs(ids):
    ids = [i.upper() for i in ids if i]
    if not ids:
        return {}
    data = await _get(f"{AWC}/taf", {"ids": ",".join(ids), "format": "json"})
    return {t.get("icaoId"): decode_taf(t) for t in (data if isinstance(data, list) else []) if t.get("icaoId")}


# ---------------------------------------------------------------- pistes et approches
def runway_options(airport, wind, spec):
    """Classe les seuils de piste selon le vent. wind : dict avec wdir, wspd, wgst, variable."""
    limit = CROSSWIND.get(spec["cat"], 20)
    need = spec.get("runway_ft") or 0
    wdir, wspd, wgst = wind.get("wdir"), wind.get("wspd") or 0, wind.get("wgst") or 0
    calm = wspd < 4 or wind.get("variable") or wdir is None
    rws = [r for r in airport.get("runways", []) if r.get("ends")]
    usable = [r for r in rws if (r["hard"] or not spec["hard"]) and r["length_ft"] >= need] or rws
    out = []
    for r in usable:
        for e in r["ends"]:
            if calm:
                head = cross = gcross = 0.0
            else:
                diff = math.radians(wdir - e["heading"])
                head, cross = wspd * math.cos(diff), abs(wspd * math.sin(diff))
                gcross = abs(max(wgst, wspd) * math.sin(diff))
            ok = gcross <= limit and head >= -5
            score = (r["length_ft"] / 1000 if calm else head * 10 + r["length_ft"] / 2000) - (0 if ok else 200)
            out.append({"ident": e["ident"], "heading": e["heading"], "length_ft": r["length_ft"],
                        "surface": r["surface"], "headwind": round(head), "crosswind": round(cross),
                        "gust_crosswind": round(gcross), "ok": ok, "score": round(score, 1),
                        "too_short": r["length_ft"] < need})
    out.sort(key=lambda x: -x["score"])
    for o in out:
        if o["headwind"] < -2:
            o["note"] = f"{-o['headwind']} kt de vent arrière"
        elif not o["ok"]:
            o["note"] = f"vent de travers {o['gust_crosswind']} kt, au-delà de ~{limit} kt"
        else:
            o["note"] = f"{o['headwind']} kt de face, {o['crosswind']} kt de travers" if not calm else "vent calme"
    return out


def approach_advice(cond, rules, runway, spec):
    """Type d'approche conseillé selon plafond et visibilité."""
    if not cond:
        return {"level": "unknown", "text": "Pas d'observation météo à cet aéroport : prépare une approche aux instruments par sécurité."}
    cat = cond["category"]
    rw = f"piste {runway['ident']}" if runway else "la piste en service"
    ceiling = cond.get("ceiling_ft")
    vis = cond.get("visib_sm")
    if rules == "VFR":
        if cat in ("IFR", "LIFR"):
            return {"level": "bad", "text": f"Conditions {cat} : vol VFR impossible à l'arrivée. Choisis un autre terrain, "
                                           f"attends l'amélioration ou passe en IFR si l'avion le permet."}
        if cat == "MVFR":
            return {"level": "warn", "text": f"Conditions marginales (plafond {ceiling or '?'} ft) : reste prudent, "
                                            f"intègre directement pour {rw} et garde un terrain de dégagement."}
        return {"level": "good", "text": f"Conditions VFR : intégration dans le circuit pour {rw} (tour de piste main gauche sauf indication)."}
    if cat == "VFR":
        return {"level": "good", "text": f"Approche à vue possible sur {rw}. Une approche ILS ou RNP reste conseillée pour la stabilisation."}
    if cat == "MVFR":
        return {"level": "good", "text": f"Approche aux instruments conseillée sur {rw} (ILS si disponible, sinon RNP)."}
    if cat == "IFR":
        return {"level": "warn", "text": f"Plafond {ceiling or '?'} ft, visibilité {vis if vis is not None else '?'} SM : "
                                         f"approche de précision (ILS) obligatoire sur {rw}, minimums CAT I autour de 200 ft."}
    return {"level": "bad", "text": f"Conditions sous les minimums CAT I (plafond {ceiling or '?'} ft) : ILS CAT II/III seulement "
                                    f"si l'avion et la piste le permettent, sinon prévois le dégagement."}


def departure_advice(cond, rules, runway):
    if not cond:
        return {"level": "unknown", "text": "Pas d'observation météo au départ."}
    rw = f"piste {runway['ident']}" if runway else "la piste en service"
    if rules == "VFR" and cond["category"] in ("IFR", "LIFR"):
        return {"level": "bad", "text": f"Conditions {cond['category']} au départ : décollage VFR impossible."}
    if rules == "VFR":
        return {"level": "good", "text": f"Décollage {rw}, sortie du circuit vers ta route."}
    return {"level": "good", "text": f"Décollage {rw} : choisis la SID qui correspond à cette piste et à ta route "
                                     f"(dans SimBrief ou le FMS)."}


# ---------------------------------------------------------------- vents en altitude
def _level(alt_ft):
    best = PRESSURE_LEVELS[0]
    for ft, hpa in PRESSURE_LEVELS:
        if abs(ft - alt_ft) < abs(best[0] - alt_ft):
            best = (ft, hpa)
    return best[1]


async def winds_aloft(points, alt_ft, course):
    """Vent moyen prévu à l'altitude de croisière sur quelques points de la route."""
    hpa = _level(alt_ft)
    params = {
        "latitude": ",".join(f"{p[0]:.3f}" for p in points),
        "longitude": ",".join(f"{p[1]:.3f}" for p in points),
        "hourly": f"wind_speed_{hpa}hPa,wind_direction_{hpa}hPa,temperature_{hpa}hPa",
        "wind_speed_unit": "kn", "forecast_days": 1, "timezone": "GMT",
    }
    data = await _get(OPEN_METEO, params)
    data = data if isinstance(data, list) else [data]
    hour = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:00")
    samples = []
    for d in data:
        h = d.get("hourly") or {}
        times = h.get("time") or []
        i = times.index(hour) if hour in times else 0
        try:
            samples.append((h[f"wind_direction_{hpa}hPa"][i], h[f"wind_speed_{hpa}hPa"][i], h[f"temperature_{hpa}hPa"][i]))
        except (KeyError, IndexError, TypeError):
            continue
    if not samples:
        raise WeatherError("Vents en altitude indisponibles")
    u = sum(s * math.sin(math.radians(d)) for d, s, _ in samples) / len(samples)
    v = sum(s * math.cos(math.radians(d)) for d, s, _ in samples) / len(samples)
    wdir = (math.degrees(math.atan2(u, v)) + 360) % 360
    wspd = math.hypot(u, v)
    head = sum(s * math.cos(math.radians(d - course)) for d, s, _ in samples) / len(samples)
    temp = sum(t for _, _, t in samples) / len(samples)
    return {"level_hpa": hpa, "wdir": round(wdir), "wspd": round(wspd), "headwind": round(head), "temp_c": round(temp)}
