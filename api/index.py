"""Vercel Python Serverless Function 진입점 (Neon Postgres 연동)."""
import sys
import threading
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit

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


def restore_original_path(raw_path, headers=None):
    """Vercel rewrite가 /api/index.py?__vercel_path=...로 바꾼 경로를 원래 요청 경로로 복원한다."""
    parsed = urlsplit(raw_path)
    pairs = parse_qsl(parsed.query, keep_blank_values=True)
    target = None
    kept = []
    for key, value in pairs:
        if key == "__vercel_path" and target is None:
            target = value
        else:
            kept.append((key, value))
    if target is None and parsed.path in ("/api/index", "/api/index.py") and headers:
        for header in ("X-Vercel-Original-Path", "X-Invoke-Path", "X-Forwarded-Uri"):
            candidate = headers.get(header)
            if candidate:
                target = urlsplit(candidate).path
                break
    if target is None:
        return raw_path
    if not target.startswith("/"):
        target = "/" + target
    query = urlencode(kept)
    return "%s?%s" % (target, query) if query else target


class handler(server.Handler):
    def _get_db(self):
        return _shared_db()

    def _get_broker(self):
        return _BROKER

    def _dispatch(self):
        self.path = restore_original_path(self.path, self.headers)
        super()._dispatch()
