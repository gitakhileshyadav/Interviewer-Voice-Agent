import logging
import threading
from datetime import datetime, timezone

from admin.log_database import AdminLogDB


class AdminLogHandler(logging.Handler):
    def __init__(self, db=None):
        super().__init__(level=logging.INFO)
        self._db = db or AdminLogDB()
        self._db.connect()
        self._lock = threading.Lock()

    def emit(self, record):
        try:
            ts = datetime.fromtimestamp(record.created, tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
            with self._lock:
                self._db.insert_log(
                    timestamp=ts,
                    level=record.levelname,
                    logger_name=record.name,
                    message=record.getMessage(),
                    module=record.module,
                    function=record.funcName,
                    line=record.lineno,
                    session_id=getattr(record, "session_id", ""),
                )
        except Exception:
            self.handleError(record)

    def close(self):
        try:
            self._db.close()
        except Exception:
            pass
        super().close()
