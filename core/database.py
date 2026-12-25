import sqlite3
from contextlib import closing, contextmanager

from core.config import DATA

DB = DATA / "data.db"


@contextmanager
def connect():
    with closing(sqlite3.connect(DB, timeout=5)) as db, db:
        db.row_factory = sqlite3.Row
        yield db


def init(owner="local"):
    with connect() as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS cards (
          id INTEGER PRIMARY KEY, source TEXT NOT NULL, created_at INTEGER NOT NULL,
          expires_at INTEGER, used_at INTEGER, removed_at INTEGER
        );
        CREATE TABLE IF NOT EXISTS snapshots (
          id INTEGER PRIMARY KEY, ts INTEGER NOT NULL, scope TEXT NOT NULL,
          label TEXT NOT NULL, remaining_pct REAL NOT NULL, reset_at INTEGER NOT NULL,
          official_cards INTEGER
        );
        CREATE INDEX IF NOT EXISTS history ON snapshots(scope,ts);
        CREATE TABLE IF NOT EXISTS feed_health (
          key TEXT PRIMARY KEY, checked INTEGER NOT NULL, success INTEGER,
          failures INTEGER NOT NULL, retry INTEGER NOT NULL, error TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS notifications (
          id TEXT PRIMARY KEY, destination TEXT NOT NULL, kind TEXT NOT NULL, owner TEXT,
          title TEXT NOT NULL, body TEXT NOT NULL, expires INTEGER NOT NULL,
          attempts INTEGER NOT NULL DEFAULT 0, due INTEGER NOT NULL, done INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS x_events (
          id TEXT PRIMARY KEY, source TEXT NOT NULL, title TEXT NOT NULL, link TEXT,
          published INTEGER NOT NULL, notice INTEGER NOT NULL
        );
        """)
        if "zh" not in {r["name"] for r in db.execute("PRAGMA table_info(x_events)")}:
            db.execute("ALTER TABLE x_events ADD COLUMN zh TEXT")
        for table in ("snapshots", "cards"):
            if "owner" not in {r["name"] for r in db.execute(f"PRAGMA table_info({table})")}:
                db.execute(f"ALTER TABLE {table} ADD COLUMN owner TEXT")
                db.execute(f"UPDATE {table} SET owner=?", (owner,))


def save(windows, now, owner):
    with connect() as db:
        # A second refresh within the same second replaces that batch only.
        if windows and windows[0][0] != "manual":
            db.execute("DELETE FROM snapshots WHERE owner=? AND ts=? AND scope!='manual'", (owner, now))
        db.executemany("""INSERT INTO snapshots
            (ts,scope,label,remaining_pct,reset_at,official_cards,owner)
            VALUES (?,?,?,?,?,?,?)""", [(now, *w, owner) for w in windows])
        db.execute("DELETE FROM snapshots WHERE ts < ? AND reset_at <= ?",
                   (now - 31 * 86400, now))
