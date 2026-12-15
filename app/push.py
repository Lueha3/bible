"""휴대폰 알림(Web Push) 발송.

- VAPID_PUBLIC_KEY와 VAPID_PRIVATE_KEY가 모두 있을 때만 켜진다(없으면 모든 발송이 조용히 생략된다).
- pywebpush는 실제 발송(_deliver) 안에서만 불러온다. 로컬 실행과 테스트에는 외부 패키지가 필요 없다.
- fanout()은 API 응답을 지키기 위해 정해진 예산(budget)만 기다리고, 끝나지 않은 발송은 버리고 돌아온다.
"""
import concurrent.futures
import hashlib
import json
import logging
import os
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

from app import proverbs, stickers

log = logging.getLogger("jenfloxplan.push")

DEFAULT_SUBJECT = "mailto:admin@jenflox-plan.vercel.app"
BODY_LIMIT = 300
TITLE_LIMIT = 120
MAX_WORKERS = 8
GONE_STATUSES = (404, 410)
SUMMARY_TIME = "07:00"          # 일정 요약을 보내기 시작하는 KST 시각
PUSH_LOG_DAYS = 14
DUE_TTL = 3600
VERSE_TTL = 6 * 3600
SUMMARY_TTL = 6 * 3600
INSTANT_TTL = 12 * 3600
CRON_BUDGET = 4.0               # 크론 1회 발송당 기다리는 최대 시간(초)
CRON_DEADLINE = 20.0            # 크론 한 번의 전체 발송 시간 상한(Vercel maxDuration 30초 안)


def public_key():
    return (os.environ.get("VAPID_PUBLIC_KEY") or "").strip()


def private_key():
    return (os.environ.get("VAPID_PRIVATE_KEY") or "").strip()


def subject():
    return (os.environ.get("VAPID_SUBJECT") or "").strip() or DEFAULT_SUBJECT


def enabled():
    return bool(public_key() and private_key())


def build_payload(message):
    payload = {
        "title": str(message.get("title") or "JenfloxPlan")[:TITLE_LIMIT],
        "body": str(message.get("body") or "")[:BODY_LIMIT],
        "tag": str(message.get("tag") or "jenfloxplan")[:64],
        "data": message.get("data") if isinstance(message.get("data"), dict) else {},
    }
    return json.dumps(payload, ensure_ascii=False).encode("utf-8")


class _NoRedirectSession:
    """pywebpush가 부르는 post()에서 리다이렉트를 따라가지 않게 한다(검증한 호스트 밖으로 나가지 않게)."""

    def __init__(self, session):
        self._session = session

    def post(self, url, **kwargs):
        kwargs["allow_redirects"] = False
        return self._session.post(url, **kwargs)


def _deliver(sub, payload_bytes, ttl, urgency, timeout=3):
    """구독 하나로 보내고 HTTP 상태 코드를 돌려준다. 네트워크 오류는 예외로 올린다."""
    import requests
    from pywebpush import WebPushException, webpush

    info = {"endpoint": sub["endpoint"], "keys": {"p256dh": sub["p256dh"], "auth": sub["auth"]}}
    claims = {"sub": subject()}  # pywebpush가 aud/exp를 채워 넣으므로 호출마다 새 dict를 쓴다.
    session = requests.Session()
    try:
        response = webpush(
            info, data=payload_bytes, vapid_private_key=private_key(), vapid_claims=claims,
            ttl=int(ttl), timeout=timeout, headers={"Urgency": urgency},
            requests_session=_NoRedirectSession(session))
    except WebPushException as error:
        response = getattr(error, "response", None)
        if response is None:
            raise
    finally:
        session.close()
    return int(response.status_code)


def fanout(db, subs, message, budget=0.8, ttl=INSTANT_TTL, urgency="normal"):
    """여러 구독에 병렬로 보내고 {sent, failed, gone, timed_out}을 돌려준다. 절대 예외를 올리지 않는다."""
    result = {"sent": 0, "failed": 0, "gone": 0, "timed_out": 0}
    subs = [s for s in (subs or []) if s and s.get("endpoint")]
    if not subs or not enabled():
        return result
    try:
        payload = build_payload(message)
        timeout = min(3.0, max(0.5, budget))
        # with 문을 쓰면 빠져나올 때 모든 작업을 기다리므로, 직접 만들고 기다리지 않고 닫는다.
        pool = ThreadPoolExecutor(max_workers=min(MAX_WORKERS, len(subs)), thread_name_prefix="push")
        try:
            futures = {pool.submit(_deliver, sub, payload, ttl, urgency, timeout): sub for sub in subs}
            done, pending = concurrent.futures.wait(futures, timeout=budget)
        finally:
            pool.shutdown(wait=False, cancel_futures=True)
        gone = []
        for future in done:
            try:
                status = future.result()
            except Exception as error:  # 네트워크 오류·잘못된 키 등: 기록만 하고 응답은 지킨다.
                log.warning("휴대폰 알림 발송 실패: %s", error)
                result["failed"] += 1
                continue
            if status in GONE_STATUSES:
                gone.append(futures[future]["endpoint"])
                result["gone"] += 1
            elif 200 <= status < 300:
                result["sent"] += 1
            else:
                log.warning("휴대폰 알림 발송 실패: HTTP %s", status)
                result["failed"] += 1
        result["timed_out"] = len(pending)
        if gone:
            try:
                db.delete_push_subscriptions(gone)
            except Exception as error:
                log.warning("만료된 알림 구독을 지우지 못했습니다: %s", error)
    except Exception as error:
        log.warning("휴대폰 알림 처리 중 오류: %s", error)
    return result


def _undelivered(result):
    """아무에게도 확실히 닿지 않았으면 True(다음 크론이 다시 시도하도록 선점을 푼다)."""
    return result["sent"] == 0 and result["timed_out"] == 0


class Deadline:
    def __init__(self, seconds=CRON_DEADLINE, clock=time.monotonic):
        self._clock = clock
        self._end = clock() + seconds

    def budget(self, cap=CRON_BUDGET):
        return max(0.0, min(cap, self._end - self._clock()))


def send_claimed(db, key, subs, message, deadline=None, **options):
    """key를 선점한 경우에만 보낸다. 전부 실패하면 선점을 풀어 다음 크론이 다시 보내게 한다."""
    budget = deadline.budget() if deadline else CRON_BUDGET
    if budget < 0.5:
        return {"skipped": "deadline"}  # 선점하지 않으므로 다음 크론이 이어서 보낸다.
    if not db.claim_push(key):
        return None
    result = fanout(db, subs, message, budget=budget, **options)
    if _undelivered(result):
        db.release_push(key)
        result["released"] = True
    return result


# ---------- 알림 문구 ----------

def _short(date):
    return date[5:].replace("-", ".")


def item_created_message(item):
    who = item.get("assignee_name") or "미지정"
    return {
        "title": "새 일정 · %s" % item["title"],
        "body": "%s · %s · 마감 %s %s" % (item.get("project") or "공통", who, _short(item["due_date"]),
                                         item.get("due_time") or ""),
        "tag": "item-%d" % item["id"],
        "data": {"item": item["id"]},
    }


def comment_body(comment):
    """텍스트만: 그대로 / 스티커만: 저장된 대체 문구 / 텍스트+스티커: '<텍스트> (스티커)'."""
    body = comment.get("body") or ""
    sticker = comment.get("sticker")
    if sticker in stickers.KEY_SET and body != stickers.fallback_text(sticker):
        return "%s (스티커)" % body
    return body


def comment_message(item, comment):
    return {
        "title": "%s님의 댓글 · %s" % (comment.get("member_name") or "팀원", item["title"]),
        "body": comment_body(comment),
        "tag": "comment-%d" % item["id"],
        "data": {"item": item["id"]},
    }


def due_message(item):
    return {
        "title": "일정 알람 · %s" % item["title"],
        "body": "%s · 마감 %s %s" % (item.get("project") or "공통", _short(item["due_date"]), item.get("due_time") or ""),
        "tag": "item-%d" % item["id"],
        "data": {"item": item["id"]},
    }


TEST_MESSAGE = {
    "title": "JenfloxPlan 테스트 알림",
    "body": "휴대폰 알림이 잘 연결됐어요. 일정 알람과 아침 잠언을 이 기기로 받아요.",
    "tag": "test",
    "data": {"kind": "test"},
}


def cooldown_key(endpoint):
    return "test:" + hashlib.sha256(endpoint.encode("utf-8")).hexdigest()[:32]


# ---------- 크론 ----------

def _reached(now, hhmm):
    return now.strftime("%H:%M") >= hhmm


def send_verse(db, now, settings=None, deadline=None):
    """오늘 잠언: 알람이 켜져 있고, 진행 중이며, 알람 시각이 지났을 때만 하루 한 번 보낸다."""
    settings = settings or db.get_settings()
    if not settings.get("alarm_enabled"):
        return {"skipped": "alarm_disabled"}
    if not _reached(now, settings["alarm_time"]):
        return {"skipped": "before_alarm_time"}
    today = proverbs.today_payload(settings, now.date(), now)
    if today["status"] != "active":
        return {"skipped": today["status"]}
    reading = today["reading"]
    message = {
        "title": "%s 오늘의 잠언 · %s" % (settings["alarm_time"], reading["reference"]),
        "body": reading.get("verse") or "",
        "tag": "verse",
        "data": {"alarm": "verse"},
    }
    result = send_claimed(db, "verse:%s" % today["date"], db.list_push_subscriptions(), message,
                          deadline=deadline, ttl=VERSE_TTL, urgency="high")
    return result if result is not None else {"skipped": "already_sent"}


def _summary_text(items, today, member_id):
    open_items = [i for i in items if i["status"] != "done"]
    mine = (lambda i: True) if member_id is None else (lambda i: i["assignee_id"] == member_id)
    due_today = [i for i in open_items if i["due_date"] == today and i["category"] != "cutoff" and mine(i)]
    cutoffs = [i for i in open_items if i["due_date"] == today and i["category"] == "cutoff"]
    overdue = [i for i in open_items if i["due_date"] < today and mine(i)]
    if not (due_today or cutoffs or overdue):
        return None
    head = "오늘 마감 %d건 · 커트라인 %d건 · 지난 미완료 %d건" % (len(due_today), len(cutoffs), len(overdue))
    titles = ["%s %s" % (i.get("due_time") or "", i["title"]) for i in cutoffs + due_today]
    titles += ["(지남) " + i["title"] for i in overdue]
    return (head + "\n" + "\n".join(titles))[:BODY_LIMIT]


def send_summaries(db, now, deadline=None):
    """팀원별 아침 요약. summary:{날짜}:{팀원}으로 따로 선점해 일부가 실패해도 나머지는 다시 보내지 않는다."""
    if not _reached(now, SUMMARY_TIME):
        return {"skipped": "before_summary_time"}
    today = now.date().isoformat()
    subs = db.list_push_subscriptions()
    if not subs:
        return {"skipped": "no_subscriptions"}
    groups = {}
    for sub in subs:
        groups.setdefault(sub["member_id"], []).append(sub)
    items = db.list_items()
    names = {m["id"]: m["name"] for m in db.list_members()}
    report = {}
    for member_id, group in groups.items():
        member_key = "team" if member_id is None else str(member_id)
        text = _summary_text(items, today, member_id)
        key = "summary:%s:%s" % (today, member_key)
        if text is None:
            db.claim_push(key)  # 보낼 것이 없는 날도 '처리함'으로 남겨 5분마다 다시 계산하지 않는다.
            report[member_key] = {"skipped": "empty"}
            continue
        who = names.get(member_id)
        message = {
            "title": "오늘의 일정 요약" + (" · %s님" % who if who else ""),
            "body": text,
            "tag": "summary-%s" % today,
            "data": {"view": "calendar"},  # 잠언 모달을 열지 않고 앱만 연다.
        }
        result = send_claimed(db, key, group, message, deadline=deadline, ttl=SUMMARY_TTL)
        report[member_key] = result if result is not None else {"skipped": "already_sent"}
    return report


def send_due(db, now, deadline=None):
    """알람 시각이 된 일정을 담당자(커트라인·미배정이면 전원)에게 한 번씩 보낸다."""
    report = {}
    everyone = None
    for item in db.push_due_items(now):
        if item["category"] == "cutoff" or item["assignee_id"] is None:
            if everyone is None:
                everyone = db.list_push_subscriptions()
            subs = everyone
        else:
            subs = db.list_push_subscriptions(member_ids=[item["assignee_id"]])
        key = "due:%d:%s" % (item["id"], item["effective_alarm_at"])
        result = send_claimed(db, key, subs, due_message(item), deadline=deadline, ttl=DUE_TTL, urgency="high")
        report[str(item["id"])] = result if result is not None else {"skipped": "already_sent"}
    return report


def run_daily(db, now=None):
    now = now or proverbs.now_kst()
    if not enabled():
        db.prune_push_log(now - timedelta(days=PUSH_LOG_DAYS))
        return {"enabled": False}
    deadline = Deadline()
    report = {"enabled": True, "verse": send_verse(db, now, deadline=deadline),
              "summary": send_summaries(db, now, deadline=deadline)}
    report["pruned"] = db.prune_push_log(now - timedelta(days=PUSH_LOG_DAYS))
    return report


def run_due(db, now=None):
    now = now or proverbs.now_kst()
    if not enabled():
        return {"enabled": False}
    deadline = Deadline()
    return {"enabled": True, "due": send_due(db, now, deadline=deadline),
            "verse": send_verse(db, now, deadline=deadline),
            "summary": send_summaries(db, now, deadline=deadline)}
