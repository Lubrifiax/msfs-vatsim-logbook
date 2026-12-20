"""Accès aux API VATSIM : historique des connexions, plans de vol, position en direct."""
import re
from datetime import datetime, timezone

import httpx

CORE = "https://api.vatsim.net"
DATAFEED = "https://data.vatsim.net/v3/vatsim-data.json"
SLURPER = "https://slurper.vatsim.net/users/info"
UA = {"User-Agent": "CarnetDeVol/1.0 (self-hosted)"}
ATC_SUFFIX = re.compile(r"_(DEL|GND|TWR|APP|DEP|CTR|FSS|ATIS|OBS|SUP|RMP|FMP|TMU)$", re.I)


class VatsimError(Exception):
    pass


def to_epoch(v):
    if v in (None, ""):
        return None
    if isinstance(v, (int, float)):
        return int(v)
    s = str(v).strip().replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        # fractions de seconde à 7 chiffres renvoyées par certaines API
        m = re.match(r"(.*?\.\d{6})\d*(.*)", s)
        if not m:
            return None
        dt = datetime.fromisoformat(m.group(1) + m.group(2))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return int(dt.timestamp())


def _items(payload):
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict):
        for k in ("items", "results", "data"):
            if isinstance(payload.get(k), list):
                return payload[k]
    return []


def _flatten(item):
    """Certaines réponses imbriquent la connexion dans 'connection_id'."""
    if isinstance(item, dict) and isinstance(item.get("connection_id"), dict):
        inner = dict(item["connection_id"])
        for k, v in item.items():
            if k != "connection_id":
                inner.setdefault(k, v)
        return inner
    return item


def _first(d, *keys):
    for k in keys:
        v = d.get(k)
        if v not in (None, ""):
            return v
    return None


async def _get_paginated(client, url, max_pages=40):
    out, pages = [], 0
    while url and pages < max_pages:
        r = await client.get(url)
        if r.status_code in (401, 403):
            raise VatsimError("Accès refusé par l'API VATSIM (une clé d'API est peut-être nécessaire)")
        if r.status_code == 404:
            raise VatsimError("CID introuvable sur VATSIM")
        if r.status_code >= 400:
            raise VatsimError(f"L'API VATSIM a répondu {r.status_code}")
        payload = r.json()
        out.extend(_items(payload))
        url = payload.get("next") if isinstance(payload, dict) else None
        pages += 1
    return out


def _client(api_key):
    headers = dict(UA)
    if api_key:
        headers["X-API-Key"] = api_key.strip()
    return httpx.AsyncClient(timeout=40, headers=headers, follow_redirects=True)


async def _fetch_first_working(cid, api_key, paths):
    errors = []
    async with _client(api_key) as client:
        for p in paths:
            try:
                return await _get_paginated(client, CORE + p.format(cid=cid))
            except (VatsimError, httpx.HTTPError, ValueError) as e:
                errors.append(str(e))
    raise VatsimError(errors[0] if errors else "API VATSIM indisponible")


async def fetch_history(cid, api_key=""):
    raw = await _fetch_first_working(cid, api_key, [
        "/v2/members/{cid}/history",
        "/api/ratings/{cid}/connections/",
    ])
    sessions = []
    for it in raw:
        it = _flatten(it)
        if not isinstance(it, dict):
            continue
        callsign = str(_first(it, "callsign") or "").upper()
        typ = it.get("type")
        if typ is not None and str(typ) not in ("1",):
            continue
        if not callsign or ATC_SUFFIX.search(callsign):
            continue
        cid_conn = _first(it, "id", "connection_id")
        start = to_epoch(_first(it, "start"))
        if cid_conn is None or start is None:
            continue
        sessions.append({
            "id": str(cid_conn),
            "callsign": callsign,
            "start": start,
            "end": to_epoch(_first(it, "end")),
        })
    return sessions


async def fetch_flightplans(cid, api_key=""):
    raw = await _fetch_first_working(cid, api_key, [
        "/v2/members/{cid}/flightplans",
        "/api/ratings/{cid}/flight_plans/",
    ])
    plans = {}
    for fp in raw:
        if not isinstance(fp, dict):
            continue
        conn = fp.get("connection_id")
        if isinstance(conn, dict):
            conn = conn.get("id")
        if conn is None:
            continue
        plans[str(conn)] = {
            "dep": str(_first(fp, "dep", "departure") or "").upper() or None,
            "arr": str(_first(fp, "arr", "arrival") or "").upper() or None,
            "aircraft": _first(fp, "aircraft", "aircraft_short"),
            "route": _first(fp, "route"),
            "altitude": str(_first(fp, "altitude", "alt") or "") or None,
            "flight_rules": _first(fp, "flight_type", "flighttype", "flight_rules"),
            "remarks": _first(fp, "rmks", "remarks"),
        }
    return plans


async def slurper_status(cid):
    """Renvoie (en_ligne_comme_pilote, callsign) via le petit service 'slurper'."""
    async with httpx.AsyncClient(timeout=15, headers=UA) as client:
        r = await client.get(SLURPER, params={"cid": cid})
    r.raise_for_status()
    for line in r.text.strip().splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) >= 3 and parts[0] == str(cid) and parts[2].lower() == "pilot":
            return True, parts[1]
    return False, None


async def datafeed_pilot(cid):
    async with httpx.AsyncClient(timeout=30, headers=UA) as client:
        r = await client.get(DATAFEED)
    r.raise_for_status()
    for p in r.json().get("pilots", []):
        if str(p.get("cid")) == str(cid):
            return p
    return None


def aircraft_type(raw):
    """'H/B744/L', 'B738/M-SDE2/LB1' ou 'A20N' -> code OACI du type."""
    if not raw:
        return None
    parts = [p for p in re.split(r"[/\-]", str(raw).upper()) if p]
    for p in parts:
        if re.fullmatch(r"[A-Z][A-Z0-9]{1,3}", p) and not re.fullmatch(r"[A-Z]", p):
            return p
    return parts[0] if parts else None


# ---------------------------------------------------------------- contrôleurs en ligne et ATIS
FACILITY = {1: "FSS", 2: "DEL", 3: "GND", 4: "TWR", 5: "APP", 6: "CTR"}
_feed = {"t": 0, "data": None}


async def datafeed(max_age=30):
    import time
    if _feed["data"] is not None and time.time() - _feed["t"] < max_age:
        return _feed["data"]
    async with httpx.AsyncClient(timeout=30, headers=UA) as client:
        r = await client.get(DATAFEED)
    r.raise_for_status()
    _feed.update(t=time.time(), data=r.json())
    return _feed["data"]


RWY_RE = re.compile(r"(?:(?:RWY|RUNWAY|PISTE)S?\s*(?:IN USE|EN SERVICE|FOR (?:ARR|DEP)[A-Z]*)?\s*[:.]?\s*(\d{2}[LRC]?))"
                    r"|(?:\b(\d{2}[LRC]?)\s+FOR\s+(?:ARR|DEP|LDG|TKOF|LANDING|TAKE))", re.I)


def _atis_info(a):
    text = " ".join(a.get("text_atis") or [])
    rwys = []
    for m in RWY_RE.finditer(text):
        r = (m.group(1) or m.group(2) or "").upper()
        if r and r not in rwys:
            rwys.append(r)
    return {"callsign": a.get("callsign"), "frequency": a.get("frequency"), "code": a.get("atis_code"),
            "text": text, "runways": rwys[:4]}


def atc_for(feed, icaos):
    """Positions en ligne pour les aéroports demandés (+ centres de la même région)."""
    out = {}
    for icao in icaos:
        icao = icao.upper()
        prefix = icao + "_"
        region = icao[:2]
        stations, atis, centres = [], [], []
        for c in feed.get("controllers", []):
            cs = (c.get("callsign") or "").upper()
            fac = FACILITY.get(c.get("facility"))
            if not fac:
                continue
            if cs.startswith(prefix):
                stations.append({"callsign": cs, "type": fac, "frequency": c.get("frequency"), "name": c.get("name")})
            elif fac in ("CTR", "FSS") and cs.startswith(region):
                centres.append({"callsign": cs, "type": fac, "frequency": c.get("frequency")})
        for a in feed.get("atis", []):
            if (a.get("callsign") or "").upper().startswith(prefix):
                atis.append(_atis_info(a))
        order = {"DEL": 0, "GND": 1, "TWR": 2, "APP": 3, "CTR": 4}
        stations.sort(key=lambda s: order.get(s["type"], 9))
        out[icao] = {"stations": stations, "atis": atis, "centres": centres}
    return out


# ---------------------------------------------------------------- où voler maintenant ?
EVENTS_URL = "https://my.vatsim.net/api/v2/events/latest"
_events = {"t": 0, "data": None}


async def events(max_age=900):
    import time
    if _events["data"] is not None and time.time() - _events["t"] < max_age:
        return _events["data"]
    async with httpx.AsyncClient(timeout=20, headers=UA) as client:
        r = await client.get(EVENTS_URL)
    r.raise_for_status()
    items = []
    for e in (r.json() or {}).get("data") or []:
        items.append({
            "id": e.get("id"), "name": e.get("name"), "link": e.get("link"),
            "start": to_epoch(e.get("start_time")), "end": to_epoch(e.get("end_time")),
            "airports": [a.get("icao") for a in e.get("airports") or [] if a.get("icao")],
            "routes": [{"dep": x.get("departure"), "arr": x.get("arrival")} for x in e.get("routes") or []],
            "summary": (e.get("short_description") or "")[:300],
            "banner": e.get("banner"),
        })
    _events.update(t=time.time(), data=items)
    return items


def online_airports(feed):
    """Aéroports avec au moins une position de contrôle en ligne (prévol, sol, tour, approche)."""
    out = {}
    for c in feed.get("controllers", []):
        fac = FACILITY.get(c.get("facility"))
        if fac not in ("DEL", "GND", "TWR", "APP"):
            continue
        cs = (c.get("callsign") or "").upper()
        icao = cs.split("_")[0]
        if not re.fullmatch(r"[A-Z]{4}", icao):
            continue
        a = out.setdefault(icao, {"code": icao, "positions": [], "atis": None})
        a["positions"].append({"type": fac, "callsign": cs, "frequency": c.get("frequency")})
    for a in feed.get("atis", []):
        icao = (a.get("callsign") or "").upper().split("_")[0]
        if icao in out:
            out[icao]["atis"] = _atis_info(a)
    order = {"DEL": 0, "GND": 1, "TWR": 2, "APP": 3}
    for a in out.values():
        a["positions"].sort(key=lambda p: order.get(p["type"], 9))
        a["types"] = sorted({p["type"] for p in a["positions"]}, key=lambda t: order[t])
    return out
