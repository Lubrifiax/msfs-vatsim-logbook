"""Pont Microsoft Flight Simulator -> Carnet de vol.

À lancer sur le PC Windows où tourne Flight Simulator (2020 ou 2024).
Il lit la position de l'avion via SimConnect et l'envoie au Carnet de vol
toutes les quelques secondes. Le Carnet détecte lui-même décollages et atterrissages.

    py msfs_bridge.py http://192.168.1.20:8080
    py msfs_bridge.py http://192.168.1.20:8080 --demo     (vol simulé, sans simulateur)

Prérequis : Python 3 64 bits et la bibliothèque SimConnect (py -m pip install SimConnect).
"""
import argparse
import gzip
import json
import os
import threading
import math
import sys
import time
import urllib.error
import urllib.request

INVALID = -999999
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import console as ui  # noqa: E402


def post(base, payload, path="/api/sim/position"):
    req = urllib.request.Request(base.rstrip("/") + path, data=json.dumps(payload).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=5) as r:
        return r.status


class Sender:
    def __init__(self, base):
        self.base = base
        self.down = False
        self.last_ok = None

    def send(self, payload, path="/api/sim/position"):
        try:
            post(self.base, payload, path)
            if self.down:
                ui.ok("Carnet de vol à nouveau joignable.")
            self.down = False
            self.last_ok = time.time()
            return True
        except (urllib.error.URLError, OSError) as e:
            if not self.down:
                ui.warn(f"Carnet de vol injoignable ({e}). Nouvel essai en continu…")
            self.down = True
            return False

    def log(self, level, msg):
        """Signale un problème au Carnet (Réglages › Vérifier ma configuration)."""
        (ui.fail if level == "erreur" else ui.info)(msg)
        try:
            post(self.base, {"source": "pont", "level": level, "msg": msg}, "/api/bridge/log")
        except (urllib.error.URLError, OSError):
            pass


def _txt(v):
    if isinstance(v, bytes):
        return v.decode("utf-8", "ignore").strip("\x00 ").strip()
    return str(v).strip() if v not in (None, INVALID) else None


def _num(aq, name):
    try:
        v = aq.get(name)
    except Exception:
        return None
    return None if v in (None, INVALID) else v


def read_weather(aq):
    """Météo réellement appliquée par le simulateur autour de l'avion."""
    wdir, wkt = _num(aq, "AMBIENT_WIND_DIRECTION"), _num(aq, "AMBIENT_WIND_VELOCITY")
    temp, slp = _num(aq, "AMBIENT_TEMPERATURE"), _num(aq, "SEA_LEVEL_PRESSURE")
    vis = _num(aq, "AMBIENT_VISIBILITY")
    return {
        "wind_dir": round(wdir) % 360 if wdir is not None else None,
        "wind_kt": round(wkt) if wkt is not None else None,
        "temp_c": round(temp, 1) if temp is not None else None,
        "qnh_hpa": round(slp) if slp is not None else None,
        "vis_m": round(vis) if vis is not None else None,
    }


def xpdr_code(v):
    """Le transpondeur est renvoyé en BCO16 (0x1200 pour 1200) ou en décimal selon les versions."""
    if v is None:
        return None
    v = int(v)
    h = f"{v:04x}"
    if len(h) == 4 and all(c in "01234567" for c in h):
        return h
    d = f"{v:04d}"
    return d if len(d) == 4 and all(c in "01234567" for c in d) else None


def read_flight(aq):
    """Données de vol utiles au copilote : vitesses, calage, transpondeur, phares, carburant…"""
    n = lambda k: _num(aq, k)
    eng = [n(f"GENERAL_ENG_COMBUSTION:{i}") for i in (1, 2)]
    lights = {k: bool(n(f"LIGHT_{k.upper()}")) for k in ("beacon", "nav", "strobe", "taxi", "landing")}
    fuel = n("FUEL_TOTAL_QUANTITY_WEIGHT")
    vs = n("VERTICAL_SPEED")
    return {
        "vs": round(vs) if vs is not None else None,
        "ias": round(n("AIRSPEED_INDICATED") or 0),
        "tas": round(n("AIRSPEED_TRUE") or 0),
        "agl": round(n("PLANE_ALT_ABOVE_GROUND") or 0),
        "baro": round(n("KOHLSMAN_SETTING_MB"), 1) if n("KOHLSMAN_SETTING_MB") else None,
        "xpdr": xpdr_code(n("TRANSPONDER_CODE:1")),
        "fuel": round(fuel * 0.4536) if fuel is not None else None, "fuel_units": "kg",
        "g": round(n("G_FORCE") or 1, 2),
        "gear": bool(n("GEAR_HANDLE_POSITION")), "gear_retract": bool(n("IS_GEAR_RETRACTABLE")),
        "flaps": round((n("FLAPS_HANDLE_PERCENT") or 0) * (100 if (n("FLAPS_HANDLE_PERCENT") or 0) <= 1 else 1)),
        "eng": any(bool(e) for e in eng if e is not None),
        "lights": lights,
        "pbrake": bool(n("BRAKE_PARKING_POSITION")),
        "ap": bool(n("AUTOPILOT_MASTER")),
        "com1": _mhz(n("COM_ACTIVE_FREQUENCY:1")), "com1_stby": _mhz(n("COM_STANDBY_FREQUENCY:1")),
    }


def _mhz(v):
    """Fréquence radio en MHz avec 3 décimales (122.800) ; None si absente ou incohérente."""
    if not v or not 108 <= v <= 137:
        return None
    return f"{v:.3f}"


def heading(aq):
    hdg = aq.get("PLANE_HEADING_DEGREES_TRUE") or 0
    if abs(hdg) <= 2 * math.pi + 0.01:   # renvoyé en radians
        hdg = math.degrees(hdg)
    return hdg % 360


def watch_touchdown(aq, sender):
    """Échantillonnage rapide près du sol : taux de descente exact au toucher, accélération et rebonds."""
    last_vs, last_ias = None, None
    t_end = time.time() + 90
    while time.time() < t_end:
        ground = bool(aq.get("SIM_ON_GROUND"))
        if not ground:
            last_vs, last_ias = _num(aq, "VERTICAL_SPEED"), _num(aq, "AIRSPEED_INDICATED")
            agl = _num(aq, "PLANE_ALT_ABOVE_GROUND") or 0
            if agl > 400:
                return False                     # remise de gaz ou montée : on repart en mode normal
            time.sleep(0.1)
            continue
        lat, lon, hdg = aq.get("PLANE_LATITUDE"), aq.get("PLANE_LONGITUDE"), heading(aq)
        g_max, bounces, was_ground, t1 = 1.0, 0, True, time.time() + 4
        while time.time() < t1:                  # 4 secondes après le toucher
            g_max = max(g_max, _num(aq, "G_FORCE") or 1)
            gr = bool(aq.get("SIM_ON_GROUND"))
            if was_ground and not gr:
                bounces += 1
            was_ground = gr
            time.sleep(0.1)
        td = {"lat": lat, "lon": lon, "hdg": hdg, "vs_fpm": round(last_vs) if last_vs is not None else None,
              "g": round(g_max, 2), "ias": round(last_ias) if last_ias else None, "bounces": bounces, "ts": int(time.time())}
        sender.send(td, "/api/sim/touchdown")
        ui.ok(f"Toucher : {td['vs_fpm']} ft/min, {td['g']} G{', ' + str(bounces) + ' rebond(s)' if bounces else ''}"
              " · la note s'affiche dans le carnet")
        return True
    return False


def live_line(sender, on_ground, alt, gs, fl):
    """Ligne d'état en direct : ce que le carnet reçoit."""
    alt = int(alt or 0)
    where = ui.tr("au sol") if on_ground else (f"FL{round(alt / 100):03d}" if alt >= 18000 else f"{alt:,} ft".replace(",", " "))
    extra = ""
    if fl:
        extra = f" · vario {fl.get('vs', 0):+} ft/min · {fl.get('ias', 0)} kt" if not on_ground else f" · {int(gs)} {ui.tr('kt sol')}"
    sent = ui.tr("envoi OK") if sender.last_ok and time.time() - sender.last_ok < 15 else f"{ui.YELLOW}{ui.tr('carnet injoignable')}{ui.RESET}"
    ui.status(f"   {ui.GREEN}●{ui.RESET} {where}{extra} · {sent} · {time.strftime('%H:%M:%S')}")


def run_sim(sender, interval):
    try:
        from SimConnect import AircraftRequests, SimConnect
    except ImportError:
        sys.exit("La bibliothèque SimConnect manque : lance « py -m pip install SimConnect ».")

    while True:
        sm = None
        with ui.Spinner("En attente de Flight Simulator (lance le simulateur et charge un vol)…"):
            while sm is None:
                try:
                    sm = SimConnect()
                except Exception:
                    time.sleep(5)
        ui.ready("Connecté à Flight Simulator", [
            "La position et les données de vol partent vers ton carnet toutes les quelques secondes.",
            "Laisse cette fenêtre ouverte pendant le vol. Ctrl+C pour arrêter."])
        aq = AircraftRequests(sm, _time=0)
        fl_errors = 0
        try:
            while True:
                lat = aq.get("PLANE_LATITUDE")
                lon = aq.get("PLANE_LONGITUDE")
                if lat in (None, INVALID) or lon in (None, INVALID) or (abs(lat) < 0.01 and abs(lon) < 0.01):
                    ui.status(f"   {ui.DIM}… menu ou chargement du simulateur : en attente d'un vol{ui.RESET}")
                    time.sleep(interval)        # menu principal, chargement…
                    continue
                on_ground = bool(aq.get("SIM_ON_GROUND"))
                try:
                    fl = read_flight(aq)
                except Exception as e:          # une variable absente ne doit pas bloquer la position
                    fl = None
                    fl_errors += 1
                    if fl_errors in (1, 50):
                        sender.log("erreur", f"Lecture des données de vol impossible : {e!r}")
                sender.send({
                    "wx": read_weather(aq),
                    "fl": fl,
                    "lat": lat, "lon": lon,
                    "alt": aq.get("PLANE_ALTITUDE") or 0,
                    "gs": aq.get("GROUND_VELOCITY") or 0,
                    "hdg": heading(aq),
                    "on_ground": on_ground,
                    "title": _txt(aq.get("TITLE")),
                    "atc_id": _txt(aq.get("ATC_ID")),
                })
                live_line(sender, on_ground, aq.get("PLANE_ALTITUDE") or 0, aq.get("GROUND_VELOCITY") or 0, fl)
                # en finale (moins de 300 ft sol, en descente) : surveillance fine du toucher
                if fl and not on_ground and fl["agl"] < 300 and (fl["vs"] or 0) < -100:
                    watch_touchdown(aq, sender)
                    continue
                time.sleep(interval if not fl or on_ground or fl["agl"] > 2500 else min(interval, 2))
        except KeyboardInterrupt:
            raise
        except Exception as e:
            ui.done()
            sender.log("erreur", f"Connexion au simulateur perdue ({e!r}).")
            try:
                sm.exit()
            except Exception:
                pass
            time.sleep(10)


def _http(base, path, payload=None, gz=False, timeout=30):
    data, headers = None, {}
    if payload is not None:
        data = json.dumps(payload).encode()
        headers["Content-Type"] = "application/json"
        if gz:
            data = gzip.compress(data)
            headers["Content-Encoding"] = "gzip"
    req = urllib.request.Request(base.rstrip("/") + path, data=data, headers=headers,
                                 method="POST" if data is not None else "GET")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read() or b"{}")


def nav_loop(base, lnm_path=None, once=False, verbose=True):
    """Envoie au Carnet les SID, STAR, approches et airways dont il a besoin."""
    from navsource import LittleNavmap, SimConnectFacilities
    lnm, simfac, announced = None, None, False
    while True:
        try:
            path = LittleNavmap.find(lnm_path)
            if path and (lnm is None or lnm.path != path or lnm.changed()):
                lnm = LittleNavmap(path)
                ui.ok(f"Base Little Navmap trouvée : {os.path.basename(path)}")
            elif not path and not announced:
                ui.info("Little Navmap introuvable : les procédures seront lues dans Flight Simulator quand il tournera.")
            announced = True
            source = "lnm" if lnm else "simconnect"
            req = _http(base, f"/api/nav/requests?source={source}")
            if lnm and req.get("airways_version") != lnm.version():
                with ui.Spinner("Lecture du réseau de voies aériennes dans Little Navmap…"):
                    rows = lnm.airways()
                with ui.Spinner(f"Envoi de {len(rows):,} segments au carnet…".replace(",", " ")):
                    _http(base, "/api/nav/airways", {"source": lnm.LABEL, "version": lnm.version(), "rows": rows},
                          gz=True, timeout=180)
                ui.ok(f"Voies aériennes envoyées ({len(rows):,} segments).".replace(",", " "))
            elif lnm and verbose and once:
                ui.ok("Voies aériennes déjà à jour dans le carnet.")
            if lnm and req.get("airspace_version") != lnm.version():
                with ui.Spinner("Lecture des espaces aériens (classes A à G) dans Little Navmap…"):
                    spaces = lnm.airspaces()
                if spaces:
                    with ui.Spinner(f"Envoi de {len(spaces):,} espaces aériens au carnet…".replace(",", " ")):
                        _http(base, "/api/nav/airspaces", {"source": lnm.LABEL, "version": lnm.version(), "rows": spaces},
                              gz=True, timeout=300)
                    ui.ok(f"Espaces aériens envoyés ({len(spaces):,}).".replace(",", " "))
                else:
                    _http(base, "/api/nav/airspaces", {"source": lnm.LABEL, "version": lnm.version(), "rows": []})
                    ui.info("Aucun espace aérien lisible dans la base Little Navmap.")
            wanted = req.get("airports") or []
            if not wanted and verbose and once:
                ui.ok("Aucune procédure demandée pour l'instant (elles sont envoyées dès que tu planifies un vol).")
            for k, icao in enumerate(wanted):
                ui.progress(k / len(wanted), f"Procédures {icao}")
                procs, label = None, None
                if lnm:
                    procs, label = lnm.procedures(icao), lnm.LABEL
                if procs is None:
                    try:
                        simfac = simfac or SimConnectFacilities()
                        procs, label = simfac.procedures(icao), SimConnectFacilities.LABEL
                    except Exception:
                        simfac, procs = None, None
                if procs is not None:
                    _http(base, "/api/nav/procedures", {"airport": icao, "source": label, "procedures": procs})
                    n = {k: sum(1 for p in procs if p["kind"] == k) for k in ("SID", "STAR", "APP")}
                    ui.done()
                    ui.ok(f"{icao} : {n['SID']} SID, {n['STAR']} STAR, {n['APP']} approches envoyées.")
                elif lnm:
                    _http(base, "/api/nav/procedures", {"airport": icao, "source": lnm.LABEL, "found": False})
            if wanted:
                ui.progress(1, "Procédures envoyées")
            for code in req.get("taxi") or []:          # plans de roulage tels que dans la scène MSFS
                raw = lnm.taxi(code) if lnm else None
                if raw:
                    _http(base, "/api/nav/taxi", {"code": code, "source": lnm.LABEL, "version": lnm.version(), "data": raw},
                          gz=True, timeout=120)
                    ui.ok(f"Plan de roulage de {code} envoyé ({len(raw['paths'])} tronçons, {len(raw['parkings'])} postes).")
                elif lnm:
                    _http(base, "/api/nav/taxi", {"code": code, "found": False})
            unknown = req.get("unknown_airports") or []
            if unknown:
                found = lnm.airport_info(unknown) if lnm else []
                known = {a["code"] for a in found}
                for code in unknown:
                    if code in known:
                        continue
                    try:
                        simfac = simfac or SimConnectFacilities()
                        pos = simfac.airport_position(code)
                    except Exception:
                        simfac, pos = None, None
                    if pos:
                        found.append({"code": code, "lat": pos[0], "lon": pos[1]})
                        known.add(code)
                # sans simulateur ni Little Navmap, on ne peut pas conclure : on ne dit rien
                missing = [c for c in unknown if c not in known] if (lnm or simfac) else []
                if found or missing:
                    _http(base, "/api/nav/airport_info", {"airports": found, "missing": missing})
                    if found:
                        ui.ok("Aérodromes complétés depuis MSFS : " + ", ".join(sorted(known)))
        except (urllib.error.URLError, OSError, ValueError) as e:
            ui.warn(f"Données de navigation impossibles à envoyer pour l'instant ({e}).")
        except Exception as e:                  # base Little Navmap inattendue, SimConnect…
            try:
                _http(base, "/api/bridge/log", {"source": "navigation", "level": "erreur", "msg": f"{type(e).__name__}: {e}"})
            except Exception:
                pass
            ui.fail(f"Erreur données de navigation : {e!r}")
        if once:
            return
        time.sleep(20)


def _demo_runway(base, icao, want_hdg):
    """Seuil d'une vraie piste (pour que la démo se pose dans l'axe)."""
    try:
        apt = _http(base, f"/api/airport/{icao}", timeout=10)
        ends = [e for r in apt.get("runways") or [] for e in r.get("ends") or [] if e.get("lat") is not None]
        e = min(ends, key=lambda e: abs((e["heading"] - want_hdg + 540) % 360 - 180))
        return e["lat"], e["lon"], e["heading"], (apt.get("elev") or 0)
    except Exception:
        return None


def _move(lat, lon, hdg, nm):
    r = math.radians
    return lat + nm / 60 * math.cos(r(hdg)), lon + nm / 60 * math.sin(r(hdg)) / math.cos(r(lat))


def run_demo(sender, speedup, base):
    """Vol LFPG -> LFMN en accéléré, avec toutes les données de vol et un vrai toucher, pour tout vérifier."""
    dep = (49.0097, 2.5479, 392)
    rw = _demo_runway(base, "LFMN", 40) or (43.648, 7.199, 40, 13)
    thr_lat, thr_lon, rhdg, arr_elev = rw
    td_lat, td_lon = _move(thr_lat, thr_lon, rhdg, 1150 / 6076)
    td_lat, td_lon = _move(td_lat, td_lon, rhdg + 90, 9 / 6076)          # 9 ft à droite de l'axe
    t = int(time.time())
    ui.ready("Vol de démonstration LFPG → LFMN", [
        "Vol accéléré, sans le simulateur. Suis-le dans l'onglet « En vol » du carnet.",
        "Ctrl+C pour arrêter."])
    lights = {"beacon": False, "nav": True, "strobe": False, "taxi": False, "landing": False}
    st = {"com1": "121.800", "com1_stby": "118.650", "baro": 1013.0, "xpdr": "7000", "fuel": 6200, "gear": True, "flaps": 0, "eng": False, "pbrake": True, "ap": False}

    def emit(lat, lon, alt, gs, hdg, ground, vs=0, ias=None, dt=10):
        nonlocal t
        fl = {**st, "vs": vs, "ias": ias if ias is not None else gs, "tas": gs, "agl": 0 if ground else max(0, alt - arr_elev if lat < 46 else alt - dep[2]),
              "g": 1.0, "fuel_units": "kg", "gear_retract": True, "lights": dict(lights)}
        sender.send({"fl": fl, "wx": {"wind_dir": 60, "wind_kt": 8, "temp_c": round(15 - alt / 500, 1), "qnh_hpa": 1009, "vis_m": 20000},
                     "lat": lat, "lon": lon, "alt": alt, "gs": gs, "hdg": hdg, "on_ground": ground,
                     "title": "Airbus A320 Neo Demo", "atc_id": "AFR7700", "ts": t})
        live_line(sender, ground, alt, gs, fl)
        st["fuel"] -= (12 if ground else 42) * dt / 60
        t += dt
        time.sleep(dt / speedup)

    def say(msg):
        ui.info(f"· {msg}")

    say("au parking, moteurs coupés")
    for _ in range(3):
        emit(dep[0], dep[1], dep[2], 0, 270, True)
    lights.update(beacon=True); st.update(eng=True, xpdr="4621"); say("mise en route")
    for _ in range(3):
        emit(dep[0], dep[1], dep[2], 0, 270, True)
    st.update(pbrake=False, flaps=20); lights.update(taxi=True); say("roulage")
    lat, lon = dep[0], dep[1]
    for _ in range(12):
        lat, lon = _move(lat, lon, 270, 0.02)
        emit(lat, lon, dep[2], 15, 270, True)
    lights.update(landing=True, strobe=True, taxi=False); say("décollage")
    for gs in (40, 90, 140):
        lat, lon = _move(lat, lon, 270, gs * 5 / 3600)
        emit(lat, lon, dep[2], gs, 270, True, ias=gs, dt=5)
    # montée et croisière vers Nice
    brg = 150.0
    alt = dep[2]
    fin_lat, fin_lon = _move(td_lat, td_lon, rhdg + 180, 8)          # début de la finale, 8 NM dans l'axe

    def dist_to_arr(a, b):
        return 60 * math.hypot(fin_lat - a, (fin_lon - b) * math.cos(math.radians(a))) + 8
    say("montée (passe l'altitude de transition, phares, 250 kt…)")
    while True:
        d = dist_to_arr(lat, lon)
        brg = math.degrees(math.atan2((fin_lon - lon) * math.cos(math.radians(lat)), fin_lat - lat)) % 360
        tod = (36000 - arr_elev) / 1000 * 3 + 12
        if d > tod and alt < 36000:
            vs = 2200 if alt < 10000 else 1500
            ias = 250 if alt < 10000 else 290
        elif d > tod:
            vs, ias = 0, 270
        else:
            target = arr_elev + 2500 + max(0, d - 8) * 318
            vs = -max(0, min(2500, (alt - target) * 2)) if alt > target else 0
            ias = 280 if alt > 10000 else (250 if d > 15 else 180 if d > 6 else 140)
        if vs > 0 and alt > 5000:
            st["baro"] = 1013.0
        if vs < 0 and alt < 7000:
            st["baro"] = 1009.0
        if alt > 10000:
            lights.update(landing=False)
        elif vs < 0:
            lights.update(landing=True)
        st["gear"] = alt < dep[2] + 400 if vs > 0 else (d < 9)
        st["flaps"] = 0 if alt > 3000 and vs >= 0 else (35 if d < 6 else 20 if d < 12 else 0)
        st["ap"] = alt > 1500 and d > 5
        dt = 30 if 3000 < alt and d > 25 else 10
        gs = ias * (1 + alt / 60000)
        step = gs * dt / 3600
        if d < 8 + step + 0.2:
            break
        lat, lon = _move(lat, lon, brg, step)
        alt = max(arr_elev + 50, alt + vs * dt / 60)
        emit(lat, lon, round(alt), round(gs), round(brg), False, vs=round(vs), ias=round(ias), dt=dt)
    # finale dans l'axe de la piste
    say("finale")
    for i in range(16):
        f = i / 16
        la = fin_lat + (td_lat - fin_lat) * f
        lo = fin_lon + (td_lon - fin_lon) * f
        a = arr_elev + 2500 * (1 - f)
        emit(la, lo, round(a), 140, round(rhdg), False, vs=-740, ias=140, dt=13)
    say("toucher")
    sender.send({"lat": td_lat, "lon": td_lon, "hdg": rhdg, "vs_fpm": -168, "g": 1.21, "ias": 134, "bounces": 0, "ts": t},
                "/api/sim/touchdown")
    lat, lon = td_lat, td_lon
    for gs in (120, 70, 30, 15):
        lat, lon = _move(lat, lon, rhdg, gs * 8 / 3600)
        emit(lat, lon, arr_elev, gs, round(rhdg), True, vs=0, dt=8)
    lights.update(landing=False, strobe=False, taxi=True); st.update(flaps=0, xpdr="7000"); say("roulage vers le parking")
    for _ in range(6):
        lat, lon = _move(lat, lon, rhdg - 90, 0.02)
        emit(lat, lon, arr_elev, 12, round(rhdg - 90) % 360, True)
    st.update(eng=False, pbrake=True); lights.update(beacon=False, taxi=False); say("arrêt")
    for _ in range(2):
        emit(lat, lon, arr_elev, 0, round(rhdg - 90) % 360, True)
    ui.ok("Démonstration terminée : le vol et sa note d'atterrissage doivent apparaître dans le journal.")


def main():
    ap = argparse.ArgumentParser(description="Envoie la position de Flight Simulator au Carnet de vol.")
    ap.add_argument("url", help="adresse du Carnet de vol, ex. http://192.168.1.20:8080")
    ap.add_argument("--interval", type=float, default=5, help="secondes entre deux envois (défaut : 5)")
    ap.add_argument("--demo", action="store_true", help="envoie un vol simulé sans lancer le simulateur")
    ap.add_argument("--speedup", type=float, default=60, help="accélération du vol de démonstration")
    ap.add_argument("--lnm", help="chemin d'une base Little Navmap (sinon recherche automatique)")
    ap.add_argument("--no-nav", action="store_true", help="ne pas envoyer de SID/STAR/airways")
    ap.add_argument("--nav-only", action="store_true", help="envoyer seulement les données de navigation, une fois")
    for act in ap._actions:              # aide en anglais avec les lanceurs anglais
        if act.help and act.help != "==SUPPRESS==":
            act.help = ui.tr(act.help)
    ap.description = ui.tr(ap.description)
    a = ap.parse_args()
    sender = Sender(a.url)
    n = 1 if a.nav_only else (2 if a.demo or a.no_nav else 3)
    ui.title("Pont Flight Simulator", about=[
        "Lit la position et les instruments de ton avion dans Flight Simulator (SimConnect)",
        "et les envoie à ton Carnet de vol, sur ton réseau."], hosts=f"ton carnet ({a.url})")
    ui.step(1, n, "Connexion au carnet")
    check_carnet(a.url)
    try:
        if a.nav_only:
            nav_loop(a.url, a.lnm, once=True)
            return
        if not a.no_nav and not a.demo:
            ui.step(2, n, "Données de navigation (SID, STAR, voies aériennes)")
            nav_loop(a.url, a.lnm, once=True)
            threading.Thread(target=nav_loop, args=(a.url, a.lnm, False, False), daemon=True).start()
        ui.step(n, n, "Vol de démonstration" if a.demo else "Flight Simulator")
        if a.demo:
            run_demo(sender, a.speedup, a.url)
        else:
            run_sim(sender, a.interval)
    except KeyboardInterrupt:
        ui.done()
        ui.say("Arrêt du pont.")


def check_carnet(url):
    """Vérifie que le carnet répond avant de commencer, avec des pistes si ce n'est pas le cas."""
    tips_shown = False
    with ui.Spinner(f"Recherche du carnet à {url}…"):
        while True:
            try:
                st = _http(url, "/api/status", timeout=6)
                break
            except (urllib.error.URLError, OSError, ValueError) as e:
                if not tips_shown:
                    ui.fail(f"Pas de réponse de {url} ({getattr(e, 'reason', e)}).")
                    ui.info("Vérifie : le serveur du carnet est allumé, le PC est sur le même réseau, l'adresse et le port (8080) sont les bons.")
                    ui.info("Nouvel essai toutes les 10 secondes… (Ctrl+C pour arrêter)")
                    tips_shown = True
                time.sleep(10)
    ui.ok(f"Carnet joignable{' (version ' + str(st.get('version')) + ')' if st.get('version') else ''} : {url}")
    return st


if __name__ == "__main__":
    main()
