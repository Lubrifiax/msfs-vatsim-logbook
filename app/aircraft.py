"""Catalogue des avions de Microsoft Flight Simulator 2024 (éditions Standard à Aviator) et add-ons courants.

Les performances sont des valeurs moyennes de planification (croisière, plafond, autonomie avec réserves,
longueur de piste confortable à masse typique). Elles servent à proposer des vols réalistes,
pas à remplacer le manuel de l'avion.

Drapeaux : i = vol IFR, j = piste en dur obligatoire, w = amphibie / flotteurs possibles,
W = hydravion uniquement, h = hélicoptère ou décollage vertical, l = vol local (pas de navigation).
"""

EDITIONS = {"S": "Standard", "D": "Deluxe", "P": "Premium Deluxe", "A": "Aviator", "X": "Add-on"}
CATEGORIES = {
    "ligne": "Avions de ligne et cargos",
    "regional": "Régionaux et turbopropulseurs",
    "affaires": "Jets d'affaires",
    "ga": "Aviation générale",
    "brousse": "Brousse, voltige et ULM",
    "hydro": "Hydravions et amphibies",
    "heli": "Hélicoptères et VTOL",
    "loisir": "Planeurs, ballons et curiosités",
    "militaire": "Militaires et spéciaux",
    "historique": "Historiques",
}

# id, nom, édition, OACI, catégorie, croisière kt, croisière ft, plafond ft, autonomie NM, piste ft, drapeaux
_DATA = [
    # --- Standard
    ("l39", "Aero Vodochody L-39 Albatros", "S", "L39", "militaire", 380, 25000, 36000, 600, 2600, "ij"),
    ("optica", "AeroElvira Optica", "S", "EA7", "ga", 70, 2000, 14000, 500, 1500, ""),
    ("at802", "Air Tractor AT-802", "S", "AT8T", "militaire", 180, 5000, 12500, 500, 2500, ""),
    ("a310", "Airbus A310-300", "S", "A310", "ligne", 460, 35000, 41000, 4400, 7500, "ij"),
    ("a20n", "Airbus A320neo", "S", "A20N", "ligne", 450, 36000, 39800, 3300, 6500, "ij"),
    ("a21n", "Airbus A321LR", "S", "A21N", "ligne", 450, 36000, 39800, 3900, 7500, "ij"),
    ("a332", "Airbus A330-200 / 200F", "S", "A332", "ligne", 470, 38000, 41000, 7000, 8000, "ij"),
    ("a333", "Airbus A330-300", "S", "A333", "ligne", 470, 38000, 41000, 5800, 8500, "ij"),
    ("a337", "Airbus A330-743L Beluga XL", "S", "A337", "ligne", 450, 35000, 35000, 2200, 7500, "ij"),
    ("a400", "Airbus A400M Atlas", "S", "A400", "militaire", 420, 31000, 40000, 3300, 3500, "i"),
    ("h125", "Airbus Helicopters H125", "S", "AS50", "heli", 125, 2000, 15000, 330, 0, "h"),
    ("skyship", "Airship Industries Skyship 600", "S", "SHIP", "loisir", 35, 1500, 5000, 300, 0, "h"),
    ("midnight", "Archer Midnight (eVTOL)", "S", "ZZZZ", "heli", 130, 1500, 5000, 50, 0, "h"),
    ("pts1", "Aviat Pitts Special S1S", "S", "PTS1", "brousse", 120, 3000, 20000, 200, 1500, ""),
    ("pts2", "Aviat Pitts Special S2S", "S", "PTS2", "brousse", 130, 3000, 20000, 250, 1500, ""),
    ("be36", "Beechcraft Bonanza G36", "S", "BE36", "ga", 170, 8000, 18500, 800, 1800, "i"),
    ("b350", "Beechcraft King Air 350i", "S", "B350", "regional", 300, 27000, 35000, 1700, 3500, "i"),
    ("b407", "Bell 407", "S", "B407", "heli", 130, 2000, 18000, 330, 0, "h"),
    ("b38m", "Boeing 737 MAX 8", "S", "B38M", "ligne", 453, 37000, 41000, 3500, 7000, "ij"),
    ("b748", "Boeing 747-8 Intercontinental / 8F", "S", "B748", "ligne", 490, 37000, 43100, 7700, 9800, "ij"),
    ("f18", "Boeing F/A-18E Super Hornet", "S", "F18S", "militaire", 500, 35000, 50000, 1200, 6000, "ij"),
    ("c152", "Cessna 152", "S", "C152", "ga", 95, 4500, 14700, 380, 1500, ""),
    ("c172gp", "Cessna 172 Skyhawk (G1000)", "S", "C172", "ga", 120, 6500, 14000, 600, 1700, ""),
    ("c208", "Cessna 208B Grand Caravan EX", "S", "C208", "regional", 170, 10000, 25000, 900, 2500, "iw"),
    ("col4", "Cessna 400 Corvalis TT", "S", "COL4", "ga", 230, 17000, 25000, 1200, 2600, "i"),
    ("c25c", "Cessna Citation CJ4", "S", "C25C", "affaires", 420, 41000, 45000, 2000, 3800, "ij"),
    ("hawk", "CGS Hawk Arrow II", "S", "ULAC", "brousse", 50, 1000, 8000, 120, 400, ""),
    ("sf50", "Cirrus Vision Jet SF50", "S", "SF50", "affaires", 300, 28000, 31000, 1200, 3500, "ij"),
    ("nxcub", "CubCrafters NX Cub", "S", "XCUB", "brousse", 110, 3000, 15000, 600, 600, "w"),
    ("xcub", "CubCrafters X-Cub", "S", "XCUB", "brousse", 120, 3000, 15000, 650, 600, "w"),
    ("jn4", "Curtiss JN-4 « Jenny »", "S", "JN4", "historique", 65, 2000, 6500, 150, 1000, ""),
    ("tbm9", "Daher TBM 930", "S", "TBM9", "regional", 320, 28000, 31000, 1700, 2800, "i"),
    ("cl415", "De Havilland Canada CL-415", "S", "CL2T", "hydro", 180, 10000, 20000, 1200, 4000, "iw"),
    ("dhc2", "De Havilland Canada DHC-2 Beaver", "S", "DHC2", "hydro", 125, 5000, 18000, 400, 1200, "w"),
    ("dhc6", "De Havilland Canada DHC-6 Twin Otter", "S", "DHC6", "regional", 160, 10000, 25000, 700, 1500, "iw"),
    ("dg1001", "DG Aviation DG-1001E (planeur)", "S", "GLID", "loisir", 60, 3000, 18000, 50, 1000, "l"),
    ("ls8", "DG Aviation LS-8 (planeur)", "S", "GLID", "loisir", 60, 3000, 18000, 50, 1000, "l"),
    ("da40ng", "Diamond DA40 NG", "S", "DA40", "ga", 145, 8000, 16400, 800, 1500, "i"),
    ("da62", "Diamond DA62", "S", "DA62", "ga", 175, 12000, 20000, 1200, 2300, "i"),
    ("dc3", "Douglas DC-3", "S", "DC3", "historique", 160, 10000, 23000, 1100, 3000, "i"),
    ("draco", "Draco X", "S", "ZZZZ", "brousse", 130, 3000, 15000, 450, 400, ""),
    ("s64", "Erickson S-64 Air Crane", "S", "S64", "heli", 100, 2000, 9000, 200, 0, "h"),
    ("e330", "Extra 330LT", "S", "E330", "brousse", 180, 3000, 16000, 400, 1500, ""),
    ("a10", "Fairchild Republic A-10 Thunderbolt II", "S", "A10", "militaire", 300, 25000, 45000, 700, 4000, "ij"),
    ("ctsl", "Flight Design CTSL", "S", "CTSW", "brousse", 110, 3000, 14000, 600, 1000, ""),
    ("g21", "Grumman G-21A Goose", "S", "G21", "hydro", 160, 6000, 21000, 600, 2500, "w"),
    ("cabri", "Guimbal Cabri G2", "S", "G2CA", "heli", 90, 1500, 13000, 380, 0, "h"),
    ("es30", "Heart Aerospace ES-30", "S", "ZZZZ", "regional", 180, 10000, 20000, 200, 3000, "ij"),
    ("balloon", "Montgolfière", "S", "BALL", "loisir", 10, 2000, 10000, 20, 0, "l"),
    ("flydoo", "Montgolfière à moteur FlyDoo", "S", "BALL", "loisir", 15, 1000, 5000, 20, 0, "l"),
    ("h4", "Hughes H-4 Hercules « Spruce Goose »", "S", "H4", "hydro", 200, 5000, 20000, 3000, 6000, "W"),
    ("icona5", "ICON A5", "S", "A5", "hydro", 90, 2500, 15000, 400, 1200, "w"),
    ("jetson", "Jetson One", "S", "ZZZZ", "loisir", 50, 300, 1500, 10, 0, "lh"),
    ("vl3", "JMB VL3", "S", "VL3", "brousse", 140, 4000, 15000, 700, 1000, ""),
    ("joby", "Joby Aviation S4 (eVTOL)", "S", "ZZZZ", "heli", 150, 2000, 10000, 100, 0, "h"),
    ("m24", "Magni M-24 Orion (autogire)", "S", "M24", "brousse", 80, 1500, 10000, 250, 500, ""),
    ("mxsr", "MX Aircraft MXS-R", "S", "MXS", "brousse", 200, 3000, 16000, 300, 1500, ""),
    ("p51", "North American P-51D Mustang", "S", "P51", "historique", 330, 15000, 41000, 1000, 2500, ""),
    ("t6", "North American T-6 Texan", "S", "T6", "historique", 180, 8000, 24000, 600, 2000, ""),
    ("pc6", "Pilatus PC-6 Porter", "S", "PC6T", "brousse", 115, 8000, 25000, 500, 700, "w"),
    ("pc12", "Pilatus PC-12 NGX", "S", "PC12", "regional", 270, 27000, 30000, 1800, 2600, "i"),
    ("rascal", "Powrachute Sky Rascal (paramoteur)", "S", "ZZZZ", "loisir", 30, 1000, 10000, 60, 300, "l"),
    ("cap10", "Robin CAP 10", "S", "CP10", "brousse", 130, 3000, 16000, 500, 1500, ""),
    ("dr400", "Robin DR400-100 Cadet", "S", "DR40", "ga", 105, 4500, 13000, 500, 1600, ""),
    ("r66", "Robinson R66", "S", "R66", "heli", 110, 2000, 14000, 350, 0, "h"),
    ("spirit", "Ryan NYP « Spirit of St. Louis »", "S", "ZZZZ", "historique", 95, 5000, 16000, 3500, 3000, ""),
    ("s12", "Stemme S12-G (motoplaneur)", "S", "S12", "loisir", 110, 6000, 20000, 600, 1500, ""),
    ("volocity", "Volocopter VoloCity", "S", "ZZZZ", "heli", 50, 1000, 3000, 20, 0, "lh"),
    ("wright", "Wright Flyer", "S", "ZZZZ", "historique", 25, 30, 100, 1, 200, "l"),
    ("edge", "Zivko Edge 540", "S", "EDGE", "brousse", 200, 3000, 16000, 300, 1500, ""),
    ("savcub", "Zlin Savage Cub", "S", "ZZZZ", "brousse", 80, 2000, 12000, 300, 500, ""),
    # --- Deluxe
    ("g111", "Amphibian Aerospace Albatross G-111 / HU-16", "D", "U16", "hydro", 200, 10000, 21000, 1500, 3500, "iw"),
    ("be58", "Beechcraft Baron G58", "D", "BE58", "ga", 190, 10000, 20000, 1000, 2500, "i"),
    ("a152", "Cessna 152 Aerobat", "D", "A152", "brousse", 95, 4500, 14700, 380, 1500, ""),
    ("c172sp", "Cessna 172 Skyhawk SP (classique)", "D", "C172", "ga", 120, 6500, 14000, 600, 1700, ""),
    ("c188", "Cessna 188 AGtruck", "D", "C188", "brousse", 100, 1000, 10000, 300, 1500, ""),
    ("c404", "Cessna 404 Titan", "D", "C404", "regional", 200, 10000, 26000, 1000, 2500, "i"),
    ("c408", "Cessna 408 SkyCourier", "D", "C408", "regional", 200, 12000, 25000, 900, 3000, "i"),
    ("da40tdi", "Diamond DA40 TDI", "D", "DA40", "ga", 135, 8000, 16400, 800, 1500, "i"),
    ("dv20", "Diamond DV20 Katana", "D", "DV20", "ga", 120, 4500, 13000, 500, 1300, ""),
    ("seastar", "Dornier Seastar", "D", "SEAS", "hydro", 180, 10000, 15000, 900, 2500, "iw"),
    # --- Premium Deluxe
    ("h225", "Airbus Helicopters H225 Super Puma", "P", "EC25", "heli", 140, 3000, 17000, 450, 0, "hi"),
    ("be9l", "Beechcraft King Air C90 GTx", "P", "BE9L", "regional", 240, 21000, 30000, 1200, 2500, "i"),
    ("b744st", "Boeing 747-400 Global SuperTanker", "P", "B744", "militaire", 490, 35000, 45000, 3500, 9000, "ij"),
    ("blcf", "Boeing 747-400 LCF Dreamlifter", "P", "BLCF", "ligne", 470, 35000, 43000, 4200, 9500, "ij"),
    ("b78x", "Boeing 787-10 Dreamliner", "P", "B78X", "ligne", 488, 39000, 43000, 6300, 9000, "ij"),
    ("c17", "Boeing C-17 Globemaster III", "P", "C17", "militaire", 450, 31000, 45000, 2400, 3500, "i"),
    ("ch47", "Boeing CH-47D Chinook", "P", "H47", "heli", 150, 3000, 15000, 400, 0, "h"),
    ("c700", "Cessna Citation Longitude", "P", "C700", "affaires", 470, 45000, 45000, 3500, 5000, "ij"),
    ("sr22", "Cirrus SR22", "P", "SR22", "ga", 180, 9000, 17500, 1000, 2000, "i"),
    ("pc24", "Pilatus PC-24", "P", "PC24", "affaires", 425, 41000, 45000, 2000, 3500, "ij"),
    ("taurus", "Pipistrel Taurus M (motoplaneur)", "P", "ZZZZ", "loisir", 70, 3000, 15000, 300, 1000, ""),
    ("virus", "Pipistrel Virus SW 121", "P", "PIVI", "brousse", 130, 5000, 15000, 600, 1000, ""),
    ("sf34", "Saab 340B", "P", "SF34", "regional", 270, 25000, 31000, 900, 4300, "ij"),
    ("norden", "Zlin Savage Norden", "P", "ZZZZ", "brousse", 100, 2500, 12000, 400, 500, ""),
    ("shock", "Zlin Shock Ultra", "P", "ZZZZ", "brousse", 90, 2500, 12000, 400, 300, ""),
    # --- Aviator
    ("ae45", "Aero Ae-45 / Ae-145", "A", "AE45", "historique", 150, 8000, 18000, 900, 1800, ""),
    ("an2", "Antonov An-2", "A", "AN2", "historique", 100, 3000, 14000, 450, 800, "w"),
    ("a225", "Antonov An-225 Mriya", "A", "A225", "ligne", 430, 33000, 36000, 8000, 11000, "ij"),
    ("at46", "ATR 42-600", "A", "AT46", "regional", 280, 23000, 25000, 700, 3700, "ij"),
    ("at76", "ATR 72-600", "A", "AT76", "regional", 275, 23000, 25000, 800, 4500, "ij"),
    ("be35", "Beechcraft Bonanza V35", "A", "BE35", "ga", 170, 8000, 17000, 700, 1800, ""),
    ("be17", "Beechcraft Model 17 Staggerwing", "A", "BE17", "historique", 180, 8000, 25000, 600, 1500, ""),
    ("be18", "Beechcraft Model 18 Twin Beech", "A", "BE18", "historique", 190, 10000, 26000, 1000, 2500, "iw"),
    ("b47", "Bell 47J Ranger", "A", "B47J", "heli", 75, 1500, 11000, 200, 0, "h"),
    ("s307", "Boeing 307 Stratoliner", "A", "S307", "historique", 190, 15000, 26000, 1500, 4000, "i"),
    ("b703", "Boeing 707-320C", "A", "B703", "ligne", 480, 35000, 42000, 5000, 10000, "ij"),
    ("c195", "Cessna 195 Businessliner", "A", "C195", "historique", 150, 7500, 18000, 700, 1500, "w"),
    ("c207", "Cessna T207 Turbo Stationair 8", "A", "C207", "ga", 150, 10000, 26000, 800, 2000, ""),
    ("c46", "Curtiss C-46 Commando", "A", "C46", "historique", 200, 10000, 27000, 1500, 4500, "i"),
    ("dhc4", "De Havilland Canada DHC-4 Caribou", "A", "DHC4", "militaire", 160, 8000, 24000, 1100, 1200, "i"),
    ("dowal", "Dornier Do J Wal", "A", "ZZZZ", "hydro", 100, 3000, 11000, 500, 3000, "W"),
    ("do31", "Dornier Do 31 (ADAV)", "A", "ZZZZ", "militaire", 300, 15000, 34000, 300, 0, "h"),
    ("dox", "Dornier Do X", "A", "ZZZZ", "hydro", 110, 2000, 10000, 800, 4000, "W"),
    ("c47", "Douglas C-47D Skytrain / Waco CG-4A", "A", "C47", "historique", 160, 10000, 24000, 1300, 3000, "i"),
    ("fw200", "Focke-Wulf Fw 200 Condor", "A", "ZZZZ", "historique", 180, 10000, 20000, 1900, 3500, ""),
    ("f7", "Fokker F.VII", "A", "ZZZZ", "historique", 100, 5000, 15000, 600, 2000, ""),
    ("trimotor", "Ford 4-AT Trimotor", "A", "TRIM", "historique", 100, 5000, 16000, 500, 2000, ""),
    ("geebee", "Granville Gee Bee R-2 / Z", "A", "ZZZZ", "historique", 230, 3000, 20000, 500, 2500, ""),
    ("f13", "Junkers F 13", "A", "ZZZZ", "historique", 90, 4000, 13000, 500, 1500, "w"),
    ("ju52", "Junkers Ju 52", "A", "JU52", "historique", 130, 8000, 18000, 600, 2500, "w"),
    ("l631", "Latécoère 631", "A", "ZZZZ", "hydro", 160, 10000, 20000, 3200, 6000, "W"),
    ("mu2", "Mitsubishi MU-2", "A", "MU2", "regional", 290, 25000, 30000, 1300, 3000, "i"),
    ("saab17", "Saab 17 B", "A", "ZZZZ", "militaire", 200, 8000, 28000, 900, 2500, "w"),
    ("s55", "Savoia-Marchetti S.55", "A", "ZZZZ", "hydro", 150, 5000, 16000, 2000, 4000, "W"),
    ("sc7", "Short SC.7 Skyvan", "A", "SC7", "regional", 170, 10000, 22000, 600, 1500, "i"),
    ("wasp", "Westland Scout / Wasp", "A", "WASP", "heli", 100, 2000, 12000, 270, 0, "h"),
    # --- add-ons répandus (même famille de performances)
    ("fenix320", "Fenix A320 (add-on)", "X", "A320", "ligne", 450, 36000, 39800, 3000, 6500, "ij"),
    ("fbw380", "FlyByWire A380X (add-on)", "X", "A388", "ligne", 485, 37000, 43000, 8000, 10000, "ij"),
    ("ini350", "iniBuilds A350-900 (add-on)", "X", "A359", "ligne", 488, 39000, 43100, 8100, 9000, "ij"),
    ("ini339", "iniBuilds A330-900neo (add-on)", "X", "A339", "ligne", 470, 38000, 41450, 7000, 8500, "ij"),
    ("pmdg738", "PMDG 737-800 (add-on)", "X", "B738", "ligne", 453, 36000, 41000, 2900, 7000, "ij"),
    ("pmdg77w", "PMDG 777-300ER (add-on)", "X", "B77W", "ligne", 490, 37000, 43100, 7300, 10000, "ij"),
    ("pmdg77f", "PMDG 777F (add-on)", "X", "B77L", "ligne", 485, 37000, 43100, 4900, 10000, "ij"),
    ("crj7", "Aerosoft CRJ 700 (add-on)", "X", "CRJ7", "regional", 450, 35000, 41000, 1400, 5500, "ij"),
    ("md82", "Leonardo MD-82 (add-on)", "X", "MD82", "ligne", 440, 33000, 37000, 2000, 7000, "ij"),
    ("e175", "Embraer E175 (add-on)", "X", "E175", "regional", 440, 35000, 41000, 2000, 5500, "ij"),
]

CATALOG = []
BY_ID, BY_ICAO = {}, {}
for row in _DATA:
    a = dict(zip(("id", "name", "edition", "icao", "cat", "cruise_kt", "cruise_ft", "ceiling_ft",
                  "range_nm", "runway_ft", "flags"), row))
    a["edition_label"] = EDITIONS[a["edition"]]
    a["cat_label"] = CATEGORIES[a["cat"]]
    a["ifr"] = "i" in a["flags"]
    a["hard"] = "j" in a["flags"]
    a["water"] = "w" in a["flags"] or "W" in a["flags"]
    a["water_only"] = "W" in a["flags"]
    a["vertical"] = "h" in a["flags"]
    a["local"] = "l" in a["flags"]
    CATALOG.append(a)
    BY_ID[a["id"]] = a
    if a["icao"] != "ZZZZ":
        BY_ICAO.setdefault(a["icao"], a)


def get(key):
    """Accepte un identifiant du catalogue ou un code OACI ; sinon renvoie un profil générique."""
    if not key:
        return BY_ID["a20n"]
    k = key.strip()
    if k.lower() in BY_ID:
        return BY_ID[k.lower()]
    if k.upper() in BY_ICAO:
        return BY_ICAO[k.upper()]
    return {"id": k.upper(), "name": k.upper(), "edition": "X", "edition_label": "Autre", "icao": k.upper(),
            "cat": "ligne", "cat_label": "Autre", "cruise_kt": 440, "cruise_ft": 35000, "ceiling_ft": 41000,
            "range_nm": 3000, "runway_ft": 6500, "flags": "ij", "ifr": True, "hard": True, "water": False,
            "water_only": False, "vertical": False, "local": False}
