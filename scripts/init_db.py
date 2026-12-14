#!/usr/bin/env python3
"""DB 스키마·초기 데이터를 수동으로 만든다.

    python3 scripts/init_db.py            # DATABASE_URL(Neon) 또는 로컬 SQLite
    DATABASE_URL=postgresql://... python3 scripts/init_db.py

PostgreSQL은 서버 첫 요청 때도 자동으로 초기화되지만(sync_state 테이블이 없을 때만),
배포 전에 미리 만들어 두면 첫 요청의 DDL 비용까지 없앨 수 있다.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.db import Database  # noqa: E402


def main():
    db = Database()
    try:
        rev = db.ensure_ready()
        print("초기화 완료 · 저장소: %s · rev=%s" % (db.path, rev))
    finally:
        db.close()


if __name__ == "__main__":
    main()
