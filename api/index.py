"""Vercel Python Serverless Function 진입점 (Neon Postgres 연동)."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import server  # noqa: E402

restore_original_path = server.restore_original_path


def _shared_db():
    return server.get_shared_db()


class handler(server.Handler):
    pass
