"""잠언 31일 스케줄 엔진.

모든 계산은 고정 오프셋 KST(UTC+09:00)로 한다. zoneinfo/tzdata에 의존하지 않는다.
"""
import json
import math
import os
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

KST = timezone(timedelta(hours=9))
TOTAL_DAYS = 31
DEFAULT_START_DATE = "2026-12-13"
WEEKDAYS = "월화수목금토일"
DATA_PATH = Path(__file__).resolve().parent.parent / "data" / "proverbs_31.json"

DEFAULT_SETTINGS = {
    "book_name": "잠언",
    "start_date": DEFAULT_START_DATE,
    "duration_days": TOTAL_DAYS,
    "alarm_time": "07:00",
    "timezone": "Asia/Seoul",
    "alarm_enabled": True,
    "sound_enabled": True,
    "auto_loop": True,
}


def _load_readings():
    with DATA_PATH.open(encoding="utf-8") as f:
        readings = json.load(f)
    if [r["day"] for r in readings] != list(range(1, TOTAL_DAYS + 1)):
        raise ValueError("proverbs_31.json은 1~31일차를 순서대로 담고 있어야 합니다.")
    for reading in readings:
        verses = reading.get("verses")
        if (not isinstance(verses, list) or not verses
                or not all(isinstance(v, str) and v.strip() for v in verses)):
            raise ValueError("proverbs_31.json %d장에 본문(verses)이 비어 있습니다." % reading["day"])
    return readings


READINGS = _load_readings()


def _clock_offset():
    """SELAHPLAN_NOW(KST, 예: 2026-12-13T06:59:50)가 있으면 그 시각부터 시계를 흘려보낸다."""
    raw = os.environ.get("SELAHPLAN_NOW")
    if not raw:
        return timedelta(0)
    return datetime.fromisoformat(raw).replace(tzinfo=KST) - datetime.now(KST)


_OFFSET = _clock_offset()


def now_kst():
    return datetime.now(KST) + _OFFSET


def parse_date(value):
    return datetime.strptime(value, "%Y-%m-%d").date()


def _alarm_datetime(day, settings):
    hour, minute = map(int, settings["alarm_time"].split(":"))
    return datetime.combine(day, time(hour, minute), KST)


def resolve(target, settings):
    """KST 날짜 하나를 챌린지 상태와 일차로 바꾼다."""
    start = parse_date(settings["start_date"])
    delta = (target - start).days
    if delta < 0:
        status, day, cycle = "upcoming", 1, 1
    elif delta < TOTAL_DAYS or settings["auto_loop"]:
        status, day, cycle = "active", delta % TOTAL_DAYS + 1, delta // TOTAL_DAYS + 1
    else:
        status, day, cycle = "completed", TOTAL_DAYS, 1
    return {
        "status": status,
        "day_number": day,
        "cycle": cycle,
        "days_until_start": max(0, -delta),
    }


def next_alarm_at(settings, now):
    """다음 자동 알람 시각. 시작 전이면 시작일의 알람, 꺼졌거나 완주했으면 None."""
    if not settings["alarm_enabled"]:
        return None
    candidate = _alarm_datetime(now.date(), settings)
    if candidate <= now:
        candidate = _alarm_datetime(now.date() + timedelta(days=1), settings)
    start = parse_date(settings["start_date"])
    if candidate.date() < start:
        candidate = _alarm_datetime(start, settings)
    if resolve(candidate.date(), settings)["status"] == "completed":
        return None
    return candidate


def start_label(settings):
    start = parse_date(settings["start_date"])
    return "%d월 %d일(%s) %s" % (
        start.month, start.day, WEEKDAYS[start.weekday()], settings["alarm_time"])


def today_payload(settings, target=None, now=None):
    now = now or now_kst()
    target = target or now.date()
    info = resolve(target, settings)
    start = parse_date(settings["start_date"])
    cycle_start = start + timedelta(days=(info["cycle"] - 1) * TOTAL_DAYS)
    if info["status"] == "upcoming":
        message = "D-%d · %s 잠언 1장 시작 예정" % (info["days_until_start"], start_label(settings))
    elif info["status"] == "active":
        message = "Day %02d / %d" % (info["day_number"], TOTAL_DAYS)
    else:
        message = "잠언 %d일 완주" % TOTAL_DAYS
    upcoming_alarm = next_alarm_at(settings, now)
    return {
        "date": target.isoformat(),
        **info,
        "total_days": TOTAL_DAYS,
        "start_date": start.isoformat(),
        "cycle_start_date": cycle_start.isoformat(),
        "end_date": (cycle_start + timedelta(days=TOTAL_DAYS - 1)).isoformat(),
        "message": message,
        "reading": READINGS[info["day_number"] - 1],
        "verse_count": len(READINGS[info["day_number"] - 1]["verses"]),
        "alarm_time": settings["alarm_time"],
        "next_alarm_at": upcoming_alarm.isoformat() if upcoming_alarm else None,
        "next_alarm_in_seconds":
            math.ceil((upcoming_alarm - now).total_seconds()) if upcoming_alarm else None,
    }


def calendar_payload(settings, checkins_by_date=None, today=None):
    """31일 전체 달력. 순환 중이면 오늘이 속한 회차를 돌려준다."""
    today = today or now_kst().date()
    checkins_by_date = checkins_by_date or {}
    info = resolve(today, settings)
    first = parse_date(settings["start_date"]) + timedelta(days=(info["cycle"] - 1) * TOTAL_DAYS)
    days = []
    for index, reading in enumerate(READINGS):
        current = first + timedelta(days=index)
        key = current.isoformat()
        checkins = checkins_by_date.get(key, [])
        verse = reading["verse"]
        days.append({
            "day_number": reading["day"],
            "date": key,
            "weekday": WEEKDAYS[current.weekday()],
            "state": "today" if current == today else "past" if current < today else "upcoming",
            "chapter": reading["chapter"],
            "reference": reading["reference"],
            "theme": reading["theme"],
            "summary": verse if len(verse) <= 40 else verse[:39] + "…",
            "verse": verse,
            "team_prompt": reading["team_prompt"],
            "verse_count": len(reading["verses"]),
            "checkin_count": len(checkins),
            "checkins": checkins,
        })
    return {
        "start_date": first.isoformat(),
        "end_date": (first + timedelta(days=TOTAL_DAYS - 1)).isoformat(),
        "total_days": TOTAL_DAYS,
        "cycle": info["cycle"],
        "status": info["status"],
        "days": days,
    }


def chapter_payload(chapter_num):
    """잠언 한 장의 전문. 1~31 밖이면 ValueError."""
    if isinstance(chapter_num, bool) or not isinstance(chapter_num, int) \
            or not 1 <= chapter_num <= TOTAL_DAYS:
        raise ValueError("잠언은 1~%d장까지 있습니다." % TOTAL_DAYS)
    reading = READINGS[chapter_num - 1]
    return {
        "day": reading["day"],
        "chapter": reading["chapter"],
        "reference": reading["reference"],
        "theme": reading["theme"],
        "verse": reading["verse"],
        "team_prompt": reading["team_prompt"],
        "verse_count": len(reading["verses"]),
        "verses": list(reading["verses"]),
    }
