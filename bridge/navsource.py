"""Sources de données de navigation pour le pont du Carnet de vol.

1. Little Navmap : sa base SQLite construite à partir de MSFS 2024 (procédures + airways).
2. SimConnect : interrogation directe du simulateur (procédures seulement), si Little Navmap est absent.

Format commun d'une procédure envoyée au carnet :
    {"kind": "SID" | "STAR" | "APP", "name": "OKIP7A", "runway": "27L" | None,
     "legs": [{"ident", "region", "lat", "lon", "alt_desc", "alt1", "alt2"}, ...],
     "transitions": [{"name": "OKIPA", "legs": [...]}, ...],
     "type": "ILS" (approches), "suffix": "Z" (approches)}
"""
import glob
import os
import sqlite3
import struct
import time

M_TO_FT = 3.28084


# ======================================================================= Little Navmap
class LittleNavmap:
    LABEL = "Little Navmap (données MSFS)"

    def __init__(self, path):
        self.path = path
        self.mtime = os.path.getmtime(path)
        self.db = sqlite3.connect(f"file:{path}?mode=ro", uri=True, check_same_thread=False)
        self.db.row_factory = sqlite3.Row

    @staticmethod
    def find(explicit=None):
        if explicit:
            return explicit if os.path.exists(explicit) else None
        base = os.path.join(os.environ.get("APPDATA", ""), "ABarthel", "little_navmap_db")
        files = [f for f in glob.glob(os.path.join(base, "little_navmap_msfs*.sqlite")) if "userdata" not in f]
        if not files:
            return None
        # MSFS 2024 d'abord, puis la base la plus récente
        files.sort(key=lambda f: ("msfs24" in os.path.basename(f).lower(), os.path.getmtime(f)), reverse=True)
        return files[0]

    def changed(self):
        try:
            return os.path.getmtime(self.path) != self.mtime
        except OSError:
            return True

    def version(self):
        return f"lnm:{os.path.basename(self.path)}:{int(self.mtime)}"

    @staticmethod
    def _leg(r):
        if r["fix_laty"] is None or not r["fix_ident"]:
            return None
        return {"ident": r["fix_ident"], "region": r["fix_region"], "lat": r["fix_laty"], "lon": r["fix_lonx"],
                "alt_desc": r["alt_descriptor"], "alt1": r["altitude1"], "alt2": r["altitude2"]}

    def airport_info(self, codes):
        """Nom et position d'aérodromes absents de la base OurAirports du carnet (terrains MSFS)."""
        out = []
        for code in codes:
            r = self.db.execute("SELECT * FROM airport WHERE ident=? LIMIT 1", (code,)).fetchone()
            if not r:
                continue
            r = dict(r)
            lat, lon = r.get("laty"), r.get("lonx")
            if lat is None or lon is None:
                continue
            out.append({"code": code, "name": r.get("name"), "city": r.get("city"), "country": r.get("country"),
                        "lat": lat, "lon": lon, "elev": r.get("altitude")})
        return out

    def has_airport(self, icao):
        return bool(self.db.execute("SELECT 1 FROM airport WHERE ident=? LIMIT 1", (icao,)).fetchone())

    def procedures(self, icao):
        """None si l'aéroport n'existe pas dans la base, sinon une liste (éventuellement vide)."""
        if not self.has_airport(icao):
            return None
        rows = self.db.execute(
            "SELECT ap.approach_id, ap.arinc_name, ap.runway_name, ap.type, ap.suffix, ap.fix_ident, ap.has_gps_overlay "
            "FROM approach ap JOIN airport a ON a.airport_id = ap.airport_id WHERE a.ident = ?", (icao,)).fetchall()
        out = []
        for r in rows:
            suffix = (r["suffix"] or "").strip()
            if suffix == "D" and r["has_gps_overlay"]:
                kind = "SID"
            elif suffix == "A" and r["has_gps_overlay"]:
                kind = "STAR"
            else:
                kind = "APP"
            legs = [self._leg(x) for x in self.db.execute(
                "SELECT * FROM approach_leg WHERE approach_id=? AND (is_missed IS NULL OR is_missed=0) "
                "ORDER BY approach_leg_id", (r["approach_id"],))]
            legs = [x for x in legs if x]
            runway = r["runway_name"]
            if not runway and r["arinc_name"] and r["arinc_name"].startswith("RW"):
                runway = r["arinc_name"][2:]
            proc = {"kind": kind, "runway": runway or None, "legs": legs, "transitions": []}
            if kind == "APP":
                t = (r["type"] or "").upper()
                proc.update(type=t, suffix=suffix or None,
                            name=f"{t}{(' ' + suffix) if suffix else ''} {runway or ''}".strip())
                missed = [self._leg(x) for x in self.db.execute(
                    "SELECT * FROM approach_leg WHERE approach_id=? AND is_missed=1 ORDER BY approach_leg_id",
                    (r["approach_id"],))]
                proc["missed"] = [x for x in missed if x]          # tracé de la remise des gaz, pour la carte
            else:
                proc["name"] = r["fix_ident"] or r["arinc_name"]
            for t in self.db.execute("SELECT transition_id, fix_ident FROM transition WHERE approach_id=?",
                                     (r["approach_id"],)).fetchall():
                tl = [self._leg(x) for x in self.db.execute(
                    "SELECT * FROM transition_leg WHERE transition_id=? ORDER BY transition_leg_id",
                    (t["transition_id"],))]
                proc["transitions"].append({"name": t["fix_ident"], "legs": [x for x in tl if x]})
            if proc.get("name"):
                out.append(proc)
        return out

    def airways(self):
        q = ("SELECT a.airway_name, a.airway_type, a.direction, a.minimum_altitude, a.maximum_altitude, "
             "wf.ident, wf.region, a.from_laty, a.from_lonx, wt.ident, wt.region, a.to_laty, a.to_lonx "
             "FROM airway a JOIN waypoint wf ON wf.waypoint_id = a.from_waypoint_id "
             "JOIN waypoint wt ON wt.waypoint_id = a.to_waypoint_id")
        return [list(r) for r in self.db.execute(q)]

    AIRSPACE_TYPES = ("CA", "CB", "CC", "CD", "CE", "CF", "CG", "T", "MCTR", "TRSA", "R", "P", "DA")

    def airspaces(self, tolerance=0.004):
        """Espaces aériens (classes A à G, zones de tour, zones réglementées), contours simplifiés."""
        cols = {r[1] for r in self.db.execute("PRAGMA table_info(boundary)")}
        if not {"type", "geometry", "min_altitude", "max_altitude"} <= cols:
            return []
        q = ("SELECT type, name, com_frequency, com_name, min_altitude, min_altitude_type, max_altitude, max_altitude_type, "
             "min_laty, max_laty, min_lonx, max_lonx, geometry FROM boundary WHERE type IN (%s)"
             % ",".join("?" * len(self.AIRSPACE_TYPES)))
        out = []
        for r in self.db.execute(q, self.AIRSPACE_TYPES):
            pts = decode_geometry(r["geometry"], (r["min_laty"], r["max_laty"], r["min_lonx"], r["max_lonx"]))
            if len(pts) < 3:
                continue
            pts = simplify(pts, tolerance)
            flat = []
            for lon, lat in pts:
                flat += [round(lon, 4), round(lat, 4)]
            out.append([r["type"], r["name"], r["com_frequency"], r["com_name"], r["min_altitude"], r["min_altitude_type"],
                        r["max_altitude"], r["max_altitude_type"], flat])
        return out

    # ------------------------------------------------------------ plan de roulage tel que MSFS le dessine
    def _cols(self, table):
        return {r[1] for r in self.db.execute(f"PRAGMA table_info({table})")}

    def taxi(self, code):
        """Taxiways, postes, aires et pistes de l'aéroport, tels qu'ils sont dans la scène MSFS.
        Données brutes : le carnet les met en forme (même format que le plan OpenStreetMap)."""
        a = self.db.execute("SELECT airport_id, lonx, laty FROM airport WHERE ident=? LIMIT 1", (code,)).fetchone()
        if not a:
            return None
        aid, box = a["airport_id"], (a["laty"] - 0.15, a["laty"] + 0.15, a["lonx"] - 0.2, a["lonx"] + 0.2)
        out = {"code": code, "lat": a["laty"], "lon": a["lonx"], "paths": [], "parkings": [], "aprons": [], "runways": []}
        tables = {r[0] for r in self.db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "taxi_path" in tables:
            for r in self.db.execute("SELECT type, name, width, start_type, start_lonx, start_laty, end_type, end_lonx, end_laty "
                                     "FROM taxi_path WHERE airport_id=?", (aid,)):
                out["paths"].append([r["type"], (r["name"] or "").strip(), r["width"], r["start_type"],
                                     round(r["start_lonx"], 7), round(r["start_laty"], 7), r["end_type"],
                                     round(r["end_lonx"], 7), round(r["end_laty"], 7)])
        if "parking" in tables:
            c = self._cols("parking")
            sfx = "suffix" if "suffix" in c else "''"
            for r in self.db.execute(f"SELECT type, name, number, {sfx} AS suffix, radius, heading, has_jetway, lonx, laty "
                                     "FROM parking WHERE airport_id=?", (aid,)):
                out["parkings"].append([r["type"], r["name"], r["number"], r["suffix"] or "", r["radius"], r["heading"],
                                        r["has_jetway"], round(r["lonx"], 7), round(r["laty"], 7)])
        if "apron" in tables:
            c = self._cols("apron")
            blobs = [x for x in ("geometry", "vertices2", "vertices") if x in c]
            for r in self.db.execute(f"SELECT {', '.join(blobs)} FROM apron WHERE airport_id=?", (aid,)):
                for b in blobs:
                    pts = decode_geometry(r[b], box) or decode_floats(r[b], box)
                    if len(pts) >= 3:
                        out["aprons"].append([v for lo, la in pts for v in (round(lo, 7), round(la, 7))])
                        break
        if "runway" in tables:
            for r in self.db.execute("SELECT r.width, r.primary_lonx, r.primary_laty, r.secondary_lonx, r.secondary_laty, "
                                     "p.name AS pn, s.name AS sn FROM runway r LEFT JOIN runway_end p ON p.runway_end_id = r.primary_end_id "
                                     "LEFT JOIN runway_end s ON s.runway_end_id = r.secondary_end_id WHERE r.airport_id=?", (aid,)):
                out["runways"].append([r["pn"] or "", r["sn"] or "", r["width"], r["primary_lonx"], r["primary_laty"],
                                       r["secondary_lonx"], r["secondary_laty"]])
        return out if out["paths"] or out["runways"] else None


def decode_floats(blob, box=None):
    """Suite brute de float32 lon, lat (sans compteur), d'un sens ou de l'autre."""
    if not blob or len(blob) < 24 or len(blob) % 8:
        return []
    for order in ("<", ">"):
        vals = struct.unpack(f"{order}{len(blob) // 4}f", blob)
        pts = list(zip(vals[0::2], vals[1::2]))
        if box and all(box[0] <= la <= box[1] and box[2] <= lo <= box[3] for lo, la in pts):
            return pts
    return []


def decode_geometry(blob, box=None):
    """Contour Little Navmap : QDataStream (gros-boutiste) = quint32 nombre de points, puis lon, lat en float32.
    On vérifie la cohérence avec le rectangle englobant ; sinon on essaie petit-boutiste et double précision."""
    if not blob or len(blob) < 4:
        return []
    for order, size, fmt in ((">", 8, "ff"), ("<", 8, "ff"), (">", 16, "dd"), ("<", 16, "dd")):
        n = struct.unpack(order + "I", blob[:4])[0]
        if n < 3 or 4 + n * size > len(blob) or 4 + n * size < len(blob) - 16:
            continue
        vals = struct.unpack(order + fmt * n, blob[4:4 + n * size])
        pts = list(zip(vals[0::2], vals[1::2]))
        if box and box[0] is not None:
            la0, la1, lo0, lo1 = box
            if not all(la0 - 0.2 <= la <= la1 + 0.2 and lo0 - 0.2 <= lo <= lo1 + 0.2 for lo, la in pts):
                continue
        elif not all(-180 <= lo <= 180 and -90 <= la <= 90 for lo, la in pts):
            continue
        return pts
    return []


def simplify(pts, tol):
    """Douglas-Peucker itératif (degrés) : garde la forme, divise le volume envoyé."""
    if len(pts) <= 8:
        return pts
    keep = [False] * len(pts)
    keep[0] = keep[-1] = True
    stack = [(0, len(pts) - 1)]
    while stack:
        a, b = stack.pop()
        ax, ay = pts[a]
        bx, by = pts[b]
        dx, dy = bx - ax, by - ay
        norm = (dx * dx + dy * dy) ** 0.5
        best, idx = 0.0, None
        for i in range(a + 1, b):
            px, py = pts[i]
            d = abs(dy * px - dx * py + bx * ay - by * ax) / norm if norm else ((px - ax) ** 2 + (py - ay) ** 2) ** 0.5
            if d > best:
                best, idx = d, i
        if idx is not None and best > tol:
            keep[idx] = True
            stack += [(a, idx), (idx, b)]
    out = [p for p, k in zip(pts, keep) if k]
    return out if len(out) >= 3 else pts


# ======================================================================= SimConnect direct (expérimental)
RECV_ID_FACILITY_DATA = 28
RECV_ID_FACILITY_DATA_END = 29
T_AIRPORT, T_APPROACH, T_APPROACH_LEG, T_FINAL_LEG, T_MISSED_LEG = 0, 5, 7, 8, 9
T_DEPARTURE, T_ARRIVAL, T_RUNWAY_TRANSITION, T_ENROUTE_TRANSITION = 10, 11, 12, 13
APPROACH_TYPES = {1: "GPS", 2: "VOR", 3: "NDB", 4: "ILS", 5: "LOC", 6: "SDF", 7: "LDA", 8: "VORDME", 9: "NDBDME",
                  10: "RNAV", 11: "LOCB"}
DESIGNATOR = {1: "L", 2: "R", 3: "C"}

LEG_FIELDS = ["FIX_ICAO", "FIX_REGION", "FIX_LATITUDE", "FIX_LONGITUDE", "APPROACH_ALT_DESC", "ALTITUDE1", "ALTITUDE2"]
LEG_FMT = "<8s8sddiff"
LAYOUT = {
    T_AIRPORT: ("<8sddiii", ["ICAO", "LATITUDE", "LONGITUDE", "N_DEPARTURES", "N_ARRIVALS", "N_APPROACHES"]),
    T_DEPARTURE: ("<8siii", ["NAME", "N_RUNWAY_TRANSITIONS", "N_ENROUTE_TRANSITIONS", "N_APPROACH_LEGS"]),
    T_ARRIVAL: ("<8siii", ["NAME", "N_RUNWAY_TRANSITIONS", "N_ENROUTE_TRANSITIONS", "N_APPROACH_LEGS"]),
    T_RUNWAY_TRANSITION: ("<iii", ["RUNWAY_NUMBER", "RUNWAY_DESIGNATOR", "N_APPROACH_LEGS"]),
    T_ENROUTE_TRANSITION: ("<8si", ["NAME", "N_APPROACH_LEGS"]),
    T_APPROACH: ("<iiii8s", ["TYPE", "SUFFIX", "RUNWAY_NUMBER", "RUNWAY_DESIGNATOR", "FAF_ICAO"]),
    T_APPROACH_LEG: (LEG_FMT, LEG_FIELDS),
}
# Début du champ Data : en-tête SIMCONNECT_RECV (12) + 6 DWORD + 1 bool. Les structures SimConnect sont
# empaquetées sur 1 octet (37) ; on vérifie quand même sur le code OACI du premier message reçu.
DATA_OFFSETS = (37, 40, 36, 38, 39)


def _s(b):
    return b.split(b"\x00")[0].decode("ascii", "ignore").strip() if isinstance(b, bytes) else b


class SimConnectFacilities:
    LABEL = "MSFS 2024 (SimConnect)"

    def __init__(self):
        import ctypes
        self.ct = ctypes
        try:
            import SimConnect as pkg
            path = os.path.join(os.path.dirname(pkg.__file__), "SimConnect.dll")
        except ImportError:
            path = "SimConnect.dll"
        self.dll = ctypes.WinDLL(path)
        self.h = None
        self.def_id = 7700
        self.req_id = 7700

    def _open(self):
        ct = self.ct
        if self.h:
            return True
        h = ct.c_void_p()
        hr = self.dll.SimConnect_Open(ct.byref(h), b"CarnetDeVol-Nav", None, 0, None, 0)
        if hr != 0:
            return False
        self.h = h
        self._define()
        return True

    def close(self):
        if self.h:
            try:
                self.dll.SimConnect_Close(self.h)
            except Exception:
                pass
        self.h = None

    def _add(self, field):
        self.dll.SimConnect_AddToFacilityDefinition(self.h, self.ct.c_uint(self.def_id), field.encode())

    def _legs(self, block):
        self._add(f"OPEN {block}")
        for f in LEG_FIELDS:
            self._add(f)
        self._add(f"CLOSE {block}")

    def _define(self):
        a = self._add
        a("OPEN AIRPORT")
        for f in LAYOUT[T_AIRPORT][1]:
            a(f)
        for proc in ("DEPARTURE", "ARRIVAL"):
            a(f"OPEN {proc}")
            for f in LAYOUT[T_DEPARTURE][1]:
                a(f)
            a("OPEN RUNWAY_TRANSITION")
            for f in LAYOUT[T_RUNWAY_TRANSITION][1]:
                a(f)
            self._legs("APPROACH_LEG")
            a("CLOSE RUNWAY_TRANSITION")
            a("OPEN ENROUTE_TRANSITION")
            for f in LAYOUT[T_ENROUTE_TRANSITION][1]:
                a(f)
            self._legs("APPROACH_LEG")
            a("CLOSE ENROUTE_TRANSITION")
            self._legs("APPROACH_LEG")
            a(f"CLOSE {proc}")
        a("OPEN APPROACH")
        for f in LAYOUT[T_APPROACH][1]:
            a(f)
        a("CLOSE APPROACH")
        a("CLOSE AIRPORT")

    def procedures(self, icao, timeout=20):
        """None si le simulateur est injoignable ou ne connaît pas l'aéroport."""
        nodes = self._fetch(icao, timeout)
        return self._convert(nodes) if nodes else None

    def airport_position(self, icao, timeout=10):
        """(lat, lon) d'un aérodrome connu de Flight Simulator, ou None."""
        nodes = self._fetch(icao, timeout)
        for n in (nodes or {}).values():
            if n["type"] == T_AIRPORT:
                d = n["data"]
                if d.get("LATITUDE") or d.get("LONGITUDE"):
                    return float(d["LATITUDE"]), float(d["LONGITUDE"])
        return None

    def _fetch(self, icao, timeout=20):
        if not self._open():
            return None
        ct = self.ct
        self.req_id += 1
        req = self.req_id
        hr = self.dll.SimConnect_RequestFacilityData(self.h, ct.c_uint(self.def_id), ct.c_uint(req),
                                                     icao.encode(), b"")
        if hr != 0:
            self.close()
            return None
        nodes, deadline = {}, time.time() + timeout
        offset = None
        p_data, cb = ct.POINTER(ct.c_ubyte)(), ct.c_uint()
        done = False
        while time.time() < deadline and not done:
            got = False
            while self.dll.SimConnect_GetNextDispatch(self.h, ct.byref(p_data), ct.byref(cb)) == 0:
                got = True
                buf = ct.string_at(p_data, cb.value)
                if len(buf) < 16:
                    continue
                size, _ver, rid = struct.unpack_from("<III", buf, 0)
                user_req = struct.unpack_from("<I", buf, 12)[0]
                if user_req != req:
                    continue
                if rid == RECV_ID_FACILITY_DATA_END or len(buf) == 16:
                    done = True
                    break
                if rid == RECV_ID_FACILITY_DATA or len(buf) > 40:
                    uniq, parent, typ = struct.unpack_from("<III", buf, 16)
                    if offset is None:
                        key = icao.encode()
                        offset = next((o for o in DATA_OFFSETS if buf[o:o + len(key)] == key), DATA_OFFSETS[0])
                    layout = LAYOUT.get(typ) or (LAYOUT[T_APPROACH_LEG] if typ in (T_FINAL_LEG, T_MISSED_LEG) else None)
                    if not layout:
                        continue
                    try:
                        vals = struct.unpack_from(layout[0], buf, offset)
                    except struct.error:
                        continue
                    nodes[uniq] = {"type": typ, "parent": parent, "data": dict(zip(layout[1], vals)), "children": []}
            if not got:
                time.sleep(0.05)
        if not nodes:
            return None
        for n in nodes.values():
            if n["parent"] in nodes:
                nodes[n["parent"]]["children"].append(n)
        return nodes

    @staticmethod
    def _leg(n):
        d = n["data"]
        ident = _s(d["FIX_ICAO"])
        if not ident or (abs(d["FIX_LATITUDE"]) < 1e-6 and abs(d["FIX_LONGITUDE"]) < 1e-6):
            return None
        return {"ident": ident, "region": _s(d["FIX_REGION"]) or None, "lat": d["FIX_LATITUDE"],
                "lon": d["FIX_LONGITUDE"], "alt_desc": d["APPROACH_ALT_DESC"],
                "alt1": round(d["ALTITUDE1"] * M_TO_FT) if d["ALTITUDE1"] else None,
                "alt2": round(d["ALTITUDE2"] * M_TO_FT) if d["ALTITUDE2"] else None}

    def _convert(self, nodes):
        legs_of = lambda n: [x for x in (self._leg(c) for c in n["children"] if c["type"] == T_APPROACH_LEG) if x]
        out = []
        for n in nodes.values():
            if n["type"] in (T_DEPARTURE, T_ARRIVAL):
                kind = "SID" if n["type"] == T_DEPARTURE else "STAR"
                name = _s(n["data"]["NAME"])
                common = legs_of(n)
                trans = [{"name": _s(c["data"]["NAME"]), "legs": legs_of(c)}
                         for c in n["children"] if c["type"] == T_ENROUTE_TRANSITION]
                rts = [c for c in n["children"] if c["type"] == T_RUNWAY_TRANSITION]
                if not rts:
                    out.append({"kind": kind, "name": name, "runway": None, "legs": common, "transitions": trans})
                for rt in rts:
                    num = rt["data"]["RUNWAY_NUMBER"]
                    rwy = f"{num:02d}{DESIGNATOR.get(rt['data']['RUNWAY_DESIGNATOR'], '')}" if num else None
                    legs = legs_of(rt) + common if kind == "SID" else common + legs_of(rt)
                    out.append({"kind": kind, "name": name, "runway": rwy, "legs": legs, "transitions": trans})
            elif n["type"] == T_APPROACH:
                d = n["data"]
                t = APPROACH_TYPES.get(d["TYPE"], "APP")
                num = d["RUNWAY_NUMBER"]
                rwy = f"{num:02d}{DESIGNATOR.get(d['RUNWAY_DESIGNATOR'], '')}" if num else None
                suf = chr(d["SUFFIX"]) if 64 < d["SUFFIX"] < 91 else None
                pick = lambda typ: [x for x in (self._leg(c) for c in n["children"] if c["type"] == typ) if x]
                trans = [{"name": _s(c["data"].get("NAME", "")) if isinstance(c.get("data"), dict) else "", "legs": legs_of(c)}
                         for c in n["children"] if c["type"] not in (T_APPROACH_LEG, T_FINAL_LEG, T_MISSED_LEG)]
                out.append({"kind": "APP", "type": t, "suffix": suf, "runway": rwy, "legs": pick(T_FINAL_LEG),
                            "missed": pick(T_MISSED_LEG), "transitions": [x for x in trans if x["legs"]],
                            "name": f"{t}{(' ' + suf) if suf else ''} {rwy or ''}".strip()})
        return out
