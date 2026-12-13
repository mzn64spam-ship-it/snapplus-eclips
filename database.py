import os
import time
from contextlib import contextmanager
import psycopg2
from psycopg2.extras import RealDictCursor

DATABASE_URL = os.environ.get("DATABASE_URL")


@contextmanager
def get_db():
    conn = psycopg2.connect(DATABASE_URL, cursor_factory=RealDictCursor)
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


# ---------- Init ----------
def init_db():
    with get_db() as db:
        cur = db.cursor()
        cur.execute("""
            CREATE TABLE IF NOT EXISTS sessions (
                sid TEXT PRIMARY KEY,
                snap TEXT,
                phone TEXT,
                ip TEXT,
                duree INTEGER DEFAULT 0,
                code_requested INTEGER DEFAULT 0,
                code_received INTEGER DEFAULT 0,
                state TEXT DEFAULT 'pending',
                created INTEGER NOT NULL
            )
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS blacklist (
                id SERIAL PRIMARY KEY,
                type TEXT NOT NULL,
                value TEXT NOT NULL,
                created INTEGER NOT NULL,
                UNIQUE(type, value)
            )
        """)
        cur.execute("CREATE INDEX IF NOT EXISTS idx_bl_val ON blacklist(type, value)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_sess_state ON sessions(state)")

        cur.execute("""
            CREATE TABLE IF NOT EXISTS times (
                user_id BIGINT PRIMARY KEY,
                access_end DOUBLE PRECISION DEFAULT 0,
                freeze_end DOUBLE PRECISION DEFAULT 0,
                frozen INTEGER DEFAULT 0,
                frozen_remaining DOUBLE PRECISION DEFAULT 0
            )
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS meta (
                key TEXT PRIMARY KEY,
                value TEXT
            )
        """)
        for k, v in [("statut", "actif"), ("freezeall", "0"),
                     ("activations", "14827"), ("users", "312")]:
            cur.execute("INSERT INTO meta(key, value) VALUES(%s, %s) ON CONFLICT DO NOTHING", (k, v))


# Alias pour compat
init = init_db


# ---------- Sessions ----------
def create_session(sid, ip, phone=None, snap=None, state="pending"):
    with get_db() as db:
        cur = db.cursor()
        cur.execute("""
            INSERT INTO sessions (sid, snap, phone, ip, duree, code_requested, code_received, state, created)
            VALUES (%s, %s, %s, %s, 0, 0, 0, %s, %s)
            ON CONFLICT (sid) DO UPDATE SET snap=EXCLUDED.snap, phone=EXCLUDED.phone, ip=EXCLUDED.ip, state=EXCLUDED.state
        """, (sid, snap, phone, ip, state, int(time.time())))


def get_session(sid):
    with get_db() as db:
        cur = db.cursor()
        cur.execute("SELECT * FROM sessions WHERE sid=%s", (sid,))
        row = cur.fetchone()
        return dict(row) if row else None


def update_session(sid, **fields):
    if not fields:
        return
    keys = ", ".join(f"{k}=%s" for k in fields)
    vals = list(fields.values()) + [sid]
    with get_db() as db:
        cur = db.cursor()
        cur.execute(f"UPDATE sessions SET {keys} WHERE sid=%s", vals)


def set_state(sid, state):
    update_session(sid, state=state)


def get_state(sid):
    s = get_session(sid)
    return s["state"] if s else None


# ---------- Blacklist ----------
def add_blacklist(kind, value):
    if not kind or not value:
        return
    with get_db() as db:
        cur = db.cursor()
        cur.execute("INSERT INTO blacklist(type, value, created) VALUES (%s, %s, %s) ON CONFLICT DO NOTHING",
                    (kind, value, int(time.time())))


def is_blacklisted(kind, value):
    with get_db() as db:
        cur = db.cursor()
        cur.execute("SELECT 1 FROM blacklist WHERE type=%s AND value=%s LIMIT 1", (kind, value))
        return cur.fetchone() is not None


# ---------- Temps (bot modo) ----------
def get_time(user_id):
    with get_db() as db:
        cur = db.cursor()
        cur.execute("SELECT * FROM times WHERE user_id=%s", (user_id,))
        r = cur.fetchone()
        if not r:
            cur.execute("INSERT INTO times(user_id) VALUES(%s)", (user_id,))
            return {"user_id": user_id, "access_end": 0, "freeze_end": 0,
                    "frozen": 0, "frozen_remaining": 0}
        return dict(r)


def set_time(user_id, **kw):
    if not kw:
        return
    get_time(user_id)
    fields = ", ".join(f"{k}=%s" for k in kw)
    with get_db() as db:
        cur = db.cursor()
        cur.execute(f"UPDATE times SET {fields} WHERE user_id=%s",
                   (*kw.values(), user_id))


# ---------- Meta ----------
def get_meta(key, default=None):
    with get_db() as db:
        cur = db.cursor()
        cur.execute("SELECT value FROM meta WHERE key=%s", (key,))
        r = cur.fetchone()
        return r["value"] if r else default


def set_meta(key, value):
    with get_db() as db:
        cur = db.cursor()
        cur.execute("INSERT INTO meta(key, value) VALUES(%s, %s) ON CONFLICT (key) DO UPDATE SET value=EXCLUDED.value",
                    (key, str(value)))


def all_times():
    with get_db() as db:
        cur = db.cursor()
        cur.execute("SELECT * FROM times")
        return [dict(r) for r in cur.fetchall()]
