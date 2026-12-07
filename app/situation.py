"""Situation en vol : qui contacter, sur quelle fréquence, quel code transpondeur, et les pistes autour.

Sources des règles :
- VATSIM : UNICOM 122.800 partout quand personne ne contrôle ; aux États-Unis, au Canada, au Mexique et dans les Caraïbes,
  fréquence CTAF réelle du terrain à moins d'environ 15 NM et sous 5 000 ft (20 NM / 10 000 ft autour des grands aéroports).
- Codes de conspicuité : Europe 7000 en VFR et 2000 en IFR ; États-Unis 1200 en VFR ; Canada 1200 en VFR (1400 au-dessus
  de 12 500 ft), 1000 en IFR sous 18 000 ft et 2000 au-dessus ; Australie 1200 en VFR (espaces E et G), 2000 en IFR
  (espace G). Codes d'urgence mondiaux : 7500, 7600, 7700.
"""
import time

import httpx

from . import airports, airspace, vatsim
from .flights import gc_distance

TRANSCEIVERS_URL = "https://data.vatsim.net/v3/transceivers-data.json"
_tx = {"t": 0, "data": {}}

EUROPE = set("""AL AD AM AT AZ BY BE BA BG HR CY CZ DK EE FI FR GE DE GR HU IS IE IT XK LV LI LT LU MT MD MC ME NL MK NO PL PT RO
SM RS SK SI ES SE CH TR UA GB VA GI FO GL""".split())
CTAF_COUNTRIES = set("""US CA MX PR VI BS BB BZ CU DO HT JM KY TC AG AI AW BQ CW DM GD GP KN LC MQ MS SX TT VC VG BM""".split())
FAC_RANGE = {"DEL": 5, "GND": 5, "TWR": 15, "APP": 60, "CTR": 300, "FSS": 800}
ORDER_GROUND = ["DEL", "GND", "TWR", "APP", "CTR", "FSS"]
ORDER_AIR = ["TWR", "APP", "CTR", "FSS"]
# nom radio des grands terrains, quand il diffère de la commune
RADIO_NAMES = {"LFPG": "De Gaulle", "LFPO": "Orly", "LFPB": "Le Bourget", "LFLL": "Lyon", "LFML": "Marseille", "LFMN": "Nice",
               "LFBO": "Toulouse", "LFBD": "Bordeaux", "LFRS": "Nantes", "LFSB": "Basel", "LFST": "Strasbourg", "LFLC": "Clermont",
               "LFMT": "Montpellier", "LFKJ": "Ajaccio", "LFKB": "Bastia", "LFRB": "Brest", "LFQQ": "Lille", "LFMD": "Cannes",
               "EGLL": "Heathrow", "EGKK": "Gatwick", "EGSS": "Stansted", "EHAM": "Schiphol", "EBBR": "Brussels", "LSGG": "Geneva",
               "LSZH": "Zurich", "LEBL": "Barcelona", "LEMD": "Madrid", "LIRF": "Roma", "LIMC": "Malpensa", "EDDM": "Munich",
               "KJFK": "Kennedy", "KLAX": "Los Angeles", "KSFO": "San Francisco",
               "LFFF": "Paris", "LFMM": "Marseille", "LFBB": "Bordeaux", "LFRR": "Brest", "LFEE": "Reims", "EGTT": "London",
               "EDGG": "Langen", "EDWW": "Bremen", "EDMM": "Munich", "LECM": "Madrid", "LECB": "Barcelona", "LIMM": "Milano",
               "LIRR": "Roma", "LSAS": "Swiss", "EBBU": "Brussels", "EHAA": "Amsterdam"}
NAME_EN = {"DEL": "Delivery", "GND": "Ground", "TWR": "Tower", "APP": "Approach", "CTR": "Control", "FSS": "Radio"}


async def _transceivers():
    if time.time() - _tx["t"] < 60 and _tx["data"]:
        return _tx["data"]
    async with httpx.AsyncClient(timeout=15, headers=vatsim.UA) as c:
        r = await c.get(TRANSCEIVERS_URL)
    r.raise_for_status()
    out = {}
    for item in r.json() or []:
        ts = [t for t in item.get("transceivers") or [] if t.get("latDeg") is not None]
        if ts:
            out[item.get("callsign")] = (sum(t["latDeg"] for t in ts) / len(ts), sum(t["lonDeg"] for t in ts) / len(ts))
    _tx.update(t=time.time(), data=out)
    return out


def transponder(country, rules, alt_ft):
    """Code à afficher quand aucun contrôleur n'en a donné."""
    vfr = rules != "IFR"
    if country in EUROPE:
        return ("7000" if vfr else "2000"), "Europe : 7000 en VFR, 2000 en IFR quand aucun code n'a été donné."
    if country == "US":
        return ("1200" if vfr else "2000"), "États-Unis : 1200 en VFR. En IFR sans contrôleur sur VATSIM, 2000 est l'usage le plus courant."
    if country == "CA":
        if vfr:
            return ("1400" if alt_ft > 12500 else "1200"), "Canada : 1200 en VFR (1400 au-dessus de 12 500 ft)."
        return ("2000" if alt_ft >= 18000 else "1000"), "Canada : en IFR sans code, 1000 sous 18 000 ft et 2000 au-dessus."
    if country == "AU":
        return ("1200" if vfr else "2000"), "Australie : 1200 en VFR (espaces E et G), 2000 en IFR en espace G."
    return ("7000" if vfr else "2000"), "Règle OACI la plus répandue : 7000 en VFR, 2000 en IFR. Vérifie la règle locale (AIP du pays)."


def _nearest_field(lat, lon, max_nm):
    """Aérodrome le plus proche (sans les héliports ni les terrains fermés)."""
    best, best_d = None, max_nm
    dlat = max_nm / 60 + 0.05
    for a in airports.all_airports():
        if abs(a["lat"] - lat) > dlat or a["type"] not in ("large_airport", "medium_airport", "small_airport", "seaplane_base"):
            continue
        d = gc_distance(lat, lon, a["lat"], a["lon"])
        if d < best_d:
            best, best_d = a, d
    return best


def _has_tower(apt):
    """Terrain contrôlé dans la réalité : OurAirports lui connaît une fréquence de tour, de sol ou de délivrance."""
    return any((f.get("type") or "")[:3] in ("TWR", "GND", "DEL", "CLD", "TOW") for f in apt.get("freqs") or [])


def _ctaf(apt):
    for kind in ("CTAF", "UNIC", "A/D", "AFIS"):
        for f in apt.get("freqs") or []:
            if f["type"] == kind:
                return f["mhz"], kind
    return None, None


def _station_name(ctrl, fac):
    prefix = (ctrl.get("callsign") or "").split("_")[0]
    apt = airports.get(prefix) if len(prefix) == 4 else None
    if apt and fac in ("DEL", "GND", "TWR", "APP"):
        if prefix in RADIO_NAMES:
            return f"{RADIO_NAMES[prefix]} {NAME_EN[fac]}"
        city = (apt.get("city") or apt.get("name") or prefix).split("/")[0].split("(")[0].split(",")[0].strip()
        return f"{city} {NAME_EN[fac]}"
    return f"{prefix} {NAME_EN.get(fac, '')}".strip()


async def situation(lat, lon, alt_ft, on_ground, rules="IFR", dep="", arr="", phase=""):
    near = _nearest_field(lat, lon, 60) or _nearest_field(lat, lon, 250)
    near_d = gc_distance(lat, lon, near["lat"], near["lon"]) if near else None
    country = (near or {}).get("country") or ""
    out = {"nearest": None, "country": country, "contact": None, "covering": [], "advisory": None, "transponder": None,
           "airports": [], "errors": []}
    if near:
        out["nearest"] = {"code": near["code"], "name": near["name"], "distance_nm": round(near_d, 1)}
    # contrôleurs qui couvrent la position (position des antennes + portée annoncée par le contrôleur)
    try:
        feed = await vatsim.datafeed()
        tx = await _transceivers()
        cov = []
        for c in feed.get("controllers", []):
            fac = vatsim.FACILITY.get(c.get("facility"))
            if fac not in FAC_RANGE or c.get("callsign") not in tx:
                continue
            plat, plon = tx[c["callsign"]]
            d = gc_distance(lat, lon, plat, plon)
            rng = c.get("visual_range") or FAC_RANGE[fac]
            rng = min(rng, FAC_RANGE[fac] * 2.5)
            if fac in ("DEL", "GND") and not on_ground:
                continue
            if (fac == "TWR" and alt_ft > 6000) or (fac == "APP" and alt_ft > 24500):
                continue                                # une tour ou une approche ne gère pas les avions en croisière
            if d <= rng:
                cov.append({"callsign": c["callsign"], "type": fac, "frequency": c.get("frequency"), "distance_nm": round(d),
                            "name": _station_name(c, fac)})
        order = ORDER_AIR
        if on_ground:
            order = {"taxi_out": ["GND", "TWR", "DEL", "APP", "CTR", "FSS"], "takeoff": ["TWR", "GND", "APP", "CTR", "FSS"],
                     "rollout": ["TWR", "GND", "APP", "CTR", "FSS"], "taxi_in": ["GND", "TWR", "APP", "CTR", "FSS"]}.get(phase, ORDER_GROUND)
        cov.sort(key=lambda x: (order.index(x["type"]) if x["type"] in order else 9, x["distance_nm"]))
        out["covering"] = cov[:6]
        if cov:
            out["contact"] = cov[0]
    except Exception as e:                      # flux VATSIM indisponible
        out["errors"].append(f"VATSIM : {e}")
    # VFR : un centre ou une approche ne gère pas un petit terrain sans tour, et en l'air hors espace
    # contrôlé, l'appeler est facultatif. Le contrôleur reste affiché, mais comme un choix.
    out["controlled_field"] = _has_tower(near) if near else False
    unicom_why = None
    top = out["contact"]
    if top and rules == "VFR" and top["type"] in ("CTR", "FSS", "APP"):
        agl = alt_ft - ((near or {}).get("elev") or 0)
        at_field = near and near_d <= 6 and (on_ground or agl < 2500)
        if at_field and not out["controlled_field"]:
            out["optional"], out["contact"] = top, None
            unicom_why = (f"{near['code']} n'a pas de tour dans la réalité : {top['name']} ne gère pas ce terrain. "
                          f"Annonce-toi sur UNICOM 122.800 pour le roulage, le décollage et le tour de piste. "
                          f"Une fois en l'air, appeler {top['name']} est facultatif en VFR, sauf pour entrer dans un espace contrôlé.")
        elif not on_ground and top["type"] in ("CTR", "FSS"):
            out["contact_optional"] = True
            out["optional_why"] = ("En VFR, contacter le centre est facultatif en espace non contrôlé (classes E et G) : "
                                   "utile pour un suivi radar ou des informations de trafic. Il faut l'appeler et attendre "
                                   "son accord avant d'entrer dans un espace contrôlé (classes B, C, D).")
    # sans contrôleur : UNICOM 122.800, ou CTAF du terrain en Amérique du Nord et aux Caraïbes
    if not out["contact"]:
        adv = {"frequency": "122.800", "name": "UNICOM",
               "why": unicom_why or "Personne ne contrôle ta zone : écoute et annonce-toi sur UNICOM 122.800 (règle VATSIM)."}
        if near and country in CTAF_COUNTRIES:
            big = near["type"] == "large_airport"
            if near_d <= (20 if big else 15) and alt_ft - (near.get("elev") or 0) <= (10000 if big else 5000):
                mhz, kind = _ctaf(near)
                if mhz:
                    adv = {"frequency": mhz, "name": f"CTAF {near['code']}",
                           "why": f"Près de {near['code']} en Amérique du Nord : VATSIM utilise la vraie fréquence CTAF du terrain ({kind}), puis 122.800 plus loin."}
        out["advisory"] = adv
    code, why = transponder(country, rules, alt_ft)
    out["transponder"] = {"code": code, "why": why, "assigned": bool(out["contact"]),
                          "emergency": [["7700", "urgence"], ["7600", "panne radio"], ["7500", "intervention illicite"]]}
    # terrains utiles autour : arrivée, départ, le plus proche, et ceux à moins de 25 NM
    seen, apts = set(), []
    for code_ in (arr, dep, near["code"] if near else None):
        a = airports.get(code_) if code_ else None
        if a and a["code"] not in seen:
            seen.add(a["code"])
            apts.append(a)
    for a in airports.all_airports():
        if len(apts) >= 8:
            break
        if a["code"] in seen or a["type"] not in ("large_airport", "medium_airport", "small_airport") or abs(a["lat"] - lat) > 0.5:
            continue
        if gc_distance(lat, lon, a["lat"], a["lon"]) <= 25 and a["runways"]:
            seen.add(a["code"])
            apts.append(a)
    out["airports"] = [airports.public(a) | {"distance_nm": round(gc_distance(lat, lon, a["lat"], a["lon"]), 1)} for a in apts]
    return out


def airspace_info(lat, lon, alt_ft, on_ground, rules, hdg, gs, vs, agl, sit):
    """Classe de l'espace où se trouve l'avion, la prochaine droit devant, et le réglage radio qui va avec."""
    if not airspace.status()["count"]:
        return {"available": False, "why": "Espaces aériens pas encore reçus : lance le pont avec Little Navmap installé."}
    if not airspace.has_data(lat, lon):
        return {"available": False, "why": "Pas d'espace aérien connu dans cette région."}
    ground = (alt_ft - agl) if agl is not None else 0
    here, nxt = airspace.lookahead(lat, lon, alt_ft, hdg, gs, 0 if on_ground else vs, rules, ground)
    if on_ground:
        nxt = None                              # au sol, le cap ne dit rien de la route qui suivra
    out = {"available": True, "current": {**here, "advice": airspace.advice(here["cls"], rules)}, "next": nxt,
           "note": airspace.VATSIM_NOTE}
    # réglage radio conseillé pour l'espace qui compte (le prochain s'il est proche et plus contraignant)
    target = nxt if nxt and nxt["in_min"] <= 4 and airspace.RANK.get(nxt["cls"], 9) < airspace.RANK.get(here["cls"], 9) else here
    adv = airspace.advice(target["cls"], rules)
    space = target.get("space") or {}
    ctl = sit.get("contact") or sit.get("optional")
    if adv["contact"] and ctl:
        radio = {"frequency": ctl.get("frequency"), "name": ctl.get("name") or ctl.get("callsign"),
                 "why": f"Contrôleur VATSIM en ligne pour cet espace : appelle-le{' avant d’y entrer' if target is nxt else ''}."}
    elif adv["contact"] and space.get("freq"):
        radio = {"frequency": f"{space['freq']:.3f}", "name": space.get("freq_name") or space.get("name"),
                 "why": "Fréquence publiée de l'espace. Personne n'est connecté sur VATSIM : reste en auto-information sur 122.800 tant qu'aucun contrôleur n'apparaît."}
    else:
        adv_r = sit.get("advisory") or {}
        radio = {"frequency": adv_r.get("frequency") or "122.800", "name": adv_r.get("name") or "UNICOM",
                 "why": "Pas de contact obligatoire ici : annonce tes intentions en auto-information."}
    out["radio"] = {**radio, "for": target["cls"], "squawk": (sit.get("transponder") or {}).get("code")}
    return out
