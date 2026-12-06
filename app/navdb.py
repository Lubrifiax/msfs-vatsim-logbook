"""Procédures (SID, STAR, approches) et réseau d'airways fournis par le pont, depuis les données
de navigation de MSFS 2024 (base Little Navmap ou interrogation directe du simulateur).

Le serveur garde une copie : les procédures d'un aéroport sont demandées au pont la première fois
qu'on planifie un vol qui le concerne, puis restent disponibles même simulateur fermé.
"""
import heapq
import json
import math
import time

from . import db
from .flights import gc_distance

SCHEMA = """
CREATE TABLE IF NOT EXISTS nav_airports(airport TEXT PRIMARY KEY, data TEXT, source TEXT, updated INTEGER);
CREATE TABLE IF NOT EXISTS nav_requests(airport TEXT PRIMARY KEY, requested INTEGER);
CREATE TABLE IF NOT EXISTS nav_airway(name TEXT, type TEXT, dir TEXT, minalt INTEGER, maxalt INTEGER,
    f_ident TEXT, f_region TEXT, f_lat REAL, f_lon REAL, t_ident TEXT, t_region TEXT, t_lat REAL, t_lon REAL);
CREATE TABLE IF NOT EXISTS nav_meta(key TEXT PRIMARY KEY, value TEXT);
"""
_graph = {"version": None, "nodes": {}, "adj": {}}
REFRESH_DAYS = 28   # une fois par cycle AIRAC


def init():
    from contextlib import closing
    with closing(db.connect()) as c:
        c.executescript(SCHEMA)
        c.commit()


def meta():
    return {r["key"]: r["value"] for r in db.query("SELECT key, value FROM nav_meta")}


def set_meta(**kv):
    db.executemany("INSERT OR REPLACE INTO nav_meta(key, value) VALUES(?, ?)", [(k, str(v)) for k, v in kv.items()])


# ---------------------------------------------------------------- procédures
def get_procedures(icao):
    rows = db.query("SELECT data, source, updated FROM nav_airports WHERE airport=?", (icao.upper(),))
    if not rows:
        return None
    return {"procedures": json.loads(rows[0]["data"]), "source": rows[0]["source"], "updated": rows[0]["updated"]}


def request(*icaos):
    """Demande au pont les procédures manquantes ou anciennes."""
    now = int(time.time())
    for icao in icaos:
        if not icao:
            continue
        cur = get_procedures(icao)
        if cur and now - cur["updated"] < REFRESH_DAYS * 86400 and not _old_format(cur["procedures"]):
            continue
        db.execute("INSERT OR IGNORE INTO nav_requests(airport, requested) VALUES(?, ?)", (icao.upper(), now))


def _old_format(procs):
    """Données envoyées par un ancien pont : approches sans tracé (il faut les redemander pour la carte)."""
    apps = [p for p in procs if p.get("kind") == "APP"]
    return bool(apps) and all("missed" not in p for p in apps)


def _pts(legs):
    return [{"ident": l.get("ident"), "lat": l["lat"], "lon": l["lon"], "alt_desc": l.get("alt_desc"),
             "alt1": l.get("alt1"), "alt2": l.get("alt2")} for l in legs or [] if l.get("lat") is not None]


def geometry(icao, kind, name, rwy=None, transition=None, join_fix=None):
    """Tracé d'une procédure : liste de points (avec contraintes d'altitude), transition comprise.
    SID : piste → points communs → transition ; STAR : transition → points communs ; APP : transition → finale (+ remise des gaz)."""
    data = get_procedures(icao) if icao else None
    if not data or not name:
        return None
    procs = [p for p in data["procedures"] if p["kind"] == kind and p.get("name") == name]
    if not procs:
        return None
    proc = next((p for p in procs if rwy and runway_match(p.get("runway"), rwy) and p.get("runway")), None) \
        or next((p for p in procs if runway_match(p.get("runway"), rwy)), procs[0])
    legs = _pts(proc.get("legs"))
    trans = proc.get("transitions") or []
    t = next((x for x in trans if transition and x.get("name") == transition), None)
    if not t and kind == "APP" and join_fix:
        t = next((x for x in trans if x.get("legs") and x["legs"][0].get("ident") == join_fix), None)
    tl = _pts(t["legs"]) if t else []
    if kind == "SID":
        path = legs + [p for p in tl if not legs or p["ident"] != legs[-1]["ident"]]
    else:
        path = tl + [p for p in legs if not tl or p["ident"] != tl[-1]["ident"]]
    out = {"kind": kind, "name": name, "runway": proc.get("runway"), "transition": t["name"] if t else None, "points": path}
    if kind == "APP":
        out["missed"] = _pts(proc.get("missed"))
        out["type"] = proc.get("type")
    return out


def pending():
    return [r["airport"] for r in db.query("SELECT airport FROM nav_requests ORDER BY requested LIMIT 20")]


def store_procedures(icao, procedures, source, found=True):
    icao = icao.upper()
    db.execute("DELETE FROM nav_requests WHERE airport=?", (icao,))
    if not found:
        set_meta(**{f"missing_{icao}": int(time.time())})
        return
    db.execute("INSERT OR REPLACE INTO nav_airports(airport, data, source, updated) VALUES(?,?,?,?)",
               (icao, json.dumps(procedures, separators=(",", ":")), source, int(time.time())))


def store_airways(rows, source, version):
    db.execute("DELETE FROM nav_airway")
    db.executemany("INSERT INTO nav_airway VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)", rows)
    set_meta(airways_source=source, airways_version=version, airways_count=len(rows), airways_updated=int(time.time()))
    _graph["version"] = None


def status():
    m = meta()
    n_ap = db.query("SELECT COUNT(*) n FROM nav_airports")[0]["n"]
    return {"airports": n_ap, "pending": pending(), "airways": int(m.get("airways_count", 0) or 0),
            "airways_source": m.get("airways_source"), "airways_version": m.get("airways_version"),
            "airways_updated": int(m["airways_updated"]) if m.get("airways_updated") else None,
            "bridge_seen": int(m["bridge_seen"]) if m.get("bridge_seen") else None,
            "bridge_source": m.get("bridge_source")}


# ---------------------------------------------------------------- choix des procédures
def runway_match(proc_rwy, rwy):
    if not rwy:
        return True
    if not proc_rwy or proc_rwy.upper() in ("ALL", ""):
        return True
    p = proc_rwy.upper().replace("RW", "")
    r = rwy.upper()
    if p == r:
        return True
    if p.endswith("B") and p[:-1] == r.rstrip("LRC"):   # « 27B » = toutes les pistes 27
        return True
    return False


def _exits(proc):
    """Points de sortie d'une SID (ou d'entrée d'une STAR) : fin des segments communs et des transitions."""
    out = []
    legs = [l for l in proc.get("legs", []) if l.get("lat") is not None]
    trans = proc.get("transitions") or []
    if proc["kind"] == "SID":
        if legs:
            out.append({"transition": None, "fix": legs[-1], "legs": legs})
        for t in trans:
            tl = [l for l in t.get("legs", []) if l.get("lat") is not None]
            if tl:
                out.append({"transition": t["name"], "fix": tl[-1], "legs": legs + tl})
    else:
        if legs:
            out.append({"transition": None, "fix": legs[0], "legs": legs})
        for t in trans:
            tl = [l for l in t.get("legs", []) if l.get("lat") is not None]
            if tl:
                out.append({"transition": t["name"], "fix": tl[0], "legs": tl + legs})
    return out


def _path_len(legs, start=None, end=None):
    pts = ([start] if start else []) + [(l["lat"], l["lon"]) for l in legs] + ([end] if end else [])
    return sum(gc_distance(a[0], a[1], b[0], b[1]) for a, b in zip(pts, pts[1:]))


def candidates(procs, kind, rwy, dep, arr, wanted=None, limit=4):
    """SID (ou STAR) possibles pour la piste, classées par cohérence avec la route."""
    out = []
    for p in procs:
        if p["kind"] != kind or not runway_match(p.get("runway"), rwy):
            continue
        if wanted and p["name"] != wanted:
            continue
        for e in _exits(p):
            f = e["fix"]
            if kind == "SID":
                score = _path_len(e["legs"], (dep["lat"], dep["lon"])) + gc_distance(f["lat"], f["lon"], arr["lat"], arr["lon"])
            else:
                score = gc_distance(dep["lat"], dep["lon"], f["lat"], f["lon"]) + _path_len(e["legs"], end=(arr["lat"], arr["lon"]))
            out.append({"name": p["name"], "runway": p.get("runway"), "transition": e["transition"], "fix": f,
                        "legs": e["legs"], "score": score})
    out.sort(key=lambda c: c["score"])
    seen, uniq = set(), []
    for c in out:
        k = (c["name"], c["transition"])
        if k not in seen:
            seen.add(k)
            uniq.append(c)
    return uniq[:limit] if limit else uniq


def procedure_names(procs, kind, rwy):
    return sorted({p["name"] for p in procs if p["kind"] == kind and runway_match(p.get("runway"), rwy)})


APPROACH_ORDER = ["ILS", "GLS", "RNAV", "RNP", "GPS", "LOC", "LDA", "SDF", "VORDME", "VOR", "NDBDME", "NDB"]


def approaches(procs, rwy, category):
    apps = [p for p in procs if p["kind"] == "APP" and (not rwy or runway_match(p.get("runway"), rwy))]

    def rank(p):
        t = (p.get("type") or "").upper()
        i = next((k for k, x in enumerate(APPROACH_ORDER) if t.startswith(x)), 99)
        return (i, p.get("suffix") or "")
    apps.sort(key=rank)
    return [{"name": p["name"], "type": p.get("type"), "runway": p.get("runway"), "suffix": p.get("suffix")} for p in apps]


def approach_reason(app, category):
    if not app:
        return None
    t = (app.get("type") or "").upper()
    if category in ("IFR", "LIFR"):
        return "approche de précision indispensable avec ce plafond" if t.startswith(("ILS", "GLS")) else \
            "pas d'ILS sur cette piste : vérifie que les minimums de cette approche sont compatibles avec la météo"
    if t.startswith(("ILS", "GLS")):
        return "guidage vertical, la plus stable"
    return "meilleure approche disponible sur cette piste"


# ---------------------------------------------------------------- réseau d'airways
def _key(ident, region):
    return f"{ident}|{region or ''}"


def graph():
    m = meta()
    ver = m.get("airways_version")
    if _graph["version"] == ver and _graph["nodes"]:
        return _graph
    nodes, adj = {}, {}
    for r in db.query("SELECT * FROM nav_airway"):
        a, b = _key(r["f_ident"], r["f_region"]), _key(r["t_ident"], r["t_region"])
        nodes[a] = (r["f_lat"], r["f_lon"], r["f_ident"], r["f_region"])
        nodes[b] = (r["t_lat"], r["t_lon"], r["t_ident"], r["t_region"])
        d = gc_distance(r["f_lat"], r["f_lon"], r["t_lat"], r["t_lon"])
        edge = (r["name"], d, r["minalt"] or 0, r["maxalt"] or 0, r["type"] or "B")
        if r["dir"] in (None, "", "N", "F"):
            adj.setdefault(a, []).append((b,) + edge)
        if r["dir"] in (None, "", "N", "B"):
            adj.setdefault(b, []).append((a,) + edge)
    _graph.update(version=ver, nodes=nodes, adj=adj)
    return _graph


def find_node(ident, region, lat, lon, max_nm=8):
    g = graph()
    k = _key(ident, region)
    if k in g["nodes"]:
        return k
    best, bd = None, max_nm
    for key, (la, lo, idt, _) in g["nodes"].items():
        if idt == ident and abs(la - lat) < 1:
            d = gc_distance(lat, lon, la, lo)
            if d < bd:
                best, bd = key, d
    return best


def nodes_near(lat, lon, radius_nm=45, limit=12):
    g = graph()
    out = []
    dl = radius_nm / 60 + 0.1
    for key, (la, lo, _, _) in g["nodes"].items():
        if abs(la - lat) > dl:
            continue
        d = gc_distance(lat, lon, la, lo)
        if d <= radius_nm and key in g["adj"]:
            out.append((d, key))
    out.sort()
    return out[:limit]


def astar(starts, goals, goal_pt, spec, box):
    """starts / goals : {clé: coût initial / coût final}. Renvoie (coût, [(clé, airway d'arrivée)])."""
    g = graph()
    nodes, adj = g["nodes"], g["adj"]
    high = spec["cruise_ft"] >= 24000
    lat_lo, lat_hi, lon_lo, lon_hi = box

    def h(k):
        la, lo = nodes[k][0], nodes[k][1]
        return gc_distance(la, lo, goal_pt[0], goal_pt[1])

    openq, best, prev = [], {}, {}
    for k, c in starts.items():
        if k in nodes:
            best[k] = c
            heapq.heappush(openq, (c + h(k), c, k))
    expanded = 0
    while openq and expanded < 60000:
        f, c, k = heapq.heappop(openq)
        if c > best.get(k, math.inf):
            continue
        if k in goals:
            path, cur = [], k
            while cur in prev:
                p, awy = prev[cur]
                path.append((cur, awy))
                cur = p
            path.append((cur, None))
            path.reverse()
            return c + goals[k], path
        expanded += 1
        for nb, name, d, minalt, maxalt, typ in adj.get(k, ()):
            la, lo = nodes[nb][0], nodes[nb][1]
            if not (lat_lo <= la <= lat_hi and lon_lo <= lo <= lon_hi):
                continue
            if minalt and minalt > spec["ceiling_ft"]:
                continue
            w = d
            if high and typ == "V":
                w *= 1.25
            elif not high and typ == "J":
                w *= 1.25
            nc = c + w + 1.0   # petite pénalité par point : routes plus lisibles
            if nc < best.get(nb, math.inf):
                best[nb] = nc
                prev[nb] = (k, name)
                heapq.heappush(openq, (nc + h(nb), nc, nb))
    return None, None


def route_string(sid, path, star):
    """Chaîne ATC : SID SORTIE AWY POINT AWY ... ENTRÉE STAR."""
    g = graph()
    parts = []
    if sid:
        parts.append(sid["name"])
        if sid.get("transition"):
            parts.append(sid["transition"])
    if path:
        idents = [(g["nodes"][k][2], awy) for k, awy in path]
        parts.append(idents[0][0])
        cur_awy, last = None, idents[0][0]
        for ident, awy in idents[1:]:
            if awy != cur_awy and cur_awy is not None:
                parts += [cur_awy, last]
            cur_awy, last = awy, ident
        if cur_awy:
            parts += [cur_awy, last]
    if star:
        if star.get("transition"):
            parts.append(star["transition"])
        parts.append(star["name"])
    out = []
    for p in parts:
        if not out or out[-1] != p:
            out.append(p)
    return " ".join(out)


def ifr_routes(dep, arr, spec, procs_dep, procs_arr, dep_rwy, arr_rwy, sid_wanted=None, star_wanted=None, max_routes=3):
    """Routes complètes SID + airways + STAR. Renvoie une liste triée par distance."""
    g = graph()
    sids = candidates(procs_dep or [], "SID", dep_rwy, dep, arr, sid_wanted) if procs_dep else []
    stars = candidates(procs_arr or [], "STAR", arr_rwy, dep, arr, star_wanted) if procs_arr else []
    sids = sids or [None]
    stars = stars or [None]
    pad = 4
    box = (min(dep["lat"], arr["lat"]) - pad, max(dep["lat"], arr["lat"]) + pad,
           min(dep["lon"], arr["lon"]) - pad * 1.5, max(dep["lon"], arr["lon"]) + pad * 1.5)
    results = []
    for sid in sids:
        if sid:
            k = find_node(sid["fix"]["ident"], sid["fix"].get("region"), sid["fix"]["lat"], sid["fix"]["lon"])
            starts = {k: 0.0} if k else {}
            sid_len = _path_len(sid["legs"], (dep["lat"], dep["lon"]))
        else:
            starts = {k: d * 1.3 for d, k in nodes_near(dep["lat"], dep["lon"])}
            sid_len = 0.0
        if not starts:
            continue
        for star in stars:
            if star:
                k = find_node(star["fix"]["ident"], star["fix"].get("region"), star["fix"]["lat"], star["fix"]["lon"])
                goals = {k: 0.0} if k else {}
                star_len = _path_len(star["legs"], end=(arr["lat"], arr["lon"]))
                gpt = (star["fix"]["lat"], star["fix"]["lon"])
            else:
                goals = {k: d * 1.3 for d, k in nodes_near(arr["lat"], arr["lon"])}
                star_len = 0.0
                gpt = (arr["lat"], arr["lon"])
            if not goals:
                continue
            if set(starts) & set(goals):
                cost, path = 0.0, [(next(iter(set(starts) & set(goals))), None)]
            else:
                cost, path = astar(starts, goals, gpt, spec, box)
            if path is None:
                continue
            wps = []
            for l in (sid["legs"] if sid else []):
                wps.append({"ident": l["ident"], "type": "SID", "lat": l["lat"], "lon": l["lon"], "region": l.get("region"),
                            "via": sid["name"]})
            for key, awy in path:
                la, lo, idt, reg = g["nodes"][key]
                if wps and wps[-1]["ident"] == idt:
                    continue
                wps.append({"ident": idt, "type": "AWY", "lat": la, "lon": lo, "region": reg, "via": awy or "DCT"})
            for l in (star["legs"] if star else []):
                if wps and wps[-1]["ident"] == l["ident"]:
                    continue
                wps.append({"ident": l["ident"], "type": "STAR", "lat": l["lat"], "lon": l["lon"], "region": l.get("region"),
                            "via": star["name"]})
            total = sid_len + cost + star_len
            awys = []
            for _, awy in path:
                if awy and (not awys or awys[-1] != awy):
                    awys.append(awy)
            results.append({"sid": sid, "star": star, "waypoints": wps, "cost": total, "airways": awys,
                            "route": route_string(sid, path, star)})
    results.sort(key=lambda r: r["cost"])
    out, seen = [], set()
    for r in results:
        sig = (r["sid"]["name"] if r["sid"] else None, tuple(r["airways"]), r["star"]["name"] if r["star"] else None)
        if sig in seen:
            continue
        seen.add(sig)
        out.append(r)
        if len(out) >= max_routes:
            break
    return out
