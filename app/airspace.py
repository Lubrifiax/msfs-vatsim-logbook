"""Espaces aériens (classes A à G, zones réglementées) lus dans la base Little Navmap par le pont.

Le pont envoie une fois les contours simplifiés ; le serveur les garde et répond à trois questions :
quels espaces sont visibles sur la carte, dans quel espace est l'avion, et lesquels la route traverse.
"""
import json
import math
import time

from . import db

SCHEMA = """
CREATE TABLE IF NOT EXISTS airspace(id INTEGER PRIMARY KEY, type TEXT, cls TEXT, name TEXT, freq REAL, freq_name TEXT,
    lo INTEGER, lo_ref TEXT, hi INTEGER, hi_ref TEXT, minlat REAL, maxlat REAL, minlon REAL, maxlon REAL, geom TEXT);
CREATE INDEX IF NOT EXISTS airspace_box ON airspace(minlat, maxlat, minlon, maxlon);
"""

# type Little Navmap -> classe affichée ; T (zone de tour, CTR) se comporte comme une classe D
TYPE_CLASS = {"CA": "A", "CB": "B", "CC": "C", "CD": "D", "CE": "E", "CF": "F", "CG": "G", "T": "D", "MCTR": "D",
              "TRSA": "C", "R": "R", "P": "P", "DA": "Q"}
CONTROLLED = "ABCDE"
RANK = {"A": 0, "B": 1, "C": 2, "D": 3, "E": 4, "F": 5, "G": 6, "P": -3, "R": -2, "Q": -1}
TYPE_NAMES = {"R": "zone réglementée", "P": "zone interdite", "Q": "zone dangereuse"}

ADVICE = {
    "A": ("IFR uniquement : le VFR y est interdit. Clairance et contact radio obligatoires.", True),
    "B": ("Clairance obligatoire en IFR comme en VFR, contact radio permanent avec le contrôle.", True),
    "C": ("Clairance obligatoire en IFR comme en VFR, contact radio permanent. En VFR, le contrôle te donne le trafic.", True),
    "D": ("Clairance obligatoire en IFR comme en VFR : appelle le contrôle avant d'y entrer et reste sur sa fréquence.", True),
    "E": ("Contrôlé pour l'IFR (clairance). En VFR, ni clairance ni contact obligatoires : contact conseillé, transpondeur en mode C.", False),
    "F": ("Service consultatif pour l'IFR, VFR libre.", False),
    "G": ("Espace non contrôlé : pas de clairance. Annonce-toi en auto-information (UNICOM 122.800 sur VATSIM).", False),
    "R": ("Zone réglementée : contourne-la ou demande l'autorisation au contrôle avant d'y entrer.", True),
    "P": ("Zone interdite : contourne-la.", True),
    "Q": ("Zone dangereuse (tirs, parachutage…) : contourne-la si elle est active, renseigne-toi auprès du contrôle.", False),
}
VATSIM_NOTE = ("Sur VATSIM, ces règles s'appliquent quand un contrôleur couvre l'espace ; si personne n'est connecté, "
               "reste en auto-information sur UNICOM 122.800.")


def init():
    from contextlib import closing
    with closing(db.connect()) as c:
        c.executescript(SCHEMA)
        c.commit()


# ---------------------------------------------------------------- stockage
def _freq(v):
    try:
        v = float(v or 0)
    except (TypeError, ValueError):
        return None
    while v > 1000:                 # Little Navmap : MHz × 1000 (parfois × 1 000 000)
        v /= 1000
    return round(v, 3) if 108 <= v <= 137 else None


def store(rows, source, version):
    """rows : [type, nom, freq, nom_freq, plancher, réf, plafond, réf, [lon, lat, lon, lat…]]"""
    out = []
    for r in rows:
        try:
            typ, name, freq, fname, lo, lo_ref, hi, hi_ref, flat = r[:9]
        except (TypeError, ValueError):
            continue
        cls = TYPE_CLASS.get(str(typ or "").upper())
        if not cls or not flat or len(flat) < 6:
            continue
        lons, lats = flat[0::2], flat[1::2]
        if not all(-180 <= x <= 180 for x in lons) or not all(-90 <= y <= 90 for y in lats):
            continue
        out.append((typ, cls, (name or "").strip(), _freq(freq), (fname or "").strip() or None, int(lo or 0), lo_ref or "MSL",
                    int(hi) if hi not in (None, "") else 99999, hi_ref or "MSL", min(lats), max(lats), min(lons), max(lons),
                    json.dumps([round(x, 4) for x in flat], separators=(",", ":"))))
    db.execute("DELETE FROM airspace")
    db.executemany("INSERT INTO airspace(type, cls, name, freq, freq_name, lo, lo_ref, hi, hi_ref, minlat, maxlat, minlon, maxlon, geom)"
                   " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)", out)
    db.execute("INSERT OR REPLACE INTO nav_meta(key, value) VALUES('airspace_version', ?), ('airspace_count', ?),"
               " ('airspace_source', ?), ('airspace_updated', ?)", (str(version), str(len(out)), source, str(int(time.time()))))
    _cache.clear()
    return len(out)


def status():
    m = {r["key"]: r["value"] for r in db.query("SELECT key, value FROM nav_meta WHERE key LIKE 'airspace_%'")}
    return {"count": int(m.get("airspace_count") or 0), "version": m.get("airspace_version"),
            "source": m.get("airspace_source"), "updated": int(m["airspace_updated"]) if m.get("airspace_updated") else None}


# ---------------------------------------------------------------- géométrie
_cache = {}


def _rows(minlat, maxlat, minlon, maxlon, limit=3000):
    return db.query("SELECT * FROM airspace WHERE maxlat >= ? AND minlat <= ? AND maxlon >= ? AND minlon <= ?"
                    " ORDER BY (maxlat - minlat) * (maxlon - minlon) LIMIT ?", (minlat, maxlat, minlon, maxlon, limit))


def _poly(r):
    g = _cache.get(r["id"])
    if g is None:
        flat = json.loads(r["geom"])
        g = list(zip(flat[0::2], flat[1::2]))
        if len(_cache) > 20000:
            _cache.clear()
        _cache[r["id"]] = g
    return g


def _inside(lon, lat, poly):
    ins, j = False, len(poly) - 1
    for i in range(len(poly)):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if (yi > lat) != (yj > lat) and lon < (xj - xi) * (lat - yi) / ((yj - yi) or 1e-12) + xi:
            ins = not ins
        j = i
    return ins


def _alt_ok(r, alt, ground=0):
    lo = r["lo"] + (ground if r["lo_ref"] == "AGL" else 0)
    hi = r["hi"] + (ground if r["hi_ref"] == "AGL" else 0)
    return lo - 50 <= alt <= hi + 50


def limits(r):
    def one(v, ref):
        if v is None or v >= 99999 or ref in ("UL", "UNL"):
            return "illimité"
        if v <= 0:
            return "sol"
        if v >= 18000 and ref != "AGL":
            return f"FL{round(v / 100):03d}"
        return f"{v:,} ft".replace(",", " ") + (" sol" if ref == "AGL" else "")
    return f"{one(r['lo'], r['lo_ref'])} – {one(r['hi'], r['hi_ref'])}"


def _pub(r):
    return {"id": r["id"], "cls": r["cls"], "type": r["type"], "name": r["name"] or TYPE_NAMES.get(r["cls"], f"classe {r['cls']}"),
            "freq": r["freq"], "freq_name": r["freq_name"], "lo": r["lo"], "lo_ref": r["lo_ref"], "hi": r["hi"],
            "hi_ref": r["hi_ref"], "limits": limits(r)}


def has_data(lat, lon, radius_deg=1.5):
    return bool(db.query("SELECT 1 FROM airspace WHERE maxlat >= ? AND minlat <= ? AND maxlon >= ? AND minlon <= ? LIMIT 1",
                         (lat - radius_deg, lat + radius_deg, lon - radius_deg, lon + radius_deg)))


def at(lat, lon, alt, ground=0):
    """Espaces contenant le point, du plus contraignant au moins contraignant."""
    found = [r for r in _rows(lat, lat, lon, lon, 400) if _alt_ok(r, alt, ground) and _inside(lon, lat, _poly(r))]
    found.sort(key=lambda r: RANK.get(r["cls"], 9))
    return found


def classify(lat, lon, alt, ground=0):
    """Classe de l'espace au point (G hors de tout espace connu), et l'espace correspondant."""
    rows = at(lat, lon, alt, ground)
    ctl = [r for r in rows if r["cls"] in CONTROLLED or r["cls"] == "F"]
    special = [r for r in rows if r["cls"] in "RPQ"]
    main = ctl[0] if ctl else None
    return {"cls": main["cls"] if main else "G", "space": _pub(main) if main else None,
            "special": [_pub(r) for r in special]}


def advice(cls, rules="IFR"):
    txt, contact = ADVICE.get(cls, ADVICE["G"])
    if cls == "A" and rules == "VFR":
        txt = "Classe A : interdite en VFR. Reste en dessous ou contourne-la."
    if cls in ("E", "F") and rules == "IFR":
        txt, contact = "Contrôlé pour l'IFR : tu restes sous clairance, en contact avec le contrôle.", True
    if cls == "G" and rules == "IFR":
        txt = "Espace non contrôlé : pas de service de contrôle. Sur VATSIM, reste sur UNICOM 122.800 si personne ne te couvre."
    return {"text": txt, "contact": contact}


def bbox_geojson(minlat, maxlat, minlon, maxlon, classes=None):
    feats = []
    for r in _rows(minlat, maxlat, minlon, maxlon, 1500):
        if classes and r["cls"] not in classes:
            continue
        g = _poly(r)
        if (r["maxlat"] - r["minlat"]) > 15 or (r["maxlon"] - r["minlon"]) > 20:      # contours géants (océans) : inutiles
            continue
        ring = [[x, y] for x, y in g]
        if ring and ring[0] != ring[-1]:
            ring.append(ring[0])
        feats.append({"type": "Feature", "properties": _pub(r), "geometry": {"type": "Polygon", "coordinates": [ring]}})
    return {"type": "FeatureCollection", "features": feats}


def _interp(a, b, t):
    return a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t


def along(samples, rules="IFR"):
    """samples : [(dist_nm, lat, lon, alt_ft)] le long de la route. Renvoie les tronçons d'espace traversés."""
    if not samples:
        return {"available": False, "segments": []}
    lats = [s[1] for s in samples]
    lons = [s[2] for s in samples]
    rows = _rows(min(lats), max(lats), min(lons), max(lons), 4000)
    if not rows and not has_data(samples[0][1], samples[0][2]):
        return {"available": status()["count"] > 0, "segments": []}
    segs = []
    for d, lat, lon, alt in samples:
        cand = [r for r in rows if r["minlat"] <= lat <= r["maxlat"] and r["minlon"] <= lon <= r["maxlon"]
                and _alt_ok(r, alt) and _inside(lon, lat, _poly(r))]
        cand.sort(key=lambda r: RANK.get(r["cls"], 9))
        ctl = next((r for r in cand if r["cls"] in "ABCDEF"), None)
        key = (ctl["id"] if ctl else None)
        cls = ctl["cls"] if ctl else "G"
        specials = [r for r in cand if r["cls"] in "RPQ"]
        if segs and segs[-1]["_key"] == key:
            segs[-1]["to_nm"] = d
            segs[-1]["alt_max"] = max(segs[-1]["alt_max"], alt)
            segs[-1]["alt_min"] = min(segs[-1]["alt_min"], alt)
        else:
            segs.append({"_key": key, "cls": cls, "space": _pub(ctl) if ctl else None, "from_nm": d, "to_nm": d,
                         "alt_min": alt, "alt_max": alt, "special": []})
        for r in specials:
            if all(x["id"] != r["id"] for x in segs[-1]["special"]):
                segs[-1]["special"].append(_pub(r))
    # on fusionne les tronçons de moins de 1 NM (bords de polygones)
    out = []
    for s in segs:
        if out and s["to_nm"] - s["from_nm"] < 1 and s is not segs[-1]:
            out[-1]["to_nm"] = s["to_nm"]
            out[-1]["special"] += [x for x in s["special"] if all(y["id"] != x["id"] for y in out[-1]["special"])]
            continue
        if out and out[-1]["_key"] == s["_key"]:
            out[-1]["to_nm"] = s["to_nm"]
            continue
        out.append(s)
    for i, s in enumerate(out):
        s.pop("_key", None)
        if i:
            s["from_nm"] = out[i - 1]["to_nm"]
        s["from_nm"], s["to_nm"] = round(s["from_nm"], 1), round(s["to_nm"], 1)
        s["alt_min"], s["alt_max"] = int(round(s["alt_min"] / 100) * 100), int(round(s["alt_max"] / 100) * 100)
        s["advice"] = advice(s["cls"], rules)
    return {"available": True, "segments": out, "note": VATSIM_NOTE}


def lookahead(lat, lon, alt, hdg, gs, vs, rules="IFR", ground=0):
    """Prochain changement de classe droit devant (jusqu'à 6 minutes ou 15 NM)."""
    here = classify(lat, lon, alt, ground)
    horizon = max(5.0, min(15.0, (gs or 100) / 10))
    k = math.radians(hdg or 0)
    steps = 10
    for i in range(1, steps + 1):
        d = horizon * i / steps
        la = lat + d / 60 * math.cos(k)
        lo = lon + d / 60 * math.sin(k) / max(0.2, math.cos(math.radians(lat)))
        a = alt + (vs or 0) * (d / max(gs or 100, 40) * 60)
        nxt = classify(la, lo, a)
        if nxt["cls"] != here["cls"] or (nxt["space"] or {}).get("id") != (here["space"] or {}).get("id"):
            return here, {**nxt, "in_nm": round(d, 1), "in_min": round(d / max(gs or 100, 40) * 60, 1),
                          "advice": advice(nxt["cls"], rules)}
    return here, None
