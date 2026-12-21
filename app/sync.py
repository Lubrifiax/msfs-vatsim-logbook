"""Tâches de fond : récupération SimBrief, historique VATSIM, suivi en direct."""
import asyncio
import logging
import time

from . import airports, db, fpl, simbrief, vatsim

log = logging.getLogger("carnet")

STATUS = {
    "simbrief": {"last": None, "ok": None, "message": None},
    "vatsim": {"last": None, "ok": None, "message": None},
    "live": {"online": False, "callsign": None, "last_check": None, "message": None, "position": None},
}


def _set(key, ok, message):
    STATUS[key].update(last=int(time.time()), ok=ok, message=message)


def store_ofp(content: bytes, source: str):
    data = simbrief.parse_payload(content)
    row = simbrief.normalize(data, source)
    if db.is_deleted(f"ofp:{row['id']}"):
        return row, False
    inserted = db.insert_row("ofps", row) > 0
    if not inserted and (row.get("fpl_text") or row.get("altn")):
        # plan déjà connu (version précédente du carnet) : on complète le plan de vol OACI
        db.execute("UPDATE ofps SET fpl_text=?, altn=?, endurance_s=? WHERE id=?",
                   (row.get("fpl_text"), row.get("altn"), row.get("endurance_s"), row["id"]))
    return row, inserted


async def sync_simbrief():
    s = db.get_settings()
    if not (s["simbrief_username"] or s["simbrief_userid"]):
        _set("simbrief", None, "Non configuré")
        return
    try:
        content = await simbrief.fetch_latest(s["simbrief_username"], s["simbrief_userid"])
        row, inserted = store_ofp(content, "auto")
        msg = f"Nouveau plan archivé : {row['origin']} → {row['dest']}" if inserted \
            else f"Dernier plan déjà archivé ({row['origin']} → {row['dest']})"
        _set("simbrief", True, msg)
    except Exception as e:
        _set("simbrief", False, str(e))
        log.warning("SimBrief : %s", e)


async def sync_vatsim():
    s = db.get_settings()
    cid = s["vatsim_cid"].strip()
    if not cid:
        _set("vatsim", None, "Non configuré")
        return
    try:
        sessions = await vatsim.fetch_history(cid, s["vatsim_api_key"])
        try:
            plans = await vatsim.fetch_flightplans(cid, s["vatsim_api_key"])
        except vatsim.VatsimError as e:
            plans = {}
            log.warning("Plans de vol VATSIM : %s", e)
        rows, gone = [], db.deleted_refs("session:")
        for se in sessions:
            if str(se["id"]) in gone:
                continue
            p = plans.get(se["id"], {})
            dep, arr = fpl.real_codes(p.get("dep"), p.get("arr"), p.get("remarks"))
            rows.append((se["id"], se["callsign"], se["start"], se["end"], dep, arr,
                         p.get("aircraft"), p.get("route"), p.get("altitude"), p.get("flight_rules"), "api",
                         p.get("remarks")))
        db.executemany(
            "INSERT OR REPLACE INTO sessions(id, callsign, start, end, dep, arr, aircraft, route, altitude,"
            " flight_rules, source, remarks) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", rows)
        _set("vatsim", True, f"{len(rows)} sessions pilote, {len(plans)} plans de vol")
    except Exception as e:
        _set("vatsim", False, str(e))
        log.warning("VATSIM : %s", e)


def real_live_codes(callsign, fp):
    """Départ / arrivée du plan VATSIM en direct, sans ZZZZ : remarques DEP/ DEST/, sinon le dernier
    plan généré par le carnet pour cet indicatif (12 h)."""
    dep, arr = fpl.real_codes(fp.get("departure"), fp.get("arrival"), fp.get("remarks"))
    if not (dep and arr):
        g = db.query("SELECT dep, arr FROM generated_fpl WHERE (upper(callsign)=? OR callsign='') AND ts>? ORDER BY ts DESC LIMIT 1",
                     ((callsign or "").upper(), int(time.time()) - 12 * 3600))
        if g and (not dep or g[0]["dep"] == dep) and (not arr or g[0]["arr"] == arr):
            dep, arr = dep or g[0]["dep"], arr or g[0]["arr"]
    return dep, arr


def record_position(p):
    logon = vatsim.to_epoch(p.get("logon_time")) or int(time.time())
    fp = p.get("flight_plan") or {}
    now = int(time.time())
    if db.is_deleted(f"live:{logon}"):
        return
    dep, arr = real_live_codes(p.get("callsign"), fp)
    db.execute(
        "INSERT INTO live_sessions(logon, callsign, dep, arr, aircraft, route, altitude, first_seen, last_seen, remarks)"
        " VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT(logon) DO UPDATE SET callsign=excluded.callsign,"
        " dep=COALESCE(excluded.dep, dep), arr=COALESCE(excluded.arr, arr),"
        " aircraft=COALESCE(excluded.aircraft, aircraft), route=COALESCE(excluded.route, route),"
        " altitude=COALESCE(excluded.altitude, altitude), last_seen=excluded.last_seen,"
        " remarks=COALESCE(excluded.remarks, remarks)",
        (logon, p.get("callsign"), dep, arr,
         fp.get("aircraft_short") or fp.get("aircraft") or None, fp.get("route") or None,
         fp.get("altitude") or None, now, now, fp.get("remarks") or None))
    db.execute("INSERT OR IGNORE INTO track_points(logon, ts, lat, lon, alt, gs, hdg) VALUES(?,?,?,?,?,?,?)",
               (logon, now, p.get("latitude"), p.get("longitude"), p.get("altitude"),
                p.get("groundspeed"), p.get("heading")))
    STATUS["live"].update(online=True, callsign=p.get("callsign"), position={
        "lat": p.get("latitude"), "lon": p.get("longitude"), "alt": p.get("altitude"),
        "gs": p.get("groundspeed"), "hdg": p.get("heading"),
        "dep": dep, "arr": arr, "aircraft": fp.get("aircraft_short"),
    })


async def live_tick():
    """Renvoie le délai avant la prochaine vérification (secondes)."""
    s = db.get_settings()
    cid = s["vatsim_cid"].strip()
    live = STATUS["live"]
    live["last_check"] = int(time.time())
    if not cid or s["live_tracking"] != "1":
        live.update(online=False, callsign=None, position=None, message="Suivi en direct désactivé")
        return 60
    try:
        try:
            online, _ = await vatsim.slurper_status(cid)
        except Exception:
            online = True  # service léger indisponible : on interroge directement le flux complet
        if not online:
            live.update(online=False, callsign=None, position=None, message="Hors ligne")
            return 60
        pilot = await vatsim.datafeed_pilot(cid)
        if not pilot:
            live.update(online=False, callsign=None, position=None, message="Hors ligne")
            return 120
        record_position(pilot)
        live["message"] = "En vol"
        return 30
    except Exception as e:
        live.update(message=f"Erreur : {e}")
        return 120


async def _loop(fn, interval_key, default_min, first_delay=0):
    await asyncio.sleep(first_delay)
    while True:
        try:
            await fn()
        except Exception:
            log.exception("Tâche %s", fn.__name__)
        try:
            minutes = max(1.0, float(db.get_settings().get(interval_key) or default_min))
        except ValueError:
            minutes = default_min
        await asyncio.sleep(minutes * 60)


async def _live_loop():
    await asyncio.sleep(5)
    while True:
        delay = await live_tick()
        await asyncio.sleep(delay)


def start_background():
    return [
        asyncio.create_task(airports.ensure()),
        asyncio.create_task(_loop(sync_simbrief, "simbrief_interval_min", 10, 3)),
        asyncio.create_task(_loop(sync_vatsim, "vatsim_interval_min", 60, 8)),
        asyncio.create_task(_live_loop()),
    ]
