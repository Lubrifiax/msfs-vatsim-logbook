"""Récupération et lecture des plans de vol SimBrief (Navigraph)."""
import hashlib
import json
import time
import xml.etree.ElementTree as ET

import httpx

FETCHER = "https://www.simbrief.com/api/xml.fetcher.php"
UA = {"User-Agent": "CarnetDeVol/1.0 (self-hosted)"}


class SimbriefError(Exception):
    pass


def _xml_to_dict(el):
    children = list(el)
    if not children:
        return (el.text or "").strip()
    out = {}
    for ch in children:
        val = _xml_to_dict(ch)
        if ch.tag in out:
            if not isinstance(out[ch.tag], list):
                out[ch.tag] = [out[ch.tag]]
            out[ch.tag].append(val)
        else:
            out[ch.tag] = val
    return out


def parse_payload(content: bytes) -> dict:
    """Accepte un OFP SimBrief en XML ou en JSON et renvoie un dictionnaire."""
    text = content.strip().lstrip(b"\xef\xbb\xbf")
    if not text:
        raise SimbriefError("Fichier vide")
    try:
        if text[:1] in (b"{", b"["):
            data = json.loads(text)
        else:
            data = _xml_to_dict(ET.fromstring(text))
    except (ValueError, ET.ParseError) as e:
        raise SimbriefError(f"Format illisible : {e}") from e
    if isinstance(data, dict) and isinstance(data.get("OFP"), dict):
        data = data["OFP"]
    if not isinstance(data, dict):
        raise SimbriefError("Ce fichier ne ressemble pas à un OFP SimBrief")
    fetch = data.get("fetch")
    if isinstance(fetch, dict):
        status = str(fetch.get("status") or "")
        if status and status.lower() != "success":
            raise SimbriefError(f"SimBrief : {status}")
    if not isinstance(data.get("origin"), dict) or not isinstance(data.get("destination"), dict):
        raise SimbriefError("Ce fichier ne ressemble pas à un OFP SimBrief")
    return data


def _get(d, *path):
    for p in path:
        if not isinstance(d, dict):
            return None
        d = d.get(p)
    if d in (None, "") or d == {} or d == []:
        return None
    return d


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _int(v):
    n = _num(v)
    return int(n) if n is not None else None


def _str(v):
    return str(v).strip() if isinstance(v, (str, int, float)) and str(v).strip() else None


def normalize(data: dict, source: str) -> dict:
    origin = _get(data, "origin") or {}
    dest = _get(data, "destination") or {}
    general = _get(data, "general") or {}

    o_icao = (_str(origin.get("icao_code")) or "").upper()
    d_icao = (_str(dest.get("icao_code")) or "").upper()
    generated = _int(_get(data, "params", "time_generated")) or int(time.time())

    fixes = []
    o_lat, o_lon = _num(origin.get("pos_lat")), _num(origin.get("pos_long"))
    d_lat, d_lon = _num(dest.get("pos_lat")), _num(dest.get("pos_long"))
    if o_lat is not None and o_lon is not None:
        fixes.append([o_lat, o_lon, _int(origin.get("elevation")) or 0, o_icao, "", "apt", 0])
    raw_fixes = _get(data, "navlog", "fix") or []
    if isinstance(raw_fixes, dict):
        raw_fixes = [raw_fixes]
    for f in raw_fixes:
        if not isinstance(f, dict):
            continue
        lat, lon = _num(f.get("pos_lat")), _num(f.get("pos_long"))
        if lat is None or lon is None:
            continue
        fixes.append([lat, lon, _int(f.get("altitude_feet")) or 0, _str(f.get("ident")) or "",
                      _str(f.get("via_airway")) or "", (_str(f.get("type")) or "").lower(),
                      1 if str(f.get("is_sid_star") or "0") == "1" else 0])
    if d_lat is not None and d_lon is not None:
        if not fixes or fixes[-1][3] != d_icao:
            fixes.append([d_lat, d_lon, _int(dest.get("elevation")) or 0, d_icao, "", "apt", 0])

    req_id = _str(_get(data, "params", "request_id")) or _str(_get(data, "params", "static_id"))
    if not req_id:
        req_id = hashlib.sha1(f"{o_icao}{d_icao}{generated}".encode()).hexdigest()[:16]

    airline = _str(general.get("icao_airline"))
    fnum = _str(general.get("flight_number"))
    callsign = _str(_get(data, "atc", "callsign")) or ((airline or "") + (fnum or "")) or None

    downloads = []
    fd = data.get("fms_downloads")
    if isinstance(fd, dict):
        directory = _str(fd.get("directory")) or ""
        for code, v in fd.items():
            if isinstance(v, dict) and _str(v.get("link")):
                downloads.append({"code": code, "name": _str(v.get("name")) or code.upper(),
                                  "url": directory + v["link"]})

    return {
        "id": req_id,
        "generated_at": generated,
        "sched_out": _int(_get(data, "times", "sched_out")),
        "sched_in": _int(_get(data, "times", "sched_in")),
        "origin": o_icao,
        "dest": d_icao,
        "origin_name": _str(origin.get("name")),
        "dest_name": _str(dest.get("name")),
        "origin_lat": o_lat, "origin_lon": o_lon,
        "dest_lat": d_lat, "dest_lon": d_lon,
        "airline": airline,
        "flight_number": fnum,
        "callsign": callsign,
        "aircraft_icao": _str(_get(data, "aircraft", "icaocode")) or _str(_get(data, "aircraft", "icao_code")),
        "aircraft_name": _str(_get(data, "aircraft", "name")),
        "registration": _str(_get(data, "aircraft", "reg")),
        "route": _str(general.get("route")),
        "cruise_alt": _int(general.get("initial_altitude")),
        "distance_nm": _num(general.get("route_distance")) or _num(general.get("air_distance"))
        or _num(general.get("gc_distance")),
        "ete_s": _int(_get(data, "times", "est_time_enroute")),
        "block_fuel": _num(_get(data, "fuel", "plan_ramp")),
        "trip_fuel": _num(_get(data, "fuel", "enroute_burn")),
        "fuel_units": _str(_get(data, "params", "units")),
        "pax": _int(_get(data, "weights", "pax_count")),
        "cost_index": _str(general.get("costindex")),
        "fixes": json.dumps(fixes, separators=(",", ":")),
        "downloads": json.dumps(downloads, separators=(",", ":")),
        "dep_rwy": _str(origin.get("plan_rwy")),
        "arr_rwy": _str(dest.get("plan_rwy")),
        "fpl_text": _str(_get(data, "atc", "flightplan_text")),
        "altn": (_str(_get(data, "alternate", "icao_code")) or "").upper() or None,
        "endurance_s": _int(_get(data, "times", "endurance")),
        "source": source,
        "imported_at": int(time.time()),
    }


async def fetch_latest(username: str = "", userid: str = "") -> bytes:
    params = {"json": "v2"}
    if userid:
        params["userid"] = userid
    elif username:
        params["username"] = username
    else:
        raise SimbriefError("Aucun alias Navigraph ni Pilot ID SimBrief configuré")
    async with httpx.AsyncClient(timeout=30, headers=UA, follow_redirects=True) as client:
        r = await client.get(FETCHER, params=params)
    if r.status_code >= 400 and not r.content:
        raise SimbriefError(f"SimBrief a répondu {r.status_code}")
    return r.content
