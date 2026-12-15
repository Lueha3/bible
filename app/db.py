"""SQLite(로컬) 및 PostgreSQL/Neon(클라우드) 공용 스키마, 시드 데이터, 입력 검증, CRUD."""
import base64
import binascii
import json
import os
import re
import sqlite3
import sys
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit

from app import proverbs, stickers

DEFAULT_DB_PATH = Path(__file__).resolve().parent.parent / "data" / "selahplan.db"
VERCEL_TMP_DB = Path("/tmp/selahplan.db")
EPHEMERAL_WARNING = ("DATABASE_URL이 설정되지 않아 Vercel의 임시 저장소(/tmp SQLite)를 사용 중입니다. "
                     "인스턴스가 바뀌면 데이터가 사라지므로 Neon 등 PostgreSQL의 DATABASE_URL을 설정하세요.")

CATEGORIES = ("upload", "dev", "assignment", "proposal", "cutoff")
STATUSES = ("todo", "in_progress", "review", "done")
PRIORITIES = ("urgent", "high", "normal", "low")
DEFAULT_DUE_TIME = "18:00"
DEFAULT_ALARM_LEAD = timedelta(minutes=30)

SQLITE_SCHEMA = """
CREATE TABLE IF NOT EXISTS members (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    role TEXT NOT NULL DEFAULT '팀원',
    avatar_color TEXT NOT NULL DEFAULT '#4F46E5',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS schedule_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    category TEXT NOT NULL CHECK(category IN ('upload','dev','assignment','proposal','cutoff')),
    project TEXT NOT NULL DEFAULT '공통',
    assignee_id INTEGER REFERENCES members(id) ON DELETE SET NULL,
    status TEXT NOT NULL DEFAULT 'todo' CHECK(status IN ('todo','in_progress','review','done')),
    priority TEXT NOT NULL DEFAULT 'normal' CHECK(priority IN ('urgent','high','normal','low')),
    start_date TEXT,
    due_date TEXT NOT NULL,
    due_time TEXT DEFAULT '18:00',
    alarm_enabled INTEGER NOT NULL DEFAULT 1,
    alarm_at TEXT,
    alarm_fired INTEGER NOT NULL DEFAULT 0,
    description TEXT NOT NULL DEFAULT '',
    checklist_json TEXT NOT NULL DEFAULT '[]',
    created_by INTEGER REFERENCES members(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS item_comments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id INTEGER NOT NULL REFERENCES schedule_items(id) ON DELETE CASCADE,
    member_id INTEGER REFERENCES members(id) ON DELETE SET NULL,
    body TEXT NOT NULL,
    sticker TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS devotional_settings (
    id INTEGER PRIMARY KEY CHECK(id = 1),
    book_name TEXT NOT NULL DEFAULT '잠언',
    start_date TEXT NOT NULL DEFAULT '2026-12-13',
    duration_days INTEGER NOT NULL DEFAULT 31,
    alarm_time TEXT NOT NULL DEFAULT '07:00',
    timezone TEXT NOT NULL DEFAULT 'Asia/Seoul',
    alarm_enabled INTEGER NOT NULL DEFAULT 1,
    sound_enabled INTEGER NOT NULL DEFAULT 1,
    auto_loop INTEGER NOT NULL DEFAULT 1,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS devotional_checkins (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    target_date TEXT NOT NULL,
    day_number INTEGER NOT NULL,
    member_id INTEGER NOT NULL REFERENCES members(id) ON DELETE CASCADE,
    note TEXT NOT NULL DEFAULT '',
    checked_at TEXT NOT NULL,
    UNIQUE(target_date, member_id)
);
CREATE TABLE IF NOT EXISTS sync_state (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    rev INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS day_stickers (
    target_date TEXT PRIMARY KEY,
    sticker TEXT NOT NULL,
    member_id INTEGER REFERENCES members(id) ON DELETE SET NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_items_due ON schedule_items(due_date, due_time);
CREATE INDEX IF NOT EXISTS idx_comments_item ON item_comments(item_id);
CREATE INDEX IF NOT EXISTS idx_items_alarm ON schedule_items(alarm_enabled, alarm_fired, due_date);
CREATE TABLE IF NOT EXISTS push_log (
    key TEXT PRIMARY KEY,
    sent_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS push_subscriptions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    endpoint TEXT NOT NULL UNIQUE,
    p256dh TEXT NOT NULL,
    auth TEXT NOT NULL,
    member_id INTEGER REFERENCES members(id) ON DELETE SET NULL,
    user_agent TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_push_member ON push_subscriptions(member_id);
"""

PG_SCHEMA_STATEMENTS = (
    """CREATE TABLE IF NOT EXISTS members (
        id SERIAL PRIMARY KEY,
        name TEXT NOT NULL UNIQUE,
        role TEXT NOT NULL DEFAULT '팀원',
        avatar_color TEXT NOT NULL DEFAULT '#4F46E5',
        created_at TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS schedule_items (
        id SERIAL PRIMARY KEY,
        title TEXT NOT NULL,
        category TEXT NOT NULL CHECK(category IN ('upload','dev','assignment','proposal','cutoff')),
        project TEXT NOT NULL DEFAULT '공통',
        assignee_id INTEGER REFERENCES members(id) ON DELETE SET NULL,
        status TEXT NOT NULL DEFAULT 'todo' CHECK(status IN ('todo','in_progress','review','done')),
        priority TEXT NOT NULL DEFAULT 'normal' CHECK(priority IN ('urgent','high','normal','low')),
        due_date TEXT NOT NULL,
        due_time TEXT DEFAULT '18:00',
        alarm_enabled INTEGER NOT NULL DEFAULT 1,
        alarm_at TEXT,
        alarm_fired INTEGER NOT NULL DEFAULT 0,
        description TEXT NOT NULL DEFAULT '',
        checklist_json TEXT NOT NULL DEFAULT '[]',
        created_by INTEGER REFERENCES members(id) ON DELETE SET NULL,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )""",
    "ALTER TABLE schedule_items ADD COLUMN IF NOT EXISTS start_date TEXT",
    """CREATE TABLE IF NOT EXISTS item_comments (
        id SERIAL PRIMARY KEY,
        item_id INTEGER NOT NULL REFERENCES schedule_items(id) ON DELETE CASCADE,
        member_id INTEGER REFERENCES members(id) ON DELETE SET NULL,
        body TEXT NOT NULL,
        created_at TEXT NOT NULL
    )""",
    "ALTER TABLE item_comments ADD COLUMN IF NOT EXISTS sticker TEXT",
    """CREATE TABLE IF NOT EXISTS devotional_settings (
        id INTEGER PRIMARY KEY CHECK(id = 1),
        book_name TEXT NOT NULL DEFAULT '잠언',
        start_date TEXT NOT NULL DEFAULT '2026-12-13',
        duration_days INTEGER NOT NULL DEFAULT 31,
        alarm_time TEXT NOT NULL DEFAULT '07:00',
        timezone TEXT NOT NULL DEFAULT 'Asia/Seoul',
        alarm_enabled INTEGER NOT NULL DEFAULT 1,
        sound_enabled INTEGER NOT NULL DEFAULT 1,
        auto_loop INTEGER NOT NULL DEFAULT 1,
        updated_at TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS devotional_checkins (
        id SERIAL PRIMARY KEY,
        target_date TEXT NOT NULL,
        day_number INTEGER NOT NULL,
        member_id INTEGER NOT NULL REFERENCES members(id) ON DELETE CASCADE,
        note TEXT NOT NULL DEFAULT '',
        checked_at TEXT NOT NULL,
        UNIQUE(target_date, member_id)
    )""",
    "CREATE INDEX IF NOT EXISTS idx_items_due ON schedule_items(due_date, due_time)",
    "CREATE INDEX IF NOT EXISTS idx_comments_item ON item_comments(item_id)",
    "CREATE INDEX IF NOT EXISTS idx_items_alarm ON schedule_items(alarm_enabled, alarm_fired, due_date)",
    """CREATE TABLE IF NOT EXISTS sync_state (
        id INTEGER PRIMARY KEY CHECK (id = 1),
        rev INTEGER NOT NULL DEFAULT 0
    )""",
    # 날짜 스티커(달력 날짜마다 하나). push_subscriptions보다 앞에 둔다.
    """CREATE TABLE IF NOT EXISTS day_stickers (
        target_date TEXT PRIMARY KEY,
        sticker TEXT NOT NULL,
        member_id INTEGER REFERENCES members(id) ON DELETE SET NULL,
        updated_at TEXT NOT NULL
    )""",
    # 휴대폰 알림(Web Push). push_subscriptions를 맨 마지막 테이블로 둔다:
    # 지연 초기화 프로브가 이 테이블의 존재로 '최신 스키마'를 판단하므로, 구버전 DB도 한 번 마이그레이션된다.
    """CREATE TABLE IF NOT EXISTS push_log (
        key TEXT PRIMARY KEY,
        sent_at TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS push_subscriptions (
        id SERIAL PRIMARY KEY,
        endpoint TEXT NOT NULL UNIQUE,
        p256dh TEXT NOT NULL,
        auth TEXT NOT NULL,
        member_id INTEGER REFERENCES members(id) ON DELETE SET NULL,
        user_agent TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )""",
    "CREATE INDEX IF NOT EXISTS idx_push_member ON push_subscriptions(member_id)",
)

# 하위 호환을 위해 기존 이름도 유지한다.
SCHEMA = SQLITE_SCHEMA

SEED_MEMBERS = (
    ("리더", "팀 리더", "#395835"),
    ("기획", "콘텐츠 기획", "#655177"),
    ("개발", "프로그램 개발", "#436172"),
    ("디자인", "영상 · 디자인", "#805134"),
)

# (제목, 카테고리, 프로젝트, 상태, 담당(1~4), 2026-12-DD, 시각, 우선순위, 메모, 체크리스트)
SEED_ITEMS = (
    ("대림절 메시지 영상 편집", "upload", "대림절 콘텐츠", "todo", 4, 14, "12:00", "high",
     "편집본의 자막과 음량을 확인한 뒤 팀 검토용 영상을 공유해 주세요.",
     (("자막 원고 반영", True), ("배경음 음량 조정", False), ("썸네일 2안 제작", False))),
    ("주간 회고 자료 정리", "assignment", "팀 운영", "todo", 1, 17, "16:00", "normal",
     "이번 주 완료한 일과 다음 주 우선순위를 한 장으로 정리합니다.", ()),
    ("홈 화면 구성안 작성", "proposal", "겨울 캠페인", "todo", 2, 18, "14:00", "normal", "", ()),
    ("잠언 묵상 쇼츠 업로드", "upload", "대림절 콘텐츠", "todo", 2, 16, "19:00", "normal", "", ()),
    ("팀 캘린더 연동", "dev", "플래너 베타", "in_progress", 3, 15, "15:00", "high",
     "일정 변경이 다른 팀원 화면에 바로 보이는지 함께 확인합니다.",
     (("일정 생성 동기화", True), ("댓글 동기화", False))),
    ("대림절 영상 최종 납품", "cutoff", "대림절 콘텐츠", "in_progress", 4, 14, "18:00", "urgent", "", ()),
    ("베타 배포 마감", "cutoff", "플래너 베타", "in_progress", 3, 13, "17:00", "urgent", "", ()),
    ("겨울 캠페인 기획서 검토", "proposal", "겨울 캠페인", "review", 2, 14, "10:00", "high", "", ()),
    ("캠페인 기획안 확정", "cutoff", "겨울 캠페인", "review", 1, 12, "12:00", "urgent",
     "확정 이후에는 범위를 바꾸지 않습니다. 이견은 마감 전에 댓글로 남겨 주세요.", ()),
    ("연말 결산 보고서 제출", "cutoff", "팀 운영", "todo", 1, 18, "18:00", "high", "", ()),
    ("브랜드 가이드 정리", "assignment", "겨울 캠페인", "done", 4, 12, "18:00", "normal", "", ()),
    ("티저 릴스 게시", "upload", "대림절 콘텐츠", "done", 2, 11, "17:00", "normal", "", ()),
    ("팀 계정 권한 설정", "dev", "플래너 베타", "done", 3, 11, "15:00", "normal", "", ()),
)


class ValidationError(Exception):
    status = 400


class NotFoundError(Exception):
    status = 404


class ConflictError(Exception):
    status = 409


# ---------- 입력 검증 ----------

def _text(value, label, limit, required=True):
    if not isinstance(value, str):
        raise ValidationError("%s은(는) 문자열이어야 합니다." % label)
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        raise ValidationError("%s에 저장할 수 없는 문자가 있습니다." % label)
    value = value.strip()
    if required and not value:
        raise ValidationError("%s을(를) 입력해 주세요." % label)
    if len(value) > limit:
        raise ValidationError("%s은(는) %d자까지 입력할 수 있습니다." % (label, limit))
    return value


def _choice(value, label, choices):
    if value not in choices:
        raise ValidationError("%s 값이 올바르지 않습니다: %s 중 하나여야 합니다." % (label, ", ".join(choices)))
    return value


def _date(value, label):
    if isinstance(value, str) and re.fullmatch(r"20[0-9]{2}-[0-9]{2}-[0-9]{2}", value):
        try:
            proverbs.parse_date(value)
            return value
        except ValueError:
            pass
    raise ValidationError("%s은(는) YYYY-MM-DD 형식이어야 합니다." % label)


def _time(value, label):
    if isinstance(value, str) and re.fullmatch(r"([01][0-9]|2[0-3]):[0-5][0-9]", value):
        return value
    raise ValidationError("%s은(는) HH:MM 형식이어야 합니다." % label)


def _bool(value, label):
    if value in (0, 1):  # True/False 포함
        return int(value)
    raise ValidationError("%s은(는) true 또는 false여야 합니다." % label)


def _member_id(conn, value, label, required=False):
    if value is None and not required:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or not 0 < value < 2 ** 53:
        raise ValidationError("%s을(를) 선택해 주세요." % label)
    if not conn.execute("SELECT 1 FROM members WHERE id = ?", (value,)).fetchone():
        raise ValidationError("%s을(를) 찾을 수 없습니다." % label)
    return value


def _sticker(value, required=False):
    """등록된 스티커 키만 받는다(문자열 검사 → 허용 목록). 빈 문자열·목록·미등록 키는 400."""
    if value is None and not required:
        return None
    if not isinstance(value, str) or value not in stickers.KEY_SET:
        raise ValidationError("스티커 값이 올바르지 않습니다.")
    return value


class _NoChange(Exception):
    """쓰기 트랜잭션을 rev 증가 없이 되돌리는 내부 신호."""


def _alarm_at(value):
    if value in (None, ""):
        return None
    if isinstance(value, str) and len(value) == 16 and value[10] == "T":
        return _date(value[:10], "알람 날짜") + "T" + _time(value[11:], "알람 시각")
    raise ValidationError("알람 시각은 YYYY-MM-DDTHH:MM 형식이어야 합니다.")


def _checklist(value):
    if not isinstance(value, list) or len(value) > 100:
        raise ValidationError("체크리스트는 100개 이하의 목록이어야 합니다.")
    result = []
    for entry in value:
        if not isinstance(entry, dict):
            raise ValidationError("체크리스트 항목 형식이 올바르지 않습니다.")
        result.append({
            "text": _text(entry.get("text"), "체크리스트 항목", 200),
            "done": bool(_bool(entry.get("done", False), "체크리스트 완료 여부")),
        })
    return json.dumps(result, ensure_ascii=False)


def _item_fields(conn, data):
    """요청 본문에 있는 필드만 검증해 DB 컬럼 값으로 바꾼다."""
    validators = {
        "title": lambda v: _text(v, "제목", 100),
        "category": lambda v: _choice(v, "카테고리", CATEGORIES),
        "project": lambda v: _text(v, "프로젝트", 70, required=False) or "공통",
        "assignee_id": lambda v: _member_id(conn, v, "담당 팀원"),
        "status": lambda v: _choice(v, "상태", STATUSES),
        "priority": lambda v: _choice(v, "우선순위", PRIORITIES),
        "start_date": lambda v: None if v in (None, "") else _date(v, "시작일"),
        "due_date": lambda v: _date(v, "마감일"),
        "due_time": lambda v: _time(v, "마감 시각") if v else DEFAULT_DUE_TIME,
        "alarm_enabled": lambda v: _bool(v, "알람 사용 여부"),
        "alarm_at": _alarm_at,
        "description": lambda v: _text(v, "메모", 5000, required=False),
    }
    fields = {key: check(data[key]) for key, check in validators.items() if key in data}
    if "checklist" in data:
        fields["checklist_json"] = _checklist(data["checklist"])
    return fields


def _normalize_item_range(fields, item):
    start, due = item.get("start_date"), item["due_date"]
    if start is None:
        return
    if start > due:
        raise ValidationError("시작일은 마감일보다 늦을 수 없습니다.")
    if start == due:
        fields["start_date"] = None


# ---------- 휴대폰 알림(Web Push) 구독 검증 ----------

PUSH_MAX_SUBSCRIPTIONS = 200
PUSH_ENDPOINT_LIMIT = 1000
# 정확히 일치해야 하는 호스트와, 점(.)으로 시작하는 '하위 도메인만' 허용하는 접미사.
PUSH_EXACT_HOSTS = ("fcm.googleapis.com", "updates.push.services.mozilla.com")
PUSH_SUFFIX_HOSTS = (".push.apple.com", ".notify.windows.com")
_B64URL = re.compile(r"[A-Za-z0-9_-]+={0,2}")
_HOST_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")


def _push_host_allowed(host):
    if host in PUSH_EXACT_HOSTS:
        return True
    for suffix in PUSH_SUFFIX_HOSTS:
        if host.endswith(suffix) and len(host) > len(suffix):
            return all(_HOST_LABEL.fullmatch(label) for label in host[:-len(suffix)].split("."))
    return False


def push_endpoint(value):
    """브라우저 푸시 서비스 주소만 받는다(임의 서버로 요청을 보내는 SSRF 통로가 되지 않게)."""
    if not isinstance(value, str) or not value or len(value) > PUSH_ENDPOINT_LIMIT:
        raise ValidationError("알림 구독 주소가 올바르지 않습니다.")
    if any(ord(ch) <= 0x20 or ord(ch) >= 0x7F for ch in value) or "\\" in value:
        raise ValidationError("알림 구독 주소가 올바르지 않습니다.")
    try:
        parts = urlsplit(value)
        port = parts.port
    except ValueError:
        raise ValidationError("알림 구독 주소가 올바르지 않습니다.")
    host = (parts.hostname or "").lower()
    if (parts.scheme != "https" or "@" in parts.netloc or parts.username is not None
            or parts.password is not None or port not in (None, 443) or parts.fragment
            or not _push_host_allowed(host)):
        raise ValidationError("지원하지 않는 알림 구독 주소입니다.")
    return value


def _push_key(value, label, size):
    if isinstance(value, str) and len(value) <= 200 and _B64URL.fullmatch(value):
        raw = value.rstrip("=")
        try:
            decoded = base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4))
        except (binascii.Error, ValueError):
            decoded = b""
        if len(decoded) == size and (size != 65 or decoded[0] == 4):
            return raw
    raise ValidationError("알림 구독 키(%s)가 올바르지 않습니다." % label)


# ---------- 알람 시각 ----------

def _due_datetime(item):
    return datetime.fromisoformat("%sT%s" % (item["due_date"], item["due_time"] or DEFAULT_DUE_TIME))


def effective_alarm_at(item):
    """alarm_at이 비어 있으면 마감 30분 전을 쓴다."""
    if item["alarm_at"]:
        return item["alarm_at"]
    return (_due_datetime(item) - DEFAULT_ALARM_LEAD).isoformat(timespec="minutes")


# ---------- 저장소 어댑터 (SQLite / PostgreSQL) ----------

def _stamp():
    return proverbs.now_kst().isoformat(timespec="microseconds")


def _translate_sql_to_pg(sql):
    """SQLite 스타일 ? 플레이스홀더를 PostgreSQL %s로 변환한다."""
    out = []
    in_quote = False
    i = 0
    length = len(sql)
    while i < length:
        ch = sql[i]
        if ch == "'":
            out.append(ch)
            if in_quote and i + 1 < length and sql[i + 1] == "'":
                out.append("'")
                i += 2
                continue
            in_quote = not in_quote
        elif ch == "%" and not in_quote:
            out.append("%%")
        elif ch == "?" and not in_quote:
            out.append("%s")
        else:
            out.append(ch)
        i += 1
    return "".join(out)


def _load_pg_driver():
    """psycopg2(기본) 또는 psycopg3를 불러온다."""
    try:
        import psycopg2
        import psycopg2.extras
        return "psycopg2", psycopg2, psycopg2.extras.RealDictCursor
    except ImportError:
        pass
    try:
        import psycopg
        from psycopg.rows import dict_row
        return "psycopg", psycopg, dict_row
    except ImportError:
        raise RuntimeError(
            "PostgreSQL 연결(DATABASE_URL)을 사용하려면 psycopg2-binary 패키지가 필요합니다."
        )


class _PgCursorWrapper:
    def __init__(self, cursor):
        self._cursor = cursor

    @property
    def rowcount(self):
        return self._cursor.rowcount

    def fetchone(self):
        return self._cursor.fetchone()

    def fetchall(self):
        return self._cursor.fetchall()

    def __iter__(self):
        return iter(self._cursor.fetchall())


class _PgConnWrapper:
    is_postgres = True

    def __init__(self, raw, driver_name, cursor_factory):
        self._raw = raw
        self._driver_name = driver_name
        self._cursor_factory = cursor_factory

    def _cursor(self):
        if self._driver_name == "psycopg2":
            return self._raw.cursor(cursor_factory=self._cursor_factory)
        return self._raw.cursor(row_factory=self._cursor_factory)

    def execute(self, sql, params=()):
        cur = self._cursor()
        cur.execute(_translate_sql_to_pg(sql), tuple(params) if params else None)
        return _PgCursorWrapper(cur)

    def insert_returning_id(self, sql, params=()):
        cur = self._cursor()
        cur.execute(_translate_sql_to_pg(sql) + " RETURNING id", tuple(params) if params else None)
        row = cur.fetchone()
        return row["id"]

    def commit(self):
        self._raw.commit()

    def rollback(self):
        self._raw.rollback()

    def close(self):
        self._raw.close()


class _SqliteConnWrapper:
    is_postgres = False

    def __init__(self, raw):
        self._raw = raw

    def execute(self, sql, params=()):
        return self._raw.execute(sql, params)

    def insert_returning_id(self, sql, params=()):
        return self._raw.execute(sql, params).lastrowid

    def executescript(self, script):
        return self._raw.executescript(script)

    def close(self):
        self._raw.close()


ITEM_SELECT = """
SELECT i.*, m.name AS assignee_name,
       (SELECT COUNT(*) FROM item_comments c WHERE c.item_id = i.id) AS comment_count
FROM schedule_items i LEFT JOIN members m ON m.id = i.assignee_id
"""
# 목록 조회는 댓글 수를 한 번에 집계한다(행마다 상관 서브쿼리를 돌리지 않는다).
ITEM_LIST_SELECT = """
SELECT i.*, m.name AS assignee_name, COALESCE(cc.comment_count, 0) AS comment_count
FROM schedule_items i LEFT JOIN members m ON m.id = i.assignee_id
LEFT JOIN (SELECT item_id, COUNT(*) AS comment_count FROM item_comments GROUP BY item_id) cc
       ON cc.item_id = i.id
"""
CHECKIN_SELECT = """
SELECT c.*, m.name AS member_name, m.avatar_color
FROM devotional_checkins c JOIN members m ON m.id = c.member_id
"""


def _item_dict(row):
    item = dict(row)
    item["alarm_enabled"] = bool(item["alarm_enabled"])
    item["alarm_fired"] = bool(item["alarm_fired"])
    item["checklist"] = json.loads(item.pop("checklist_json"))
    item["effective_alarm_at"] = effective_alarm_at(item)
    return item


def _settings_dict(row):
    settings = dict(row)
    settings.pop("id")
    for key in ("alarm_enabled", "sound_enabled", "auto_loop"):
        settings[key] = bool(settings[key])
    return settings


def _detect_postgres_url(path=None):
    if path is not None:
        raw = str(path)
        if raw.startswith(("postgres://", "postgresql://")):
            return raw
        return None
    for key in ("DATABASE_URL", "POSTGRES_URL", "NEON_DATABASE_URL"):
        value = (os.environ.get(key) or "").strip()
        if value.startswith(("postgres://", "postgresql://")):
            return value
    return None


def _normalize_pg_url(url):
    if url.startswith("postgres://"):
        return "postgresql://" + url[len("postgres://"):]
    return url


# ---------- PostgreSQL 미니 커넥션 풀 ----------

PG_POOL_SIZE = 2
PG_IDLE_SECONDS = 240.0
PG_CONNECT_OPTIONS = {
    "connect_timeout": 5,
    "keepalives": 1,
    "keepalives_idle": 30,
    "keepalives_interval": 10,
    "keepalives_count": 3,
}
PG_ACQUIRE_TIMEOUT = 30.0


def _is_closed(raw):
    # psycopg2: closed는 int(0=열림), psycopg3: bool
    try:
        return bool(raw.closed)
    except Exception:
        return True


def _safe_close(raw):
    try:
        raw.close()
    except Exception:
        pass


def _set_autocommit(raw, on):
    if bool(raw.autocommit) != on:
        raw.autocommit = on


class _PgPool:
    """드라이버와 무관한 작은 LIFO 풀. 최대 연결 수는 세마포어로 제한한다."""

    def __init__(self, connect, max_size=PG_POOL_SIZE, idle_seconds=PG_IDLE_SECONDS, clock=time.monotonic):
        self._connect = connect
        self._slots = threading.BoundedSemaphore(max_size)
        self._lock = threading.Lock()
        self._idle = []  # [(raw, 마지막 사용 시각)] — 끝이 가장 최근
        self._idle_seconds = idle_seconds
        self._clock = clock

    def acquire(self, fresh=False, timeout=PG_ACQUIRE_TIMEOUT):
        if not self._slots.acquire(timeout=timeout):
            raise RuntimeError("DB 연결을 기다리다 시간이 초과됐습니다.")
        try:
            raw = None if fresh else self._pop_idle()
            return raw if raw is not None else self._connect()
        except BaseException:
            self._slots.release()
            raise

    def _pop_idle(self):
        now = self._clock()
        stale, found = [], None
        with self._lock:
            while self._idle:
                raw, used = self._idle.pop()
                if now - used > self._idle_seconds or _is_closed(raw):
                    stale.append(raw)
                    continue
                found = raw
                break
        for raw in stale:
            _safe_close(raw)
        return found

    def release(self, raw, broken=False):
        try:
            if broken or _is_closed(raw):
                _safe_close(raw)
            else:
                with self._lock:
                    self._idle.append((raw, self._clock()))
        finally:
            self._slots.release()

    @property
    def idle_count(self):
        with self._lock:
            return len(self._idle)

    def close(self):
        with self._lock:
            idle, self._idle = self._idle, []
        for raw, _ in idle:
            _safe_close(raw)


class _Session:
    """요청 하나 동안 같은 스레드의 읽기가 공유하는 연결."""

    def __init__(self):
        self.raw = None      # PostgreSQL 원시 연결(지연 체크아웃)
        self.sqlite = None   # SQLite 래퍼
        self.closer = None


class Database:
    def __init__(self, path=None, seed=True):
        pg_url = _detect_postgres_url(path)
        self._write_lock = threading.Lock()
        self._tls = threading.local()
        self._seed = seed
        self.ephemeral = False
        if pg_url:
            # 콜드스타트에서는 DB I/O를 하지 않는다. 첫 체크아웃 때 한 번만 확인한다.
            self.backend = "postgres"
            self._pg_url = _normalize_pg_url(pg_url)
            self._driver_name, self._pg_module, self._cursor_factory = _load_pg_driver()
            self._pg_errors = tuple(
                e for e in (getattr(self._pg_module, "OperationalError", None),
                            getattr(self._pg_module, "InterfaceError", None)) if e)
            self._pg_ready = False
            self._ready_lock = threading.Lock()
            self._pool = _PgPool(self._pg_connect)
            self.path = "postgresql (Neon)"
        else:
            self.backend = "sqlite"
            self._pg_url = None
            on_vercel = bool(os.environ.get("VERCEL"))
            env_path = os.environ.get("SELAHPLAN_DB_PATH")
            default_path = VERCEL_TMP_DB if on_vercel else DEFAULT_DB_PATH
            self.path = Path(path or env_path or default_path)
            if on_vercel and not path and not env_path:
                # 명시 경로가 없는 Vercel SQLite는 인스턴스마다 사라지는 /tmp에 저장된다.
                self.ephemeral = True
                print("[SelahPlan] 경고: " + EPHEMERAL_WARNING, file=sys.stderr, flush=True)
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self._connect() as conn:
                conn.execute("PRAGMA journal_mode=WAL")
                conn.executescript(SQLITE_SCHEMA)
            with self._write() as conn:
                columns = conn.execute("PRAGMA table_info(schedule_items)")
                if not any(column["name"] == "start_date" for column in columns):
                    conn.execute("ALTER TABLE schedule_items ADD COLUMN start_date TEXT")
                columns = conn.execute("PRAGMA table_info(item_comments)")
                if not any(column["name"] == "sticker" for column in columns):
                    conn.execute("ALTER TABLE item_comments ADD COLUMN sticker TEXT")
                self._init_data(conn, seed)

    # ----- 연결 -----

    def _pg_connect(self):
        return self._pg_module.connect(self._pg_url, **PG_CONNECT_OPTIONS)

    def _wrap(self, raw):
        return _PgConnWrapper(raw, self._driver_name, self._cursor_factory)

    def _pg_checkout(self, fresh=False):
        raw = self._pool.acquire(fresh=fresh)
        try:
            self._ensure_pg_ready(raw)
        except BaseException:
            self._pool.release(raw, broken=True)
            raise
        return raw

    def _ensure_pg_ready(self, raw):
        """프로세스당 1회: push_subscriptions·day_stickers 테이블, 일정 시작일·댓글 스티커 컬럼 중 하나라도 없으면
        스키마·초기 데이터를 만든다.

        모든 문장이 IF NOT EXISTS / ON CONFLICT DO NOTHING이라 구버전 DB에 다시 돌려도 데이터와 rev는 그대로다.
        """
        if self._pg_ready:
            return
        with self._ready_lock:
            if self._pg_ready:
                return
            conn = self._wrap(raw)
            _set_autocommit(raw, True)
            row = conn.execute(
                "SELECT to_regclass('public.push_subscriptions') AS reg, "
                "to_regclass('public.day_stickers') AS day_stickers, "
                "(SELECT column_name FROM information_schema.columns WHERE table_schema = 'public' "
                "AND table_name = 'schedule_items' AND column_name = 'start_date') AS start_date, "
                "(SELECT column_name FROM information_schema.columns WHERE table_schema = 'public' "
                "AND table_name = 'item_comments' AND column_name = 'sticker') AS sticker"
            ).fetchone()
            if any(row.get(key) is None for key in ("reg", "day_stickers", "start_date", "sticker")):
                _set_autocommit(raw, False)
                try:
                    conn.execute("SELECT pg_advisory_xact_lock(7070707)")
                    for stmt in PG_SCHEMA_STATEMENTS:
                        conn.execute(stmt)
                    self._init_data(conn, self._seed)
                    raw.commit()
                except BaseException:
                    try:
                        raw.rollback()
                    except Exception:
                        pass
                    raise
            self._pg_ready = True

    def ensure_ready(self):
        """수동 초기화(scripts/init_db.py)용. SQLite는 생성 시 이미 초기화된다."""
        if self.backend == "postgres":
            self._pool.release(self._pg_checkout())
        return self.get_rev()

    def close(self):
        if self.backend == "postgres":
            self._pool.close()

    @contextmanager
    def _connect(self):
        """SQLite 연결 하나를 연다."""
        raw = sqlite3.connect(str(self.path), timeout=10, isolation_level=None)
        try:
            raw.row_factory = sqlite3.Row
            raw.execute("PRAGMA foreign_keys=ON")
            yield _SqliteConnWrapper(raw)
        finally:
            raw.close()

    @contextmanager
    def _write(self):
        """SQLite 쓰기 트랜잭션."""
        with self._write_lock, self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                yield conn
            except BaseException:
                conn.execute("ROLLBACK")
                raise
            conn.execute("COMMIT")

    @contextmanager
    def session(self):
        """같은 요청 안의 여러 읽기가 연결 하나를 재사용한다(중첩 가능)."""
        if getattr(self._tls, "session", None) is not None:
            yield self
            return
        holder = _Session()
        if self.backend == "sqlite":
            holder.closer = self._connect()
            holder.sqlite = holder.closer.__enter__()
        self._tls.session = holder
        try:
            yield self
        finally:
            self._tls.session = None
            if holder.closer is not None:
                holder.closer.__exit__(None, None, None)
            if holder.raw is not None:
                self._pool.release(holder.raw)

    # ----- 실행 -----

    def last_write_rev(self):
        return getattr(self._tls, "last_rev", None)

    def clear_last_write_rev(self):
        self._tls.last_rev = None

    @staticmethod
    def _bump_rev(conn):
        if conn.is_postgres:
            row = conn.execute("UPDATE sync_state SET rev = rev + 1 WHERE id = 1 RETURNING rev").fetchone()
        else:
            conn.execute("UPDATE sync_state SET rev = rev + 1 WHERE id = 1")
            row = conn.execute("SELECT rev FROM sync_state WHERE id = 1").fetchone()
        if row is None:
            conn.execute("INSERT INTO sync_state (id, rev) VALUES (1, 1)")
            return 1
        return row["rev"]

    def _read(self, fn):
        if self.backend == "sqlite":
            session = getattr(self._tls, "session", None)
            if session is not None:
                return fn(session.sqlite)
            with self._connect() as conn:
                return fn(conn)
        return self._pg_run(fn, write=False)

    def _transact(self, fn, bump=True):
        """쓰기 트랜잭션. 커밋 직전에 전역 rev를 1 올린다(실패·롤백 시에는 올리지 않는다)."""
        if self.backend == "sqlite":
            with self._write() as conn:
                result = fn(conn)
                rev = self._bump_rev(conn) if bump else None
            if rev is not None:
                self._tls.last_rev = rev
            return result
        return self._pg_run(fn, write=True, bump=bump)

    def _pg_run(self, fn, write, bump=True):
        session = getattr(self._tls, "session", None)
        for attempt in (0, 1):
            if session is not None:
                if session.raw is None:
                    session.raw = self._pg_checkout(fresh=attempt > 0)
                raw = session.raw
            else:
                raw = self._pg_checkout(fresh=attempt > 0)
            broken = committing = False
            try:
                _set_autocommit(raw, not write)
                conn = self._wrap(raw)
                if not write:
                    return fn(conn)
                try:
                    result = fn(conn)
                    rev = self._bump_rev(conn) if bump else None
                except BaseException:
                    try:
                        raw.rollback()
                    except Exception:
                        broken = True
                    raise
                committing = True
                raw.commit()
                if rev is not None:
                    self._tls.last_rev = rev
                return result
            except self._pg_errors:
                # 죽은 연결: 버린다. 커밋 전이면 새 연결로 한 번만 다시 시도한다.
                broken = True
                if committing or attempt:
                    raise
            finally:
                if session is not None:
                    if broken:
                        self._pool.release(raw, broken=True)
                        session.raw = None
                    elif write:
                        try:
                            _set_autocommit(raw, True)
                        except Exception:
                            pass
                else:
                    self._pool.release(raw, broken=broken)
        raise AssertionError("unreachable")

    # ----- 초기 데이터 -----

    def _init_data(self, conn, seed):
        now = _stamp()
        conn.execute(
            "INSERT INTO devotional_settings (id, updated_at) VALUES (1, ?)"
            " ON CONFLICT (id) DO NOTHING",
            (now,),
        )
        conn.execute("INSERT INTO sync_state (id, rev) VALUES (1, 0) ON CONFLICT (id) DO NOTHING")
        # 팀원은 삭제할 수 없으므로 팀원이 없으면 처음 만든 DB다.
        if not seed or conn.execute("SELECT 1 FROM members LIMIT 1").fetchone():
            return
        member_ids = []
        for name, role, color in SEED_MEMBERS:
            member_ids.append(conn.insert_returning_id(
                "INSERT INTO members (name, role, avatar_color, created_at) VALUES (?, ?, ?, ?)",
                (name, role, color, now),
            ))
        first_item_id = None
        for title, category, project, status, member_idx, day, due_time, priority, memo, checks in SEED_ITEMS:
            item = {"due_date": "2026-12-%02d" % day, "due_time": due_time, "alarm_at": None}
            # 첫 실행 때 이미 지난 샘플 알람이 한꺼번에 울리지 않게 한다.
            fired = effective_alarm_at(item) <= now[:16]
            item_id = conn.insert_returning_id(
                "INSERT INTO schedule_items (title, category, project, assignee_id, status, priority,"
                " due_date, due_time, alarm_fired, description, checklist_json, created_by,"
                " created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (title, category, project, member_ids[member_idx - 1], status, priority,
                 item["due_date"], due_time, int(fired), memo,
                 json.dumps([{"text": t, "done": d} for t, d in checks], ensure_ascii=False),
                 member_ids[0], now, now),
            )
            if first_item_id is None:
                first_item_id = item_id
        if first_item_id is not None and len(member_ids) >= 2:
            conn.execute(
                "INSERT INTO item_comments (item_id, member_id, body, created_at) VALUES (?, ?, ?, ?)",
                (first_item_id, member_ids[1], "최종 자막 원고를 확인했어요. 이 버전으로 진행해 주세요.", now),
            )

    # 동기화 리비전

    def get_rev(self):
        def run(conn):
            row = conn.execute("SELECT rev FROM sync_state WHERE id = 1").fetchone()
            return row["rev"] if row else 0
        return self._read(run)

    # 팀원

    def list_members(self):
        return self._read(lambda conn: [dict(r) for r in conn.execute("SELECT * FROM members ORDER BY id")])

    def create_member(self, data):
        name = _text(data.get("name"), "이름", 20)
        role = _text(data.get("role") or "팀원", "역할", 30)
        color = data.get("avatar_color") or "#4F46E5"
        if not isinstance(color, str) or not re.fullmatch(r"#[0-9A-Fa-f]{6}", color):
            raise ValidationError("아바타 색상은 #RRGGBB 형식이어야 합니다.")

        def run(conn):
            if conn.execute("SELECT 1 FROM members WHERE name = ?", (name,)).fetchone():
                raise ConflictError("같은 이름의 팀원이 이미 있습니다.")
            new_id = conn.insert_returning_id(
                "INSERT INTO members (name, role, avatar_color, created_at) VALUES (?, ?, ?, ?)",
                (name, role, color, _stamp()),
            )
            return dict(conn.execute("SELECT * FROM members WHERE id = ?", (new_id,)).fetchone())
        return self._transact(run)

    # 일정

    def _get_item(self, conn, item_id, for_update=False):
        sql = ITEM_SELECT + " WHERE i.id = ?"
        if for_update and self.backend == "postgres":
            sql += " FOR UPDATE OF i"
        row = conn.execute(sql, (item_id,)).fetchone()
        if not row:
            raise NotFoundError("일정을 찾을 수 없습니다.")
        return _item_dict(row)

    def get_item(self, item_id):
        return self._read(lambda conn: self._get_item(conn, item_id))

    def list_items(self, category=None, status=None, project=None, assignee_id=None, q=None):
        where, params = [], []
        if category:
            where.append("i.category = ?")
            params.append(_choice(category, "카테고리", CATEGORIES))
        if status:
            where.append("i.status = ?")
            params.append(_choice(status, "상태", STATUSES))
        if project:
            where.append("i.project = ?")
            params.append(project)
        if assignee_id:
            if not re.fullmatch(r"[0-9]{1,15}", assignee_id):
                raise ValidationError("담당 팀원 값이 올바르지 않습니다.")
            where.append("i.assignee_id = ?")
            params.append(int(assignee_id))
        if q and q.strip():
            pattern = "%" + re.sub(r"([\\%_])", r"\\\1", q.strip()) + "%"
            columns = ("i.title", "i.project", "i.description", "m.name")
            where.append("(" + " OR ".join(c + " LIKE ? ESCAPE '\\'" for c in columns) + ")")
            params.extend([pattern] * len(columns))
        sql = ITEM_LIST_SELECT + (" WHERE " + " AND ".join(where) if where else "")
        return self._read(lambda conn: [
            _item_dict(r) for r in conn.execute(sql + " ORDER BY i.due_date, i.due_time, i.id", params)])

    def create_item(self, data):
        for key, label in (("title", "제목"), ("category", "카테고리"), ("due_date", "마감일")):
            if not data.get(key):
                raise ValidationError("%s을(를) 입력해 주세요." % label)

        def run(conn):
            fields = _item_fields(conn, data)
            _normalize_item_range(fields, fields)
            fields["created_by"] = _member_id(conn, data.get("created_by"), "작성자")
            fields["created_at"] = fields["updated_at"] = _stamp()
            # 컬럼 이름은 위 검증기에서 정한 고정 키만 쓴다.
            new_id = conn.insert_returning_id(
                "INSERT INTO schedule_items (%s) VALUES (%s)" % (
                    ", ".join(fields), ", ".join("?" * len(fields))),
                list(fields.values()),
            )
            return self._get_item(conn, new_id)
        return self._transact(run)

    def update_item(self, item_id, data):
        def run(conn):
            before = self._get_item(conn, item_id, for_update=True)
            fields = _item_fields(conn, data)
            if not fields:
                raise ValidationError("변경할 내용이 없습니다.")
            _normalize_item_range(fields, {**before, **fields})
            after = {**before, **fields}
            if before["alarm_at"] and "alarm_at" not in fields:
                # 마감을 옮기면 직접 지정한 알람도 같은 간격을 유지한다.
                shift = _due_datetime(after) - _due_datetime(before)
                if shift:
                    moved = datetime.fromisoformat(before["alarm_at"]) + shift
                    fields["alarm_at"] = after["alarm_at"] = moved.isoformat(timespec="minutes")
            if (effective_alarm_at(after) != before["effective_alarm_at"]
                    or (after["alarm_enabled"] and not before["alarm_enabled"])):
                fields["alarm_fired"] = 0
            fields["updated_at"] = _stamp()
            conn.execute(
                "UPDATE schedule_items SET %s WHERE id = ?" % ", ".join(k + " = ?" for k in fields),
                list(fields.values()) + [item_id],
            )
            return self._get_item(conn, item_id)
        return self._transact(run)

    def delete_item(self, item_id):
        def run(conn):
            if not conn.execute("DELETE FROM schedule_items WHERE id = ?", (item_id,)).rowcount:
                raise NotFoundError("일정을 찾을 수 없습니다.")
        return self._transact(run)

    # 댓글

    _COMMENT_SELECT = """SELECT c.*, m.name AS member_name, m.avatar_color
        FROM item_comments c LEFT JOIN members m ON m.id = c.member_id"""

    def list_comments(self, item_id):
        def run(conn):
            if not conn.execute("SELECT 1 FROM schedule_items WHERE id = ?", (item_id,)).fetchone():
                raise NotFoundError("일정을 찾을 수 없습니다.")
            return [dict(r) for r in conn.execute(
                self._COMMENT_SELECT + " WHERE c.item_id = ? ORDER BY c.id", (item_id,))]
        return self._read(run)

    def create_comment(self, item_id, data):
        """본문(최대 500자)과 스티커는 각각 선택이지만 둘 다 비면 안 된다.
        스티커만 보내면 본문에 대체 문구('(스티커) 고양이·눈치')를 채워 구버전 화면·푸시에서도 읽히게 한다."""
        sticker = _sticker(data.get("sticker"))
        raw = data.get("body")
        body = _text("" if raw is None else raw, "댓글", 500, required=False)
        if not body:
            if sticker is None:
                raise ValidationError("댓글을(를) 입력해 주세요.")
            body = stickers.fallback_text(sticker)

        def run(conn):
            if not conn.execute("SELECT 1 FROM schedule_items WHERE id = ?", (item_id,)).fetchone():
                raise NotFoundError("일정을 찾을 수 없습니다.")
            member_id = _member_id(conn, data.get("member_id"), "작성자", required=True)
            new_id = conn.insert_returning_id(
                "INSERT INTO item_comments (item_id, member_id, body, sticker, created_at) VALUES (?, ?, ?, ?, ?)",
                (item_id, member_id, body, sticker, _stamp()),
            )
            return dict(conn.execute(
                self._COMMENT_SELECT + " WHERE c.id = ?", (new_id,)).fetchone())
        return self._transact(run)

    # 날짜 스티커 (달력 날짜마다 하나, 팀 공용)

    _DAY_STICKER_SELECT = "SELECT target_date, sticker, member_id, updated_at FROM day_stickers"

    def list_day_stickers(self):
        return self._read(lambda conn: [dict(r) for r in conn.execute(
            self._DAY_STICKER_SELECT + " ORDER BY target_date")])

    def set_day_sticker(self, target_date, data):
        target = _date(target_date, "날짜")
        if not isinstance(data, dict):
            raise ValidationError("스티커 정보가 올바르지 않습니다.")
        sticker = _sticker(data.get("sticker"), required=True)

        def run(conn):
            member_id = _member_id(conn, data.get("member_id"), "팀원")
            conn.execute(
                "INSERT INTO day_stickers (target_date, sticker, member_id, updated_at) VALUES (?, ?, ?, ?)"
                " ON CONFLICT (target_date) DO UPDATE SET sticker = excluded.sticker,"
                " member_id = excluded.member_id, updated_at = excluded.updated_at",
                (target, sticker, member_id, _stamp()))
            return dict(conn.execute(self._DAY_STICKER_SELECT + " WHERE target_date = ?", (target,)).fetchone())
        return self._transact(run)

    def delete_day_sticker(self, target_date):
        """(날짜, 삭제 여부). 없던 스티커는 rev를 올리지 않는다(동시에 지워진 경우도 롤백)."""
        target = _date(target_date, "날짜")
        exists = self._read(lambda conn: conn.execute(
            "SELECT 1 FROM day_stickers WHERE target_date = ?", (target,)).fetchone())
        if not exists:
            return target, False

        def run(conn):
            if not conn.execute("DELETE FROM day_stickers WHERE target_date = ?", (target,)).rowcount:
                raise _NoChange()
        try:
            self._transact(run)
        except _NoChange:
            return target, False
        return target, True

    # 일정 알람

    def due_alarms(self, now=None):
        moment = now or proverbs.now_kst()
        current = moment.strftime("%Y-%m-%dT%H:%M")
        tomorrow = (moment.date() + timedelta(days=1)).isoformat()
        # SQL로 내일까지의 후보만 추린 뒤 아래에서 정확한 알람 시각으로 거른다.
        # 직접 지정한 alarm_at은 마감일과 무관하게 alarm_at 자체로 비교해 누락되지 않게 한다.
        sql = (ITEM_SELECT + " WHERE i.alarm_enabled = 1 AND i.alarm_fired = 0 AND i.status <> 'done'"
               " AND ((i.alarm_at IS NOT NULL AND i.alarm_at <= ?)"
               " OR (i.alarm_at IS NULL AND i.due_date <= ?))")
        items = self._read(lambda conn: [
            _item_dict(r) for r in conn.execute(sql, (tomorrow + "T23:59", tomorrow))])
        return sorted((i for i in items if i["effective_alarm_at"] <= current),
                      key=lambda i: i["effective_alarm_at"])

    def ack_alarm(self, item_id):
        def run(conn):
            self._get_item(conn, item_id)
            conn.execute("UPDATE schedule_items SET alarm_fired = 1, updated_at = ? WHERE id = ?",
                         (_stamp(), item_id))
            return self._get_item(conn, item_id)
        return self._transact(run)

    # 잠언 설정 · 체크인

    def get_settings(self):
        return self._read(lambda conn: _settings_dict(
            conn.execute("SELECT * FROM devotional_settings WHERE id = 1").fetchone()))

    def update_settings(self, data):
        validators = {
            "start_date": lambda v: _date(v, "시작일"),
            "alarm_time": lambda v: _time(v, "알람 시각"),
            "alarm_enabled": lambda v: _bool(v, "알람 사용 여부"),
            "sound_enabled": lambda v: _bool(v, "소리 사용 여부"),
            "auto_loop": lambda v: _bool(v, "자동 순환 여부"),
        }
        fields = {key: check(data[key]) for key, check in validators.items() if key in data}
        if not fields:
            raise ValidationError("변경할 설정이 없습니다.")
        fields["updated_at"] = _stamp()

        def run(conn):
            conn.execute(
                "UPDATE devotional_settings SET %s WHERE id = 1" % ", ".join(k + " = ?" for k in fields),
                list(fields.values()))
            return _settings_dict(conn.execute("SELECT * FROM devotional_settings WHERE id = 1").fetchone())
        return self._transact(run)

    def list_checkins(self, first, last=None):
        return self._read(lambda conn: [dict(r) for r in conn.execute(
            CHECKIN_SELECT + " WHERE c.target_date BETWEEN ? AND ? ORDER BY c.target_date, c.id",
            (first, last or first))])

    def create_checkin(self, data):
        today = proverbs.now_kst().date()
        target = proverbs.parse_date(
            _date(data.get("target_date") or data.get("date") or today.isoformat(), "확인 날짜"))
        if target > today:
            raise ValidationError("아직 오지 않은 날의 말씀은 미리 확인할 수 없습니다.")
        note = _text(data.get("note") or "", "묵상 메모", 300, required=False)
        day_number = proverbs.resolve(target, self.get_settings())["day_number"]

        def run(conn):
            member_id = _member_id(conn, data.get("member_id"), "팀원", required=True)
            # 다시 확인해도 최초 확인 시각을 지키고, 메모는 새로 쓴 경우에만 바꾼다.
            conn.execute(
                "INSERT INTO devotional_checkins (target_date, day_number, member_id, note, checked_at)"
                " VALUES (?, ?, ?, ?, ?) ON CONFLICT(target_date, member_id) DO UPDATE SET"
                " note = CASE WHEN excluded.note != '' THEN excluded.note ELSE devotional_checkins.note END",
                (target.isoformat(), day_number, member_id, note, _stamp()))
            return dict(conn.execute(
                CHECKIN_SELECT + " WHERE c.target_date = ? AND c.member_id = ?",
                (target.isoformat(), member_id)).fetchone())
        return self._transact(run)

    # 휴대폰 알림(Web Push) — 화면 데이터가 아니므로 rev를 올리지 않는다(bump=False).

    _PUSH_COLUMNS = "id, endpoint, p256dh, auth, member_id, user_agent, created_at, updated_at"

    def upsert_push_subscription(self, data):
        if not isinstance(data, dict):
            raise ValidationError("알림 구독 정보가 올바르지 않습니다.")
        endpoint = push_endpoint(data.get("endpoint"))
        keys = data.get("keys") if isinstance(data.get("keys"), dict) else {}
        p256dh = _push_key(keys.get("p256dh", data.get("p256dh")), "p256dh", 65)
        auth = _push_key(keys.get("auth", data.get("auth")), "auth", 16)
        agent = data.get("user_agent") if isinstance(data.get("user_agent"), str) else ""
        agent = "".join(ch for ch in agent if ch.isprintable())[:300]

        def run(conn):
            member_id = _member_id(conn, data.get("member_id"), "팀원")
            if conn.is_postgres:
                # 상한 확인과 추가를 직렬화한다(SQLite는 BEGIN IMMEDIATE가 이미 직렬화한다).
                conn.execute("SELECT pg_advisory_xact_lock(7070708)")
            now = _stamp()
            exists = conn.execute("SELECT 1 FROM push_subscriptions WHERE endpoint = ?", (endpoint,)).fetchone()
            if not exists:
                count = conn.execute("SELECT COUNT(*) AS n FROM push_subscriptions").fetchone()["n"]
                extra = count - PUSH_MAX_SUBSCRIPTIONS + 1
                if extra > 0:
                    # 가장 오래 갱신되지 않은 구독부터 정리해 상한을 넘지 않게 한다.
                    stale = [r["id"] for r in conn.execute(
                        "SELECT id FROM push_subscriptions ORDER BY updated_at, id LIMIT ?", (extra,))]
                    for stale_id in stale:
                        conn.execute("DELETE FROM push_subscriptions WHERE id = ?", (stale_id,))
            # member_id를 보내지 않은 재등록(서비스 워커의 pushsubscriptionchange)은 기존 팀원 연결을 지킨다.
            member_sql = ("excluded.member_id" if "member_id" in data
                          else "COALESCE(excluded.member_id, push_subscriptions.member_id)")
            conn.execute(
                "INSERT INTO push_subscriptions (endpoint, p256dh, auth, member_id, user_agent, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT (endpoint) DO UPDATE SET"
                " p256dh = excluded.p256dh, auth = excluded.auth, member_id = " + member_sql + ","
                " user_agent = excluded.user_agent, updated_at = excluded.updated_at",
                (endpoint, p256dh, auth, member_id, agent, now, now))
            return dict(conn.execute(
                "SELECT %s FROM push_subscriptions WHERE endpoint = ?" % self._PUSH_COLUMNS, (endpoint,)).fetchone())
        return self._transact(run, bump=False)

    def delete_push_subscriptions(self, endpoints):
        endpoints = [e for e in (endpoints or []) if isinstance(e, str) and e]
        if not endpoints:
            return 0

        def run(conn):
            return sum(conn.execute("DELETE FROM push_subscriptions WHERE endpoint = ?", (e,)).rowcount or 0
                       for e in endpoints)
        return self._transact(run, bump=False)

    def list_push_subscriptions(self, member_ids=None, exclude_member_id=None):
        where, params = [], []
        if member_ids is not None:
            ids = [int(i) for i in member_ids if isinstance(i, int) and not isinstance(i, bool)]
            if not ids:
                return []
            where.append("member_id IN (%s)" % ", ".join("?" * len(ids)))
            params.extend(ids)
        if exclude_member_id is not None:
            where.append("(member_id IS NULL OR member_id <> ?)")
            params.append(exclude_member_id)
        sql = "SELECT %s FROM push_subscriptions" % self._PUSH_COLUMNS
        if where:
            sql += " WHERE " + " AND ".join(where)
        return self._read(lambda conn: [dict(r) for r in conn.execute(sql + " ORDER BY id", params)])

    def get_push_subscription(self, endpoint):
        if not isinstance(endpoint, str) or not endpoint:
            return None
        row = self._read(lambda conn: conn.execute(
            "SELECT %s FROM push_subscriptions WHERE endpoint = ?" % self._PUSH_COLUMNS, (endpoint,)).fetchone())
        return dict(row) if row else None

    def claim_push(self, key):
        """발송 권한을 원자적으로 선점한다. 처음 선점한 요청만 True(여러 크론·인스턴스 중복 발송 방지)."""
        def run(conn):
            return conn.execute("INSERT INTO push_log (key, sent_at) VALUES (?, ?) ON CONFLICT (key) DO NOTHING",
                                (key, _stamp())).rowcount == 1
        return self._transact(run, bump=False)

    def claim_push_cooldown(self, key, seconds):
        """마지막 선점 뒤 seconds초가 지났을 때만 True. 갱신과 비교를 한 문장으로 처리한다."""
        moment = proverbs.now_kst()
        threshold = (moment - timedelta(seconds=seconds)).isoformat(timespec="microseconds")

        def run(conn):
            return conn.execute(
                "INSERT INTO push_log (key, sent_at) VALUES (?, ?) ON CONFLICT (key) DO UPDATE"
                " SET sent_at = excluded.sent_at WHERE push_log.sent_at <= ?",
                (key, moment.isoformat(timespec="microseconds"), threshold)).rowcount == 1
        return self._transact(run, bump=False)

    def release_push(self, key):
        return self._transact(
            lambda conn: conn.execute("DELETE FROM push_log WHERE key = ?", (key,)).rowcount, bump=False)

    def prune_push_log(self, before):
        stamp = before.isoformat(timespec="microseconds") if isinstance(before, datetime) else str(before)
        return self._transact(
            lambda conn: conn.execute("DELETE FROM push_log WHERE sent_at < ?", (stamp,)).rowcount, bump=False)

    def push_due_items(self, now=None, lookback_hours=6):
        """now - lookback < 알람 시각 <= now 인 미완료 일정. 인앱 확인(alarm_fired)과 무관하게 휴대폰에는 한 번 보낸다."""
        moment = now or proverbs.now_kst()
        current = moment.strftime("%Y-%m-%dT%H:%M")
        floor = (moment - timedelta(hours=lookback_hours)).strftime("%Y-%m-%dT%H:%M")
        # 기본 알람(마감 30분 전)은 마감일이 floor 날짜 ~ 내일 사이인 일정만 후보가 된다.
        first_day = floor[:10]
        last_day = (moment.date() + timedelta(days=1)).isoformat()
        sql = (ITEM_SELECT + " WHERE i.alarm_enabled = 1 AND i.status <> 'done'"
               " AND ((i.alarm_at IS NOT NULL AND i.alarm_at > ? AND i.alarm_at <= ?)"
               " OR (i.alarm_at IS NULL AND i.due_date BETWEEN ? AND ?))")
        items = self._read(lambda conn: [
            _item_dict(r) for r in conn.execute(sql, (floor, current, first_day, last_day))])
        return sorted((i for i in items if floor < i["effective_alarm_at"] <= current),
                      key=lambda i: (i["effective_alarm_at"], i["id"]))
