"""Positions envoyées par le pont Flight Simulator : sessions, décollages et atterrissages."""
import time

from . import airports, db
from .flights import gc_distance

SESSION_GAP = 15 * 60       # au-delà, une nouvelle session commence
TOUCH_AND_GO = 180          # redécollage rapide après un atterrissage
TELEPORT_NM_PER_MIN = 30    # saut de position impossible en vol normal -> nouveau vol

STATE = {"connected": False, "last": None, "position": None, "title": None, "session": None, "wx": None, "fl": None}
FL_KEYS = ("vs", "ias", "agl", "baro", "xpdr", "fuel", "fuel_units", "g", "gear", "gear_retract", "flaps", "eng",
           "lights", "pbrake", "ap", "tas", "com1", "com1_stby")


def _open_session(now, lat=None, lon=None):
    rows = db.query("SELECT * FROM sim_sessions ORDER BY id DESC LIMIT 1")
    if not rows:
        return None
    s = rows[0]
    if now - s["last_seen"] <= SESSION_GAP:
        return s
    # vol en cours interrompu (simulateur en pause, pont relancé…) : on reprend le même vol
    # si l'avion est resté au même endroit, pour ne pas perdre l'atterrissage qui suivra
    if s["takeoff_ts"] and not s["landing_ts"] and lat is not None and now - s["last_seen"] <= 12 * 3600:
        last = _last_point(s["id"])
        if last and gc_distance(last["lat"], last["lon"], lat, lon) < 3:
            return s
    return None


def _new_session(now, p):
    db.execute("INSERT INTO sim_sessions(start, last_seen, title, atc_id) VALUES(?,?,?,?)",
               (now, now, p.get("title"), p.get("atc_id")))
    return db.query("SELECT * FROM sim_sessions ORDER BY id DESC LIMIT 1")[0]


def _last_point(sid):
    rows = db.query("SELECT * FROM sim_points WHERE session_id=? ORDER BY ts DESC LIMIT 1", (sid,))
    return rows[0] if rows else None


def _code_near(lat, lon):
    a = airports.nearest(lat, lon)
    return a["code"] if a else None


def ingest(p: dict):
    now = int(p.get("ts") or time.time())
    lat, lon = float(p["lat"]), float(p["lon"])
    on_ground = bool(p.get("on_ground"))
    alt = int(p.get("alt") or 0)
    gs = int(p.get("gs") or 0)
    hdg = int(p.get("hdg") or 0) % 360

    s = _open_session(now, lat, lon)
    last = _last_point(s["id"]) if s else None
    if s and last:
        mins = max((now - last["ts"]) / 60, 0.1)
        jump = gc_distance(last["lat"], last["lon"], lat, lon)
        if jump > 5 and jump / mins > TELEPORT_NM_PER_MIN:   # repositionnement dans le simulateur
            s, last = None, None
    if s is None:
        s = _new_session(now, p)

    was_ground = bool(last["on_ground"]) if last else on_ground
    updates = {"last_seen": now, "title": p.get("title") or s["title"], "atc_id": p.get("atc_id") or s["atc_id"]}

    # décollage
    if was_ground and not on_ground:
        if s["landing_ts"] and now - s["landing_ts"] <= TOUCH_AND_GO:
            updates.update(landing_ts=None, landing_lat=None, landing_lon=None, arr=None)
        elif s["landing_ts"]:
            s = _new_session(now, p)
            last = None
            updates = {"last_seen": now, "title": p.get("title"), "atc_id": p.get("atc_id")}
            updates.update(takeoff_ts=now, takeoff_lat=lat, takeoff_lon=lon, dep=_code_near(lat, lon))
        elif not s["takeoff_ts"]:
            updates.update(takeoff_ts=now, takeoff_lat=lat, takeoff_lon=lon, dep=_code_near(lat, lon))
    fl = p.get("fl") if isinstance(p.get("fl"), dict) else {}
    fl = {k: fl.get(k) for k in FL_KEYS if fl.get(k) is not None}
    # atterrissage
    landed = False
    if not was_ground and on_ground and (s["takeoff_ts"] or updates.get("takeoff_ts")):
        updates.update(landing_ts=now, landing_lat=lat, landing_lon=lon, arr=_code_near(lat, lon))
        landed = True

    sets = ", ".join(f"{k}=?" for k in updates)
    db.execute(f"UPDATE sim_sessions SET {sets} WHERE id=?", (*updates.values(), s["id"]))

    # au sol et immobile : un point par minute suffit
    keep = True
    if last and on_ground and gs < 3 and last["on_ground"] and now - last["ts"] < 60:
        keep = False
    if keep:
        db.execute("INSERT OR IGNORE INTO sim_points(session_id, ts, lat, lon, alt, gs, hdg, on_ground, vs, ias)"
                   " VALUES(?,?,?,?,?,?,?,?,?,?)", (s["id"], now, lat, lon, alt, gs, hdg, int(on_ground),
                                                     _int(fl.get("vs")), _int(fl.get("ias"))))
    if landed and last and last["vs"] is not None:
        # ancien pont sans mesure au toucher : estimation avec le dernier taux de descente connu
        from . import copilot
        copilot.record_touchdown({"ts": now, "lat": lat, "lon": lon, "hdg": hdg, "vs_fpm": last["vs"]},
                                 s["id"], updates.get("title"), estimated=True)

    STATE.update(connected=True, last=now, title=updates.get("title"), session=s["id"], position={
        "lat": lat, "lon": lon, "alt": alt, "gs": gs, "hdg": hdg, "on_ground": on_ground,
        "atc_id": updates.get("atc_id"),
    }, wx=p.get("wx") if isinstance(p.get("wx"), dict) else None, fl=fl or None)
    return {"ok": True, "session": s["id"]}


def _int(v):
    try:
        return int(round(float(v)))
    except (TypeError, ValueError):
        return None


def touchdown(p: dict):
    """Toucher mesuré finement par le pont. Il sert aussi à noter l'atterrissage du vol, au cas où
    la position suivante n'arriverait jamais (simulateur quitté juste après l'arrivée)."""
    from . import copilot
    sid = STATE.get("session")
    if sid:
        try:
            lat, lon = float(p["lat"]), float(p["lon"])
            db.execute("UPDATE sim_sessions SET landing_ts=?, landing_lat=?, landing_lon=?, arr=? "
                       "WHERE id=? AND takeoff_ts IS NOT NULL AND landing_ts IS NULL",
                       (int(p.get("ts") or time.time()), lat, lon, _code_near(lat, lon), sid))
        except (KeyError, TypeError, ValueError):
            pass
    return copilot.record_touchdown(p, sid, STATE.get("title"))


def status():
    st = dict(STATE)
    st["connected"] = bool(st["last"] and time.time() - st["last"] < 60)
    return st
