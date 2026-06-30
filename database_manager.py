"""
database_manager.py
===================
Async SQLite database manager for the Engineering Interview Coach.
All I/O is non-blocking via aiosqlite so the asyncio event loop is never stalled.

Schema
------
sessions   : (session_id TEXT PK, created_at TEXT, title TEXT)
messages   : (id INTEGER PK, session_id TEXT FK, role TEXT, content TEXT, timestamp TEXT)

Key Design Decisions
---------------------
* aiosqlite wraps sqlite3 in a background thread and exposes an async API,
  meaning zero event-loop blocking on disk I/O.
* WAL journal mode is enabled for concurrent reads while a write is in progress.
* The DB file is created inside /data/ on first connection.
* "get_context_window" returns only the last 3 user/assistant EXCHANGE pairs
  (6 rows max) to keep LLM prompt tokens low on a constrained machine.
"""

import asyncio
import logging
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import aiosqlite  # pip install aiosqlite

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
BASE_DIR = Path(__file__).parent
DATA_DIR = BASE_DIR / "data"
DB_PATH  = DATA_DIR / "coach.db"

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# DatabaseManager
# ---------------------------------------------------------------------------
class DatabaseManager:
    """
    Async context-manager aware SQLite layer.

    Usage
    -----
        async with DatabaseManager() as db:
            session_id = await db.create_session("Python OOP")
            await db.save_message(session_id, "user", "Tell me about SOLID.")
            history = await db.get_session_history(session_id)

    Or, initialise once and call `await db.connect()` / `await db.close()`.
    """

    def __init__(self, db_path: Path = DB_PATH) -> None:
        self._db_path = db_path
        self._conn: Optional[aiosqlite.Connection] = None

    # ------------------------------------------------------------------
    # Connection lifecycle
    # ------------------------------------------------------------------
    async def connect(self) -> None:
        """Open (or create) the SQLite database and run schema migration."""
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        self._conn = await aiosqlite.connect(self._db_path)
        self._conn.row_factory = aiosqlite.Row  # dict-like rows

        # Performance pragmas — safe for embedded use
        # Batch in executescript to avoid "cannot change inside a transaction" errors
        await self._conn.executescript("""
            PRAGMA journal_mode=WAL;
            PRAGMA synchronous=NORMAL;
            PRAGMA cache_size=-8000;
            PRAGMA temp_store=MEMORY;
        """)

        await self._ensure_schema()
        logger.info("DatabaseManager: connected to %s", self._db_path)

    async def close(self) -> None:
        """Flush WAL and close the connection cleanly."""
        if self._conn:
            await self._conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
            await self._conn.close()
            self._conn = None
            logger.info("DatabaseManager: connection closed.")

    # Async context-manager support
    async def __aenter__(self) -> "DatabaseManager":
        await self.connect()
        return self

    async def __aexit__(self, *_) -> None:
        await self.close()

    # ------------------------------------------------------------------
    # Schema
    # ------------------------------------------------------------------
    async def _ensure_schema(self) -> None:
        """Create tables if they do not already exist."""
        await self._conn.executescript("""
            CREATE TABLE IF NOT EXISTS sessions (
                session_id  TEXT PRIMARY KEY,
                title       TEXT NOT NULL DEFAULT 'Interview Session',
                created_at  TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS messages (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id  TEXT    NOT NULL REFERENCES sessions(session_id),
                role        TEXT    NOT NULL CHECK(role IN ('system', 'user', 'assistant')),
                content     TEXT    NOT NULL,
                timestamp   TEXT    NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_messages_session
                ON messages(session_id, id);
        """)
        await self._conn.commit()

    # ------------------------------------------------------------------
    # Session helpers
    # ------------------------------------------------------------------
    async def create_session(self, title: str = "Interview Session") -> str:
        """
        Persist a new session row and return its UUID.

        Parameters
        ----------
        title : str
            A human-readable label shown in the sidebar.

        Returns
        -------
        str
            The newly created session_id (UUID4 string).
        """
        self._require_connection()
        session_id = str(uuid.uuid4())
        now = _utcnow()
        await self._conn.execute(
            "INSERT INTO sessions (session_id, title, created_at) VALUES (?, ?, ?);",
            (session_id, title, now),
        )
        await self._conn.commit()
        logger.debug("Created session %s: '%s'", session_id, title)
        return session_id

    async def get_last_three_sessions(self) -> list[dict]:
        """
        Return the 3 most recent session rows (for the sidebar widget).

        Returns
        -------
        list[dict]
            Each dict contains: session_id, title, created_at.
        """
        self._require_connection()
        async with self._conn.execute(
            """
            SELECT session_id, title, created_at
            FROM   sessions
            ORDER  BY created_at DESC
            LIMIT  3;
            """
        ) as cursor:
            rows = await cursor.fetchall()
        return [dict(r) for r in rows]

    # ------------------------------------------------------------------
    # Message helpers
    # ------------------------------------------------------------------
    async def save_message(
        self, session_id: str, role: str, content: str
    ) -> None:
        """
        Persist a single chat turn to the database.

        Parameters
        ----------
        session_id : str
            Must already exist in the sessions table.
        role : str
            One of 'system', 'user', 'assistant'.
        content : str
            Raw text of the message.
        """
        self._require_connection()
        if role not in ("system", "user", "assistant"):
            raise ValueError(f"Invalid role '{role}'. Must be system/user/assistant.")
        await self._conn.execute(
            """
            INSERT INTO messages (session_id, role, content, timestamp)
            VALUES (?, ?, ?, ?);
            """,
            (session_id, role, content, _utcnow()),
        )
        await self._conn.commit()
        logger.debug("Saved [%s] message for session %s", role, session_id)

    async def get_session_history(self, session_id: str) -> list[dict]:
        """
        Fetch the FULL message history for a given session.

        Use this for display in the chat window only — NOT for LLM prompts.
        For LLM prompts, use `get_context_window`.

        Parameters
        ----------
        session_id : str

        Returns
        -------
        list[dict]
            Ordered oldest-first. Each dict: id, role, content, timestamp.
        """
        self._require_connection()
        async with self._conn.execute(
            """
            SELECT id, role, content, timestamp
            FROM   messages
            WHERE  session_id = ?
            ORDER  BY id ASC;
            """,
            (session_id,),
        ) as cursor:
            rows = await cursor.fetchall()
        return [dict(r) for r in rows]

    async def get_context_window(
        self, session_id: str, exchange_count: int = 3
    ) -> list[dict]:
        """
        Return the last `exchange_count` user+assistant exchange PAIRS
        suitable for injection into an LLM system prompt.

        Only 'user' and 'assistant' roles are returned — 'system' messages
        are excluded to avoid duplication inside the prompt template.

        Parameters
        ----------
        session_id : str
        exchange_count : int
            Number of back-and-forth exchanges to fetch (default 3 → 6 rows max).

        Returns
        -------
        list[dict]
            Ordered oldest-first: [{"role": ..., "content": ...}, ...]
        """
        self._require_connection()
        row_limit = exchange_count * 2  # 1 exchange = 1 user + 1 assistant
        async with self._conn.execute(
            """
            SELECT role, content
            FROM (
                SELECT role, content, id
                FROM   messages
                WHERE  session_id = ?
                  AND  role IN ('user', 'assistant')
                ORDER  BY id DESC
                LIMIT  ?
            )
            ORDER BY id ASC;
            """,
            (session_id, row_limit),
        ) as cursor:
            rows = await cursor.fetchall()
        context = [{"role": r["role"], "content": r["content"]} for r in rows]
        logger.debug(
            "Context window for session %s: %d messages fetched", session_id, len(context)
        )
        return context

    async def delete_session(self, session_id: str) -> None:
        """
        Remove a session and all its messages (cascade).

        Parameters
        ----------
        session_id : str
        """
        self._require_connection()
        await self._conn.execute(
            "DELETE FROM messages WHERE session_id = ?;", (session_id,)
        )
        await self._conn.execute(
            "DELETE FROM sessions WHERE session_id = ?;", (session_id,)
        )
        await self._conn.commit()
        logger.info("Deleted session %s and all its messages.", session_id)

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------
    def _require_connection(self) -> None:
        if self._conn is None:
            raise RuntimeError(
                "DatabaseManager is not connected. "
                "Call `await db.connect()` or use it as an async context manager."
            )


# ---------------------------------------------------------------------------
# Utility
# ---------------------------------------------------------------------------
def _utcnow() -> str:
    """Return current UTC time as an ISO-8601 string (always UTC)."""
    return datetime.now(tz=timezone.utc).isoformat()


# ---------------------------------------------------------------------------
# Quick smoke-test (run directly: python database_manager.py)
# ---------------------------------------------------------------------------
async def _smoke_test() -> None:
    logging.basicConfig(level=logging.DEBUG)
    print("\n=== DatabaseManager Smoke Test ===\n")

    async with DatabaseManager() as db:
        # 1. Create two sessions
        s1 = await db.create_session("Python Fundamentals")
        s2 = await db.create_session("System Design Round")
        print(f"Sessions created: {s1[:8]}... | {s2[:8]}...")

        # 2. Populate messages
        await db.save_message(s1, "user",      "Explain the GIL.")
        await db.save_message(s1, "assistant", "The GIL (Global Interpreter Lock) prevents multiple threads...")
        await db.save_message(s1, "user",      "How does asyncio bypass it?")
        await db.save_message(s1, "assistant", "asyncio uses cooperative multitasking on a single thread...")
        await db.save_message(s1, "user",      "Give me a real-world example.")
        await db.save_message(s1, "assistant", "Sure — consider a web scraper using aiohttp...")

        # 3. Fetch full history
        history = await db.get_session_history(s1)
        print(f"\nFull history ({len(history)} messages):")
        for m in history:
            print(f"  [{m['role']:>9}] {m['content'][:60]}...")

        # 4. Fetch context window (last 3 exchanges = 6 rows)
        ctx = await db.get_context_window(s1, exchange_count=3)
        print(f"\nContext window ({len(ctx)} messages for LLM prompt):")
        for m in ctx:
            print(f"  [{m['role']:>9}] {m['content'][:60]}...")

        # 5. Sidebar sessions
        sidebar = await db.get_last_three_sessions()
        print(f"\nSidebar sessions ({len(sidebar)}):")
        for s in sidebar:
            print(f"  {s['session_id'][:8]}... | {s['title']} | {s['created_at'][:19]}")

    print("\n=== Test Passed [OK] ===\n")


if __name__ == "__main__":
    asyncio.run(_smoke_test())
