"""Carnet de vol : serveur web et API."""
import asyncio
import csv
import gzip
import io
import json
import logging
import os
import re
import time
import zipfile
from collections import Counter
from contextlib import asynccontextmanager
from datetime import datetime, timezone

from fastapi import Body, FastAPI, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

from . import aircraft, airports, airspace, copilot, db, taxi, flights, fpl, situation, navdb, navplan, planner, sim, sync, terrain, vatsim, weather

def _read_version():
    """Numéro de version : fichier VERSION à la racine du dépôt (le même que le tag vX.Y sur GitHub)."""
    for path in (os.path.join(os.path.dirname(os.path.dirname(__file__)), "VERSION"), "/srv/VERSION"):
        try:
            with open(path, encoding="utf-8") as f:
                return f.read().strip()
        except OSError:
            pass
    return "dev"


VERSION = _read_version()
REPO = "Lubrifiax/msfs-vatsim-logbook"
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
STATIC = os.path.join(os.path.dirname(__file__), "static")
BRIDGE = os.path.join(os.path.dirname(os.path.dirname(__file__)), "bridge", "msfs_bridge.py")


@asynccontextmanager
async def lifespan(app):
    db.init()
    navdb.init()
    airspace.init()
    taxi.init()
    airports.load()
    airports.set_extra(_extra_airports())
    tasks = [] if os.environ.get("DISABLE_BACKGROUND") else sync.start_background()
    if not os.environ.get("DISABLE_BACKGROUND"):
        tasks.append(asyncio.create_task(copilot.backup_loop()))
    yield
    for t in tasks:
        t.cancel()


app = FastAPI(title="Carnet de vol", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/manifest.webmanifest")
def manifest():
    return FileResponse(os.path.join(STATIC, "manifest.webmanifest"), media_type="application/manifest+json")


@app.get("/sw.js")
def service_worker():
    return FileResponse(os.path.join(STATIC, "sw.js"), media_type="text/javascript", headers={"Cache-Control": "no-cache"})


@app.get("/")
def index():
    return FileResponse(os.path.join(STATIC, "index.html"))


# ---------------------------------------------------------------- réglages et état
@app.get("/api/settings")
def get_settings():
    s = db.get_settings()
    key = s.pop("vatsim_api_key")
    s["has_vatsim_api_key"] = bool(key)
    return s


@app.put("/api/settings")
def put_settings(values: dict = Body(...)):
    values = dict(values)
    if values.get("vatsim_api_key") in (None, "") and not values.pop("clear_vatsim_api_key", False):
        values.pop("vatsim_api_key", None)
    for k in ("simbrief_username", "simbrief_userid", "vatsim_cid"):
        if k in values and values[k] is not None:
            values[k] = str(values[k]).strip()
    db.set_settings(values)
    return get_settings()


@app.get("/api/status")
def status():
    counts = db.query("SELECT (SELECT COUNT(*) FROM ofps) ofps, (SELECT COUNT(*) FROM sessions) sessions,"
                      " (SELECT COUNT(*) FROM live_sessions) tracks, (SELECT COUNT(*) FROM track_points) points")[0]
    counts.update(db.query("SELECT (SELECT COUNT(*) FROM sim_sessions WHERE takeoff_ts IS NOT NULL) sim_flights,"
                           " (SELECT COUNT(*) FROM sim_points) sim_points")[0])
    return {**sync.STATUS, "sim": sim.status(), "airports": airports.STATE, "counts": counts, "nav": navdb.status(), "version": VERSION, "repo": REPO}


@app.post("/api/sync/{what}")
async def sync_now(what: str):
    if what == "simbrief":
        await sync.sync_simbrief()
    elif what == "vatsim":
        await sync.sync_vatsim()
    elif what == "live":
        await sync.live_tick()
    elif what == "airports":
        await airports.ensure(force=True)
    else:
        raise HTTPException(404)
    return status()


# ---------------------------------------------------------------- import
@app.post("/api/import")
async def import_files(files: list[UploadFile] = File(...)):
    results = []

    def handle(name, content):
        try:
            row, inserted = sync.store_ofp(content, "import")
            results.append({"file": name, "ok": True, "new": inserted,
                            "message": f"{row['origin']} → {row['dest']}" + ("" if inserted else " (déjà présent)")})
        except Exception as e:
            results.append({"file": name, "ok": False, "message": str(e)})

    for f in files:
        content = await f.read()
        if f.filename.lower().endswith(".zip"):
            try:
                with zipfile.ZipFile(io.BytesIO(content)) as z:
                    for n in z.namelist():
                        if n.lower().endswith((".xml", ".json")) and not n.startswith("__MACOSX"):
                            handle(n, z.read(n))
            except zipfile.BadZipFile:
                results.append({"file": f.filename, "ok": False, "message": "Archive ZIP illisible"})
        else:
            handle(f.filename, content)
    return {"results": results}


# ---------------------------------------------------------------- vols
@app.get("/api/flights")
def list_flights(include_hidden: bool = False):
    return flights.build(include_hidden=include_hidden)


@app.get("/api/flights/{fid}")
def flight_detail(fid: str):
    f = flights.find(fid)
    if not f:
        raise HTTPException(404, "Vol introuvable")
    return {**f, "paths": flights.paths_for(f, detail=True),
            "landings": copilot.landings_for_session(f["sim_session"]) if f.get("sim_session") else []}


@app.patch("/api/flights/{fid}")
def flight_update(fid: str, values: dict = Body(...)):
    if not flights.find(fid):
        raise HTTPException(404, "Vol introuvable")
    cur = db.query("SELECT * FROM overrides WHERE flight_id=?", (fid,))
    status_v = cur[0]["status"] if cur else None
    notes = cur[0]["notes"] if cur else None
    if "status" in values:
        status_v = values["status"] if values["status"] in ("hidden", "flown") else None
    if "notes" in values:
        notes = (values["notes"] or "").strip() or None
    db.execute("INSERT OR REPLACE INTO overrides(flight_id, status, notes) VALUES(?,?,?)", (fid, status_v, notes))
    return flight_detail(fid)


@app.delete("/api/ofps/{oid}")
def delete_ofp(oid: str):
    if not db.execute("DELETE FROM ofps WHERE id=?", (oid,)):
        raise HTTPException(404)
    db.execute("INSERT OR REPLACE INTO deleted(ref, ts) VALUES(?,?)", (f"ofp:{oid}", int(time.time())))
    db.execute("DELETE FROM overrides WHERE flight_id=?", (f"o-{oid}",))
    return {"ok": True}


@app.delete("/api/flights/{fid}")
def flight_delete(fid: str):
    f = flights.find(fid)
    if not f:
        raise HTTPException(404, "Vol introuvable")
    if f["status"] == "inflight":
        raise HTTPException(409, "Ce vol est en cours : attends l'atterrissage pour le supprimer.")
    flights.delete(fid)
    return {"ok": True}


@app.post("/api/flights/delete")
def flights_delete(values: dict = Body(...)):
    done, skipped = 0, 0
    for fid in values.get("ids") or []:
        f = flights.find(str(fid))
        if not f or f["status"] == "inflight":
            skipped += 1
            continue
        flights.delete(f["id"])
        done += 1
    return {"deleted": done, "skipped": skipped}


@app.get("/api/map")
def map_data():
    fl = [f for f in flights.build() if f["status"] != "planned"]
    out, visits = [], {}
    for f in fl:
        p = flights.paths_for(f)
        out.append({k: f[k] for k in ("id", "date", "dep", "arr", "callsign", "aircraft", "kind", "status",
                                      "distance_nm", "duration_s")} | {"paths": p})
        for side in ("dep", "arr"):
            if f[side] and f[f"{side}_lat"] is not None:
                v = visits.setdefault(f[side], {"code": f[side], "name": f[f"{side}_name"],
                                                "lat": f[f"{side}_lat"], "lon": f[f"{side}_lon"],
                                                "country": f[f"{side}_country"], "count": 0})
                v["count"] += 1
    return {"flights": out, "airports": list(visits.values()), "live": sync.STATUS["live"], "sim": sim.status()}


@app.get("/api/stats")
def get_stats(year: int | None = None):
    return flights.stats(year)


@app.get("/api/export.csv")
def export_csv():
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";")
    w.writerow(["Date (UTC)", "Indicatif", "Départ", "Arrivée", "Avion", "Immatriculation", "Compagnie",
                "Durée (min)", "Durée prévue (min)", "Distance (NM)", "Niveau croisière", "Carburant bloc",
                "Unité", "Source", "Statut", "Route", "Notes"])
    for f in flights.build():
        date = datetime.fromtimestamp(f["date"], timezone.utc).strftime("%Y-%m-%d %H:%M") if f["date"] else ""
        w.writerow([date, f["callsign"] or "", f["dep"] or "", f["arr"] or "", f["aircraft"] or "",
                    f["registration"] or "", f["airline"] or "",
                    round(f["duration_s"] / 60) if f["duration_s"] else "",
                    round(f["planned_ete_s"] / 60) if f["planned_ete_s"] else "",
                    f["distance_nm"] or "", f["cruise_alt"] or "", f["block_fuel"] or "", f["fuel_units"] or "",
                    "VATSIM" if f["kind"] == "vatsim" else "SimBrief",
                    {"flown": "Volé", "offline": "Volé hors ligne", "planned": "Planifié"}[f["status"]],
                    f["route"] or "", f["notes"] or ""])
    data = "﻿" + buf.getvalue()
    return StreamingResponse(iter([data]), media_type="text/csv; charset=utf-8",
                             headers={"Content-Disposition": 'attachment; filename="carnet-de-vol.csv"'})


# ---------------------------------------------------------------- Flight Simulator
@app.post("/api/sim/position")
def sim_position(p: dict = Body(...)):
    try:
        float(p["lat"]), float(p["lon"])
    except (KeyError, TypeError, ValueError):
        raise HTTPException(422, "lat et lon sont obligatoires")
    return sim.ingest(p)


@app.post("/api/sim/touchdown")
def sim_touchdown(p: dict = Body(...)):
    try:
        float(p["lat"]), float(p["lon"])
    except (KeyError, TypeError, ValueError):
        raise HTTPException(422, "lat et lon sont obligatoires")
    return sim.touchdown(p)


@app.get("/api/landings")
def landings_list(limit: int = 30):
    return {"items": copilot.recent_landings(min(limit, 200))}


@app.post("/api/bridge/log")
def bridge_log(body: dict = Body(...)):
    copilot.log(body.get("source") or "pont", body.get("level") or "info", body.get("msg") or "")
    return {"ok": True}


@app.get("/api/logs")
def logs_list():
    return {"items": copilot.logs()}


@app.delete("/api/logs")
def logs_clear():
    db.execute("DELETE FROM bridge_log")
    return {"ok": True}


@app.get("/api/diagnostic")
async def diagnostic():
    return await copilot.diagnostic(db.get_settings(), sim.status(), _listener_state(), VERSION)


@app.get("/api/backups")
def backups_list():
    return {"items": copilot.backups(), "dir": copilot.backup_dir()}


@app.post("/api/backups")
def backups_make():
    return copilot.make_backup()


@app.get("/api/backups/{name}")
def backups_get(name: str):
    if not re.fullmatch(r"carnet-[\d-]+\.db", name):
        raise HTTPException(404)
    path = os.path.join(copilot.backup_dir(), name)
    if not os.path.exists(path):
        raise HTTPException(404)
    return FileResponse(path, filename=name, media_type="application/octet-stream")


# ---------------------------------------------------------------- planification
def _visited():
    ap, cty = set(), set()
    for f in flights.build():
        if f["counted"]:
            for side in ("dep", "arr"):
                if f[side]:
                    ap.add(f[side])
                if f[f"{side}_country"]:
                    cty.add(f[f"{side}_country"])
    return ap, cty


@app.get("/api/aircraft")
def aircraft_catalog():
    return {"categories": aircraft.CATEGORIES, "editions": aircraft.EDITIONS, "aircraft": aircraft.CATALOG}


@app.get("/api/planner/context")
def planner_context():
    fl = [f for f in flights.build() if f["counted"]]
    last = fl[0] if fl else None
    ac = Counter(f["aircraft"] for f in fl if f["aircraft"]).most_common(1)
    al = Counter(f["airline"] for f in fl if f["airline"]).most_common(1)
    pos = sim.status()
    near = airports.nearest(pos["position"]["lat"], pos["position"]["lon"], 5) \
        if pos["connected"] and pos["position"] and pos["position"]["on_ground"] else None
    sim_ac = flights.guess_aircraft(pos.get("title")) if pos["connected"] else None
    pick = aircraft.get(sim_ac or (ac[0][0] if ac else "a20n"))
    return {
        "last_arrival": last["arr"] if last else None,
        "sim_airport": near["code"] if near else None,
        "aircraft": pick["id"] if pick["id"] in aircraft.BY_ID else "a20n",
        "airline": al[0][0] if al else None,
        "airports_ready": airports.STATE["count"] > 0,
        "runways_ready": airports.STATE["runways"] > 0,
        "navaids_ready": airports.STATE["navaids"] > 0,
    }


@app.get("/api/planner/suggest")
def planner_suggest(dep: str, aircraft_id: str = Query("a20n", alias="aircraft"), min_h: float = 1.0,
                    max_h: float = 2.5, size: str = "auto", new_airport: bool = False, new_country: bool = False,
                    same_country: bool = False, continent: str = "", count: int = 8, seed: int | None = None,
                    airline: str = ""):
    if size not in ("auto", "large", "medium", "small"):
        raise HTTPException(422, "Taille d'aéroport inconnue")
    spec = aircraft.get(aircraft_id)
    ap, cty = _visited()
    try:
        res = planner.suggest(dep.strip().upper(), spec, min_h, max_h, size, new_airport, new_country,
                              same_country, continent or None, min(count, 20), ap, cty, seed)
    except ValueError as e:
        raise HTTPException(404, str(e))
    for s in res["suggestions"]:
        s["simbrief_url"] = planner.simbrief_url(res["departure"]["code"], s["code"], spec,
                                                 airline.strip().upper() or None)
    return res


def _pair(dep, arr):
    d, a = airports.get(dep.strip()), airports.get(arr.strip())
    if not d or not a:
        raise HTTPException(404, f"Aéroport inconnu : {dep if not d else arr}")
    return d, a


def _rules(spec, rules):
    rules = (rules or "").upper()
    if rules not in ("IFR", "VFR"):
        rules = "IFR" if spec["ifr"] else "VFR"
    return rules


async def _nearby_metars(aps, ms):
    """Petits terrains sans station météo : METAR de l'aéroport équipé le plus proche (moins de 50 NM)."""
    missing = [ap for ap in aps if ap["code"] not in ms]
    if not missing:
        return {}
    cands = {}
    for ap in missing:
        near = []
        for x in airports.all_airports():
            c = x["code"] or ""
            if x is ap or len(c) != 4 or not c[0].isalpha() or x["type"] not in ("large_airport", "medium_airport", "small_airport"):
                continue
            if abs(x["lat"] - ap["lat"]) > 0.9:
                continue
            dist = flights.gc_distance(ap["lat"], ap["lon"], x["lat"], x["lon"])
            if dist <= 50:
                near.append((dist + (0 if x["type"] != "small_airport" else 8), dist, c))
        cands[ap["code"]] = sorted(near)[:10]
    codes = sorted({c for v in cands.values() for _, _, c in v})
    if not codes:
        return {}
    try:
        found = await weather.metars(codes)
    except weather.WeatherError:
        return {}
    out = {}
    for ap in missing:
        for _, dist, c in cands[ap["code"]]:
            if c in found:
                out[ap["code"]] = {**found[c], "nearby": {"code": c, "distance_nm": round(dist)}}
                break
    return out


async def _weather_block(d, a, spec, rules, eta_ts):
    """METAR/TAF au départ et à l'arrivée, pistes et approche conseillées."""
    out = {"ok": False, "message": None, "departure": None, "arrival": None}
    try:
        ms = await weather.metars([d["code"], a["code"]])
        ts = await weather.tafs([d["code"], a["code"]])
        ms.update(await _nearby_metars([d, a], ms))
    except weather.WeatherError as e:
        out["message"] = str(e)
        ms, ts = {}, {}
    for side, ap, when in (("departure", d, time.time()), ("arrival", a, eta_ts)):
        m, t = ms.get(ap["code"]), ts.get(ap["code"])
        cond, temp, source = m, [], "METAR"
        if side == "arrival" and t and eta_ts - time.time() > 2700:
            base, temp = weather.taf_at(t, eta_ts)
            if base and base.get("wspd") is not None:
                cond, source = base, "TAF à l'heure d'arrivée"
        wind = cond or {"wspd": 0, "variable": True}
        rwys = weather.runway_options(ap, wind, spec)
        best = rwys[0] if rwys else None
        advice = weather.departure_advice(cond, rules, best) if side == "departure" \
            else weather.approach_advice(cond, rules, best, spec)
        if m and m.get("nearby") and source == "METAR":
            source = f"METAR de {m['nearby']['code']} à {m['nearby']['distance_nm']} NM"
        out[side] = {"code": ap["code"], "metar": m, "taf": t, "conditions": cond, "source": source if cond else None,
                     "temporary": temp, "runways": rwys[:8], "recommended": best, "advice": advice}
        if m or t:
            out["ok"] = True
    out["updated"] = int(time.time())
    return out


def _procs_block(d, a, rules, dep_rwy, arr_rwy, wx, chosen, approach_wanted):
    pd, pa = navdb.get_procedures(d["code"]), navdb.get_procedures(a["code"])
    procs_d = pd["procedures"] if pd else []
    procs_a = pa["procedures"] if pa else []
    cat = ((wx.get("arrival") or {}).get("conditions") or {}).get("category")
    apps = navdb.approaches(procs_a, arr_rwy, cat)
    app = next((x for x in apps if x["name"] == approach_wanted), apps[0] if apps else None)
    st = navdb.status()
    return {
        "departure": {"available": bool(pd), "source": pd["source"] if pd else None, "runway": dep_rwy,
                      "sids": navdb.procedure_names(procs_d, "SID", dep_rwy),
                      "chosen": chosen.get("sid")},
        "arrival": {"available": bool(pa), "source": pa["source"] if pa else None, "runway": arr_rwy,
                    "stars": navdb.procedure_names(procs_a, "STAR", arr_rwy), "chosen": chosen.get("star"),
                    "approaches": apps, "approach": app, "approach_why": navdb.approach_reason(app, cat)},
        "pending": [c for c in (d["code"], a["code"]) if c in st["pending"]],
        "airways": st["airways"], "bridge_seen": st["bridge_seen"],
    }, procs_d, procs_a


@app.get("/api/planner/analyze")
async def planner_analyze(dep: str, arr: str, aircraft_id: str = Query("a20n", alias="aircraft"),
                          rules: str = "", airline: str = "", depart_in: int = 0, dep_rwy: str = "", arr_rwy: str = "",
                          sid: str = "", star: str = "", approach: str = ""):
    spec = aircraft.get(aircraft_id)
    rules = _rules(spec, rules)
    d, a = _pair(dep, arr)
    depart_ts = time.time() + depart_in * 60
    gc = flights.gc_distance(d["lat"], d["lon"], a["lat"], a["lon"])
    wx = await _weather_block(d, a, spec, rules, depart_ts + (gc / spec["cruise_kt"] + 0.4) * 3600)
    rec_d = (wx["departure"] or {}).get("recommended")
    rec_a = (wx["arrival"] or {}).get("recommended")
    dep_rwy = dep_rwy.strip().upper() or (rec_d["ident"] if rec_d else "")
    arr_rwy = arr_rwy.strip().upper() or (rec_a["ident"] if rec_a else "")

    options = [(k, label, wps, {}) for k, label, wps in navplan.route_options(d, a, spec, rules)]
    procs = None
    if rules == "IFR":
        navdb.request(d["code"], a["code"])
        procs, procs_d, procs_a = _procs_block(d, a, rules, dep_rwy, arr_rwy, wx, {"sid": sid or None, "star": star or None},
                                              approach or None)
        if procs_d or procs_a or procs["airways"]:
            routes = navdb.ifr_routes(d, a, spec, procs_d, procs_a, dep_rwy, arr_rwy, sid or None, star or None) \
                if procs["airways"] else []
            extra = []
            for i, r in enumerate(routes):
                name = " ".join(r["airways"][:4]) + ("…" if len(r["airways"]) > 4 else "")
                label = "Par airways" + (f" {name}" if name else "")
                bits = [x for x in ((r["sid"] or {}).get("name"), (r["star"] or {}).get("name")) if x]
                if bits:
                    label += f" ({' / '.join(bits)})"
                extra.append((f"awy{i}", label, r["waypoints"], {"route": r["route"], "sid": r["sid"], "star": r["star"]}))
            options = extra + options

    analyses = []
    try:
        for key, label, wps, info in options:
            res = await navplan.analyse(d, a, spec, wps)
            res.update(key=key, label=label, route=info.get("route"),
                       sid=(info.get("sid") or {}).get("name"), sid_transition=(info.get("sid") or {}).get("transition"),
                       star=(info.get("star") or {}).get("name"), star_transition=(info.get("star") or {}).get("transition"))
            analyses.append(res)
    except terrain.TerrainError as e:
        raise HTTPException(503, str(e))
    best, why = navplan.pick_recommended(spec, rules, analyses)
    if sid or star:
        chosen_awy = next((i for i, x in enumerate(analyses) if x["key"].startswith("awy")), None)
        if chosen_awy is not None:
            best, why = chosen_awy, "elle suit la SID et la STAR que tu as choisies"
    for i, x in enumerate(analyses):
        x["recommended"] = i == best
    rec = analyses[best]

    aloft = None
    if rec["cruise_alt"] >= 2500:
        pts = [(w["lat"], w["lon"]) for w in rec["waypoints"]]
        sample = [navplan.interpolate(pts[0][0], pts[0][1], pts[-1][0], pts[-1][1], f) for f in (0.25, 0.5, 0.75)]
        try:
            aloft = await weather.winds_aloft(sample, rec["cruise_alt"], rec["course"])
        except weather.WeatherError:
            aloft = None
    for x in analyses:
        gs = spec["cruise_kt"] - (aloft["headwind"] if aloft else 0)
        x["ete_min"] = round((x["distance_nm"] / max(60, gs) + 0.25) * 60)
    warnings = []
    if rules == "VFR":
        for side in ("departure", "arrival"):
            c = (wx[side] or {}).get("conditions")
            if c and c["category"] in ("IFR", "LIFR"):
                warnings.append(f"Météo {c['category']} à {wx[side]['code']} : le VFR n'y est pas possible"
                                + (", passe en IFR." if spec["ifr"] else "."))
    if procs:
        procs["departure"]["recommended"] = rec.get("sid")
        procs["arrival"]["recommended"] = rec.get("star")
    return {
        "departure": airports.public(d), "arrival": airports.public(a), "aircraft": spec, "rules": rules,
        "options": analyses, "recommended_index": best, "recommended_why": why, "winds_aloft": aloft,
        "weather": wx, "weather_warnings": warnings, "depart_in": depart_in, "procedures": procs,
        "dep_rwy": dep_rwy, "arr_rwy": arr_rwy,
        "simbrief_url": planner.simbrief_url(d["code"], a["code"], spec, airline.strip().upper() or None,
                                             origrwy=dep_rwy or None, destrwy=arr_rwy or None),
    }


# ---------------------------------------------------------------- plan de vol OACI (formulaire VATSIM)
@app.get("/api/fpl/route")
def fpl_route(dep: str, arr: str, aircraft_id: str = Query("a20n", alias="aircraft"), rules: str = "", route: str = "",
              alt: int = 0, ete: int = 0, callsign: str = "", offblock: str = "", reg: str = "",
              alternate: str | None = None, remarks: str = "", depart_in: float = 0):
    spec = aircraft.get(aircraft_id)
    rules = _rules(spec, rules)
    d, a = _pair(dep, arr)
    if not ete:
        ete = round((flights.gc_distance(d["lat"], d["lon"], a["lat"], a["lon"]) / max(60, spec["cruise_kt"]) + 0.25) * 60)
    if not offblock and depart_in:
        t = time.gmtime(time.time() + depart_in * 3600)
        offblock = f"{t.tm_hour:02d}{(t.tm_min // 5) * 5:02d}"
    if alternate == "-":
        alternate = ""
    s = db.get_settings()
    out = fpl.build(d, a, spec, rules, route, alt, ete, callsign=callsign or s.get("callsign", ""), offblock=offblock,
                    reg=reg, alternate=alternate, remarks=remarks)
    # garde les vrais codes des terrains : un vol déposé avec ZZZZ les retrouve dans le journal et les stats
    if out.get("departure") == "ZZZZ" or out.get("arrival") == "ZZZZ":
        db.execute("INSERT INTO generated_fpl(ts, callsign, dep, arr) VALUES(?,?,?,?)",
                   (int(time.time()), (out.get("callsign") or "").upper(), d["code"], a["code"]))
    return out


@app.get("/api/fpl/ofp/{oid}")
def fpl_ofp(oid: str):
    rows = db.query("SELECT * FROM ofps WHERE id=?", (oid,))
    if not rows:
        raise HTTPException(404, "Plan SimBrief introuvable")
    o = rows[0]
    if o.get("fpl_text"):
        f = fpl.parse(o["fpl_text"])
        if f:
            if not f["endurance"]:
                f["endurance"] = _ofp_endurance(o, f)
            f["source"] = "SimBrief"
            return f
    d, a = airports.get(o["origin"]), airports.get(o["dest"])
    if not d or not a:
        raise HTTPException(404, "Aéroport du plan inconnu")
    spec = aircraft.get(o.get("aircraft_icao") or "a20n")
    f = fpl.build(d, a, spec, "IFR", o.get("route") or "", o.get("cruise_alt") or 0, (o.get("ete_s") or 0) / 60 or 60,
                  callsign=o.get("callsign") or "", reg=o.get("registration") or "", alternate=o.get("altn"),
                  endurance_min=(o["endurance_s"] / 60) if o.get("endurance_s") else None)
    if o.get("endurance_s") or (o.get("block_fuel") and o.get("trip_fuel")):
        f["endurance"] = _ofp_endurance(o, f)
        f["text"] = fpl.to_text(f)
    f["source"] = "reconstitué depuis le plan SimBrief"
    return f


def _ofp_endurance(o, f):
    """Autonomie : celle de SimBrief, sinon carburant embarqué ÷ consommation moyenne du vol,
    sinon durée du vol + dégagement + 45 minutes de réserve."""
    if o.get("endurance_s"):
        return fpl.hhmm(o["endurance_s"] / 60)
    ete_min = (o.get("ete_s") or 0) / 60 or fpl.ete_minutes(f.get("enroute"))
    if o.get("block_fuel") and o.get("trip_fuel") and ete_min:
        flow = o["trip_fuel"] / ete_min                       # carburant par minute pendant le vol
        if flow > 0:
            return fpl.hhmm((o["block_fuel"] / flow) // 5 * 5)
    return fpl.hhmm(-(-(ete_min + 75) // 5) * 5) if ete_min else ""


@app.post("/api/fpl/parse")
def fpl_parse(body: dict = Body(...)):
    f = fpl.parse(body.get("text") or "")
    if not f:
        raise HTTPException(422, "Texte non reconnu : un plan OACI commence par « (FPL- » et finit par « ) ».")
    return f


@app.get("/api/flight/situation")
async def flight_situation(lat: float, lon: float, alt: float = 0, ground: bool = False, rules: str = "IFR",
                           dep: str = "", arr: str = "", phase: str = "", hdg: float = 0, gs: float = 0, vs: float = 0,
                           agl: float | None = None):
    """Copilote : qui contacter maintenant, fréquence, transpondeur, espace aérien et terrains autour de l'avion."""
    out = await situation.situation(lat, lon, alt, ground, rules.upper(), dep.upper(), arr.upper(), phase)
    try:
        out["airspace"] = situation.airspace_info(lat, lon, alt, ground, rules.upper(), hdg, gs, vs, agl, out)
    except Exception as e:                      # données d'espaces aériens absentes ou inattendues
        out["airspace"] = {"available": False, "error": str(e)}
    return out


@app.get("/api/weather")
async def get_weather(ids: str):
    codes = [c.strip().upper() for c in ids.split(",") if c.strip()][:10]
    try:
        return {"metars": await weather.metars(codes), "tafs": await weather.tafs(codes), "updated": int(time.time())}
    except weather.WeatherError as e:
        raise HTTPException(503, str(e))


@app.get("/api/flight/live")
async def flight_live(dest: str = "", aircraft_id: str = Query("", alias="aircraft"), rules: str = ""):
    st = sim.status()
    res = {"sim": st, "destination": None}
    a = airports.get(dest) if dest else None
    if a:
        spec = aircraft.get(aircraft_id or flights.guess_aircraft(st.get("title")) or "a20n")
        rules = _rules(spec, rules)
        eta = time.time()
        pos = st.get("position") if st.get("connected") else None
        if pos:
            dist = flights.gc_distance(pos["lat"], pos["lon"], a["lat"], a["lon"])
            eta += dist / max(60, pos.get("gs") or spec["cruise_kt"]) * 3600
            res["distance_nm"] = round(dist)
            res["eta"] = int(eta)
        wx = await _weather_block(a, a, spec, rules, eta)
        res["destination"] = wx["arrival"]
        res["weather_message"] = wx["message"]
        res["rules"] = rules
    return res


@app.get("/api/planner/pln")
async def planner_pln(dep: str, arr: str, aircraft_id: str = Query("a20n", alias="aircraft"), rules: str = "",
                      route: str = "", alt: int | None = None, dep_rwy: str = "", arr_rwy: str = "",
                      sid: str = "", star: str = ""):
    spec = aircraft.get(aircraft_id)
    rules = _rules(spec, rules)
    d, a = _pair(dep, arr)
    opts = navplan.route_options(d, a, spec, rules)
    wps = next((w for k, _, w in opts if k == route), opts[0][2] if opts else [])
    proc_info = {}
    if route.startswith("awy"):
        pd, pa = navdb.get_procedures(d["code"]), navdb.get_procedures(a["code"])
        routes = navdb.ifr_routes(d, a, spec, pd["procedures"] if pd else [], pa["procedures"] if pa else [],
                                  dep_rwy, arr_rwy, sid or None, star or None)
        i = int(route[3:] or 0)
        if i < len(routes):
            wps = routes[i]["waypoints"]
            proc_info = {"sid": (routes[i]["sid"] or {}).get("name"), "star": (routes[i]["star"] or {}).get("name"),
                         "dep_rwy": dep_rwy, "arr_rwy": arr_rwy}
    if alt is None:
        try:
            alt = (await navplan.analyse(d, a, spec, wps))["cruise_alt"]
        except terrain.TerrainError:
            alt = None
    spec = {**spec, "ifr": rules == "IFR"}
    content = planner.make_pln(d, a, spec, wps, alt, proc_info)
    return Response(content, media_type="application/xml",
                    headers={"Content-Disposition": f'attachment; filename="{d["code"]}{a["code"]}.pln"'})


async def _ofp_analysis(o):
    fixes = json.loads(o["fixes"] or "[]")
    d, a = airports.get(o["origin"]), airports.get(o["dest"])
    d = d or {"code": o["origin"], "lat": o["origin_lat"], "lon": o["origin_lon"], "elev": None, "runways": []}
    a = a or {"code": o["dest"], "lat": o["dest_lat"], "lon": o["dest_lon"], "elev": None, "runways": []}
    mid = [f for f in fixes[1:-1]] if len(fixes) > 2 else []
    wps = [{"ident": f[3], "lat": f[0], "lon": f[1], "alt": f[2],
            "via": f[4] if len(f) > 4 else "", "type": f[5] if len(f) > 5 else "",
            "sidstar": f[6] if len(f) > 6 else 0} for f in mid]
    alts = [d.get("elev") or 0] + [w["alt"] for w in wps] + [a.get("elev") or 0]
    spec = aircraft.get(o["aircraft_icao"])
    res = await navplan.analyse(d, a, spec, wps, planned_alts=alts)
    sids = [w["via"] for w in wps[:12] if w["sidstar"] and w["via"]]
    stars = [w["via"] for w in wps[-12:] if w["sidstar"] and w["via"]]
    airways = sorted({w["via"] for w in wps if w["via"] and not w["sidstar"] and w["via"] != "DCT"})
    downloads = json.loads(o.get("downloads") or "[]")
    for dl in downloads:
        dl["msfs"] = dl["code"].lower() in ("mfs", "msfs", "mfs24", "msfs24") or any(
            k in (dl["name"] or "").upper() for k in ("MSFS", "FS2020", "FS2024", "MICROSOFT"))
    res.update(ofp_id=o["id"], origin=o["origin"], dest=o["dest"], route=o["route"], callsign=o["callsign"],
               aircraft_icao=o["aircraft_icao"], cruise_alt=o["cruise_alt"] or res["cruise_alt"],
               generated_at=o["generated_at"], sid=sids[0] if sids else None, star=stars[-1] if stars else None,
               airways=airways, dep_rwy=o.get("dep_rwy"), arr_rwy=o.get("arr_rwy"), downloads=downloads)
    if o.get("ete_s"):
        res["ete_min"] = round(o["ete_s"] / 60)
    if d.get("runways") is not None and a.get("runways") is not None and d.get("name") and a.get("name"):
        wx = await _weather_block(d, a, spec, "IFR", (o["generated_at"] or time.time()) + (o.get("ete_s") or 3600))
        res["weather"] = wx
        tips = []
        for side, planned in (("departure", o.get("dep_rwy")), ("arrival", o.get("arr_rwy"))):
            blk = wx.get(side) or {}
            best = blk.get("recommended")
            if planned and best and blk.get("conditions"):
                match = next((r for r in blk["runways"] if r["ident"] == planned.upper()), None)
                if match and (not match["ok"] or match["headwind"] < -2) and best["ident"] != planned.upper():
                    tips.append(f"{blk['code']} : le plan prévoit la piste {planned} ({match['note']}), "
                                f"le vent actuel favorise la {best['ident']}. Regénère le plan avec cette piste.")
        res["runway_tips"] = tips
    return res


@app.get("/api/ofps/latest")
async def ofp_latest():
    rows = db.query("SELECT * FROM ofps ORDER BY generated_at DESC LIMIT 1")
    if not rows:
        raise HTTPException(404, "Aucun plan SimBrief archivé pour l'instant")
    try:
        return await _ofp_analysis(rows[0])
    except terrain.TerrainError as e:
        raise HTTPException(503, str(e))


@app.get("/api/ofps/{oid}/analysis")
async def ofp_analysis(oid: str):
    rows = db.query("SELECT * FROM ofps WHERE id=?", (oid,))
    if not rows:
        raise HTTPException(404)
    try:
        return await _ofp_analysis(rows[0])
    except terrain.TerrainError as e:
        raise HTTPException(503, str(e))


# ---------------------------------------------------------------- téléchargement du pont
BRIDGE_DIR = os.path.dirname(BRIDGE)


BAT_NAMES = {
    "fr": {"pont": "lancer_pont.bat", "pont-demo": "lancer_pont_demo.bat", "ecoute": "ecouter_atc.bat",
           "ecoute-demo": "ecouter_atc_demo.bat", "readme": "LISEZMOI.txt", "folder": "pont-carnet-de-vol"},
    "en": {"pont": "start_bridge.bat", "pont-demo": "start_bridge_demo.bat", "ecoute": "listen_atc.bat",
           "ecoute-demo": "listen_atc_demo.bat", "readme": "README.txt", "folder": "flight-logbook-bridge"},
}
BAT_TITLES = {
    "fr": {"pont": "Pont Flight Simulator", "pont-demo": "Pont (demonstration)", "ecoute": "Ecoute ATC",
           "ecoute-demo": "Ecoute ATC (demonstration)"},
    "en": {"pont": "Flight Simulator bridge", "pont-demo": "Bridge (demo)", "ecoute": "ATC listener",
           "ecoute-demo": "ATC listener (demo)"},
}


def _bat(mode, url, title=None, lang="fr"):
    """Lanceur Windows : tout le travail (Python, bibliothèques, barres de progression) est fait par
    installer.ps1. Fichier en ASCII pur pour éviter les soucis d'encodage de cmd.exe."""
    title = title or BAT_TITLES[lang][mode]
    if lang == "en":
        head = ["rem Flight logbook - launcher for the gaming PC (readable text file).",
                "rem It runs installer.ps1 (same folder): checks Python, installs the Python libraries",
                "rem from pypi.org for your Windows account (no administrator rights), then starts the",
                "rem Python program. See README.txt.",
                f"title {title} - Flight logbook"]
    else:
        head = ["rem Carnet de vol - lanceur pour le PC de jeu (fichier texte lisible).",
                "rem Il lance installer.ps1 (meme dossier) : verification de Python, installation des bibliotheques",
                "rem Python depuis pypi.org pour ton compte Windows (sans droits administrateur), puis demarrage",
                "rem du programme Python. Voir LISEZMOI.txt.",
                f"title {title} - Carnet de vol"]
    return "\r\n".join(["@echo off"] + head + [
        'cd /d "%~dp0"',
        f'powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0installer.ps1" -Mode {mode} -Url {url} -Version {VERSION} -Lang {lang} %*',
        "if errorlevel 1 pause",
        "",
    ])


def _launcher(url):
    return _bat("pont", url)


def _readme_bridge(base, lang="fr"):
    if lang == "en":
        txt = f"""Flight logbook - files for the gaming PC
========================================

Logbook: {base}

start_bridge.bat        Position, flight data, landing score, SIDs/STARs. Start it before or during the flight.
start_bridge_demo.bat   Demo flight Paris -> Nice, without the simulator.
listen_atc.bat          Transcription of what controllers say (vPilot), shown in the logbook,
                        and dictation of your readbacks (headset microphone) for radio training.
                        Dictation only: listen_atc.bat --dictee-seulement
listen_atc_demo.bat     Sample controller messages, without sound.

What these files do (everything is readable: open them with Notepad)
  - The .bat files run installer.ps1, which:
      1. checks for 64-bit Python 3 (and installs it with winget, Microsoft's package manager, if missing);
      2. installs the needed Python libraries from pypi.org, the official Python repository,
         for your Windows account only. No administrator rights are needed. The details are written
         to install-log.txt;
  - then the Python program in this folder takes over: connection to the logbook, then Flight Simulator
    or listening to the sound. An overall progress bar shows where it is, then a "RUNNING" box tells
    you it works.
  - These programs only contact your logbook ({base}), and for downloads pypi.org (libraries) and
    huggingface.co (speech recognition model of the ATC listener).
    They send nothing on the Internet and do not modify Flight Simulator.
  - To stop: Ctrl+C, or close the window.

Administrator rights are only requested in one case: if Flight Simulator itself runs as administrator.
SimConnect only links two programs of the same level, so the bridge must then run as administrator too.
Start Flight Simulator normally to avoid it. To force administrator mode: start_bridge.bat --admin

If Windows shows "Windows protected your PC": click "More info", then "Run anyway".
Or: right-click the zip > Properties > tick "Unblock" before extracting it.
"""
        return txt.replace("\n", "\r\n")
    txt = f"""Carnet de vol - fichiers pour le PC de jeu
==========================================

Carnet : {base}

lancer_pont.bat         Position, donnees de vol, note d'atterrissage, SID/STAR. A lancer avant ou pendant le vol.
lancer_pont_demo.bat    Vol de demonstration Paris -> Nice, sans le simulateur.
ecouter_atc.bat         Transcription de ce que disent les controleurs (vPilot), affichee dans le carnet,
                        et dictee de tes collations (micro du casque) pour l'entrainement radio.
                        Dictee seule : ecouter_atc.bat --dictee-seulement
ecouter_atc_demo.bat    Messages de controleurs d'exemple, sans son.

Ce que font ces fichiers (tout est lisible : ouvre-les avec le Bloc-notes)
  - Les .bat lancent installer.ps1, qui :
      1. verifie Python 3 64 bits (et l'installe avec winget, le gestionnaire de Microsoft, s'il manque) ;
      2. installe les bibliotheques Python necessaires depuis pypi.org, le depot officiel de Python,
         pour ton compte Windows seulement. Aucun droit administrateur n'est necessaire. Le detail est
         note dans journal-installation.txt ;
  - puis le programme Python du dossier prend la suite : connexion au carnet, puis Flight Simulator
    ou l'ecoute du son. Une barre de progression generale montre ou il en est, puis un encadre
    "EN MARCHE" indique qu'il fonctionne.
  - Ces programmes ne contactent que ton carnet ({base}), et pour les telechargements pypi.org
    (bibliotheques) et huggingface.co (modele de reconnaissance vocale de l'ecoute ATC).
    Ils n'envoient rien sur Internet et ne modifient pas Flight Simulator.
  - Pour arreter : Ctrl+C, ou fermer la fenetre.

Les droits administrateur ne sont demandes que dans un cas : si Flight Simulator tourne lui-meme en
administrateur. SimConnect ne relie que deux programmes de meme niveau, le pont doit alors l'etre aussi.
Lance Flight Simulator normalement pour l'eviter. Pour forcer le mode administrateur : lancer_pont.bat --admin

Si Windows affiche "Windows a protege votre ordinateur" : clic sur "Informations complementaires",
puis "Executer quand meme". Ou : clic droit sur le zip > Proprietes > cocher "Debloquer" avant de l'extraire.
"""
    return txt.replace("\n", "\r\n")


@app.get("/api/bridge/msfs_bridge.py")
def bridge_script():
    return FileResponse(BRIDGE, media_type="text/x-python", filename="msfs_bridge.py")


@app.get("/api/bridge/lancer_pont.bat")
def bridge_launcher(request: Request):
    return Response(_launcher(str(request.base_url).rstrip("/")), media_type="application/octet-stream",
                    headers={"Content-Disposition": 'attachment; filename="lancer_pont.bat"'})


@app.get("/api/bridge/pont.zip")
def bridge_zip(request: Request, lang: str = "fr"):
    """Fichiers du PC de jeu, dans la langue de l'interface (lanceurs, explications et messages)."""
    lang = "en" if lang.lower().startswith("en") else "fr"
    names = BAT_NAMES[lang]
    folder = names["folder"]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        base = str(request.base_url).rstrip("/")
        for mode in ("pont", "pont-demo", "ecoute", "ecoute-demo"):
            z.writestr(f"{folder}/{names[mode]}", _bat(mode, base, lang=lang))
        # PowerShell 5 (Windows) ne lit correctement l'UTF-8 qu'avec la marque BOM
        with open(os.path.join(BRIDGE_DIR, "installer.ps1"), encoding="utf-8") as f:
            ps = f.read().replace("\r\n", "\n").replace("\n", "\r\n")
        z.writestr(f"{folder}/installer.ps1", "\ufeff".encode("utf-8") + ps.encode("utf-8"))
        z.writestr(f"{folder}/{names['readme']}", _readme_bridge(base, lang))
        for name in ("msfs_bridge.py", "navsource.py", "ecouter_atc.py", "console.py", "i18n_en.json"):
            z.write(os.path.join(BRIDGE_DIR, name), f"{folder}/{name}")
    return Response(buf.getvalue(), media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="{folder}.zip"'})


# ---------------------------------------------------------------- données de navigation (pont)
def _extra_airports():
    try:
        return json.loads(db.kv_get("extra_airports") or "{}")
    except ValueError:
        return {}


def _unknown_airports():
    """Codes de départ ou d'arrivée du journal introuvables dans OurAirports, à demander au pont (MSFS).
    Un code que le pont n'a pas trouvé n'est redemandé qu'une semaine plus tard."""
    try:
        missing = json.loads(db.kv_get("extra_airports_missing") or "{}")
    except ValueError:
        missing = {}
    now, out = time.time(), []
    cache = getattr(_unknown_airports, "cache", None)
    if cache and now - cache[0] < 120:
        return [c for c in cache[1] if now - missing.get(c, 0) > 7 * 86400]
    for f in flights.build(include_hidden=True):
        for side in ("dep", "arr"):
            code = f.get(side)
            if code and f.get(f"{side}_lat") is None and code not in out and now - missing.get(code, 0) > 7 * 86400:
                out.append(code)
    _unknown_airports.cache = (now, out[:40])
    return out[:40]


@app.get("/api/nav/requests")
def nav_requests(source: str = ""):
    navdb.set_meta(bridge_seen=int(time.time()), bridge_source=source or "?")
    m = navdb.meta()
    return {"airports": navdb.pending(), "airways_version": m.get("airways_version"),
            "airspace_version": m.get("airspace_version"), "unknown_airports": _unknown_airports(),
            "taxi": taxi.requests()}


@app.post("/api/nav/airspaces")
async def nav_airspaces(request: Request):
    raw = await request.body()
    if request.headers.get("content-encoding") == "gzip" or raw[:2] == b"\x1f\x8b":
        raw = gzip.decompress(raw)
    body = json.loads(raw)
    n = airspace.store(body.get("rows") or [], body.get("source") or "?", body.get("version") or str(int(time.time())))
    return {"ok": True, "count": n}


@app.get("/api/airspace/bbox")
def airspace_bbox(minlat: float, maxlat: float, minlon: float, maxlon: float, classes: str = ""):
    """Contours des espaces aériens visibles sur la carte (GeoJSON)."""
    if maxlat - minlat > 12 or maxlon - minlon > 18:
        return {"type": "FeatureCollection", "features": [], "too_wide": True}
    cls = set(classes.upper().replace(",", "")) if classes else None
    return airspace.bbox_geojson(minlat, maxlat, minlon, maxlon, cls)


@app.get("/api/taxi/near")
def taxi_near(lat: float, lon: float):
    """Aéroport sous l'avion (moins de 6 NM), pour afficher son plan de roulage."""
    a = airports.nearest(lat, lon, 6.0)
    return {"code": a["code"], "name": a.get("name")} if a else {"code": None}


@app.post("/api/nav/taxi")
async def nav_taxi(request: Request):
    """Plan de roulage de la scène MSFS envoyé par le pont (lu dans Little Navmap)."""
    raw = await request.body()
    if request.headers.get("content-encoding") == "gzip" or raw[:2] == b"\x1f\x8b":
        raw = gzip.decompress(raw)
    body = json.loads(raw)
    code = (body.get("code") or "").upper()
    if not code:
        raise HTTPException(400, "code manquant")
    if body.get("found") is False or not body.get("data"):
        taxi.sim_missing(code)
        return {"ok": True, "found": False}
    d = taxi.store_sim(code, body["data"], body.get("version"))
    return {"ok": True, "taxiways": len(d["taxiways"]), "stands": len(d["stands"])}


@app.get("/api/taxi/{code}")
async def taxi_chart(code: str, lat: float | None = None, lon: float | None = None, refresh: bool = False,
                     source: str = "auto"):
    """Plan de roulage de l'aéroport (scène MSFS si le pont l'a envoyé, sinon OpenStreetMap) et position de l'avion."""
    try:
        data = await taxi.chart_any(code, source, refresh)
    except taxi.ChartError as e:
        raise HTTPException(502, str(e))
    out = taxi.public(data)
    if lat is not None and lon is not None:
        out["where"] = taxi.where(data, (lat, lon))
    return out


@app.get("/api/taxi/{code}/where")
async def taxi_where(code: str, lat: float, lon: float, source: str = "auto"):
    """Où est l'avion sur le plan (taxiway, poste, piste) : réponse légère, appelée toutes les quelques secondes."""
    try:
        return taxi.where(await taxi.chart_any(code, source), (lat, lon))
    except taxi.ChartError as e:
        raise HTTPException(502, str(e))


@app.get("/api/taxi/{code}/route")
async def taxi_route(code: str, lat: float, lon: float, runway: str = "", stand: str = "",
                     tlat: float | None = None, tlon: float | None = None, source: str = "auto"):
    """Chemin de roulage depuis une position vers une piste (point d'arrêt), un poste ou un point."""
    try:
        data = await taxi.chart_any(code, source)
        return taxi.route(data, (lat, lon), runway=runway or None, stand=stand or None,
                          target=(tlat, tlon) if tlat is not None and tlon is not None else None)
    except taxi.ChartError as e:
        raise HTTPException(422, str(e))


@app.get("/api/airspace/status")
def airspace_status():
    return airspace.status()


@app.post("/api/nav/airport_info")
def nav_airport_info(body: dict = Body(...)):
    extra = _extra_airports()
    for a in body.get("airports") or []:
        code = (a.get("code") or "").upper()
        try:
            lat, lon = float(a["lat"]), float(a["lon"])
        except (KeyError, TypeError, ValueError):
            continue
        if code and -90 <= lat <= 90 and -180 <= lon <= 180:
            extra[code] = {"code": code, "name": a.get("name") or code, "city": a.get("city"),
                           "country": a["country"] if len(str(a.get("country") or "")) == 2 else None, "lat": lat, "lon": lon, "elev": a.get("elev"), "type": "small_airport", "runways": [],
                           "source": "msfs"}
    db.kv_set("extra_airports", json.dumps(extra))
    airports.set_extra(extra)
    try:
        missing = json.loads(db.kv_get("extra_airports_missing") or "{}")
    except ValueError:
        missing = {}
    for c in body.get("missing") or []:
        missing[str(c).upper()] = int(time.time())
    db.kv_set("extra_airports_missing", json.dumps(missing))
    _unknown_airports.cache = None
    return {"ok": True, "stored": len(extra)}


@app.post("/api/nav/procedures")
def nav_procedures(body: dict = Body(...)):
    icao = (body.get("airport") or "").upper()
    if not icao:
        raise HTTPException(422, "airport manquant")
    navdb.store_procedures(icao, body.get("procedures") or [], body.get("source") or "?", body.get("found", True))
    return {"ok": True, "count": len(body.get("procedures") or [])}


@app.post("/api/nav/airways")
async def nav_airways(request: Request):
    raw = await request.body()
    if request.headers.get("content-encoding") == "gzip" or raw[:2] == b"\x1f\x8b":
        raw = gzip.decompress(raw)
    body = json.loads(raw)
    rows = [tuple(r) for r in body.get("rows") or [] if len(r) == 13]
    navdb.store_airways(rows, body.get("source") or "?", body.get("version") or str(int(time.time())))
    return {"ok": True, "count": len(rows)}


@app.get("/api/nav/geometry")
def nav_geometry(dep: str = "", dep_rwy: str = "", sid: str = "", sid_trans: str = "", arr: str = "", arr_rwy: str = "",
                 star: str = "", star_trans: str = "", approach: str = ""):
    """Tracés des procédures choisies, pour la carte de préparation du vol."""
    d, a = dep.upper(), arr.upper()
    s = navdb.geometry(d, "SID", sid, dep_rwy, sid_trans or None) if sid else None
    st = navdb.geometry(a, "STAR", star, arr_rwy, star_trans or None) if star else None
    join = st["points"][-1]["ident"] if st and st["points"] else None
    if approach == "auto":                         # approche conseillée pour la piste (plan SimBrief)
        pa = navdb.get_procedures(a) if a else None
        apps = navdb.approaches(pa["procedures"], arr_rwy, None) if pa else []
        approach = apps[0]["name"] if apps else ""
    ap = navdb.geometry(a, "APP", approach, arr_rwy, None, join) if approach else None
    stale = [c for c in (d, a) if c and (p := navdb.get_procedures(c)) and navdb._old_format(p["procedures"])]
    if stale:
        navdb.request(*stale)
    return {"sid": s, "star": st, "approach": ap, "refreshing": stale}


@app.get("/api/nav/status")
def nav_status():
    return navdb.status()


@app.get("/api/nav/procedures/{icao}")
def nav_get(icao: str):
    p = navdb.get_procedures(icao)
    if not p:
        navdb.request(icao)
        raise HTTPException(404, "Procédures pas encore reçues : elles arriveront dès que le pont sera lancé.")
    return p


# ---------------------------------------------------------------- vue aéroport (pistes, tour de piste)
@app.get("/api/airport/{icao}")
async def airport_view(icao: str, aircraft_id: str = Query("a20n", alias="aircraft")):
    a = airports.get(icao)
    if not a:
        raise HTTPException(404, f"Aéroport inconnu : {icao}")
    spec = aircraft.get(aircraft_id)
    out = airports.public(a)
    out["aircraft"] = spec
    try:
        ms = await weather.metars([a["code"]])
        ms.update(await _nearby_metars([a], ms))
        m = ms.get(a["code"])
    except weather.WeatherError:
        m = None
    out["metar"] = m
    out["runway_options"] = weather.runway_options(a, m or {"wspd": 0, "variable": True}, spec)
    return out


# ---------------------------------------------------------------- contrôleurs VATSIM en ligne
@app.get("/api/vatsim/atc")
async def vatsim_atc(ids: str):
    codes = [c.strip().upper() for c in ids.split(",") if c.strip()][:6]
    try:
        feed = await vatsim.datafeed()
    except Exception as e:
        raise HTTPException(503, f"Flux VATSIM indisponible : {e}")
    return {"airports": vatsim.atc_for(feed, codes), "updated": int(time.time()),
            "general": feed.get("general", {}).get("update_timestamp")}


@app.get("/api/vatsim/now")
async def vatsim_now(aircraft_id: str = Query("", alias="aircraft"), base: str = ""):
    """Où voler maintenant : terrains contrôlés en ligne, liaisons entre eux, événements à venir."""
    spec = aircraft.get(aircraft_id or "a20n")
    try:
        feed = await vatsim.datafeed()
        online = vatsim.online_airports(feed)
        feed_err = None
    except Exception as e:
        online, feed_err = {}, str(e)
    try:
        evts = [e for e in await vatsim.events() if (e["end"] or 0) > time.time()][:12]
        evt_err = None
    except Exception as e:
        evts, evt_err = [], str(e)
    apts = []
    for code, a in online.items():
        info = airports.get(code)
        if not info:
            continue
        apts.append({**a, "name": info.get("name"), "city": info.get("city"), "country": info.get("country"),
                     "lat": info["lat"], "lon": info["lon"]})
    apts.sort(key=lambda a: (-len(a["types"]), -len(a["positions"])))
    rng = spec.get("range_nm") or 1500
    lo, hi = (40, min(250, rng)) if spec.get("cat") in ("ga", "brousse", "hydro", "heli", "loisir", "historique") else (120, min(900, rng * 0.8))
    pairs = []
    good = [a for a in apts if {"TWR", "APP"} & set(a["types"])]
    for i, x in enumerate(good):
        for y in good[i + 1:]:
            d = flights.gc_distance(x["lat"], x["lon"], y["lat"], y["lon"])
            if lo <= d <= hi:
                pairs.append({"dep": x["code"], "arr": y["code"], "distance_nm": round(d),
                              "score": len(x["positions"]) + len(y["positions"]),
                              "dep_types": x["types"], "arr_types": y["types"]})
    pairs.sort(key=lambda p: -p["score"])
    from_base = []
    b = airports.get(base) if base else None
    if b:
        for a in apts:
            d = flights.gc_distance(b["lat"], b["lon"], a["lat"], a["lon"])
            if a["code"] != b["code"] and lo / 2 <= d <= hi:
                from_base.append({"code": a["code"], "name": a["name"], "distance_nm": round(d), "types": a["types"]})
        from_base.sort(key=lambda a: (-len(a["types"]), a["distance_nm"]))
    for e in evts:
        e["airports_info"] = [{"code": c, "name": (airports.get(c) or {}).get("name")} for c in e["airports"][:6]]
    return {"airports": apts[:40], "pairs": pairs[:10], "from_base": from_base[:8], "base": b["code"] if b else None,
            "events": evts, "range": [lo, hi], "errors": {"feed": feed_err, "events": evt_err}, "updated": int(time.time())}


# ---------------------------------------------------------------- écoute ATC (transcription des contrôleurs)
# Le pont, sur le PC, écoute le son de vPilot, le transcrit avec Whisper et envoie le texte ici.
# Rien n'est jamais renvoyé vers VATSIM : c'est le pilote qui parle.
ATC_KEEP = 500


@app.post("/api/atc/transcript")
def atc_post(body: dict = Body(...)):
    text = " ".join(str(body.get("text") or "").split())[:600]
    if not text:
        raise HTTPException(422, "texte vide")
    ts = int(body.get("ts") or time.time())
    db.execute("INSERT INTO atc_transcripts(ts, text, duration, conf, level, source) VALUES(?,?,?,?,?,?)",
               (ts, text, body.get("duration"), body.get("conf"), body.get("level"), str(body.get("source") or "pont")[:20]))
    db.execute("DELETE FROM atc_transcripts WHERE id <= (SELECT MAX(id) FROM atc_transcripts) - ?", (ATC_KEEP,))
    db.kv_set("listener_seen", int(time.time()))
    return {"ok": True}


@app.get("/api/atc/transcripts")
def atc_list(since_id: int = 0, limit: int = 50):
    rows = db.query("SELECT * FROM atc_transcripts WHERE id > ? ORDER BY id DESC LIMIT ?", (since_id, min(limit, 200)))
    return {"items": rows[::-1], "listener": _listener_state()}


@app.delete("/api/atc/transcripts")
def atc_clear():
    db.execute("DELETE FROM atc_transcripts")
    return {"ok": True}


@app.post("/api/atc/heartbeat")
def atc_heartbeat(body: dict = Body(default={})):
    db.kv_set("listener_seen", int(time.time()))
    db.kv_set("listener_info", {k: body.get(k) for k in ("model", "device", "gpu", "demo") if k in body})
    return {"ok": True, "context": _atc_context()}


# ---------------------------------------------------------------- dictée par le micro du PC (Whisper du pont)
# La page demande une dictée, le pont d'écoute (ecouter_atc) l'enregistre au micro du casque, la transcrit et répond.
DICTATE = {}


@app.post("/api/atc/dictate")
def dictate_start(body: dict = Body(default={})):
    now = time.time()
    for k in [k for k, v in DICTATE.items() if now - v["ts"] > 120]:
        DICTATE.pop(k, None)
    did = f"{int(now * 1000)}"
    DICTATE[did] = {"id": did, "ts": now, "status": "pending", "text": "", "lang": body.get("lang") or "en",
                    "hint": str(body.get("hint") or "")[:200]}
    return {"id": did, "listener": _listener_state()}


@app.get("/api/atc/dictate/next")
def dictate_next():
    """Pour le pont : la plus ancienne demande en attente (moins de 20 s)."""
    db.kv_set("listener_seen", int(time.time()))
    now = time.time()
    for d in sorted(DICTATE.values(), key=lambda x: x["ts"]):
        if d["status"] == "pending" and now - d["ts"] < 20:
            d["status"] = "taken"
            return {"request": {k: d[k] for k in ("id", "lang", "hint")}}
    return {"request": None}


@app.post("/api/atc/dictate/{did}")
def dictate_update(did: str, body: dict = Body(...)):
    d = DICTATE.get(did)
    if not d:
        raise HTTPException(404, "demande inconnue")
    d["status"] = str(body.get("status") or "done")[:12]
    d["text"] = " ".join(str(body.get("text") or "").split())[:400]
    d["conf"] = body.get("conf")
    d["error"] = str(body.get("error") or "")[:200]
    return {"ok": True}


@app.get("/api/atc/dictate/{did}")
def dictate_get(did: str):
    d = DICTATE.get(did)
    if not d:
        raise HTTPException(404, "demande inconnue")
    if d["status"] in ("pending", "taken") and time.time() - d["ts"] > 25:
        d["status"], d["error"] = "error", "Le pont d'écoute n'a pas répondu (ecouter_atc.bat est-il lancé ?)"
    return d


def _listener_state():
    seen = db.kv_get("listener_seen", 0) or 0
    return {"seen": seen, "online": time.time() - seen < 45, "info": db.kv_get("listener_info", {})}


def _atc_context():
    ctx = db.kv_get("atc_context", {}) or {}
    if not ctx.get("callsign"):
        s = db.query("SELECT atc_id FROM sim_sessions WHERE atc_id IS NOT NULL AND atc_id != '' ORDER BY last_seen DESC LIMIT 1")
        o = db.query("SELECT callsign, origin, dest FROM ofps ORDER BY generated_at DESC LIMIT 1")
        if o and o[0]["callsign"]:
            ctx.setdefault("callsign", o[0]["callsign"])
            ctx.setdefault("airports", [o[0]["origin"], o[0]["dest"]])
        elif s:
            ctx.setdefault("callsign", s[0]["atc_id"])
    return ctx


@app.get("/api/atc/context")
def atc_context_get():
    return _atc_context()


@app.put("/api/atc/context")
def atc_context_put(body: dict = Body(...)):
    keep = {} if body.get("replace") else (db.kv_get("atc_context", {}) or {})
    for k in ("callsign", "say", "say_short", "lang"):
        if body.get(k):
            keep[k] = str(body[k])[:60]
    for k in ("airports", "cities", "runways", "procedures", "waypoints", "stations"):
        v = body.get(k)
        if isinstance(v, list):
            keep[k] = [str(x)[:40] for x in v if x][:40]
    keep["updated"] = int(time.time())
    db.kv_set("atc_context", keep)
    return keep
