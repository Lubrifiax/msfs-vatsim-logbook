"""Altitude du relief (modèle Copernicus DEM GLO-90, via l'API Elevation d'Open-Meteo), avec cache local."""
import httpx

from . import db

API = "https://api.open-meteo.com/v1/elevation"
M_TO_FT = 3.28084
BATCH = 100

SCHEMA = "CREATE TABLE IF NOT EXISTS elevation(key TEXT PRIMARY KEY, ft INTEGER)"


class TerrainError(Exception):
    pass


def _key(lat, lon):
    return f"{lat:.2f},{lon:.2f}"


async def elevations(points):
    """points : liste de (lat, lon). Renvoie l'altitude du sol en pieds (0 en mer)."""
    db.execute(SCHEMA)
    keys = [_key(la, ((lo + 180) % 360) - 180) for la, lo in points]
    known = {}
    uniq = list(dict.fromkeys(keys))
    for i in range(0, len(uniq), 500):
        chunk = uniq[i:i + 500]
        rows = db.query(f"SELECT key, ft FROM elevation WHERE key IN ({','.join('?' * len(chunk))})", chunk)
        known.update({r["key"]: r["ft"] for r in rows})
    missing = [k for k in uniq if k not in known]
    if missing:
        try:
            async with httpx.AsyncClient(timeout=30) as client:
                for i in range(0, len(missing), BATCH):
                    chunk = missing[i:i + BATCH]
                    lats = ",".join(k.split(",")[0] for k in chunk)
                    lons = ",".join(k.split(",")[1] for k in chunk)
                    r = await client.get(API, params={"latitude": lats, "longitude": lons})
                    r.raise_for_status()
                    vals = r.json().get("elevation") or []
                    rows = []
                    for k, v in zip(chunk, vals):
                        ft = max(0, int(round((v or 0) * M_TO_FT)))
                        known[k] = ft
                        rows.append((k, ft))
                    db.executemany("INSERT OR REPLACE INTO elevation(key, ft) VALUES(?, ?)", rows)
        except (httpx.HTTPError, ValueError) as e:
            raise TerrainError(f"Relief indisponible (Open-Meteo) : {e}") from e
    return [known.get(k, 0) for k in keys]
