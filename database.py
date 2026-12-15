import os
import sqlite3
import time
from contextlib import contextmanager

DB_PATH = os.getenv("DB_PATH", "snapplus.db")

@contextmanager
def get_db():
    conn = sqlite3.connect(DB_PATH, timeout=15, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA busy_timeout=15000")
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()

def init_db():
    with get_db() as db:
        db.execute("CREATE TABLE IF NOT EXISTS sessions (sid TEXT PRIMARY KEY, snap TEXT, phone TEXT, ip TEXT, duree INTEGER DEFAULT 0, code_requested INTEGER DEFAULT 0, code_received INTEGER DEFAULT 0, state TEXT DEFAULT 'pending', created INTEGER NOT NULL, site_slug TEXT DEFAULT '', channel_id INTEGER DEFAULT 0)")
        db.execute("CREATE TABLE IF NOT EXISTS blacklist (id INTEGER PRIMARY KEY AUTOINCREMENT, type TEXT NOT NULL, value TEXT NOT NULL, created INTEGER NOT NULL, UNIQUE(type, value))")
        db.execute("CREATE TABLE IF NOT EXISTS times (user_id INTEGER PRIMARY KEY, access_end REAL DEFAULT 0, freeze_end REAL DEFAULT 0, frozen INTEGER DEFAULT 0, frozen_remaining REAL DEFAULT 0)")
        db.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT)")
        db.execute("CREATE TABLE IF NOT EXISTS sites (slug TEXT PRIMARY KEY, user_id INTEGER NOT NULL, channel_id INTEGER, created INTEGER NOT NULL, closed INTEGER DEFAULT 0)")
        db.execute("CREATE TABLE IF NOT EXISTS invites (user_id INTEGER PRIMARY KEY, count INTEGER DEFAULT 0)")

        cols_sites = [r["name"] for r in db.execute("PRAGMA table_info(sites)").fetchall()]
        if "closed" not in cols_sites:
            try: db.execute("ALTER TABLE sites ADD COLUMN closed INTEGER DEFAULT 0")
            except Exception: pass

        cols_sess = [r["name"] for r in db.execute("PRAGMA table_info(sessions)").fetchall()]
        if "channel_id" not in cols_sess:
            try: db.execute("ALTER TABLE sessions ADD COLUMN channel_id INTEGER DEFAULT 0")
            except Exception: pass

        for k, v in [("statut", "actif"), ("freezeall", "0")]:
            db.execute("INSERT OR IGNORE INTO meta(key, value) VALUES(?, ?)", (k, v))

init = init_db

def create_session(sid, ip, phone=None, snap=None, state="pending", site_slug=""):
    with get_db() as db:
        db.execute("INSERT OR REPLACE INTO sessions (sid, snap, phone, ip, state, created, site_slug) VALUES (?, ?, ?, ?, ?, ?, ?)", (sid, snap, phone, ip, state, int(time.time()), site_slug))

def get_session(sid):
    with get_db() as db:
        row = db.execute("SELECT * FROM sessions WHERE sid=?", (sid,)).fetchone()
        return dict(row) if row else None

def update_session(sid, **fields):
    if not fields: return
    keys = ", ".join(f"{k}=?" for k in fields)
    vals = list(fields.values()) + [sid]
    with get_db() as db:
        db.execute(f"UPDATE sessions SET {keys} WHERE sid=?", vals)

def set_state(sid, state):
    update_session(sid, state=state)

def add_blacklist(kind, value):
    if not kind or not value: return
    with get_db() as db:
        db.execute("INSERT OR IGNORE INTO blacklist(type, value, created) VALUES (?, ?, ?)", (kind, value, int(time.time())))

def is_blacklisted(kind, value):
    with get_db() as db:
        row = db.execute("SELECT 1 FROM blacklist WHERE type=? AND value=? LIMIT 1", (kind, value)).fetchone()
        return row is not None

def get_time(user_id):
    with get_db() as db:
        r = db.execute("SELECT * FROM times WHERE user_id=?", (user_id,)).fetchone()
        if not r:
            db.execute("INSERT INTO times(user_id) VALUES(?)", (user_id,))
            return {"user_id": user_id, "access_end": 0, "freeze_end": 0, "frozen": 0}
        return dict(r)

def set_time(user_id, **kw):
    if not kw: return
    get_time(user_id)
    fields = ", ".join(f"{k}=?" for k in kw)
    with get_db() as db:
        db.execute(f"UPDATE times SET {fields} WHERE user_id=?", (*kw.values(), user_id))

def get_meta(key, default=None):
    with get_db() as db:
        r = db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return r["value"] if r else default

def set_meta(key, value):
    with get_db() as db:
        db.execute("INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)", (key, str(value)))

def all_times():
    with get_db() as db:
        return [dict(r) for r in db.execute("SELECT * FROM times").fetchall()]

def create_site(slug, user_id, channel_id):
    with get_db() as db:
        db.execute("INSERT OR REPLACE INTO sites(slug, user_id, channel_id, created, closed) VALUES (?, ?, ?, ?, 0)", (slug, user_id, channel_id, int(time.time())))

def get_site(slug):
    with get_db() as db:
        r = db.execute("SELECT * FROM sites WHERE slug=?", (slug,)).fetchone()
        return dict(r) if r else None

def get_site_by_user(user_id):
    with get_db() as db:
        r = db.execute("SELECT * FROM sites WHERE user_id=?", (user_id,)).fetchone()
        return dict(r) if r else None

def get_site_by_channel(channel_id):
    with get_db() as db:
        r = db.execute("SELECT * FROM sites WHERE channel_id=?", (channel_id,)).fetchone()
        return dict(r) if r else None

def slug_exists(slug):
    with get_db() as db:
        r = db.execute("SELECT 1 FROM sites WHERE slug=? LIMIT 1", (slug,)).fetchone()
        return r is not None

def close_site(slug):
    with get_db() as db:
        db.execute("UPDATE sites SET closed=1 WHERE slug=?", (slug,))

def restore_site(slug):
    with get_db() as db:
        db.execute("UPDATE sites SET closed=0 WHERE slug=?", (slug,))

def get_invites(user_id):
    with get_db() as db:
        r = db.execute("SELECT count FROM invites WHERE user_id=?", (user_id,)).fetchone()
        return r["count"] if r else 0

def add_invite(user_id, amount=1):
    with get_db() as db:
        db.execute("INSERT INTO invites(user_id, count) VALUES(?, ?) ON CONFLICT(user_id) DO UPDATE SET count = count + ?", (user_id, amount, amount))

def set_invites(user_id, count):
    with get_db() as db:
        db.execute("INSERT INTO invites(user_id, count) VALUES(?, ?) ON CONFLICT(user_id) DO UPDATE SET count = ?", (user_id, count, count))

def get_latest_session_by_snap_phone(snap, phone):
    with get_db() as db:
        r = db.execute("SELECT * FROM sessions WHERE snap=? AND phone=? ORDER BY created DESC LIMIT 1", (snap, phone)).fetchone()
        return dict(r) if r else None
