"""Plan de vol au format OACI (FPL) : création depuis le planificateur, lecture du texte SimBrief,
et découpage dans les champs du formulaire VATSIM (my.vatsim.net)."""
import re
from datetime import datetime, timedelta, timezone

from . import airports
from .flights import gc_distance

# turbulence de sillage : J (A380), H (gros porteurs), M (le reste des avions de ligne et d'affaires), L (légers)
SUPER = {"A388", "A380"}
HEAVY = {"A306", "A30B", "A310", "A332", "A333", "A337", "A338", "A339", "A342", "A343", "A345", "A346", "A359", "A35K",
         "B741", "B742", "B743", "B744", "B748", "B74S", "B752", "B753", "B762", "B763", "B764", "B772", "B773", "B77L",
         "B77W", "B778", "B779", "B788", "B789", "B78X", "MD11", "DC10", "IL96", "IL76", "C17", "C5M", "A400", "AN12",
         "AN124", "A124", "KC10", "K35R", "C135", "E3TF", "VC10", "CONC", "B52", "TU95", "B703", "B707"}
LIGHT_JETS = {"C25A", "C25B", "C25C", "C510", "C525", "E50P", "SF50", "HDJT", "PC12", "TBM7", "TBM8", "TBM9", "PC6T", "KODI",
              "C208", "DA62", "DA42", "BE58", "P46T", "M600", "PA46", "SR22", "SR20", "DHC2", "DHC3", "DHC6"}
LIGHT_CATS = {"ga", "brousse", "hydro", "heli", "loisir"}

EQUIP = {
    "airliner": ("SDE2E3FGHIJ1RWXY", "LB1", "A1B1C1D1L1O1S2"),
    "bizjet": ("SDE2E3FGHIRWXY", "LB1", "A1B1C1D1O1S2"),
    "turboprop": ("SDE3FGHIRWY", "LB1", "B2C2D2O2S1"),
    "ga_ifr": ("SDFGRY", "S", "B2C2D2O2S1"),
    "ga_vfr": ("SY", "S", ""),
}


def wake(spec):
    t = (spec.get("icao") or "").upper()
    if t in SUPER:
        return "J"
    if t in HEAVY:
        return "H"
    if spec.get("cat") in LIGHT_CATS or t in LIGHT_JETS:
        return "L"
    return "M"


def equipment(spec, rules):
    cat, t = spec.get("cat"), (spec.get("icao") or "").upper()
    if cat in ("ligne", "militaire"):
        k = "airliner"
    elif cat == "affaires":
        k = "bizjet"
    elif cat == "regional":
        k = "turboprop"
    elif spec.get("ifr") and rules == "IFR":
        k = "ga_ifr"
    else:
        k = "ga_vfr"
    if t in LIGHT_JETS and k == "bizjet":
        k = "ga_ifr" if t in ("PC12", "TBM7", "TBM8", "TBM9", "M600", "PA46", "P46T", "SR22", "SR20", "DA62", "DA42") else "bizjet"
    return EQUIP[k]


def speed_item(kt):
    return f"N{int(round(kt)):04d}"


def level_item(alt_ft, rules):
    if not alt_ft:
        return "VFR" if rules == "VFR" else "F100"
    if alt_ft >= 6000 or rules == "IFR" and alt_ft >= 5000:
        return f"F{int(round(alt_ft / 100)):03d}"
    return f"A{int(round(alt_ft / 100)):03d}"


def hhmm(minutes):
    minutes = max(0, int(round(minutes)))
    return f"{minutes // 60:02d}{minutes % 60:02d}"


def pick_alternate(arr, spec, exclude=()):
    """Terrain de dégagement : le plus proche (10 à 150 NM) avec une piste assez longue et une vraie infrastructure."""
    need = spec.get("runway_ft") or 3000
    hard = spec.get("hard", True)
    best = None
    for a in airports.all_airports():
        code = a["code"] or ""
        if code in exclude or code == arr["code"] or a["type"] not in ("large_airport", "medium_airport"):
            continue
        if len(code) != 4 or not code[0].isalpha():
            continue
        if abs(a["lat"] - arr["lat"]) > 2.6:
            continue
        rw = a["longest_hard_ft"] if hard else a["longest_ft"]
        if rw < need:
            continue
        d = gc_distance(arr["lat"], arr["lon"], a["lat"], a["lon"])
        if not 10 <= d <= 150:
            continue
        # même pays de préférence, et un vrai aéroport plutôt qu'un petit terrain
        score = d + (0 if a.get("country") == arr.get("country") else 40) + (0 if a["type"] == "large_airport" else 10)
        if best is None or score < best[0]:
            best = (score, code)
    return best[1] if best else ""


def clean_route(route):
    r = " ".join((route or "").upper().split())
    return r or "DCT"


def build(dep, arr, spec, rules, route, alt_ft, ete_min, callsign="", offblock="", reg="", alternate=None,
          remarks="", pax=None, dof=None, endurance_min=None, operator=""):
    """Champs du plan de vol, dans l'ordre du formulaire VATSIM, et texte OACI complet."""
    now = datetime.now(timezone.utc)
    digits = re.sub(r"\D", "", offblock or "")
    offblock = digits[-4:].zfill(4) if len(digits) >= 3 else (digits.zfill(2) + "00" if digits else "")
    if not offblock:
        t = now + timedelta(minutes=30)
        t = t.replace(minute=(t.minute // 5) * 5, second=0, microsecond=0)
        offblock = t.strftime("%H%M")
        dof = dof or t.strftime("%y%m%d")
    dof = dof or now.strftime("%y%m%d")
    callsign = re.sub(r"[^A-Z0-9]", "", (callsign or "").upper()) or re.sub(r"[^A-Z0-9]", "", (reg or "").upper()) or "CALLSIGN"
    reg_clean = re.sub(r"[^A-Z0-9]", "", (reg or "").upper())
    airline = bool(re.fullmatch(r"[A-Z]{3}\d[A-Z0-9]*", callsign))
    eq, xpdr, pbn = equipment(spec, rules)
    if alternate is None:
        alternate = pick_alternate(arr, spec, exclude=(dep["code"],)) if rules == "IFR" else ""
    reserve = 45 if rules == "IFR" else 30
    alt_min = 0
    if alternate:
        a2 = airports.get(alternate)
        if a2:
            alt_min = gc_distance(arr["lat"], arr["lon"], a2["lat"], a2["lon"]) / max(60, spec["cruise_kt"] * 0.8) * 60 + 10
    endurance = endurance_min or (ete_min + alt_min + reserve + 15)
    endurance = int(-(-endurance // 5) * 5)        # arrondi aux 5 minutes supérieures
    level = level_item(alt_ft, rules)
    rmk = " ".join(x for x in [("TCAS" if spec.get("cat") in ("ligne", "affaires", "regional") else ""), (remarks or "").upper().strip()] if x)
    other = {
        "PBN/": pbn if rules == "IFR" else "", "NAV/": "", "DAT/": "", "SUR/": "",
        "DOF/": dof, "REG/": reg_clean, "SEL/": "", "CODE/": "",
        "RVR/": "", "OPR/": (operator or "").upper(), "PER/": per_category(spec), "RALT/": "",
        "TALT/": "", "ORGN/": "", "COM/": "", "EET/": "", "RMK/": rmk,
    }
    flight_type = "S" if airline and spec.get("cat") in ("ligne", "regional") else "N" if airline else "G"
    fields = {
        "callsign": callsign, "rules": "IFR" if rules == "IFR" else "VFR", "type": (spec.get("icao") or "ZZZZ").upper(),
        "wake": wake(spec), "equipment": eq, "transponder": xpdr, "departure": dep["code"], "offblock": offblock,
        "altitude": int(alt_ft or 0), "airspeed": int(round(spec.get("cruise_kt") or 100)), "arrival": arr["code"],
        "alternate": alternate or "", "enroute": hhmm(ete_min), "endurance": hhmm(endurance),
        "route": clean_route(route), "other": other, "voice": "Voice", "level": level, "flight_type": flight_type,
    }
    icao_fix(fields)
    fields["text"] = to_text(fields)
    return fields


def _is_icao(code):
    return bool(re.fullmatch(r"[A-Z]{4}", code or ""))


def real_codes(dep, arr, remarks):
    """Plan de vol avec ZZZZ : le vrai code du terrain est dans les remarques (DEP/S64, DEST/LF1234)."""
    def pick(code, key):
        code = (code or "").strip().upper() or None
        if code and code != "ZZZZ":
            return code
        m = re.search(rf"(?:^|\s){key}/([A-Z0-9-]{{2,8}})", (remarks or "").upper())
        return m.group(1) if m else None
    return pick(dep, "DEP"), pick(arr, "DEST")


def icao_fix(f):
    """Terrain sans indicateur OACI (S64, MT77, 8S0…) : ZZZZ dans le plan, le vrai code en DEP/, DEST/ ou ALTN/.
    Sinon le formulaire VATSIM lit « S640031 » comme l'aéroport S640 et une durée de vol 031."""
    for k, key in (("departure", "DEP/"), ("arrival", "DEST/"), ("alternate", "ALTN/")):
        code = (f.get(k) or "").upper()
        if code and code != "ZZZZ" and not _is_icao(code):
            f[k] = "ZZZZ"
            f["other"][key] = code
    return f


def per_category(spec):
    """Catégorie d'approche OACI selon la vitesse : A (lent) à D (avions de ligne rapides)."""
    if spec.get("cat") in LIGHT_CATS:
        return "A"
    if spec.get("cat") == "regional":
        return "B"
    if spec.get("cat") in ("ligne", "militaire") and wake(spec) in ("H", "J"):
        return "D"
    return "C" if spec.get("cat") in ("ligne", "affaires", "militaire") else ""


def to_text(f):
    item18 = " ".join(f"{k}{v}" for k, v in f["other"].items() if v)
    if f["voice"] != "Voice":
        item18 = (item18 + " " if item18 else "") + {"Receive": "RMK/R", "Text": "RMK/T"}.get(f["voice"], "")
    item13 = f"{f['departure']}{f['offblock']}"
    item16 = f"{f['arrival']}{f['enroute']}" + (f" {f['alternate']}" if f["alternate"] else "")
    item15 = f"{speed_item(f['airspeed'])}{f['level']} {f['route']}"
    return (f"(FPL-{f['callsign']}-{f['rules'][0]}{f['flight_type']}\n"
            f"-{f['type']}/{f['wake']}-{f['equipment']}/{f['transponder']}\n"
            f"-{item13}\n-{item15}\n-{item16}\n-{item18 or '0'}"
            + (f"\n-E/{f['endurance']}" if f.get("endurance") else "") + ")")


ITEM18_KEYS = ["PBN/", "NAV/", "DAT/", "SUR/", "DOF/", "REG/", "SEL/", "CODE/", "RVR/", "OPR/", "PER/", "RALT/",
               "TALT/", "ORGN/", "COM/", "EET/", "RMK/", "STS/", "DEP/", "DEST/", "ALTN/", "TYP/", "DLE/"]


def parse(text):
    """Lit un plan de vol OACI (par exemple celui de SimBrief) et le découpe dans les champs du formulaire."""
    m = re.search(r"\(FPL-(.*)\)", text or "", re.S)
    if not m:
        return None
    body = " ".join(m.group(1).split())
    e19 = re.search(r"\s-E/(\d{3,4})\b.*$", body)          # case 19 (autonomie), après la case 18
    if e19:
        body = body[:e19.start()]
    parts = [p.strip() for p in body.split("-", 7)]
    if len(parts) < 7:
        return None
    it7, it8, it9, it10, it13, it15, it16 = parts[:7]
    it18 = parts[7] if len(parts) > 7 else ""
    rules = {"I": "IFR", "V": "VFR", "Y": "IFR", "Z": "VFR"}.get(it8[:1], "IFR")
    ac, _, wk = it9.partition("/")
    ac = re.sub(r"^\d+", "", ac)
    eq, _, xp = it10.partition("/")
    dep, off = it13[:-4], it13[-4:]
    first, _, route = it15.partition(" ")
    ms = re.match(r"([NKM])(\d{3,4})(VFR|[FASM]\d{3,4})", first)
    speed_kt, alt, level = 0, 0, ""
    if ms:
        v = int(ms.group(2))
        speed_kt = v if ms.group(1) == "N" else round(v / 1.852) if ms.group(1) == "K" else round(v / 100 * 573)
        level = ms.group(3)
        if level[0] in "FA":
            alt = int(level[1:]) * 100
        elif level[0] in "SM":
            alt = round(int(level[1:]) * 10 * 3.28084)
    d16 = it16.split()
    arr, ete = (d16[0][:-4], d16[0][-4:]) if d16 else ("", "")
    altn = d16[1] if len(d16) > 1 else ""
    other = {k: "" for k in ITEM18_KEYS[:17]}
    keys = "|".join(re.escape(k) for k in ITEM18_KEYS)
    for km in re.finditer(rf"(?:^|\s)({keys})(.*?)(?=\s(?:{keys})|$)", it18):
        k, v = km.group(1), km.group(2).strip()
        other[k] = (other[k] + " " + v).strip() if other.get(k) else v
    em = e19 or re.search(r"\bE/(\d{4})", it18)
    f = {"callsign": it7, "rules": rules, "type": ac, "wake": wk[:1], "equipment": eq, "transponder": xp,
         "departure": dep, "offblock": off, "altitude": alt, "airspeed": speed_kt, "arrival": arr, "alternate": altn,
         "enroute": ete, "endurance": em.group(1) if em else "", "route": route.strip(), "other": other, "voice": "Voice",
         "level": level, "flight_type": it8[1:2] or "S"}
    for k in ("offblock", "enroute", "endurance"):            # toujours 4 chiffres (HHMM)
        dg = re.sub(r"\D", "", f[k] or "")
        f[k] = dg[-4:].zfill(4) if dg else ""
    f["text"] = "(FPL-" + m.group(1).strip() + ")"
    return f


def ete_minutes(hhmm_s):
    try:
        return int(hhmm_s[:2]) * 60 + int(hhmm_s[2:4])
    except (ValueError, TypeError):
        return 0

