"""Plans de roulage des aéroports, tirés d'OpenStreetMap (pistes, taxiways, aires de stationnement, postes,
points d'arrêt), et calcul du chemin de roulage entre un poste et une piste.

Les données OSM sont celles du monde réel : noms de taxiways et numéros de postes comme sur les cartes VAC/Jeppesen.
Elles sont demandées une fois par aéroport à l'API Overpass puis gardées 30 jours.
"""
import heapq
import json
import math
import re
import time

import httpx

from . import airports, db

OVERPASS = ["https://overpass-api.de/api/interpreter", "https://overpass.kumi.systems/api/interpreter",
            "https://overpass.private.coffee/api/interpreter"]
UA = {"User-Agent": "CarnetDeVol/1.3 (self-hosted logbook; taxi charts)"}
TTL = 30 * 86400
SCHEMA = """
CREATE TABLE IF NOT EXISTS airport_chart(code TEXT PRIMARY KEY, fetched INTEGER, data TEXT);
CREATE TABLE IF NOT EXISTS airport_chart_sim(code TEXT PRIMARY KEY, updated INTEGER, version TEXT, data TEXT);
CREATE TABLE IF NOT EXISTS taxi_requests(code TEXT PRIMARY KEY, requested INTEGER);
"""
SIM_LABEL = "Simulateur (scène MSFS, via Little Navmap)"
TAXI_KT = 15
_MEM = {}          # plans déjà décodés : (table, code, horodatage) -> données


def _load(table, code, stamp, text):
    key = (table, code)
    hit = _MEM.get(key)
    if hit and hit[0] == stamp:
        return hit[1]
    data = json.loads(text)
    if len(_MEM) > 40:
        _MEM.clear()
    _MEM[key] = (stamp, data)
    return data


class ChartError(Exception):
    pass


def init():
    from contextlib import closing
    with closing(db.connect()) as c:
        c.executescript(SCHEMA)
        c.commit()


# ---------------------------------------------------------------- géométrie
def _dist(a, b):
    """Distance en mètres entre deux points (lat, lon), assez précise à l'échelle d'un aéroport."""
    k = math.cos(math.radians((a[0] + b[0]) / 2))
    return math.hypot((a[0] - b[0]) * 111195, (a[1] - b[1]) * 111195 * k)


def _brg(a, b):
    k = math.cos(math.radians(a[0]))
    return (math.degrees(math.atan2((b[1] - a[1]) * k, b[0] - a[0])) + 360) % 360


def _proj(p, a, b):
    """Projection de p sur le segment ab : (point, t, distance en m)."""
    k = math.cos(math.radians(p[0]))
    ax, ay, bx, by, px, py = a[1] * k, a[0], b[1] * k, b[0], p[1] * k, p[0]
    dx, dy = bx - ax, by - ay
    t = 0.0 if dx == dy == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)))
    q = (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)
    return q, t, _dist(p, q)


def _width(tags, default):
    v = str(tags.get("width") or "").strip().lower().replace(",", ".")
    m = re.match(r"([\d.]+)\s*(m|ft|'|)?", v)
    if not m:
        return default
    w = float(m.group(1))
    if m.group(2) in ("ft", "'"):
        w *= 0.3048
    return w if 3 <= w <= 150 else default


def _ref(tags):
    return (tags.get("ref") or tags.get("name") or "").strip()


# ---------------------------------------------------------------- Overpass
def _query(lat, lon, radius):
    return f"""[out:json][timeout:90];
(
  way["aeroway"~"^(runway|taxiway|taxilane|apron|parking_position|stopway|terminal|hangar|helipad|holding_position)$"](around:{radius},{lat},{lon});
  relation["aeroway"~"^(apron|terminal|runway)$"](around:{radius},{lat},{lon});
  node["aeroway"~"^(gate|parking_position|holding_position|helipad|windsock)$"](around:{radius},{lat},{lon});
  way["building"]["building"~"^(terminal|hangar|transportation)$"](around:{radius},{lat},{lon});
);
out geom;"""


async def _overpass(q):
    last = None
    async with httpx.AsyncClient(timeout=120, headers=UA) as client:
        for url in OVERPASS:
            try:
                r = await client.post(url, data={"data": q})
                if r.status_code == 200:
                    return r.json()
                last = f"{url.split('/')[2]} : HTTP {r.status_code}"
            except (httpx.HTTPError, ValueError) as e:
                last = f"{url.split('/')[2]} : {e}"
    raise ChartError(f"OpenStreetMap ne répond pas ({last}). Réessaie dans une minute.")


def _ring(geom):
    return [[round(p["lat"], 7), round(p["lon"], 7)] for p in geom if p]


def process(osm, apt):
    """Transforme la réponse Overpass en plan léger : surfaces, lignes, postes, points d'arrêt et graphe."""
    out = {"code": apt["code"], "name": apt.get("name"), "lat": apt["lat"], "lon": apt["lon"], "elev": apt.get("elev"),
           "runways": [], "runway_areas": [], "taxiways": [], "aprons": [], "buildings": [], "stands": [], "holds": [],
           "helipads": [], "graph": {"nodes": {}, "edges": []}, "source": "OpenStreetMap", "fetched": int(time.time())}
    nodes = out["graph"]["nodes"]
    for el in osm.get("elements", []):
        tags = el.get("tags") or {}
        kind = tags.get("aeroway") or ("terminal" if tags.get("building") in ("terminal", "transportation") else
                                       "hangar" if tags.get("building") == "hangar" else None)
        if el["type"] == "node":
            p = [round(el["lat"], 7), round(el["lon"], 7)]
            if kind in ("gate", "parking_position"):
                out["stands"].append({"ref": _ref(tags), "pos": p, "kind": kind, "osm": el["id"]})
            elif kind == "holding_position":
                out["holds"].append({"ref": _ref(tags), "pos": p, "osm": el["id"]})
            elif kind == "helipad":
                out["helipads"].append({"ref": _ref(tags), "pos": p})
            continue
        if el["type"] == "relation":
            for m in el.get("members", []):
                if m.get("type") == "way" and m.get("role") in ("outer", "") and m.get("geometry"):
                    r = _ring(m["geometry"])
                    if len(r) >= 3:
                        (out["aprons"] if kind == "apron" else out["runway_areas"] if kind == "runway" else out["buildings"]).append(r)
            continue
        geom, ids = el.get("geometry") or [], el.get("nodes") or []
        pts = _ring(geom)
        if len(pts) < 2:
            continue
        closed = len(ids) > 3 and ids[0] == ids[-1]
        area = tags.get("area") == "yes" or (closed and kind in ("apron", "terminal", "hangar", "helipad"))
        if kind in ("apron",) or (area and kind in ("taxiway", "taxilane")):
            out["aprons"].append(pts)
        elif kind in ("terminal", "hangar") or tags.get("building"):
            out["buildings"].append(pts)
        elif kind == "runway" and area:
            out["runway_areas"].append(pts)
        elif kind == "helipad":
            out["helipads"].append({"ref": _ref(tags), "pos": pts[0]})
        elif kind == "holding_position":
            out["holds"].append({"ref": _ref(tags), "pos": pts[len(pts) // 2], "line": pts, "osm": el["id"]})
        elif kind in ("runway", "taxiway", "taxilane", "parking_position", "stopway"):
            ref = _ref(tags)
            if kind == "runway":
                out["runways"].append({"ref": ref, "pts": pts, "width": _width(tags, 45), "surface": tags.get("surface")})
            elif kind == "parking_position":
                out["stands"].append({"ref": ref, "pos": pts[-1], "line": pts, "kind": kind, "osm": el["id"]})
            elif kind != "stopway":
                out["taxiways"].append({"ref": ref, "pts": pts, "width": _width(tags, 18 if kind == "taxiway" else 10),
                                        "kind": kind})
            if kind == "stopway" or len(ids) != len(pts):
                continue
            # graphe de roulage : les voies OSM partagent leurs nœuds aux intersections
            for nid, p in zip(ids, pts):
                nodes[str(nid)] = p
            out["graph"]["edges"].append({"ids": [str(i) for i in ids], "ref": ref, "kind": kind})
    # postes sans nom : on n'affiche que ceux qui en ont un, le reste sert quand même au calcul
    out["stands"].sort(key=lambda s: _natkey(s["ref"]))
    return out


def _natkey(s):
    return [int(x) if x.isdigit() else x for x in re.split(r"(\d+)", s or "~")]


# ---------------------------------------------------------------- plan de la scène MSFS (pont + Little Navmap)
SIM_KIND = {"T": "taxiway", "PT": "taxilane", "P": "parking_position", "R": "runway"}
HOLD_TYPES = {"HS", "IHS", "HSND", "IHSND", "H", "HOLD_SHORT", "ILS_HOLD_SHORT"}


def _stand_ref(name, number, suffix):
    """« GA » + 12 -> A12 ; « G » + 5 -> 5 ; « NP » + 3 -> 3 (nom de poste comme dans MSFS)."""
    name = (name or "").upper()
    letter = name[1] if len(name) == 2 and name[0] == "G" and name[1].isalpha() else ""
    num = "" if number in (None, "", 0, -1) else str(number)
    return f"{letter}{num}{suffix or ''}".strip()


def _chains(segs):
    """Relie bout à bout les tronçons de même nom pour dessiner des lignes continues."""
    left = list(segs)
    out = []
    while left:
        a, b = left.pop()
        line = [a, b]
        grown = True
        while grown:
            grown = False
            for i, (c, d) in enumerate(left):
                if c == line[-1]:
                    line.append(d)
                elif d == line[-1]:
                    line.append(c)
                elif d == line[0]:
                    line.insert(0, c)
                elif c == line[0]:
                    line.insert(0, d)
                else:
                    continue
                left.pop(i)
                grown = True
                break
        out.append(line)
    return out


def from_sim(raw, apt):
    """Données Little Navmap brutes (voir bridge/navsource.py, LittleNavmap.taxi) -> même format que process()."""
    out = {"code": apt["code"], "name": apt.get("name"), "lat": apt.get("lat") or raw["lat"], "lon": apt.get("lon") or raw["lon"],
           "elev": apt.get("elev"), "runways": [], "runway_areas": [], "taxiways": [], "aprons": [], "buildings": [],
           "stands": [], "holds": [], "helipads": [], "graph": {"nodes": {}, "edges": []}, "source": SIM_LABEL,
           "fetched": int(time.time()), "radius_m": 4000}
    ft = 0.3048
    for pn, sn, w, lo1, la1, lo2, la2 in raw.get("runways") or []:
        if None in (lo1, la1, lo2, la2):
            continue
        out["runways"].append({"ref": f"{pn}/{sn}".strip("/"), "pts": [[la1, lo1], [la2, lo2]],
                               "width": max(15, (w or 150) * ft), "surface": None})
    nodes, ids = out["graph"]["nodes"], {}

    def nid(lat, lon):
        k = (round(lat, 6), round(lon, 6))
        if k not in ids:
            ids[k] = f"n{len(ids)}"
            nodes[ids[k]] = [lat, lon]
        return ids[k]

    groups, holds = {}, {}
    for typ, name, w, st, lo1, la1, et, lo2, la2 in raw.get("paths") or []:
        kind = SIM_KIND.get(str(typ or "").upper())
        if not kind or None in (lo1, la1, lo2, la2) or (la1, lo1) == (la2, lo2):
            continue
        a, b = nid(la1, lo1), nid(la2, lo2)
        ref = name or ""
        if kind == "runway":                    # tronçon sur une piste : on lui donne le nom de la piste la plus proche
            mid = ((la1 + la2) / 2, (lo1 + lo2) / 2)
            best = min(out["runways"], key=lambda r: _proj(mid, tuple(r["pts"][0]), tuple(r["pts"][1]))[2], default=None)
            ref = best["ref"] if best else ref
        out["graph"]["edges"].append({"ids": [a, b], "ref": ref, "kind": kind})
        if kind != "runway":
            groups.setdefault((ref, kind, round((w or 0) * ft)), []).append((a, b))
        for t, n in ((st, a), (et, b)):
            if str(t or "").upper() in HOLD_TYPES and kind != "runway":
                holds.setdefault(n, ref)
    for (ref, kind, w), segs in groups.items():
        for line in _chains(segs):
            out["taxiways"].append({"ref": ref if kind != "parking_position" else "", "pts": [nodes[n] for n in line],
                                    "width": max(5, w or (18 if kind == "taxiway" else 10)),
                                    "kind": "taxilane" if kind == "parking_position" else kind})
    out["holds"] = [{"ref": ref, "pos": nodes[n]} for n, ref in holds.items()]
    for typ, name, num, sfx, radius, hdg, jet, lo, la in raw.get("parkings") or []:
        if lo is None or la is None or str(typ or "").upper() in ("V", "FUEL"):
            continue
        out["stands"].append({"ref": _stand_ref(name, num, sfx), "pos": [la, lo],
                              "kind": "gate" if str(typ or "").upper().startswith("G") or jet else "parking_position",
                              "heading": hdg, "radius_m": round((radius or 0) * ft, 1)})
    for flat in raw.get("aprons") or []:
        if len(flat) >= 6:
            out["aprons"].append([[flat[i + 1], flat[i]] for i in range(0, len(flat) - 1, 2)])
    out["stands"].sort(key=lambda s: _natkey(s["ref"]))
    return out


def store_sim(code, raw, version):
    code = code.upper()
    apt = airports.get(code) or {"code": code, "lat": raw.get("lat"), "lon": raw.get("lon")}
    apt = {**apt, "code": code}
    data = from_sim(raw, apt)
    db.execute("INSERT OR REPLACE INTO airport_chart_sim(code, updated, version, data) VALUES(?,?,?,?)",
               (code, int(time.time()), str(version or ""), json.dumps(data, separators=(",", ":"))))
    db.execute("DELETE FROM taxi_requests WHERE code = ?", (code,))
    return data


def sim_missing(code):
    db.execute("INSERT OR REPLACE INTO airport_chart_sim(code, updated, version, data) VALUES(?,?,?,NULL)",
               (code.upper(), int(time.time()), "missing"))
    db.execute("DELETE FROM taxi_requests WHERE code = ?", (code.upper(),))


def requests():
    """Plans demandés au pont (les demandes de plus d'une heure sont abandonnées)."""
    db.execute("DELETE FROM taxi_requests WHERE requested < ?", (int(time.time()) - 3600,))
    return [r["code"] for r in db.query("SELECT code FROM taxi_requests ORDER BY requested LIMIT 5")]


def _bridge_lnm_recent():
    m = {r["key"]: r["value"] for r in db.query("SELECT key, value FROM nav_meta WHERE key IN ('bridge_seen', 'bridge_source')")}
    return m.get("bridge_source") == "lnm" and time.time() - int(m.get("bridge_seen") or 0) < 300


async def chart_any(code, source="auto", refresh=False):
    """Plan à afficher : celui de la scène MSFS s'il existe (ou s'il est demandé), sinon OpenStreetMap."""
    code = code.upper()
    row = db.query("SELECT updated, version, data FROM airport_chart_sim WHERE code = ?", (code,))
    sim = _load("sim", code, row[0]["updated"], row[0]["data"]) if row and row[0]["data"] else None
    sim_missing_recent = bool(row and not row[0]["data"] and time.time() - row[0]["updated"] < 86400)
    pending = False
    if (sim is None or refresh) and not sim_missing_recent and _bridge_lnm_recent():
        db.execute("INSERT OR IGNORE INTO taxi_requests(code, requested) VALUES(?, ?)", (code, int(time.time())))
        pending = True
    osm, osm_err = None, None
    if source == "osm" or (source == "auto" and sim is None) or refresh:
        try:
            osm = await chart(code, refresh)
        except ChartError as e:
            osm_err = str(e)
    data = sim if (sim is not None and source != "osm") else osm
    if data is None:
        if pending:
            raise ChartError(f"{osm_err or 'Plan OpenStreetMap indisponible.'} Le plan de la scène MSFS est demandé au pont : "
                             "réessaie dans une demi-minute.")
        raise ChartError(osm_err or f"Pas de plan pour {code}.")
    key = "sim" if data is sim else "osm"
    data = dict(data)
    data["sources"] = [x for x, ok in (("sim", sim is not None), ("osm", True)) if ok]
    data["source_key"] = key
    data["sim_pending"] = pending and sim is None
    return data


async def chart(code, refresh=False):
    code = code.upper()
    apt = airports.get(code)
    if not apt or apt.get("lat") is None:
        raise ChartError(f"Aéroport {code} inconnu.")
    row = db.query("SELECT fetched, data FROM airport_chart WHERE code = ?", (code,))
    if row and not refresh and time.time() - row[0]["fetched"] < TTL:
        return _load("osm", code, row[0]["fetched"], row[0]["data"])
    longest_m = (apt.get("longest_ft") or 3000) * 0.3048
    radius = int(max(1500, min(6000, longest_m * 0.9 + 700)))
    try:
        osm = await _overpass(_query(apt["lat"], apt["lon"], radius))
    except ChartError:
        if row:                                   # vieux plan plutôt que rien
            return json.loads(row[0]["data"])
        raise
    data = process(osm, apt)
    data["radius_m"] = radius
    db.execute("INSERT OR REPLACE INTO airport_chart(code, fetched, data) VALUES(?, ?, ?)",
               (code, int(time.time()), json.dumps(data, separators=(",", ":"))))
    return data


def public(data):
    """Ce que la page dessine (sans le graphe brut)."""
    out = {k: v for k, v in data.items() if k != "graph"}
    apt = airports.get(data["code"]) or {}
    out["country"] = apt.get("country")
    return out


# ---------------------------------------------------------------- chemin de roulage
COST = {"taxiway": 1.0, "taxilane": 1.15, "parking_position": 1.3, "runway": 6.0}


def _build(data):
    nodes = {k: tuple(v) for k, v in data["graph"]["nodes"].items()}
    adj = {}
    segs = []
    for e in data["graph"]["edges"]:
        f = COST.get(e["kind"], 1.0)
        for a, b in zip(e["ids"], e["ids"][1:]):
            if a not in nodes or b not in nodes:
                continue
            d = _dist(nodes[a], nodes[b])
            adj.setdefault(a, []).append((b, d * f, d, e))
            adj.setdefault(b, []).append((a, d * f, d, e))
            segs.append((a, b, e))
    return nodes, adj, segs


def _snap(p, nodes, segs, adj, tag, kinds=None):
    """Raccroche un point au réseau : nœud virtuel sur le segment le plus proche."""
    best = None
    for a, b, e in segs:
        if kinds and e["kind"] not in kinds:
            continue
        q, t, d = _proj(p, nodes[a], nodes[b])
        if best is None or d < best[0]:
            best = (d, a, b, q, e)
    if not best:
        return None, None
    d, a, b, q, e = best
    nodes[tag] = q
    for n in (a, b):
        dd = _dist(q, nodes[n])
        f = COST.get(e["kind"], 1.0)
        adj.setdefault(tag, []).append((n, dd * f, dd, e))
        adj.setdefault(n, []).append((tag, dd * f, dd, e))
    return tag, d


def _dijkstra(adj, src, dst):
    dist, prev = {src: 0.0}, {}
    pq = [(0.0, src)]
    while pq:
        c, u = heapq.heappop(pq)
        if u == dst:
            break
        if c > dist.get(u, 1e18):
            continue
        for v, w, _, e in adj.get(u, []):
            nc = c + w
            if nc < dist.get(v, 1e18):
                dist[v], prev[v] = nc, (u, e)
                heapq.heappush(pq, (nc, v))
    if dst not in dist:
        return None
    path, u = [], dst
    while u != src:
        p, e = prev[u]
        path.append((p, u, e))
        u = p
    return path[::-1]


def _runway_end(data, ident):
    """Seuil de la piste demandée (« 27L ») et le point opposé, d'après la ligne OSM de la piste."""
    ident = ident.upper().lstrip("0")
    for rw in data["runways"]:
        parts = [x.strip().upper().lstrip("0") for x in re.split(r"[/\-]", rw["ref"] or "") if x.strip()]
        if ident not in parts or len(rw["pts"]) < 2:
            continue
        a, b = tuple(rw["pts"][0]), tuple(rw["pts"][-1])
        num = re.match(r"\d+", ident)
        hdg = int(num.group()) * 10 if num else None
        if hdg is not None:
            diff = abs((_brg(a, b) - hdg + 180) % 360 - 180)
            return (a, b, rw) if diff < 90 else (b, a, rw)
        return (a, b, rw) if parts.index(ident) == 0 else (b, a, rw)
    return None


def _runway_end_from_db(code, ident):
    apt = airports.get(code) or {}
    for rw in apt.get("runways") or []:
        ends = rw.get("ends") or []
        for i, e in enumerate(ends):
            if (e.get("ident") or "").upper().lstrip("0") == ident.upper().lstrip("0") and e.get("lat") is not None \
                    and len(ends) == 2 and ends[1 - i].get("lat") is not None:
                o = ends[1 - i]
                return (e["lat"], e["lon"]), (o["lat"], o["lon"])
    return None


def route(data, start, runway=None, stand=None, target=None):
    """Chemin de roulage du point start (lat, lon) vers l'entrée de la piste, un poste ou un point."""
    nodes, adj, segs = _build(data)
    if not segs:
        raise ChartError("Pas de taxiways cartographiés sur cet aéroport dans OpenStreetMap.")
    taxi_kinds = ("taxiway", "taxilane", "parking_position")
    src, d0 = _snap(tuple(start), nodes, segs, adj, "_start", taxi_kinds)
    goal_label, threshold = None, None
    if runway:
        end = _runway_end(data, runway)
        if end:
            thr, opp, rw_osm = end
        else:
            db_end = _runway_end_from_db(data["code"], runway)
            if not db_end:
                raise ChartError(f"Piste {runway} introuvable sur le plan.")
            (thr, opp), rw_osm = db_end, None
        threshold = thr
        # entrée de piste : nœud commun entre la piste et un taxiway, le plus près du seuil (départ en pleine longueur)
        rw_nodes = set()
        for e in data["graph"]["edges"]:
            if e["kind"] == "runway" and (rw_osm is None or e["ref"] == rw_osm["ref"]):
                rw_nodes.update(e["ids"])
        taxi_nodes = set()
        for e in data["graph"]["edges"]:
            if e["kind"] in taxi_kinds:
                taxi_nodes.update(e["ids"])
        entries = [n for n in rw_nodes & taxi_nodes if n in nodes]
        length = _dist(thr, opp) or 1
        if entries:
            # premier tiers de la piste côté seuil, puis le plus près du seuil
            entries.sort(key=lambda n: (_dist(nodes[n], thr) > length / 3, _dist(nodes[n], thr)))
            dst = entries[0]
        else:
            dst, _ = _snap(thr, nodes, segs, adj, "_goal", taxi_kinds)
        hold = None
        for h in data["holds"]:
            if _dist(tuple(h["pos"]), nodes[dst]) < 120 and (hold is None or _dist(tuple(h["pos"]), nodes[dst]) < hold[0]):
                hold = (_dist(tuple(h["pos"]), nodes[dst]), h)
        goal_label = f"point d'arrêt {hold[1]['ref']} de la piste {runway}" if hold and hold[1]["ref"] \
            else f"point d'arrêt de la piste {runway}"
    elif stand:
        st = next((s for s in data["stands"] if s["ref"].upper() == stand.upper()), None)
        if not st:
            raise ChartError(f"Poste {stand} introuvable sur le plan.")
        dst, _ = _snap(tuple(st["pos"]), nodes, segs, adj, "_goal", taxi_kinds)
        goal_label = f"poste {st['ref']}"
    elif target:
        dst, _ = _snap(tuple(target), nodes, segs, adj, "_goal", taxi_kinds)
        goal_label = "point choisi"
    else:
        raise ChartError("Destination de roulage manquante.")
    path = _dijkstra(adj, src, dst)
    if path is None:
        raise ChartError("Pas de chemin continu sur le plan OpenStreetMap entre ces deux points (taxiways non reliés).")
    coords = [list(start)] + [list(nodes[path[0][0]])] + [list(nodes[v]) for _, v, _ in path]
    # suite des taxiways empruntés, pistes traversées
    rw_of = {}
    for e in data["graph"]["edges"]:
        if e["kind"] == "runway":
            for n in e["ids"]:
                rw_of[n] = e["ref"]
    dest_rw = None
    if runway:
        dest_rw = next((r["ref"] for r in data["runways"] if runway.upper().lstrip("0") in
                        [x.strip().upper().lstrip("0") for x in re.split(r"[/\-]", r["ref"] or "")]), None)
    seq, crossings, dist_m = [], [], 0.0
    for i, (u, v, e) in enumerate(path):
        dist_m += _dist(nodes[u], nodes[v])
        # nœud d'une piste au milieu du chemin : on la traverse
        if v in rw_of and v != dst and rw_of[v] != dest_rw:
            lab = f"la piste {rw_of[v]}" if rw_of[v] else "une piste"
            if lab not in crossings:
                crossings.append(lab)
        name = e["ref"] or ""
        if e["kind"] == "runway":
            lab = f"la piste {name}" if name else "une piste"
            if name != dest_rw and lab not in crossings:
                crossings.append(lab)
            continue
        if e["kind"] == "parking_position":
            continue
        if name and (not seq or seq[-1] != name):
            seq.append(name)
    mins = dist_m / (TAXI_KT * 1852 / 60)
    via = ", ".join(seq) if seq else "les voies de circulation"
    text = f"Roule via {via} jusqu'au {goal_label}"
    if crossings:
        text += " ; tu traverses " + " puis ".join(crossings) + " : attends l'autorisation avant chaque piste"
    return {"coords": [[round(a, 7), round(b, 7)] for a, b in coords], "via": seq, "crossings": crossings,
            "goal": goal_label, "distance_m": round(dist_m), "minutes": max(1, round(mins)), "text": text + ".",
            "snap_m": round(d0 or 0)}


def where(data, pos):
    """Où est l'avion : taxiway le plus proche, poste, piste."""
    p = tuple(pos)
    best = (None, 1e9)
    for t in data["taxiways"]:
        for a, b in zip(t["pts"], t["pts"][1:]):
            d = _proj(p, tuple(a), tuple(b))[2]
            if d < best[1]:
                best = (t, d)
    on_rw = None
    for rw in data["runways"]:
        for a, b in zip(rw["pts"], rw["pts"][1:]):
            if _proj(p, tuple(a), tuple(b))[2] < rw["width"] / 2 + 3:
                on_rw = rw["ref"]
    st = min(data["stands"], key=lambda s: _dist(p, tuple(s["pos"])), default=None)
    st_d = _dist(p, tuple(st["pos"])) if st else 1e9
    out = {"runway": on_rw}
    if st and st_d < 35 and st["ref"]:
        out["stand"] = st["ref"]
    if best[0] and best[1] < 40 and best[0]["ref"]:
        out["taxiway"] = best[0]["ref"]
    return out
