"""Accès SQLite : schéma, requêtes simples et réglages."""
import json
import os
import sqlite3
from contextlib import closing

DATA_DIR = os.environ.get("DATA_DIR", "/data")
DB_PATH = os.path.join(DATA_DIR, "carnet.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);

CREATE TABLE IF NOT EXISTS ofps(
    id TEXT PRIMARY KEY,
    generated_at INTEGER, sched_out INTEGER, sched_in INTEGER,
    origin TEXT, dest TEXT, origin_name TEXT, dest_name TEXT,
    origin_lat REAL, origin_lon REAL, dest_lat REAL, dest_lon REAL,
    airline TEXT, flight_number TEXT, callsign TEXT,
    aircraft_icao TEXT, aircraft_name TEXT, registration TEXT,
    route TEXT, cruise_alt INTEGER, distance_nm REAL, ete_s INTEGER,
    block_fuel REAL, trip_fuel REAL, fuel_units TEXT, pax INTEGER, cost_index TEXT,
    fixes TEXT, source TEXT, imported_at INTEGER
);

CREATE TABLE IF NOT EXISTS sessions(
    id TEXT PRIMARY KEY,
    callsign TEXT, start INTEGER, end INTEGER,
    dep TEXT, arr TEXT, aircraft TEXT, route TEXT, altitude TEXT,
    flight_rules TEXT, source TEXT
);

CREATE TABLE IF NOT EXISTS live_sessions(
    logon INTEGER PRIMARY KEY,
    callsign TEXT, dep TEXT, arr TEXT, aircraft TEXT, route TEXT, altitude TEXT,
    first_seen INTEGER, last_seen INTEGER
);

CREATE TABLE IF NOT EXISTS track_points(
    logon INTEGER, ts INTEGER, lat REAL, lon REAL, alt INTEGER, gs INTEGER, hdg INTEGER,
    PRIMARY KEY(logon, ts)
);

CREATE TABLE IF NOT EXISTS sim_sessions(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    start INTEGER, last_seen INTEGER, title TEXT, atc_id TEXT,
    takeoff_ts INTEGER, takeoff_lat REAL, takeoff_lon REAL,
    landing_ts INTEGER, landing_lat REAL, landing_lon REAL,
    dep TEXT, arr TEXT
);

CREATE TABLE IF NOT EXISTS sim_points(
    session_id INTEGER, ts INTEGER, lat REAL, lon REAL, alt INTEGER, gs INTEGER, hdg INTEGER, on_ground INTEGER,
    PRIMARY KEY(session_id, ts)
);

CREATE TABLE IF NOT EXISTS overrides(
    flight_id TEXT PRIMARY KEY, status TEXT, notes TEXT
);
CREATE TABLE IF NOT EXISTS atc_transcripts(
    id INTEGER PRIMARY KEY AUTOINCREMENT, ts INTEGER, text TEXT, duration REAL, conf REAL,
    level REAL, source TEXT
);
CREATE TABLE IF NOT EXISTS kv(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS deleted(ref TEXT PRIMARY KEY, ts INTEGER);
CREATE TABLE IF NOT EXISTS generated_fpl(id INTEGER PRIMARY KEY AUTOINCREMENT, ts INTEGER, callsign TEXT, dep TEXT, arr TEXT);
CREATE TABLE IF NOT EXISTS landings(
    id INTEGER PRIMARY KEY AUTOINCREMENT, session_id INTEGER, ts INTEGER, lat REAL, lon REAL, hdg REAL,
    vs_fpm REAL, g REAL, ias REAL, bounces INTEGER, airport TEXT, runway TEXT, along_ft REAL, offset_ft REAL,
    score INTEGER, estimated INTEGER DEFAULT 0, aircraft TEXT
);
CREATE INDEX IF NOT EXISTS landings_session ON landings(session_id);
CREATE TABLE IF NOT EXISTS bridge_log(id INTEGER PRIMARY KEY AUTOINCREMENT, ts INTEGER, source TEXT, level TEXT, msg TEXT);
"""

DEFAULT_SETTINGS = {
    "simbrief_username": "",
    "simbrief_userid": "",
    "vatsim_cid": "",
    "vatsim_api_key": "",
    "simbrief_interval_min": "10",
    "vatsim_interval_min": "60",
    "live_tracking": "1",
    "min_session_min": "5",
}


def connect():
    os.makedirs(DATA_DIR, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


MIGRATIONS = [
    "ALTER TABLE ofps ADD COLUMN downloads TEXT",
    "ALTER TABLE ofps ADD COLUMN dep_rwy TEXT",
    "ALTER TABLE ofps ADD COLUMN arr_rwy TEXT",
    "ALTER TABLE ofps ADD COLUMN fpl_text TEXT",
    "ALTER TABLE ofps ADD COLUMN altn TEXT",
    "ALTER TABLE ofps ADD COLUMN endurance_s INTEGER",
    "ALTER TABLE sim_points ADD COLUMN vs INTEGER",
    "ALTER TABLE sim_points ADD COLUMN ias INTEGER",
    "ALTER TABLE sessions ADD COLUMN remarks TEXT",
    "ALTER TABLE live_sessions ADD COLUMN remarks TEXT",
]


def init():
    with closing(connect()) as c:
        c.executescript(SCHEMA)
        for m in MIGRATIONS:
            try:
                c.execute(m)
            except sqlite3.OperationalError:
                pass  # colonne déjà présente
        c.commit()


def query(sql, args=()):
    with closing(connect()) as c:
        return [dict(r) for r in c.execute(sql, args)]


def execute(sql, args=()):
    with closing(connect()) as c:
        cur = c.execute(sql, args)
        c.commit()
        return cur.rowcount


def executemany(sql, rows):
    with closing(connect()) as c:
        c.executemany(sql, rows)
        c.commit()


def insert_row(table, row, mode="OR IGNORE"):
    cols = list(row.keys())
    sql = f"INSERT {mode} INTO {table}({','.join(cols)}) VALUES({','.join('?' * len(cols))})"
    return execute(sql, [row[k] for k in cols])


def insert_id(table, row):
    cols = list(row.keys())
    with closing(connect()) as c:
        cur = c.execute(f"INSERT INTO {table}({','.join(cols)}) VALUES({','.join('?' * len(cols))})", [row[k] for k in cols])
        c.commit()
        return cur.lastrowid


def get_settings():
    s = dict(DEFAULT_SETTINGS)
    for r in query("SELECT key, value FROM settings"):
        s[r["key"]] = r["value"]
    return s


def set_settings(values: dict):
    rows = [(k, "" if v is None else str(v)) for k, v in values.items() if k in DEFAULT_SETTINGS]
    executemany("INSERT OR REPLACE INTO settings(key, value) VALUES(?, ?)", rows)


def kv_get(key, default=None):
    r = query("SELECT value FROM kv WHERE key=?", (key,))
    if not r:
        return default
    try:
        return json.loads(r[0]["value"])
    except ValueError:
        return default


def kv_set(key, value):
    execute("INSERT OR REPLACE INTO kv(key, value) VALUES(?, ?)", (key, json.dumps(value)))


def dumps(o):
    return json.dumps(o, separators=(",", ":"))


def is_deleted(ref):
    """Élément supprimé du carnet par l'utilisateur (pour ne pas le réimporter à la synchronisation)."""
    return bool(query("SELECT 1 FROM deleted WHERE ref=?", (ref,)))


def deleted_refs(prefix):
    return {r["ref"][len(prefix):] for r in query("SELECT ref FROM deleted WHERE ref LIKE ?", (prefix + "%",))}
