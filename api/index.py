"""Vercel Python Serverless Function 진입점 (Neon Postgres 연동)."""
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import server  # noqa: E402
from app.db import Database  # noqa: E402


class _NoopBroker:
    def publish(self, event, data):
        return None


_DB_LOCK = threading.Lock()
_DB_INSTANCE = None
_BROKER = _NoopBroker()


def _shared_db():
    global _DB_INSTANCE
    if _DB_INSTANCE is None:
        with _DB_LOCK:
            if _DB_INSTANCE is None:
                _DB_INSTANCE = Database()
    return _DB_INSTANCE


class handler(server.Handler):
    def _get_db(self):
        return _shared_db()

    def _get_broker(self):
        return _BROKER
