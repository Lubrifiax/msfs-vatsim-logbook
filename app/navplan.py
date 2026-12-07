"""Construction et vérification d'une route : balises VOR réelles, relief, altitude de sécurité,
règle semi-circulaire et profil vertical."""
import math

from . import airports, airspace, terrain
from .flights import gc_distance

CORRIDOR_NM = 5          # largeur de part et d'autre de la route pour chercher le relief
MAX_SAMPLES = 110        # points sur l'axe (x3 avec les deux bords du couloir)
VOR_TYPES = {"VOR", "VOR-DME", "VORTAC"}
NDB_TYPES = {"NDB", "NDB-DME"}

# pentes moyennes (pieds par mille nautique) selon la catégorie
GRADIENTS = {
    "ligne": (300, 320), "affaires": (330, 320), "regional": (350, 320), "militaire": (400, 330),
    "ga": (450, 300), "brousse": (450, 300), "historique": (400, 300), "hydro": (400, 300),
    "heli": (600, 500), "loisir": (300, 300),
}


# ---------------------------------------------------------------- géodésie
def _fl(ft):
    """FL350 au-dessus de 18 000 ft, sinon une altitude en pieds."""
    ft = int(ft)
    return f"FL{round(ft / 100):03d}" if ft >= 18000 else f"{ft:,} ft".replace(",", "\u202f")


def bearing(lat1, lon1, lat2, lon2):
    p1, p2, dl = math.radians(lat1), math.radians(lat2), math.radians(lon2 - lon1)
    y = math.sin(dl) * math.cos(p2)
    x = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    return (math.degrees(math.atan2(y, x)) + 360) % 360


def destination(lat, lon, brg, nm):
    d = nm / 3440.065
    p1, l1, b = math.radians(lat), math.radians(lon), math.radians(brg)
    p2 = math.asin(math.sin(p1) * math.cos(d) + math.cos(p1) * math.sin(d) * math.cos(b))
    l2 = l1 + math.atan2(math.sin(b) * math.sin(d) * math.cos(p1), math.cos(d) - math.sin(p1) * math.sin(p2))
    return math.degrees(p2), (math.degrees(l2) + 540) % 360 - 180


def interpolate(lat1, lon1, lat2, lon2, f):
    p1, l1, p2, l2 = map(math.radians, (lat1, lon1, lat2, lon2))
    d = 2 * math.asin(min(1, math.sqrt(math.sin((p2 - p1) / 2) ** 2
                                     + math.cos(p1) * math.cos(p2) * math.sin((l2 - l1) / 2) ** 2)))
    if d < 1e-9:
        return lat1, lon1
    a, b = math.sin((1 - f) * d) / math.sin(d), math.sin(f * d) / math.sin(d)
    x = a * math.cos(p1) * math.cos(l1) + b * math.cos(p2) * math.cos(l2)
    y = a * math.cos(p1) * math.sin(l1) + b * math.cos(p2) * math.sin(l2)
    z = a * math.sin(p1) + b * math.sin(p2)
    return math.degrees(math.atan2(z, math.hypot(x, y))), math.degrees(math.atan2(y, x))


def cross_along(lat, lon, lat1, lon1, lat2, lon2):
    """Écart latéral et distance parcourue (NM) d'un point par rapport à l'orthodromie 1 -> 2."""
    r = 3440.065
    d13 = gc_distance(lat1, lon1, lat, lon) / r
    t13, t12 = math.radians(bearing(lat1, lon1, lat, lon)), math.radians(bearing(lat1, lon1, lat2, lon2))
    xt = math.asin(max(-1, min(1, math.sin(d13) * math.sin(t13 - t12))))
    at = math.acos(max(-1, min(1, math.cos(d13) / max(1e-12, math.cos(xt)))))
    if math.cos(t13 - t12) < 0:
        at = -at
    return abs(xt) * r, at * r


# ---------------------------------------------------------------- route par balises
def vor_route(dep, arr, spec, include_ndb=False):
    """Choisit des VOR réels proches de l'orthodromie, espacés régulièrement."""
    total = gc_distance(dep["lat"], dep["lon"], arr["lat"], arr["lon"])
    if total < 40:
        return []
    ideal = max(30, min(110 if spec["cat"] in ("ligne", "affaires") else 70, total / 5))
    max_xt = max(8, min(30, total * 0.06))
    types = VOR_TYPES | (NDB_TYPES if include_ndb else set())
    cands = []
    lat_lo, lat_hi = min(dep["lat"], arr["lat"]) - 3, max(dep["lat"], arr["lat"]) + 3
    for n in airports.navaids():
        if n["type"] not in types or not (lat_lo <= n["lat"] <= lat_hi):
            continue
        xt, at = cross_along(n["lat"], n["lon"], dep["lat"], dep["lon"], arr["lat"], arr["lon"])
        if xt <= max_xt and 15 < at < total - 15:
            cands.append((at, xt, n))
    cands.sort(key=lambda c: c[0])
    route, pos = [], 0.0
    while total - pos > ideal * 1.2:
        window = [c for c in cands if ideal * 0.5 <= c[0] - pos <= ideal * 1.6]
        if not window:
            nxt = [c for c in cands if c[0] - pos > ideal * 0.5]
            if not nxt:
                break
            window = nxt[:1]
        best = min(window, key=lambda c: c[1] * 1.5 + abs((c[0] - pos) - ideal) * 0.3
                   + (0 if c[2]["type"] in VOR_TYPES else 8))
        route.append(best[2])
        pos = best[0]
    return route


# ---------------------------------------------------------------- altitude
def semicircular(alt, course, ifr):
    """Arrondit vers le haut au niveau conforme : impair vers l'est (0-179°), pair vers l'ouest."""
    east = course < 180
    if ifr:
        thousands = max(1, math.ceil(alt / 1000))
        while (thousands % 2 == 1) != east:
            thousands += 1
        return thousands * 1000
    hundreds = max(alt, 1500)
    base = math.ceil((hundreds - 500) / 1000)
    while (base % 2 == 1) != east:
        base += 1
    return base * 1000 + 500


def _n(v):
    return f"{int(round(v)):,}".replace(",", "\u202f")


def safety_margin(max_terrain):
    return 2000 if max_terrain >= 3000 else 1000


async def analyse(dep, arr, spec, waypoints=None, planned_alts=None, cruise_alt=None):
    """waypoints : liste de dicts {ident, lat, lon, ...} entre le départ et l'arrivée (sans eux).
    planned_alts : altitudes prévues par point (OFP SimBrief), sinon le profil est calculé."""
    pts = [{"ident": dep["code"], "type": "APT", "lat": dep["lat"], "lon": dep["lon"]}]
    pts += [dict(w) for w in (waypoints or [])]
    pts.append({"ident": arr["code"], "type": "APT", "lat": arr["lat"], "lon": arr["lon"]})

    cum = [0.0]
    for a, b in zip(pts, pts[1:]):
        b["leg_nm"] = round(gc_distance(a["lat"], a["lon"], b["lat"], b["lon"]), 1)
        b["course"] = round(bearing(a["lat"], a["lon"], b["lat"], b["lon"]))
        cum.append(cum[-1] + b["leg_nm"])
    total = cum[-1]
    for p, c in zip(pts, cum):
        p["dist_nm"] = round(c, 1)

    # échantillonnage le long de la route et des deux bords du couloir
    step = max(1.0, total / MAX_SAMPLES)
    samples = []
    for i, (a, b) in enumerate(zip(pts, pts[1:])):
        leg = b["leg_nm"]
        n = max(1, int(leg / step))
        for k in range(n + (1 if i == len(pts) - 2 else 0)):
            f = k / n
            la, lo = interpolate(a["lat"], a["lon"], b["lat"], b["lon"], f)
            brg = bearing(a["lat"], a["lon"], b["lat"], b["lon"])
            samples.append((cum[i] + leg * f, la, lo, brg))
    query = []
    for _, la, lo, brg in samples:
        query.append((la, lo))
        query.append(destination(la, lo, brg + 90, CORRIDOR_NM))
        query.append(destination(la, lo, brg - 90, CORRIDOR_NM))
    elev = await terrain.elevations(query)
    prof_d, prof_t, prof_axis = [], [], []
    max_t, max_at = 0, None
    for i, (d, la, lo, _) in enumerate(samples):
        e_axis, e_l, e_r = elev[3 * i], elev[3 * i + 1], elev[3 * i + 2]
        e = max(e_axis, e_l, e_r)
        prof_d.append(round(d, 1))
        prof_t.append(e)
        prof_axis.append(e_axis)
        if e > max_t:
            max_t, max_at = e, {"lat": la, "lon": lo, "dist_nm": round(d)}

    # IFR : altitude minimale de secteur (+1 000 ft, +2 000 ft en montagne). VFR : on voit le relief,
    # 1 000 ft au-dessus du point le plus haut du couloir suffisent (500 ft exigés par la réglementation)
    margin = safety_margin(max_t) if spec["ifr"] else 1000
    msa = int(math.ceil((max_t + margin) / 100) * 100)
    course = bearing(dep["lat"], dep["lon"], arr["lat"], arr["lon"])
    climb, desc = GRADIENTS.get(spec["cat"], (350, 320))
    dep_el, arr_el = dep.get("elev") or prof_axis[0], arr.get("elev") or prof_axis[-1]
    ifr = spec["ifr"]
    warnings = []

    forced = False
    if planned_alts:
        alt_plan = max(planned_alts)
        rule = "Altitudes du plan SimBrief"
    else:
        # part du trajet laissée à la montée et à la descente : les jets gagnent à monter haut même pour peu
        # de temps, les avions légers et turbopropulseurs volent plus bas et gardent un vrai palier (60 % du trajet)
        jet = spec["cat"] in ("ligne", "affaires", "militaire")
        share = 0.55 if jet else 0.4
        by_distance = share * total / (1 / climb + 1 / desc) + min(dep_el, arr_el)
        desired = min(spec["cruise_ft"], spec["ceiling_ft"], by_distance)
        # règle semi-circulaire VFR : seulement à plus de 3 000 ft du sol ; plus bas, n'importe quels 500 ft
        ground = sorted(prof_axis)[len(prof_axis) // 2] if prof_axis else min(dep_el, arr_el)
        low = max(msa, max(dep_el, arr_el) + 1000)

        def level(a):
            if not ifr and a - ground < 3000:
                return int(math.ceil(a / 500) * 500)
            return semicircular(a, course, ifr)
        floor = level(low)                                                          # le plus bas permis
        if cruise_alt:
            alt_plan = semicircular(max(cruise_alt, msa, max(dep_el, arr_el) + 1000), course, ifr)
        else:
            # niveau réglementaire le plus proche SOUS l'altitude visée (pas au-dessus), sans descendre sous le plancher
            alt_plan = max(level(max(desired, low)), floor)
            while alt_plan - 2000 >= floor and alt_plan > desired + 200:
                alt_plan -= 2000
            if alt_plan > desired + 200 and alt_plan - floor < 2000:
                alt_plan = floor

            def cruise_share(a):
                return 1 - (max(0, a - dep_el) / climb + max(0, a - arr_el) / desc) / total
            while alt_plan - 2000 >= floor and cruise_share(alt_plan) < 1 - share - 0.05:
                alt_plan -= 2000
            if cruise_share(alt_plan) < 1 - share - 0.05 and alt_plan > floor:
                alt_plan = floor
        if not ifr and alt_plan > 19500:
            alt_plan = semicircular(19000, course, False)
        forced = not cruise_alt and alt_plan == floor and floor > by_distance + 1000
        rule = ("IFR : niveaux impairs vers l'est, pairs vers l'ouest" if ifr
                else "VFR : milliers impairs + 500 ft vers l'est, pairs + 500 ft vers l'ouest (au-delà de 3 000 ft sol)")
        if alt_plan > spec["ceiling_ft"]:
            warnings.append(f"Le relief impose au moins {_n(msa)} ft, au-dessus du plafond de l'avion "
                            f"({_n(spec['ceiling_ft'])} ft). Choisis une autre route ou un autre avion.")
        if spec.get("range_nm") and total > spec["range_nm"]:
            warnings.append(f"Distance ({round(total)} NM) supérieure à l'autonomie de l'avion "
                            f"(~{spec['range_nm']} NM) : prévois une escale.")

    def planned_at(d):
        if planned_alts:
            for i in range(1, len(cum)):
                if d <= cum[i] or i == len(cum) - 1:
                    a0, a1 = planned_alts[i - 1] or 0, planned_alts[i] or 0
                    seg = cum[i] - cum[i - 1] or 1
                    return a0 + (a1 - a0) * (d - cum[i - 1]) / seg
        return min(alt_plan, dep_el + climb * d, arr_el + desc * (total - d))

    prof_p = [round(planned_at(d)) for d in prof_d]
    vertical = _vertical(pts, cum, total, alt_plan, dep_el, arr_el, climb, desc, spec,
                         prof_d if planned_alts else None, prof_p if planned_alts else None)
    cruise_nm = vertical["tod"]["dist_nm"] - vertical["toc"]["dist_nm"]
    if forced and cruise_nm < 0.35 * total:
        where = f" (point le plus haut : {_n(max_t)} ft à {max_at['dist_nm']} NM du départ)" if max_at else ""
        warnings.append(f"Le relief impose au moins {_n(alt_plan)} ft sur ce trajet{where} : la croisière sera courte. "
                        + ("En VFR, tu peux voler plus bas en contournant les sommets par les vallées, en gardant 1 000 ft au-dessus du relief."
                           if not ifr else "C'est normal en montagne."))
    if total > 25 and cruise_nm < max(0.15 * total, 8):
        if planned_alts:
            fit = semicircular(max(0.55 * total / (1 / climb + 1 / desc) + min(dep_el, arr_el), msa), course, ifr)
            warnings.append(f"Le plan SimBrief monte à {_fl(alt_plan)} : sur {round(total)} NM, il ne reste que "
                            f"{max(0, round(cruise_nm))} NM de croisière, la descente suit presque aussitôt la montée. "
                            f"Pour un vrai palier, demande plutôt {_fl(fit)} dans SimBrief (champ « Cruise altitude »).")
        elif cruise_alt:
            warnings.append(f"À {_fl(alt_plan)}, il ne reste que {max(0, round(cruise_nm))} NM de croisière sur ce trajet : "
                            f"choisis une altitude plus basse pour avoir un vrai palier.")
    conflicts = []
    for d, t, p in zip(prof_d, prof_t, prof_p):
        if 8 < d < total - 12 and p < t + 500:
            conflicts.append((d, t, p))
    if conflicts:
        d, t, p = max(conflicts, key=lambda c: c[1] - c[2])
        if d < total / 2:
            advice = "monte plus vite (pente plus forte, circuit d'attente en montée) ou choisis un départ qui contourne"
        else:
            advice = "commence la descente plus tard et suis la procédure d'approche publiée"
        warnings.append(f"Relief à {_n(t)} ft à {round(d)} NM du départ alors que le profil standard passe à "
                        f"{_n(p)} ft : {advice}.")

    for side, a in (("départ", dep), ("arrivée", arr)):
        if a.get("runways"):
            need = spec.get("runway_ft") or 0
            longest = a["longest_hard_ft"] if spec["hard"] else a["longest_ft"]
            if spec["vertical"] or spec.get("water_only"):
                continue
            if need and longest and longest < need:
                warnings.append(f"Piste la plus longue à {a['code']} ({side}) : {_n(longest)} ft, "
                                f"il en faut environ {_n(need)} pour cet avion.")

    # durée décollage → atterrissage d'après le profil (montée plus lente, descente) + tour de piste / approche
    if spec["cruise_kt"]:
        light = spec["cat"] in ("ga", "brousse", "historique", "hydro", "heli", "loisir")
        ete_min = round(vertical["tod"]["time_min"] + (total - vertical["tod"]["dist_nm"]) / max(40, vertical["descent"]["gs_kt"]) * 60
                        + (5 if light else 8))
    else:
        ete_min = None
    try:                                           # espaces aériens traversés, avec le profil vertical prévu
        step = max(1.0, total / 250)
        samples, d = [], 0.0
        while True:
            la, lo = point_at(pts, cum, d)
            samples.append((d, la, lo, planned_at(d)))
            if d >= total:
                break
            d = min(total, d + step)
        spaces = airspace.along(samples, "IFR" if ifr else "VFR")
        if not ifr:
            for sg in spaces["segments"]:
                sp = sg.get("space") or {}
                if sg["cls"] == "A":
                    warnings.append(f"La route traverse la classe A « {sp.get('name')} » ({sp.get('limits')}) entre "
                                    f"{round(sg['from_nm'])} et {round(sg['to_nm'])} NM : interdit en VFR. Reste sous "
                                    f"{_n(sp.get('lo') or 0)} ft à cet endroit ou contourne-la.")
                    break
    except Exception as e:                          # pas de données ou base inattendue : la préparation continue
        spaces = {"available": False, "segments": [], "error": str(e)}
    return {
        "airspaces": spaces,
        "distance_nm": round(total),
        "course": round(course),
        "waypoints": pts,
        "max_terrain": {"ft": max_t, **(max_at or {})},
        "msa_ft": msa,
        "margin_ft": margin,
        "cruise_alt": alt_plan,
        "rule": rule,
        "ete_min": ete_min,
        "profile": {"dist": prof_d, "terrain": prof_t, "planned": prof_p},
        "vertical": vertical,
        "warnings": warnings,
    }


def point_at(pts, cum, d):
    """Position sur la route à d milles du départ."""
    d = max(0.0, min(d, cum[-1]))
    for i in range(1, len(cum)):
        if d <= cum[i] or i == len(cum) - 1:
            seg = (cum[i] - cum[i - 1]) or 1
            return interpolate(pts[i - 1]["lat"], pts[i - 1]["lon"], pts[i]["lat"], pts[i]["lon"], (d - cum[i - 1]) / seg)
    return pts[-1]["lat"], pts[-1]["lon"]


def _vertical(pts, cum, total, alt_plan, dep_el, arr_el, climb, desc, spec, prof_d=None, prof_p=None):
    """Début de croisière (TOC) et début de descente (TOD), avec le taux de montée et de descente à tenir.
    Vitesses sol moyennes : 75 % de la croisière en montée, 85 % en descente (sans vent)."""
    cruise = spec.get("cruise_kt") or 120
    gs_c, gs_d = cruise * 0.75, cruise * 0.85
    if prof_d and prof_p:                         # plan SimBrief : on lit le profil prévu
        top = max(prof_p)
        at_top = [d for d, a in zip(prof_d, prof_p) if a >= top - 150]
        d_toc, d_tod = at_top[0], at_top[-1]
        climb = (top - dep_el) / d_toc if d_toc > 0 else climb
        desc = (top - arr_el) / (total - d_tod) if total - d_tod > 0 else desc
        alt_top, level_off = top, True
    else:
        d_toc = (alt_plan - dep_el) / climb
        d_tod = total - (alt_plan - arr_el) / desc
        alt_top, level_off = alt_plan, True
        if d_toc > d_tod:                           # trajet trop court pour un palier à cette altitude
            d_toc = d_tod = (arr_el - dep_el + desc * total) / (climb + desc)
            alt_top, level_off = dep_el + climb * d_toc, False
    vs_c = climb * gs_c / 60
    vs_d = desc * gs_d / 60
    t_toc = d_toc / gs_c * 60
    t_tod = t_toc + max(0.0, d_tod - d_toc) / cruise * 60
    toc_ll, tod_ll = point_at(pts, cum, d_toc), point_at(pts, cum, d_tod)
    return {
        "level_off": level_off,
        "alt_ft": int(round(alt_top / 100) * 100),
        "toc": {"dist_nm": round(d_toc, 1), "lat": toc_ll[0], "lon": toc_ll[1], "time_min": round(t_toc)},
        "tod": {"dist_nm": round(d_tod, 1), "to_arr_nm": round(total - d_tod, 1), "lat": tod_ll[0], "lon": tod_ll[1],
                "time_min": round(t_tod)},
        "climb": {"vs_fpm": int(round(vs_c / 50) * 50), "gs_kt": int(round(gs_c)), "gradient_ft_nm": int(round(climb)),
                  "angle_deg": round(math.degrees(math.atan(climb / 6076.12)), 1)},
        "descent": {"vs_fpm": int(round(vs_d / 50) * 50), "gs_kt": int(round(gs_d)), "gradient_ft_nm": int(round(desc)),
                    "angle_deg": round(math.degrees(math.atan(desc / 6076.12)), 1),
                    "ratio": round(desc / 1000 * 1, 2), "nm_per_1000": round(1000 / desc, 1)},
    }


# ---------------------------------------------------------------- plusieurs routes possibles
def _pseudo(lat, lon, code="PIVOT"):
    return {"code": code, "lat": lat, "lon": lon}


def _nearest_navaid(lat, lon, types, max_nm=35):
    best, bd = None, max_nm
    for n in airports.navaids():
        if n["type"] not in types or abs(n["lat"] - lat) > 1:
            continue
        d = gc_distance(lat, lon, n["lat"], n["lon"])
        if d < bd:
            best, bd = n, d
    return best


def _wp(n):
    return {"ident": n["ident"], "type": n["type"], "name": n["name"], "freq_khz": n["freq_khz"],
            "lat": n["lat"], "lon": n["lon"]}


def route_options(dep, arr, spec, rules):
    """Renvoie [(clé, libellé, points de passage)] : directe, par balises, variantes de part et d'autre."""
    total = gc_distance(dep["lat"], dep["lon"], arr["lat"], arr["lon"])
    types = VOR_TYPES | (NDB_TYPES if rules == "VFR" else set())
    opts = []
    main = [_wp(n) for n in vor_route(dep, arr, spec, include_ndb=rules == "VFR")]
    if rules == "VFR":
        opts.append(("direct", "Directe", []))
        if main:
            opts.append(("vor", "Par balises radio (VOR/NDB)", main))
    else:
        if main:
            opts.append(("vor", "Par balises VOR, au plus court", main))
        if total > 120:
            mid = interpolate(dep["lat"], dep["lon"], arr["lat"], arr["lon"], 0.5)
            course = bearing(mid[0], mid[1], arr["lat"], arr["lon"])
            for side in (1, -1):
                plat, plon = destination(mid[0], mid[1], course + 90 * side, max(30, min(150, total * 0.12)))
                piv = _nearest_navaid(plat, plon, types)
                if not piv:
                    continue
                a = [_wp(n) for n in vor_route(dep, _pseudo(piv["lat"], piv["lon"]), spec)]
                b = [_wp(n) for n in vor_route(_pseudo(piv["lat"], piv["lon"]), arr, spec)]
                wps = [w for w in a if w["ident"] != piv["ident"]] + [_wp(piv)] + [w for w in b if w["ident"] != piv["ident"]]
                north = piv["lat"] > mid[0]
                east = ((piv["lon"] - mid[1] + 540) % 360 - 180) > 0
                ns = abs(math.sin(math.radians(course))) > 0.6   # route plutôt est-ouest
                label = ("Variante par le nord" if north else "Variante par le sud") if ns else \
                    ("Variante par l'est" if east else "Variante par l'ouest")
                opts.append((f"alt{'N' if side > 0 else 'S'}", f"{label} (via {piv['ident']})", wps))
        opts.append(("direct", "Directe (RNAV / GPS)", []))
    seen, out = set(), []
    for key, label, wps in opts:
        sig = tuple(w["ident"] for w in wps)
        if sig in seen:
            continue
        seen.add(sig)
        out.append((key, label, wps))
    return out


def pick_recommended(spec, rules, analyses):
    """Choisit l'option la plus adaptée et explique pourquoi."""
    pressurized = spec["ceiling_ft"] >= 25000 and spec["cat"] not in ("ga", "brousse", "historique")
    best, best_score = None, None
    shortest = min(a["distance_nm"] for a in analyses)
    lowest = min(a["msa_ft"] for a in analyses)
    for i, a in enumerate(analyses):
        score = a["distance_nm"] + 250 * len(a["warnings"])
        if not pressurized:
            score += max(0, a["msa_ft"] - 8000) / 25
        if rules == "IFR" and a["key"] == "direct":
            score += a["distance_nm"] * 0.04 + 10   # un réseau de balises reste plus réaliste en IFR
        if rules == "IFR" and a["key"].startswith("awy"):
            score -= a["distance_nm"] * 0.15 + 20   # route réelle avec SID, airways et STAR
        if best_score is None or score < best_score:
            best, best_score = i, score
    a = analyses[best]
    why = []
    if not a["warnings"]:
        why.append("aucune alerte de relief ni de piste")
    if a["distance_nm"] == shortest:
        why.append("la plus courte")
    if a["msa_ft"] == lowest and len({x["msa_ft"] for x in analyses}) > 1:
        why.append("l'altitude de sécurité la plus basse")
    if rules == "VFR" and a["key"] == "direct":
        why.append("navigation directe adaptée au VFR")
    if a["key"].startswith("awy"):
        why.insert(0, "route réelle par les airways avec procédures publiées")
    return best, ", ".join(why) or "le meilleur compromis distance / relief"
