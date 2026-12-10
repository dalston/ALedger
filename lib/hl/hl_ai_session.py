"""hl_ai_session -- Persistent conversation storage (SQLite).

Provides ``SessionDB`` for saving/loading/listing AI chat sessions,
with automatic size-based eviction.

    hl ai-session --list                 # list saved sessions
    hl ai-session --info SESSION_ID      # show session metadata
    hl ai-session --delete SESSION_ID    # delete a session
    hl ai-session --stats                # db size and session count
"""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import sqlite3
import sys
import time
from typing import Optional

from hl.hl_ai_config import load_config

__all__ = [
    "SessionDB",
    "resolve_session",
    "main",
]

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# SessionDB
# ---------------------------------------------------------------------------


class SessionDB:
    """Persistent conversation storage with automatic size-based eviction."""

    def __init__(self, db_path: str, max_size: int = 25 * 1024 * 1024):
        if not db_path:
            xdg = os.environ.get(
                "XDG_DATA_HOME", os.path.expanduser("~/.local/share")
            )
            db_path = os.path.join(xdg, "hledger", "ai-sessions.db")
        self.db_path = db_path
        self.max_size = max_size
        os.makedirs(os.path.dirname(db_path), exist_ok=True)
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS sessions (
                id         TEXT PRIMARY KEY,
                title      TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT (datetime('now')),
                updated_at TEXT NOT NULL DEFAULT (datetime('now')),
                messages   TEXT NOT NULL DEFAULT '[]'
            )
            """
        )
        self._conn.commit()

    def close(self):
        if self._conn:
            self._conn.close()
            self._conn = None

    def db_size(self) -> int:
        row = self._conn.execute(
            "SELECT page_count * page_size "
            "FROM pragma_page_count, pragma_page_size"
        ).fetchone()
        return row[0] if row else 0

    def _evict_if_needed(self):
        threshold = int(self.max_size * 0.95)
        while self.db_size() > threshold:
            oldest = self._conn.execute(
                "SELECT id FROM sessions ORDER BY updated_at ASC LIMIT 1"
            ).fetchone()
            if not oldest:
                break
            self._conn.execute(
                "DELETE FROM sessions WHERE id = ?", (oldest[0],)
            )
            self._conn.commit()
            self._conn.execute("VACUUM")

    def create_session(
        self, title: str = "", messages: Optional[list] = None
    ) -> str:
        sid = hashlib.sha256(
            f"{time.time()}{os.getpid()}".encode()
        ).hexdigest()[:12]
        if not title:
            title = time.strftime("Session %Y-%m-%d %H:%M")
        msgs = json.dumps(messages or [])
        self._conn.execute(
            "INSERT INTO sessions (id, title, messages) VALUES (?, ?, ?)",
            (sid, title, msgs),
        )
        self._conn.commit()
        self._evict_if_needed()
        return sid

    def save_session(
        self, sid: str, messages: list, title: Optional[str] = None
    ):
        if title:
            self._conn.execute(
                """UPDATE sessions SET messages = ?, title = ?,
                   updated_at = datetime('now') WHERE id = ?""",
                (json.dumps(messages), title, sid),
            )
        else:
            self._conn.execute(
                """UPDATE sessions SET messages = ?,
                   updated_at = datetime('now') WHERE id = ?""",
                (json.dumps(messages), sid),
            )
        self._conn.commit()
        self._evict_if_needed()

    def load_session(self, sid: str) -> Optional[dict]:
        row = self._conn.execute(
            "SELECT id, title, created_at, updated_at, messages "
            "FROM sessions WHERE id = ?",
            (sid,),
        ).fetchone()
        if not row:
            return None
        return {
            "id": row[0],
            "title": row[1],
            "created_at": row[2],
            "updated_at": row[3],
            "messages": json.loads(row[4]),
        }

    def list_sessions(self, limit: int = 20) -> list:
        rows = self._conn.execute(
            "SELECT id, title, created_at, updated_at FROM sessions "
            "ORDER BY updated_at DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [
            {
                "id": r[0],
                "title": r[1],
                "created_at": r[2],
                "updated_at": r[3],
            }
            for r in rows
        ]

    def delete_session(self, sid: str) -> bool:
        cur = self._conn.execute(
            "DELETE FROM sessions WHERE id = ?", (sid,)
        )
        self._conn.commit()
        return cur.rowcount > 0

    def session_count(self) -> int:
        row = self._conn.execute(
            "SELECT COUNT(*) FROM sessions"
        ).fetchone()
        return row[0] if row else 0


# ---------------------------------------------------------------------------
# Utilities
# ---------------------------------------------------------------------------


def resolve_session(arg: str, sessions: list) -> Optional[dict]:
    """Resolve a session argument (1-based number or ID prefix)."""
    if not arg:
        return None
    try:
        idx = int(arg) - 1
        if 0 <= idx < len(sessions):
            return sessions[idx]
    except ValueError:
        pass
    for s in sessions:
        if s["id"].startswith(arg):
            return s
    return None


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="hl ai-session",
        description="Manage AI chat sessions.",
    )
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--list",
        action="store_true",
        dest="list_sessions",
        help="list saved sessions",
    )
    group.add_argument(
        "--info",
        metavar="ID",
        help="show metadata for a session (ID or number)",
    )
    group.add_argument(
        "--delete",
        metavar="ID",
        help="delete a session",
    )
    group.add_argument(
        "--stats",
        action="store_true",
        help="show database size and session count",
    )
    parser.add_argument(
        "--db",
        metavar="PATH",
        help="override database path",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    cfg = load_config()
    db_path = args.db or cfg["db_path"]
    if not os.path.isfile(db_path):
        if args.stats or args.list_sessions:
            print("No session database found.")
            return 0
        if args.info or args.delete:
            print("No session database found.", file=sys.stderr)
            return 1

    db = SessionDB(db_path)
    try:
        if args.stats:
            size = db.db_size()
            count = db.session_count()
            print(f"sessions: {count}")
            print(f"db size:  {size:,} bytes ({size / 1024 / 1024:.1f} MB)")
            print(f"db path:  {db_path}")
            return 0

        if args.delete:
            sessions = db.list_sessions(limit=100)
            sess = resolve_session(args.delete, sessions)
            if not sess:
                print(f"session not found: {args.delete}", file=sys.stderr)
                return 1
            db.delete_session(sess["id"])
            print(f"deleted: {sess['id']} ({sess['title']})")
            return 0

        if args.info:
            sessions = db.list_sessions(limit=100)
            sess = resolve_session(args.info, sessions)
            if not sess:
                print(f"session not found: {args.info}", file=sys.stderr)
                return 1
            full = db.load_session(sess["id"])
            if not full:
                print("session data missing", file=sys.stderr)
                return 1
            print(f"id:       {full['id']}")
            print(f"title:    {full['title']}")
            print(f"created:  {full['created_at']}")
            print(f"updated:  {full['updated_at']}")
            print(f"messages: {len(full['messages'])}")
            return 0

        sessions = db.list_sessions()
        if not sessions:
            print("No sessions.")
            return 0
        for i, s in enumerate(sessions, 1):
            print(f"  {i:3d}  {s['id']}  {s['updated_at']}  {s['title']}")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
