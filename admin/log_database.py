import sqlite3
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

ADMIN_DB_PATH = Path(__file__).resolve().parent.parent / "data" / "admin_logs.db"


class AdminLogDB:
    def __init__(self, db_path: Path = ADMIN_DB_PATH):
        self._db_path = db_path
        self._conn: Optional[sqlite3.Connection] = None

    def connect(self):
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(self._db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA synchronous=NORMAL")
        self._ensure_schema()

    def close(self):
        if self._conn:
            self._conn.close()
            self._conn = None

    def _ensure_schema(self):
        self._conn.executescript("""
            CREATE TABLE IF NOT EXISTS agent_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL,
                level TEXT NOT NULL,
                logger TEXT NOT NULL,
                message TEXT NOT NULL,
                module TEXT DEFAULT '',
                function TEXT DEFAULT '',
                line INTEGER DEFAULT 0,
                session_id TEXT DEFAULT ''
            );
            CREATE INDEX IF NOT EXISTS idx_logs_ts ON agent_logs(timestamp);
            CREATE INDEX IF NOT EXISTS idx_logs_level ON agent_logs(level);
            CREATE INDEX IF NOT EXISTS idx_logs_logger ON agent_logs(logger);
        """)
        self._conn.commit()

    def insert_log(self, timestamp, level, logger_name, message, module="", function="", line=0, session_id=""):
        self._conn.execute(
            "INSERT INTO agent_logs (timestamp, level, logger, message, module, function, line, session_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (timestamp, level, logger_name, message, module, function, line, session_id),
        )
        self._conn.commit()

    def get_recent_logs(self, limit=100, level=None):
        if level:
            cursor = self._conn.execute(
                "SELECT * FROM agent_logs WHERE level = ? ORDER BY id DESC LIMIT ?", (level, limit)
            )
        else:
            cursor = self._conn.execute("SELECT * FROM agent_logs ORDER BY id DESC LIMIT ?", (limit,))
        return [dict(r) for r in cursor.fetchall()]

    def get_agent_stats(self):
        cursor = self._conn.execute("""
            SELECT logger, level, COUNT(*) as count
            FROM agent_logs
            GROUP BY logger, level
            ORDER BY count DESC
        """)
        return [dict(r) for r in cursor.fetchall()]

    def get_error_summary(self, limit=50):
        cursor = self._conn.execute(
            "SELECT timestamp, logger, message, session_id FROM agent_logs WHERE level IN ('ERROR', 'CRITICAL') ORDER BY id DESC LIMIT ?",
            (limit,),
        )
        return [dict(r) for r in cursor.fetchall()]

    def get_user_activity(self):
        cursor = self._conn.execute("""
            SELECT session_id, COUNT(*) as actions,
                   MIN(timestamp) as first_seen, MAX(timestamp) as last_seen
            FROM agent_logs WHERE session_id != ''
            GROUP BY session_id ORDER BY last_seen DESC
        """)
        return [dict(r) for r in cursor.fetchall()]

    def get_log_count(self, since: Optional[str] = None) -> int:
        if since:
            cursor = self._conn.execute("SELECT COUNT(*) as cnt FROM agent_logs WHERE timestamp >= ?", (since,))
        else:
            cursor = self._conn.execute("SELECT COUNT(*) as cnt FROM agent_logs")
        row = cursor.fetchone()
        return row["cnt"] if row else 0
