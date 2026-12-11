"""SQLite(로컬) 및 PostgreSQL/Neon(클라우드) 공용 스키마, 시드 데이터, 입력 검증, CRUD."""
import json
import os
import re
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path

from app import proverbs

DEFAULT_DB_PATH = Path(__file__).resolve().parent.parent / "data" / "selahplan.db"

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
CREATE INDEX IF NOT EXISTS idx_items_due ON schedule_items(due_date, due_time);
CREATE INDEX IF NOT EXISTS idx_comments_item ON item_comments(item_id);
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
    """CREATE TABLE IF NOT EXISTS item_comments (
        id SERIAL PRIMARY KEY,
        item_id INTEGER NOT NULL REFERENCES schedule_items(id) ON DELETE CASCADE,
        member_id INTEGER REFERENCES members(id) ON DELETE SET NULL,
        body TEXT NOT NULL,
        created_at TEXT NOT NULL
    )""",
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


class Database:
    def __init__(self, path=None, seed=True):
        pg_url = _detect_postgres_url(path)
        self._write_lock = threading.Lock()
        if pg_url:
            self.backend = "postgres"
            self._pg_url = _normalize_pg_url(pg_url)
            self._driver_name, self._pg_module, self._cursor_factory = _load_pg_driver()
            self.path = "postgresql (Neon)"
            with self._write() as conn:
                conn.execute("SELECT pg_advisory_xact_lock(7070707)")
                for stmt in PG_SCHEMA_STATEMENTS:
                    conn.execute(stmt)
        else:
            self.backend = "sqlite"
            self._pg_url = None
            default_path = Path("/tmp/selahplan.db") if os.environ.get("VERCEL") else DEFAULT_DB_PATH
            self.path = Path(path or os.environ.get("SELAHPLAN_DB_PATH") or default_path)
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self._connect() as conn:
                conn.execute("PRAGMA journal_mode=WAL")
                conn.executescript(SQLITE_SCHEMA)
        self._initialize(seed)

    @contextmanager
    def _connect(self):
        if self.backend == "postgres":
            raw = self._pg_module.connect(self._pg_url, connect_timeout=10)
            conn = _PgConnWrapper(raw, self._driver_name, self._cursor_factory)
            try:
                yield conn
            finally:
                conn.close()
        else:
            raw = sqlite3.connect(str(self.path), timeout=10, isolation_level=None)
            try:
                raw.row_factory = sqlite3.Row
                raw.execute("PRAGMA foreign_keys=ON")
                yield _SqliteConnWrapper(raw)
            finally:
                raw.close()

    @contextmanager
    def _write(self):
        if self.backend == "postgres":
            with self._connect() as conn:
                try:
                    yield conn
                except BaseException:
                    conn.rollback()
                    raise
                conn.commit()
        else:
            with self._write_lock, self._connect() as conn:
                conn.execute("BEGIN IMMEDIATE")
                try:
                    yield conn
                except BaseException:
                    conn.execute("ROLLBACK")
                    raise
                conn.execute("COMMIT")

    def _initialize(self, seed):
        with self._write() as conn:
            if conn.is_postgres:
                conn.execute("SELECT pg_advisory_xact_lock(7070708)")
            now = _stamp()
            conn.execute(
                "INSERT INTO devotional_settings (id, updated_at) VALUES (1, ?)"
                " ON CONFLICT (id) DO NOTHING",
                (now,),
            )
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

    # 팀원

    def list_members(self):
        with self._connect() as conn:
            return [dict(r) for r in conn.execute("SELECT * FROM members ORDER BY id")]

    def create_member(self, data):
        name = _text(data.get("name"), "이름", 20)
        role = _text(data.get("role") or "팀원", "역할", 30)
        color = data.get("avatar_color") or "#4F46E5"
        if not isinstance(color, str) or not re.fullmatch(r"#[0-9A-Fa-f]{6}", color):
            raise ValidationError("아바타 색상은 #RRGGBB 형식이어야 합니다.")
        with self._write() as conn:
            if conn.execute("SELECT 1 FROM members WHERE name = ?", (name,)).fetchone():
                raise ConflictError("같은 이름의 팀원이 이미 있습니다.")
            new_id = conn.insert_returning_id(
                "INSERT INTO members (name, role, avatar_color, created_at) VALUES (?, ?, ?, ?)",
                (name, role, color, _stamp()),
            )
            return dict(conn.execute("SELECT * FROM members WHERE id = ?", (new_id,)).fetchone())

    # 일정

    def _get_item(self, conn, item_id):
        row = conn.execute(ITEM_SELECT + " WHERE i.id = ?", (item_id,)).fetchone()
        if not row:
            raise NotFoundError("일정을 찾을 수 없습니다.")
        return _item_dict(row)

    def get_item(self, item_id):
        with self._connect() as conn:
            return self._get_item(conn, item_id)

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
        sql = ITEM_SELECT + (" WHERE " + " AND ".join(where) if where else "")
        with self._connect() as conn:
            rows = conn.execute(sql + " ORDER BY i.due_date, i.due_time, i.id", params)
            return [_item_dict(r) for r in rows]

    def create_item(self, data):
        for key, label in (("title", "제목"), ("category", "카테고리"), ("due_date", "마감일")):
            if not data.get(key):
                raise ValidationError("%s을(를) 입력해 주세요." % label)
        with self._write() as conn:
            fields = _item_fields(conn, data)
            fields["created_by"] = _member_id(conn, data.get("created_by"), "작성자")
            fields["created_at"] = fields["updated_at"] = _stamp()
            # 컬럼 이름은 위 검증기에서 정한 고정 키만 쓴다.
            new_id = conn.insert_returning_id(
                "INSERT INTO schedule_items (%s) VALUES (%s)" % (
                    ", ".join(fields), ", ".join("?" * len(fields))),
                list(fields.values()),
            )
            return self._get_item(conn, new_id)

    def update_item(self, item_id, data):
        with self._write() as conn:
            before = self._get_item(conn, item_id)
            fields = _item_fields(conn, data)
            if not fields:
                raise ValidationError("변경할 내용이 없습니다.")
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

    def delete_item(self, item_id):
        with self._write() as conn:
            if not conn.execute("DELETE FROM schedule_items WHERE id = ?", (item_id,)).rowcount:
                raise NotFoundError("일정을 찾을 수 없습니다.")

    # 댓글

    _COMMENT_SELECT = """SELECT c.*, m.name AS member_name, m.avatar_color
        FROM item_comments c LEFT JOIN members m ON m.id = c.member_id"""

    def list_comments(self, item_id):
        with self._connect() as conn:
            self._get_item(conn, item_id)
            return [dict(r) for r in conn.execute(
                self._COMMENT_SELECT + " WHERE c.item_id = ? ORDER BY c.id", (item_id,))]

    def create_comment(self, item_id, data):
        body = _text(data.get("body"), "댓글", 500)
        with self._write() as conn:
            self._get_item(conn, item_id)
            member_id = _member_id(conn, data.get("member_id"), "작성자", required=True)
            new_id = conn.insert_returning_id(
                "INSERT INTO item_comments (item_id, member_id, body, created_at) VALUES (?, ?, ?, ?)",
                (item_id, member_id, body, _stamp()),
            )
            return dict(conn.execute(
                self._COMMENT_SELECT + " WHERE c.id = ?", (new_id,)).fetchone())

    # 일정 알람

    def due_alarms(self, now=None):
        current = (now or proverbs.now_kst()).strftime("%Y-%m-%dT%H:%M")
        with self._connect() as conn:
            rows = conn.execute(
                ITEM_SELECT + " WHERE i.alarm_enabled = 1 AND i.alarm_fired = 0 AND i.status != 'done'")
            items = [_item_dict(r) for r in rows]
        return sorted((i for i in items if i["effective_alarm_at"] <= current),
                      key=lambda i: i["effective_alarm_at"])

    def ack_alarm(self, item_id):
        with self._write() as conn:
            self._get_item(conn, item_id)
            conn.execute("UPDATE schedule_items SET alarm_fired = 1, updated_at = ? WHERE id = ?",
                         (_stamp(), item_id))
            return self._get_item(conn, item_id)

    # 잠언 설정 · 체크인

    def get_settings(self):
        with self._connect() as conn:
            return _settings_dict(conn.execute("SELECT * FROM devotional_settings WHERE id = 1").fetchone())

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
        with self._write() as conn:
            conn.execute(
                "UPDATE devotional_settings SET %s WHERE id = 1" % ", ".join(k + " = ?" for k in fields),
                list(fields.values()))
            return _settings_dict(conn.execute("SELECT * FROM devotional_settings WHERE id = 1").fetchone())

    def list_checkins(self, first, last=None):
        with self._connect() as conn:
            return [dict(r) for r in conn.execute(
                CHECKIN_SELECT + " WHERE c.target_date BETWEEN ? AND ? ORDER BY c.target_date, c.id",
                (first, last or first))]

    def create_checkin(self, data):
        today = proverbs.now_kst().date()
        target = proverbs.parse_date(
            _date(data.get("target_date") or data.get("date") or today.isoformat(), "확인 날짜"))
        if target > today:
            raise ValidationError("아직 오지 않은 날의 말씀은 미리 확인할 수 없습니다.")
        note = _text(data.get("note") or "", "묵상 메모", 300, required=False)
        day_number = proverbs.resolve(target, self.get_settings())["day_number"]
        with self._write() as conn:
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
