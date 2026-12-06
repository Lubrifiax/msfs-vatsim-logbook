"""Copilote : analyse des atterrissages, journal du pont, sauvegardes, diagnostic de la configuration."""
import asyncio
import math
import os
import shutil
import sqlite3
import time
from contextlib import closing

import httpx

from . import airports, db, navdb

FT_PER_NM = 6076.12


# ---------------------------------------------------------------- atterrissages
def _local_ft(lat0, lon0, lat, lon):
    """Position (est, nord) en pieds par rapport à un point."""
    x = math.radians(lon - lon0) * math.cos(math.radians(lat0)) * 3440.065 * FT_PER_NM
    y = math.radians(lat - lat0) * 3440.065 * FT_PER_NM
    return x, y


def _runway_fit(apt, lat, lon, hdg):
    """Seuil de piste utilisé : cap le plus proche et avion dans l'axe. Retourne (ident, along_ft, offset_ft)."""
    best = None
    for rw in apt.get("runways") or []:
        for end in rw.get("ends") or []:
            if end.get("lat") is None or end.get("heading") is None:
                continue
            d_hdg = abs((hdg - end["heading"] + 540) % 360 - 180)
            if d_hdg > 35:
                continue
            x, y = _local_ft(end["lat"], end["lon"], lat, lon)
            h = math.radians(end["heading"])
            along = x * math.sin(h) + y * math.cos(h) - (end.get("disp_ft") or 0)
            offset = x * math.cos(h) - y * math.sin(h)          # positif = à droite de l'axe
            length = (rw.get("length_ft") or 12000)
            if along < -3000 or along > length + 500 or abs(offset) > 400:
                continue
            cost = abs(offset) + d_hdg * 20
            if best is None or cost < best[0]:
                best = (cost, end["ident"], along, offset)
    return (best[1], best[2], best[3]) if best else (None, None, None)


def verdict(vs):
    v = abs(vs or 0)
    if v < 60:
        return "Papillon"
    if v < 200:
        return "Doux"
    if v < 300:
        return "Correct"
    if v < 450:
        return "Ferme"
    if v < 600:
        return "Dur"
    return "Très dur"


def score(vs, g, along, offset, bounces):
    s, notes = 100.0, []
    v = abs(vs or 0)
    if v > 200:
        pen = (v - 200) / 10 if v <= 300 else 10 + (v - 300) / 5 if v <= 450 else 40 + (v - 450) / 5
        s -= min(pen, 70)
    if v > 450:
        notes.append("Toucher dur : réduis le taux de descente en finale (vise environ 700 ft/min) et commence l'arrondi vers 20-30 ft.")
    elif v > 300:
        notes.append("Toucher ferme : un arrondi un peu plus tôt, en réduisant doucement la puissance, adoucira le contact.")
    elif v < 60:
        notes.append("Très doux. Attention à ne pas trop prolonger l'arrondi : l'avion consomme de la piste.")
    if g and g > 1.6:
        s -= 10 if g <= 2 else 20
    if bounces:
        s -= 10 * min(bounces, 3)
        notes.append("Rebond : garde l'avion au sol en relâchant doucement le manche après le toucher, sans cabrer.")
    if offset is not None:
        o = abs(offset)
        if o > 15:
            s -= min((o - 15) / 3, 25)
        if o > 30:
            notes.append(f"Décalé de {round(o)} ft à {'droite' if offset > 0 else 'gauche'} de l'axe : corrige plus tôt en finale (palonnier contre le vent de travers).")
    if along is not None:
        if along < 0:
            s -= 40
            notes.append("Toucher AVANT le seuil de piste ! Vise les grands rectangles blancs (point d'aboutissement, environ 1 000 ft après le seuil).")
        elif along > 3000:
            s -= min((along - 3000) / 100, 25)
            notes.append(f"Toucher long ({round(along)} ft après le seuil) : vise le point d'aboutissement et réduis la vitesse en courte finale.")
    return max(0, round(s)), notes


def _describe(row):
    if not row:
        return None
    sc, notes = score(row["vs_fpm"], row["g"], row["along_ft"], row["offset_ft"], row["bounces"])
    return {**row, "verdict": verdict(row["vs_fpm"]), "score": sc, "notes": notes}


def record_touchdown(p, session_id=None, aircraft=None, estimated=False):
    lat, lon = float(p["lat"]), float(p["lon"])
    hdg = float(p.get("hdg") or 0) % 360
    apt = airports.nearest(lat, lon)
    code = ident = along = offset = None
    if apt:
        from .flights import gc_distance
        if gc_distance(lat, lon, apt["lat"], apt["lon"]) < 4:
            code = apt["code"]
            ident, along, offset = _runway_fit(airports.get(code) or apt, lat, lon, hdg)
    vs = p.get("vs_fpm")
    vs = -abs(float(vs)) if vs is not None else None
    ts = int(p.get("ts") or time.time())
    if session_id:
        # une estimation (ancien pont) est remplacée par la mesure précise si elle arrive juste après
        old = db.query("SELECT id, estimated, ts FROM landings WHERE session_id=? AND ABS(ts - ?) < 40", (session_id, ts))
        for o in old:
            if o["estimated"] and not estimated:
                db.execute("DELETE FROM landings WHERE id=?", (o["id"],))
            elif not o["estimated"] or estimated:
                return {"ok": True, "duplicate": True}
    sc, _ = score(vs, p.get("g"), along, offset, p.get("bounces") or 0)
    lid = db.insert_id("landings", {
        "session_id": session_id, "ts": ts, "lat": lat, "lon": lon, "hdg": hdg, "vs_fpm": vs,
        "g": p.get("g"), "ias": p.get("ias"), "bounces": int(p.get("bounces") or 0), "airport": code, "runway": ident,
        "along_ft": round(along) if along is not None else None, "offset_ft": round(offset, 1) if offset is not None else None,
        "score": sc, "estimated": int(estimated), "aircraft": aircraft,
    })
    return {"ok": True, "landing": landing(lid)}


def landing(lid):
    rows = db.query("SELECT * FROM landings WHERE id=?", (lid,))
    return _describe(rows[0]) if rows else None


def landings_for_session(sid):
    return [_describe(r) for r in db.query("SELECT * FROM landings WHERE session_id=? ORDER BY ts", (sid,))]


def recent_landings(limit=20):
    return [_describe(r) for r in db.query("SELECT * FROM landings ORDER BY ts DESC LIMIT ?", (limit,))]


# ---------------------------------------------------------------- journal du pont
def log(source, level, msg):
    db.execute("INSERT INTO bridge_log(ts, source, level, msg) VALUES(?,?,?,?)",
               (int(time.time()), str(source)[:20], str(level)[:10], str(msg)[:1500]))
    db.execute("DELETE FROM bridge_log WHERE id <= (SELECT MAX(id) FROM bridge_log) - 300")


def logs(limit=80):
    return db.query("SELECT * FROM bridge_log ORDER BY id DESC LIMIT ?", (limit,))


# ---------------------------------------------------------------- sauvegardes
def backup_dir():
    return os.path.join(db.DATA_DIR, "sauvegardes")


def backups():
    d = backup_dir()
    if not os.path.isdir(d):
        return []
    out = []
    for f in sorted(os.listdir(d), reverse=True):
        if f.endswith(".db"):
            st = os.stat(os.path.join(d, f))
            out.append({"name": f, "size": st.st_size, "ts": int(st.st_mtime)})
    return out


def make_backup(keep=14):
    d = backup_dir()
    os.makedirs(d, exist_ok=True)
    name = time.strftime("carnet-%Y-%m-%d-%H%M.db")
    dest = os.path.join(d, name)
    with closing(db.connect()) as src, closing(sqlite3.connect(dest)) as dst:
        src.backup(dst)          # copie cohérente même pendant une écriture
    files = [f for f in sorted(os.listdir(d)) if f.endswith(".db")]
    for f in files[:-keep]:
        os.remove(os.path.join(d, f))
    return {"name": name, "size": os.path.getsize(dest)}


async def backup_loop():
    await asyncio.sleep(60)
    while True:
        try:
            last = backups()
            if not last or time.time() - last[0]["ts"] > 23 * 3600:
                await asyncio.to_thread(make_backup)
        except Exception as e:     # disque plein, droits…
            log("carnet", "erreur", f"Sauvegarde impossible : {e}")
        await asyncio.sleep(3600)


# ---------------------------------------------------------------- diagnostic
async def _http_check(client, url, ok_codes=(200,)):
    try:
        r = await client.get(url)
        return r.status_code in ok_codes, r
    except httpx.HTTPError as e:
        return False, e


async def diagnostic(settings, sim_status, listener, version):
    checks = []

    def add(cid, group, label, ok, detail, fix=""):
        checks.append({"id": cid, "group": group, "label": label, "ok": ok, "detail": detail, "fix": fix})

    async with httpx.AsyncClient(timeout=8, headers={"User-Agent": "carnet-de-vol"}, follow_redirects=True) as c:
        tasks = {
            "internet": _http_check(c, "https://status.vatsim.net/status.json"),
            "metar": _http_check(c, "https://aviationweather.gov/api/data/metar?ids=LFPG&format=json"),
            "elev": _http_check(c, "https://api.open-meteo.com/v1/elevation?latitude=48.85&longitude=2.35"),
            "github": _http_check(c, "https://api.github.com/repos/Lubrifiax/msfs-vatsim-logbook/tags?per_page=20"),
        }
        user = settings.get("simbrief_username") or settings.get("simbrief_userid")
        if user:
            key = "userid" if settings.get("simbrief_userid") and not settings.get("simbrief_username") else "username"
            tasks["simbrief"] = _http_check(c, f"https://www.simbrief.com/api/xml.fetcher.php?{key}={user}&json=v2", (200, 400))
        cid = settings.get("vatsim_cid")
        if cid:
            tasks["vatsim"] = _http_check(c, f"https://api.vatsim.net/v2/members/{cid}", (200, 404))
        res = dict(zip(tasks, await asyncio.gather(*tasks.values())))

    ok, r = res["internet"]
    add("internet", "Réseau", "Accès Internet depuis le serveur", ok,
        "Le serveur joint les services en ligne." if ok else f"Pas de réponse ({f'HTTP {r.status_code}' if isinstance(r, httpx.Response) else r}).",
        "" if ok else "Vérifie le câble ou le Wi-Fi du serveur, et son DNS (un bloqueur comme Pi-hole ou AdGuard peut bloquer certains domaines).")
    ok, r = res["metar"]
    add("metar", "Réseau", "Météo réelle (aviationweather.gov)", ok,
        "METAR et TAF disponibles." if ok else "Service météo injoignable.", "" if ok else "Si un bloqueur DNS est actif (Pi-hole, AdGuard…), autorise aviationweather.gov.")
    ok, r = res["elev"]
    add("elev", "Réseau", "Relief et vents en altitude (open-meteo.com)", ok,
        "Disponibles." if ok else "Service injoignable.", "" if ok else "Si un bloqueur DNS est actif (Pi-hole, AdGuard…), autorise api.open-meteo.com.")

    if "simbrief" in res:
        ok, r = res["simbrief"]
        detail, good = "Service injoignable.", False
        if ok and isinstance(r, httpx.Response):
            try:
                j = r.json()
                status = (j.get("fetch") or {}).get("status", "")
                good = r.status_code == 200 and status.lower().startswith("success")
                detail = (f"Dernier plan : {(j.get('origin') or {}).get('icao_code', '?')} → {(j.get('destination') or {}).get('icao_code', '?')}"
                          if good else f"SimBrief répond : « {status or r.status_code} »")
            except ValueError:
                detail = "Réponse illisible."
        add("simbrief", "Comptes", "SimBrief / Navigraph", good, detail,
            "" if good else "Vérifie ton nom d'utilisateur SimBrief dans Réglages, et qu'au moins un plan de vol a été généré.")
    else:
        add("simbrief", "Comptes", "SimBrief / Navigraph", False, "Aucun identifiant renseigné.", "Renseigne ton nom d'utilisateur SimBrief dans Réglages.")
    if "vatsim" in res:
        ok, r = res["vatsim"]
        good = ok and isinstance(r, httpx.Response) and r.status_code == 200
        detail = "Compte trouvé." if good else ("Numéro VATSIM inconnu." if ok else "API VATSIM injoignable.")
        if good:
            try:
                j = r.json()
                detail = f"Compte {j.get('id')} · grade pilote P{j.get('pilotrating', 0)}"
            except ValueError:
                pass
        add("vatsim", "Comptes", "VATSIM", good, detail, "" if good else "Vérifie ton numéro VATSIM (CID) dans Réglages.")
    else:
        add("vatsim", "Comptes", "VATSIM", False, "Aucun numéro renseigné.", "Renseigne ton numéro VATSIM (CID) dans Réglages.")

    n_apt = len(airports.all_airports()) if hasattr(airports, "all_airports") else 0
    add("airports", "Données", "Base des aéroports (OurAirports)", n_apt > 1000,
        f"{n_apt:,} aéroports chargés".replace(",", " ") if n_apt else "Pas encore téléchargée.",
        "" if n_apt > 1000 else "Elle se télécharge au démarrage ; vérifie l'accès Internet puis redémarre le conteneur.")
    ns = navdb.status()
    nav_ok = bool(ns.get("airports") or ns.get("airways"))
    add("navdb", "Données", "SID, STAR et voies aériennes", nav_ok if nav_ok else None,
        (f"{ns.get('airports', 0)} aéroports avec procédures · {ns.get('airways', 0)} segments de voies aériennes"
         f"{' · source : ' + ns['airways_source'] if ns.get('airways_source') else ''}"
         if nav_ok else "Pas encore reçues du pont."),
        "" if nav_ok else "Lance le pont sur le PC ; avec Little Navmap installé, tout est envoyé en une fois.")

    last = sim_status.get("last")
    ago = int(time.time() - last) if last else None
    add("bridge", "PC de jeu", "Pont Flight Simulator", True if sim_status.get("connected") else (None if last else False),
        f"Position reçue il y a {ago} s · {sim_status.get('title') or ''}" if sim_status.get("connected")
        else (f"Dernier signe il y a {_ago(ago)}" if last else "Jamais connecté."),
        "" if sim_status.get("connected") else "Lance lancer_pont.bat sur le PC (Réglages › Flight Simulator), puis démarre un vol.")
    fl = sim_status.get("fl") or {}
    if sim_status.get("connected"):
        has = [k for k in ("vs", "ias", "baro", "xpdr", "fuel") if fl.get(k) is not None]
        add("telemetry", "PC de jeu", "Données de vol détaillées", len(has) >= 4,
            f"Reçues : {', '.join(has) or 'aucune'}", "" if len(has) >= 4 else "Mets à jour le pont (télécharge à nouveau pont-carnet-de-vol.zip).")
    lseen = listener.get("seen") or 0
    add("listen", "PC de jeu", "Écoute ATC (Whisper)", True if listener.get("online") else (None if lseen else None),
        "Le pont d'écoute fonctionne." if listener.get("online") else (f"Dernier signe il y a {_ago(int(time.time() - lseen))}" if lseen else "Pas lancé (facultatif)."),
        "" if listener.get("online") else "Facultatif : lance ecouter_atc.bat pendant tes vols VATSIM.")
    errs = db.query("SELECT COUNT(*) n FROM bridge_log WHERE level='erreur' AND ts > ?", (int(time.time()) - 86400,))[0]["n"]
    add("bridgelog", "PC de jeu", "Erreurs signalées par le pont (24 h)", errs == 0, f"{errs} erreur(s)" if errs else "Aucune.",
        "" if not errs else "Ouvre le journal ci-dessous ; tu peux me le copier pour que je corrige.")

    du = shutil.disk_usage(db.DATA_DIR)
    free = du.free / 1e9
    add("disk", "Serveur", "Espace disque", free > 1 if free > 0.3 else False, f"{free:.1f} Go libres",
        "" if free > 1 else "Libère de la place sur le serveur (anciennes images Docker : docker image prune).")
    bk = backups()
    add("backup", "Serveur", "Sauvegarde automatique", bool(bk) and time.time() - bk[0]["ts"] < 3 * 86400,
        f"Dernière : {time.strftime('%d/%m %H:%M', time.localtime(bk[0]['ts']))} · {len(bk)} conservées" if bk else "Aucune pour l'instant (la première se fait une minute après le démarrage).",
        "" if bk else "")
    size = os.path.getsize(db.DB_PATH) / 1e6 if os.path.exists(db.DB_PATH) else 0
    # mise à jour disponible sur GitHub ?
    latest = None
    _ok, r = res.get("github", (False, None))
    if _ok and isinstance(r, httpx.Response) and r.status_code == 200:
        def _v(t):
            try:
                return tuple(int(x) for x in t.lstrip("v").split("."))
            except ValueError:
                return ()
        tags = [t.get("name", "") for t in r.json() if _v(t.get("name", ""))]
        if tags:
            latest = max(tags, key=_v).lstrip("v")
            newer = _v(latest) > _v(version)
            add("update", "Serveur", "Mise à jour", not newer,
                f"Version {version} : à jour." if not newer else f"Version {latest} disponible (tu as la {version}).",
                "" if not newer else "Dans le dossier du carnet : git pull, puis docker compose up -d --build.")
    return {"checks": checks, "version": version, "latest": latest, "db_mb": round(size, 1), "ts": int(time.time())}


def _ago(s):
    if s is None:
        return "?"
    if s < 120:
        return f"{s} s"
    if s < 7200:
        return f"{s // 60} min"
    if s < 172800:
        return f"{s // 3600} h"
    return f"{s // 86400} jours"
