import sqlite3
import time
from contextlib import contextmanager

DB_PATH = "snapplus.db"


@contextmanager
def get_db():
    conn = sqlite3.connect(DB_PATH, timeout=15, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")       # ← concurrence multi-process
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA busy_timeout=15000")
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


# ---------- Init ----------
def init_db():
    with get_db() as db:
        db.execute("""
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
        db.execute("""
            CREATE TABLE IF NOT EXISTS blacklist (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                type TEXT NOT NULL,
                value TEXT NOT NULL,
                created INTEGER NOT NULL,
                UNIQUE(type, value)
            )
        """)
        db.execute("CREATE INDEX IF NOT EXISTS idx_bl_val ON blacklist(type, value)")
        db.execute("CREATE INDEX IF NOT EXISTS idx_sess_state ON sessions(state)")

        db.execute("""
            CREATE TABLE IF NOT EXISTS times (
                user_id INTEGER PRIMARY KEY,
                access_end REAL DEFAULT 0,
                freeze_end REAL DEFAULT 0,
                frozen INTEGER DEFAULT 0,
                frozen_remaining REAL DEFAULT 0
            )
        """)
        db.execute("""
            CREATE TABLE IF NOT EXISTS meta (
                key TEXT PRIMARY KEY,
                value TEXT
            )
        """)
        for k, v in [("statut", "actif"), ("freezeall", "0"),
                     ("activations", "14827"), ("users", "312")]:
            db.execute("INSERT OR IGNORE INTO meta(key, value) VALUES(?, ?)", (k, v))


# Alias pour compat
init = init_db


# ---------- Sessions ----------
def create_session(sid, ip, phone=None, snap=None, state="pending"):
    with get_db() as db:
        db.execute("""
            INSERT OR REPLACE INTO sessions
            (sid, snap, phone, ip, duree, code_requested, code_received, state, created)
            VALUES (?, ?, ?, ?, 0, 0, 0, ?, ?)
        """, (sid, snap, phone, ip, state, int(time.time())))


def get_session(sid):
    with get_db() as db:
        row = db.execute("SELECT * FROM sessions WHERE sid=?", (sid,)).fetchone()
        return dict(row) if row else None


def update_session(sid, **fields):
    if not fields:
        return
    keys = ", ".join(f"{k}=?" for k in fields)
    vals = list(fields.values()) + [sid]
    with get_db() as db:
        db.execute(f"UPDATE sessions SET {keys} WHERE sid=?", vals)


def set_state(sid, state):
    update_session(sid, state=state)


def get_state(sid):
    s = get_session(sid)
    return s["state"] if s else None


# ---------- Blacklist ----------
def add_blacklist(kind, value):
    """Signature unique : add_blacklist('ip', '1.2.3.4') ou add_blacklist('phone', '06...')"""
    if not kind or not value:
        return
    with get_db() as db:
        db.execute(
            "INSERT OR IGNORE INTO blacklist(type, value, created) VALUES (?, ?, ?)",
            (kind, value, int(time.time()))
        )


def is_blacklisted(kind, value):
    with get_db() as db:
        row = db.execute(
            "SELECT 1 FROM blacklist WHERE type=? AND value=? LIMIT 1",
            (kind, value)
        ).fetchone()
        return row is not None


# ---------- Temps (bot modo) ----------
def get_time(user_id):
    with get_db() as db:
        r = db.execute("SELECT * FROM times WHERE user_id=?", (user_id,)).fetchone()
        if not r:
            db.execute("INSERT INTO times(user_id) VALUES(?)", (user_id,))
            return {"user_id": user_id, "access_end": 0, "freeze_end": 0,
                    "frozen": 0, "frozen_remaining": 0}
        return dict(r)


def set_time(user_id, **kw):
    if not kw:
        return
    get_time(user_id)
    fields = ", ".join(f"{k}=?" for k in kw)
    with get_db() as db:
        db.execute(f"UPDATE times SET {fields} WHERE user_id=?",
                   (*kw.values(), user_id))


# ---------- Meta ----------
def get_meta(key, default=None):
    with get_db() as db:
        r = db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return r["value"] if r else default


def set_meta(key, value):
    with get_db() as db:
        db.execute("INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)",
                   (key, str(value)))


def all_times():
    with get_db() as db:
        return [dict(r) for r in db.execute("SELECT * FROM times").fetchall()]
