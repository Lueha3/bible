#!/usr/bin/env python3
"""SelahPlan 서버. 외부 패키지 없이 `python3 server.py`로 실행한다."""
import hashlib
import hmac
import json
import os
import queue
import re
import signal
import sys
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, parse_qsl, unquote, urlencode, urlsplit

from app import proverbs, push, stickers
from app.db import EPHEMERAL_WARNING, ConflictError, Database, NotFoundError, ValidationError, _date
from app.sse import Broker, format_event

STATIC_ROOT = (Path(__file__).resolve().parent / "static").resolve()
MAX_BODY = 256 * 1024
HEARTBEAT_SECONDS = 20
CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".json": "application/manifest+json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".txt": "text/plain; charset=utf-8",
    ".png": "image/png",
}
# 아이콘 PNG는 바뀔 일이 드물어 브라우저가 하루 동안 다시 묻지 않게 한다(나머지는 매번 재검증).
LONG_CACHE_SUFFIXES = {".png": "public, max-age=86400"}
# 스티커 PNG는 버전 폴더(v1)째로 바뀌므로 1년 동안 재검증하지 않는다(이 경로에만 적용).
STICKER_PATH = re.compile(r"/stickers/%s/([a-z]+-[0-9]{2})\.png" % re.escape(stickers.VERSION))
STICKER_CACHE = "public, max-age=31536000, immutable"
_NUMERIC_ARG = re.compile(r"[0-9]{1,15}")
PUSH_BUDGET = 0.8
PUSH_TEST_BUDGET = 3.0
PUSH_TEST_COOLDOWN = 10
STATIC_CDN_CACHE = "public, s-maxage=86400, stale-while-revalidate=604800"
CSP = ("default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
       "object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")
ROBOTS_TAG = "noindex, nofollow"
ACCESS_COOKIE = "jfp_access"
ACCESS_MAX_AGE = 180 * 86400
ACCESS_DENY_DELAY = 0.4


def access_code():
    """요청 시점의 팀 입장 코드. 비어 있으면 게이트를 쓰지 않는다."""
    return (os.environ.get("TEAM_ACCESS_CODE") or "").strip()


def access_token(code):
    """쿠키에는 코드 원문 대신 코드에서 파생한 HMAC만 담는다. 코드가 바뀌면 기존 쿠키는 무효가 된다."""
    return hmac.new(code.encode("utf-8"), b"jenfloxplan-access-v1", hashlib.sha256).hexdigest()


def _same(a, b):
    return hmac.compare_digest(str(a).encode("utf-8"), str(b).encode("utf-8"))


def storage_warning(db):
    """임시 저장소(Vercel /tmp SQLite)를 쓰고 있으면 'ephemeral', 아니면 None."""
    return "ephemeral" if getattr(db, "ephemeral", False) else None


class HTTPError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


class SelahPlanServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address, db, heartbeat=HEARTBEAT_SECONDS):
        self.db = db
        self.broker = Broker()
        self.heartbeat = heartbeat
        super().__init__(address, Handler)

    def server_close(self):
        self.broker.close()
        super().server_close()

    def handle_error(self, request, client_address):
        if not isinstance(sys.exc_info()[1], (ConnectionError, TimeoutError)):
            super().handle_error(request, client_address)


# ---------- API ----------

def server_time():
    return int(proverbs.now_kst().timestamp() * 1000)


def today_response(db, target=None, settings=None, checkins=None):
    """settings/checkins를 넘기면 이미 읽은 값을 재사용한다(checkins는 해당 날짜분이어야 한다)."""
    settings = settings if settings is not None else db.get_settings()
    payload = proverbs.today_payload(settings, target)
    payload["checkins"] = checkins if checkins is not None else db.list_checkins(payload["date"])
    payload["settings"] = settings
    payload["server_time"] = server_time()
    return payload


def calendar_response(db, settings=None, checkins=None):
    """checkins를 넘기면 달력 기간 밖의 체크인은 걸러 쓴다."""
    settings = settings if settings is not None else db.get_settings()
    calendar = proverbs.calendar_payload(settings)
    first, last = calendar["start_date"], calendar["end_date"]
    if checkins is None:
        checkins = db.list_checkins(first, last)
    by_date = {}
    for checkin in checkins:
        if first <= checkin["target_date"] <= last:
            by_date.setdefault(checkin["target_date"], []).append(checkin)
    return proverbs.calendar_payload(settings, by_date)


def api_bootstrap(ctx):
    db = ctx.db
    with db.session():
        # rev를 가장 먼저 읽는다: 이후 쓰기가 끼어들어도 다음 폴링에서 다시 받게 된다.
        rev = db.get_rev()
        day = proverbs.now_kst().date().isoformat()
        warning = storage_warning(db)
        if ctx.query.get("rev") == str(rev) and ctx.query.get("day") == day:
            unchanged = {"changed": False, "rev": rev, "server_time": server_time()}
            if access_code():
                unchanged["access_required"] = True
            if warning:
                unchanged["storage_warning"] = warning
            return 200, unchanged
        settings = db.get_settings()
        members = db.list_members()
        items = db.list_items()
        span = proverbs.calendar_payload(settings)
        first = min(span["start_date"], day)
        last = max(span["end_date"], day)
        checkins = db.list_checkins(first, last)
        day_stickers = db.list_day_stickers()
    today_checkins = [c for c in checkins if c["target_date"] == day]
    today = today_response(db, settings=settings, checkins=today_checkins)
    payload = {
        "members": members,
        "items": items,
        "devotional": today,
        "calendar": calendar_response(db, settings=settings, checkins=checkins),
        "settings": settings,
        "checkins": today_checkins,
        "day_stickers": day_stickers,
        "server_time": server_time(),
        "sync_mode": "poll" if os.environ.get("VERCEL") else "sse",
        "storage": db.backend,
        "rev": rev,
        "changed": True,
        "access_required": bool(access_code()),
    }
    if warning:
        payload["storage_warning"] = warning
    return 200, payload


def api_list_members(ctx):
    return 200, {"members": ctx.db.list_members()}


def api_create_member(ctx):
    member = ctx.db.create_member(ctx.body)
    ctx.publish("member_created", {"member": member})
    return 201, {"member": member}


def api_list_items(ctx):
    keys = ("category", "status", "project", "assignee_id", "q")
    return 200, {"items": ctx.db.list_items(**{k: ctx.query.get(k) for k in keys})}


def notify_phones(db, message, exclude_member_id=None):
    """다른 팀원 휴대폰에 즉시 알린다. 실패해도 API 응답에는 영향을 주지 않는다(최대 PUSH_BUDGET초)."""
    if not push.enabled():
        return None
    try:
        subs = db.list_push_subscriptions(exclude_member_id=exclude_member_id)
        return push.fanout(db, subs, message, budget=PUSH_BUDGET)
    except Exception:
        traceback.print_exc()
        return None


def api_create_item(ctx):
    item = ctx.db.create_item(ctx.body)
    ctx.publish("item_created", {"item": item})
    notify_phones(ctx.db, push.item_created_message(item), exclude_member_id=item.get("created_by"))
    return 201, {"item": item}


def api_get_item(ctx, item_id):
    return 200, {"item": ctx.db.get_item(item_id)}


def api_update_item(ctx, item_id):
    item = ctx.db.update_item(item_id, ctx.body)
    ctx.publish("item_updated", {"item": item})
    return 200, {"item": item}


def api_delete_item(ctx, item_id):
    ctx.db.delete_item(item_id)
    ctx.publish("item_deleted", {"id": item_id})
    return 200, {"deleted": True, "id": item_id}


def api_list_comments(ctx, item_id):
    return 200, {"comments": ctx.db.list_comments(item_id)}


def api_create_comment(ctx, item_id):
    comment = ctx.db.create_comment(item_id, ctx.body)
    ctx.publish("comment_created", {"item_id": item_id, "comment": comment})
    if push.enabled():
        try:
            item = ctx.db.get_item(item_id)
        except NotFoundError:
            item = None
        if item:
            notify_phones(ctx.db, push.comment_message(item, comment), exclude_member_id=comment.get("member_id"))
    return 201, {"comment": comment}


def api_list_day_stickers(ctx):
    return 200, {"day_stickers": ctx.db.list_day_stickers()}


def api_set_day_sticker(ctx, target_date):
    # 날짜 스티커는 화면 장식이라 휴대폰 알림을 보내지 않는다.
    day_sticker = ctx.db.set_day_sticker(target_date, ctx.body)
    rev = ctx.db.last_write_rev()
    ctx.publish("day_sticker_updated", {"day_sticker": day_sticker, "rev": rev})
    return 200, {"day_sticker": day_sticker, "rev": rev}


def api_delete_day_sticker(ctx, target_date):
    date, deleted = ctx.db.delete_day_sticker(target_date)
    rev = ctx.db.last_write_rev() if deleted else ctx.db.get_rev()
    if deleted:
        ctx.publish("day_sticker_deleted", {"date": date, "rev": rev})
    return 200, {"deleted": deleted, "date": date, "rev": rev}


def api_today(ctx):
    raw = ctx.query.get("date")
    target = proverbs.parse_date(_date(raw, "날짜")) if raw else None
    return 200, today_response(ctx.db, target)


def api_calendar(ctx):
    return 200, calendar_response(ctx.db)


def api_chapter(ctx, chapter):
    try:
        return 200, proverbs.chapter_payload(chapter)
    except ValueError:
        raise NotFoundError("잠언은 1~%d장까지 있습니다." % proverbs.TOTAL_DAYS)


def api_settings(ctx):
    return 200, {"settings": ctx.db.get_settings()}


def api_update_settings(ctx):
    settings = ctx.db.update_settings(ctx.body)
    ctx.publish("settings_updated", {"settings": settings})
    return 200, {"settings": settings}


def api_checkin(ctx):
    checkin = ctx.db.create_checkin(ctx.body)
    ctx.publish("devotional_checked_in", {"checkin": checkin})
    return 201, {"checkin": checkin}


def api_due_alarms(ctx):
    return 200, {"alarms": ctx.db.due_alarms(), "server_time": server_time()}


def api_ack_alarm(ctx, item_id):
    item = ctx.db.ack_alarm(item_id)
    ctx.publish("item_updated", {"item": item})
    return 200, {"item": item}


def _require_push():
    if not push.enabled():
        raise HTTPError(503, "휴대폰 알림이 아직 설정되지 않았습니다. 관리자에게 VAPID 키 설정을 요청해 주세요.")


def _endpoint_of(body):
    endpoint = body.get("endpoint")
    if not isinstance(endpoint, str) or not endpoint or len(endpoint) > 1000:
        raise ValidationError("알림 구독 주소가 올바르지 않습니다.")
    return endpoint


def api_push_config(ctx):
    on = push.enabled()
    return 200, {"enabled": on, "public_key": push.public_key() if on else ""}


def api_push_subscribe(ctx):
    _require_push()
    data = dict(ctx.body)
    data["user_agent"] = ctx.headers.get("User-Agent") or ""
    ctx.db.upsert_push_subscription(data)
    return 201, {"subscribed": True}


def api_push_unsubscribe(ctx):
    ctx.db.delete_push_subscriptions([_endpoint_of(ctx.body)])
    return 200, {"subscribed": False}


def api_push_test(ctx):
    _require_push()
    endpoint = _endpoint_of(ctx.body)
    sub = ctx.db.get_push_subscription(endpoint)
    if not sub:
        raise HTTPError(404, "이 기기는 휴대폰 알림에 등록되어 있지 않습니다.")
    if not ctx.db.claim_push_cooldown(push.cooldown_key(endpoint), PUSH_TEST_COOLDOWN):
        raise HTTPError(429, "테스트 알림은 %d초에 한 번만 보낼 수 있어요." % PUSH_TEST_COOLDOWN)
    result = push.fanout(ctx.db, [sub], push.TEST_MESSAGE, budget=PUSH_TEST_BUDGET, ttl=60, urgency="high")
    if result["gone"]:
        raise HTTPError(410, "알림 구독이 만료되어 삭제했어요. 휴대폰 알림을 다시 켜 주세요.")
    if not result["sent"]:
        raise HTTPError(502, "푸시 서버에 알림을 전달하지 못했어요. 잠시 뒤 다시 시도해 주세요.")
    return 200, {"sent": True}


CRON_ROUTES = {
    "/api/cron/daily": push.run_daily,
    "/api/cron/due": push.run_due,
}


_ID = r"([0-9]{1,15})"
ROUTES = [(method, re.compile(pattern), handler) for method, pattern, handler in (
    ("GET", r"/api/bootstrap", api_bootstrap),
    ("GET", r"/api/members", api_list_members),
    ("POST", r"/api/members", api_create_member),
    ("GET", r"/api/items", api_list_items),
    ("POST", r"/api/items", api_create_item),
    ("GET", r"/api/items/" + _ID, api_get_item),
    ("PATCH", r"/api/items/" + _ID, api_update_item),
    ("DELETE", r"/api/items/" + _ID, api_delete_item),
    ("GET", r"/api/items/" + _ID + "/comments", api_list_comments),
    ("POST", r"/api/items/" + _ID + "/comments", api_create_comment),
    ("GET", r"/api/day-stickers", api_list_day_stickers),
    ("PUT", r"/api/day-stickers/([^/]+)", api_set_day_sticker),
    ("DELETE", r"/api/day-stickers/([^/]+)", api_delete_day_sticker),
    ("GET", r"/api/devotional/today", api_today),
    ("GET", r"/api/devotional/calendar", api_calendar),
    ("GET", r"/api/devotional/chapter/([0-9]{1,3})", api_chapter),
    ("GET", r"/api/devotional/settings", api_settings),
    ("PATCH", r"/api/devotional/settings", api_update_settings),
    ("POST", r"/api/devotional/checkin", api_checkin),
    ("GET", r"/api/alarms/due", api_due_alarms),
    ("POST", r"/api/alarms/" + _ID + "/ack", api_ack_alarm),
    ("GET", r"/api/push/config", api_push_config),
    ("POST", r"/api/push/subscribe", api_push_subscribe),
    ("POST", r"/api/push/unsubscribe", api_push_unsubscribe),
    ("POST", r"/api/push/test", api_push_test),
)]


class Context:
    def __init__(self, db, broker, query, body, headers=None):
        self.db = db
        self.publish = broker.publish
        self.query = query
        self.body = body
        self.headers = headers if headers is not None else {}


# ---------- HTTP ----------

def resolve_static(url_path):
    """URL 경로를 static/ 안의 파일로만 바꾼다. 벗어나면 None."""
    relative = unquote(url_path).lstrip("/") or "index.html"
    if "\0" in relative or "\\" in relative:
        return None
    try:
        path = (STATIC_ROOT / relative).resolve()
        if path.is_relative_to(STATIC_ROOT) and path.is_file() and path.suffix in CONTENT_TYPES:
            return path
    except (OSError, ValueError):
        pass
    return None


class _NoopBroker:
    def publish(self, event, data):
        return None


_LAZY_DB_LOCK = threading.Lock()
_LAZY_DB = None
_NOOP_BROKER = _NoopBroker()


def get_shared_db():
    global _LAZY_DB
    if _LAZY_DB is None:
        with _LAZY_DB_LOCK:
            if _LAZY_DB is None:
                _LAZY_DB = Database()
    return _LAZY_DB


def restore_original_path(raw_path, headers=None):
    """Vercel rewrite(/api/index.py?__vercel_path=...) 경로를 원래 요청 경로로 복원한다."""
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


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "SelahPlan"
    sys_version = ""
    timeout = 65
    wbufsize = -1  # 헤더와 본문을 한 번에 보낸다. SSE는 직접 flush한다.

    def do_GET(self):
        self._dispatch()

    do_HEAD = do_POST = do_PUT = do_PATCH = do_DELETE = do_GET

    def log_message(self, fmt, *args):
        if not os.environ.get("SELAHPLAN_QUIET"):
            super().log_message(fmt, *args)

    def _get_db(self):
        return getattr(self.server, "db", None) or get_shared_db()

    def _get_broker(self):
        return getattr(self.server, "broker", None) or _NOOP_BROKER

    def _dispatch(self):
        try:
            self.path = restore_original_path(self.path, self.headers)
            url = urlsplit(self.path)
            raw = self._read_body()
            if url.path == "/healthz" and self.command in ("GET", "HEAD"):
                db = self._get_db()
                health = {"ok": True, "storage": db.backend}
                if storage_warning(db):
                    health["ephemeral"] = True
                    health["warning"] = EPHEMERAL_WARNING
                self._send_json(200, health)
            elif url.path == "/api/access":
                self._serve_access(raw)
            elif url.path == "/api/events" and self.command == "GET":
                self._require_access()
                self._serve_events()
            elif url.path.startswith("/api/cron/"):
                # Vercel Cron·외부 크론 전용: 팀 입장 코드 대신 CRON_SECRET Bearer 토큰으로만 인증한다.
                self._serve_cron(url)
            elif url.path == "/api" or url.path.startswith("/api/"):
                self._require_access()
                self._serve_api(url, raw)
            elif self.command in ("GET", "HEAD"):
                self._serve_static(url.path)
            else:
                raise HTTPError(405, "지원하지 않는 요청 방식입니다.")
        except (HTTPError, ValidationError, NotFoundError, ConflictError) as error:
            self._send_json(error.status, {"error": str(error)})
        except (ConnectionError, TimeoutError):
            self.close_connection = True
        except Exception:
            traceback.print_exc()
            self.close_connection = True
            self._send_json(500, {"error": "서버에서 요청을 처리하지 못했습니다."})

    def _read_body(self):
        if self.headers.get("Transfer-Encoding"):
            self.close_connection = True
            raise HTTPError(411, "Content-Length가 필요합니다.")
        raw = self.headers.get("Content-Length") or "0"
        if not re.fullmatch(r"[0-9]{1,12}", raw):
            self.close_connection = True
            raise HTTPError(400, "Content-Length가 올바르지 않습니다.")
        if int(raw) > MAX_BODY:
            self.close_connection = True
            raise HTTPError(413, "요청 본문이 너무 큽니다.")
        return self.rfile.read(int(raw))

    def _check_origin(self):
        # 로그인이 없는 로컬 서버이므로, 다른 사이트(교차 출처·DNS 리바인딩)가 브라우저를 통해 쓰는 것을 막는다.
        host = (self.headers.get("Host") or "").strip().lower()
        if (not os.environ.get("VERCEL")
                and isinstance(self.server, SelahPlanServer)
                and self.server.server_address[0] in ("127.0.0.1", "localhost", "::1")):
            try:
                hostname = urlsplit("http://" + host).hostname or ""
            except ValueError:
                hostname = ""
            if hostname not in ("127.0.0.1", "localhost", "::1"):
                raise HTTPError(403, "허용되지 않은 Host 헤더입니다.")
        origin = self.headers.get("Origin")
        if origin and urlsplit(origin).netloc.lower() != host:
            raise HTTPError(403, "다른 출처의 요청은 허용하지 않습니다.")

    def _access_cookie(self):
        for part in (self.headers.get("Cookie") or "").split(";"):
            name, _, value = part.strip().partition("=")
            if name == ACCESS_COOKIE:
                return value.strip()
        return None

    def _require_access(self):
        code = access_code()
        if not code:
            return
        header = self.headers.get("X-Team-Code")
        if header is not None and _same(header.strip(), code):
            return
        cookie = self._access_cookie()
        if cookie and _same(cookie, access_token(code)):
            return
        raise HTTPError(401, "입장 코드가 필요합니다.")

    def _secure_request(self):
        if os.environ.get("VERCEL"):
            return True
        proto = (self.headers.get("X-Forwarded-Proto") or "").split(",")[0].strip().lower()
        return proto == "https"

    def _serve_access(self, raw):
        if self.command != "POST":
            raise HTTPError(405, "지원하지 않는 요청 방식입니다.")
        self._check_origin()
        try:
            body = json.loads(raw.decode("utf-8")) if raw else {}
        except (ValueError, RecursionError):
            raise HTTPError(400, "JSON 형식이 올바르지 않습니다.")
        if not isinstance(body, dict):
            raise HTTPError(400, "JSON 객체를 보내 주세요.")
        code = access_code()
        if not code:
            self._send_json(200, {"ok": True, "required": False})
            return
        given = body.get("code")
        if not isinstance(given, str) or not _same(given.strip(), code):
            # 사람의 연속 오입력 속도만 늦춘다. 병렬 대입을 막는 기능은 아니다.
            time.sleep(ACCESS_DENY_DELAY)
            raise HTTPError(403, "입장 코드가 올바르지 않습니다.")
        cookie = "%s=%s; Path=/; Max-Age=%d; HttpOnly; SameSite=Lax" % (
            ACCESS_COOKIE, access_token(code), ACCESS_MAX_AGE)
        if self._secure_request():
            cookie += "; Secure"
        self._send_json(200, {"ok": True, "required": True}, {"Set-Cookie": cookie})

    def _serve_api(self, url, raw):
        allowed = False
        for method, pattern, handler in ROUTES:
            match = pattern.fullmatch(url.path)
            if not match:
                continue
            allowed = True
            if method != self.command:
                continue
            body = {}
            if method != "GET":
                self._check_origin()
                if raw:
                    try:
                        body = json.loads(raw.decode("utf-8"))
                    except (ValueError, RecursionError):
                        raise HTTPError(400, "JSON 형식이 올바르지 않습니다.")
                    if not isinstance(body, dict):
                        raise HTTPError(400, "JSON 객체를 보내 주세요.")
            query = {k: v[-1] for k, v in parse_qs(url.query).items()}
            db = self._get_db()
            context = Context(db, self._get_broker(), query, body, self.headers)
            if method != "GET":
                db.clear_last_write_rev()
            # 숫자 그룹(일정 id)만 정수로 바꾸고, 날짜 등 나머지는 문자열 그대로 넘겨 핸들러가 검증한다.
            args = [int(g) if _NUMERIC_ARG.fullmatch(g) else g for g in match.groups()]
            status, payload = handler(context, *args)
            extra = {}
            if method != "GET" and status < 400:
                rev = db.last_write_rev()
                if rev is not None:
                    extra["X-Sync-Rev"] = str(rev)
            self._send_json(status, payload, extra)
            return
        if allowed:
            raise HTTPError(405, "지원하지 않는 요청 방식입니다.")
        raise HTTPError(404, "API를 찾을 수 없습니다.")

    def _serve_cron(self, url):
        secret = (os.environ.get("CRON_SECRET") or "").strip()
        if not secret:
            raise HTTPError(503, "CRON_SECRET이 설정되지 않았습니다.")
        given = (self.headers.get("Authorization") or "").strip()
        if not _same(given, "Bearer " + secret):
            raise HTTPError(401, "크론 인증에 실패했습니다.")
        job = CRON_ROUTES.get(url.path)
        if job is None:
            raise HTTPError(404, "API를 찾을 수 없습니다.")
        if self.command not in ("GET", "POST"):
            raise HTTPError(405, "지원하지 않는 요청 방식입니다.")
        self._send_json(200, {"ok": True, **job(self._get_db())})

    def _serve_static(self, url_path):
        sticker = url_path.startswith("/stickers/")
        if sticker:
            # 원본 경로를 엄격히 맞춘 뒤 등록된 키만 허용하고, resolve_static으로 한 번 더 막는다.
            match = STICKER_PATH.fullmatch(url_path)
            if not match or match.group(1) not in stickers.KEY_SET:
                raise HTTPError(404, "파일을 찾을 수 없습니다.")
        path = resolve_static(url_path)
        if not path:
            raise HTTPError(404, "파일을 찾을 수 없습니다.")
        headers = {
            "Cache-Control": STICKER_CACHE if sticker else LONG_CACHE_SUFFIXES.get(path.suffix, "no-cache"),
            "Content-Security-Policy": CSP,
            "Referrer-Policy": "same-origin",
        }
        if os.environ.get("VERCEL"):
            # 브라우저는 매번 재검증하고, Vercel CDN은 배포 단위로 캐시해 함수 호출을 줄인다.
            headers["Vercel-CDN-Cache-Control"] = STATIC_CDN_CACHE
        self._send(200, path.read_bytes(), CONTENT_TYPES[path.suffix], headers)

    def _serve_events(self):
        if os.environ.get("VERCEL"):
            self.close_connection = True
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache, no-transform")
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(format_event("mode", {"sync_mode": "poll", "server_time": server_time()}))
            self.wfile.flush()
            return
        subscription = self._get_broker().subscribe()
        self.close_connection = True
        try:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache, no-transform")
            self.send_header("X-Accel-Buffering", "no")
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(b"retry: 3000\n\n" + format_event("connected", {"server_time": server_time()}))
            self.wfile.flush()
            while True:
                try:
                    message = subscription.get(timeout=self.server.heartbeat)
                except queue.Empty:
                    message = format_event("heartbeat", {"server_time": server_time()})
                if message is None:
                    return
                self.wfile.write(message)
                self.wfile.flush()
        finally:
            self._get_broker().unsubscribe(subscription)

    def _send_json(self, status, payload, extra_headers=None):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers = {"Cache-Control": "no-store"}
        if extra_headers:
            headers.update(extra_headers)
        self._send(status, body, "application/json; charset=utf-8", headers)

    def _send(self, status, body, content_type, headers):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Robots-Tag", ROBOTS_TAG)
        for key, value in headers.items():
            self.send_header(key, value)
        if self.close_connection:
            self.send_header("Connection", "close")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)


def main():
    default_host = "0.0.0.0" if any(
        os.environ.get(k) for k in ("RENDER", "RAILWAY_ENVIRONMENT", "FLY_APP_NAME", "KOYEB_APP_NAME")
    ) else "127.0.0.1"
    host = os.environ.get("HOST") or default_host
    port = int(os.environ.get("PORT") or 8787)
    db = Database()
    try:
        server = SelahPlanServer((host, port), db)
    except OSError as error:
        sys.exit("서버를 시작하지 못했습니다 (%s:%d): %s\n다른 포트로 실행하려면: PORT=8788 python3 server.py"
                 % (host, port, error))
    def _handle_sigterm(_signum, _frame):
        threading.Thread(target=server.shutdown, daemon=True).start()
    signal.signal(signal.SIGTERM, _handle_sigterm)
    shown = "localhost" if host in ("127.0.0.1", "0.0.0.0") else host
    print("SelahPlan 실행 중 → http://%s:%d" % (shown, server.server_port), flush=True)
    if host == "0.0.0.0":
        print("같은 네트워크의 팀원은 http://<이 컴퓨터의 IP>:%d 로 접속하세요." % server.server_port, flush=True)
    print("DB: %s · 종료: Ctrl+C" % db.path, flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n종료합니다.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
