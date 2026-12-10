"""SQLite sessions. All timestamps are Unix seconds in UTC."""

import sqlite3
from pathlib import Path


class SessionStore:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        # shortcut: synchronous SQLite targets one small server; use a DB worker if writes delay heartbeats.
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS sessions (
                id INTEGER PRIMARY KEY,
                guild_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                user_name TEXT NOT NULL,
                channel_id INTEGER NOT NULL,
                channel_name TEXT NOT NULL,
                observed_at INTEGER NOT NULL,
                joined_at INTEGER,
                left_at INTEGER,
                closed_at INTEGER,
                end_reason TEXT
            );
            CREATE UNIQUE INDEX IF NOT EXISTS active_user
                ON sessions (guild_id, user_id) WHERE closed_at IS NULL;
        """)

    def interrupt(self, guild_id: int, now: int, reason: str) -> int:
        with self.db:
            return self.db.execute(
                "UPDATE sessions SET closed_at = ?, end_reason = ? "
                "WHERE guild_id = ? AND closed_at IS NULL",
                (now, reason, guild_id),
            ).rowcount

    def transition(self, guild_id, user_id, user_name, before, after, now, *, known_join=True):
        """Channels are (id, name) or None. Return closed/opened rows for logging."""
        if before == after:
            return None, None
        closed = opened = None
        with self.db:
            active = self.db.execute(
                "SELECT * FROM sessions WHERE guild_id = ? AND user_id = ? AND closed_at IS NULL",
                (guild_id, user_id),
            ).fetchone()
            if active and after and active['channel_id'] == after[0]:
                return None, None
            if active:
                # A mismatched previous channel means events were missed; do not invent a leave time.
                matched = before is not None and active['channel_id'] == before[0]
                self.db.execute(
                    "UPDATE sessions SET left_at = ?, closed_at = ?, end_reason = ? WHERE id = ?",
                    (
                        now if matched else None, now,
                        ('move' if after else 'leave') if matched else 'interrupted', active['id'],
                    ),
                )
                closed = self.db.execute('SELECT * FROM sessions WHERE id = ?', (active['id'],)).fetchone()
            elif before:
                cursor = self.db.execute(
                    "INSERT INTO sessions (guild_id, user_id, user_name, channel_id, channel_name, "
                    "observed_at, left_at, closed_at, end_reason) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (guild_id, user_id, user_name, *before, now, now, now, 'move' if after else 'leave'),
                )
                closed = self.db.execute('SELECT * FROM sessions WHERE id = ?', (cursor.lastrowid,)).fetchone()
            if after:
                cursor = self.db.execute(
                    "INSERT INTO sessions (guild_id, user_id, user_name, channel_id, channel_name, "
                    "observed_at, joined_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (guild_id, user_id, user_name, *after, now, now if known_join else None),
                )
                opened = self.db.execute('SELECT * FROM sessions WHERE id = ?', (cursor.lastrowid,)).fetchone()
        return closed, opened

    def close(self):
        self.db.close()
