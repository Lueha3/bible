#!/usr/bin/env python3
"""브라우저가 꺼져 있어도 오늘의 잠언을 알려 주는 스크립트.

  python3 scripts/proverbs_alarm.py                    오늘의 말씀을 알림으로 보내기
  python3 scripts/proverbs_alarm.py --dry-run          보내지 않고 내용만 출력
  python3 scripts/proverbs_alarm.py --date 2026-12-13  해당 날짜의 말씀을 바로 보내기
  python3 scripts/proverbs_alarm.py --print-launchd    macOS LaunchAgent plist 출력

SELAHPLAN_WEBHOOK_URL을 지정하면 {"text": "..."} 형식(Slack 호환)으로도 전송한다.
"""
import argparse
import json
import os
import plistlib
import sqlite3
import subprocess
import sys
import urllib.request
from datetime import date, datetime, time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import proverbs  # noqa: E402

LABEL = "com.selahplan.proverbs"


def db_path():
    return Path(os.environ.get("SELAHPLAN_DB_PATH") or ROOT / "data" / "selahplan.db").resolve()


def load_settings():
    """서버에서 바꾼 알람 설정을 읽는다. DB가 아직 없으면 기본값을 쓴다."""
    settings = dict(proverbs.DEFAULT_SETTINGS)
    path = db_path()
    if path.exists():
        try:
            conn = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=5)
            try:
                conn.row_factory = sqlite3.Row
                row = conn.execute("SELECT * FROM devotional_settings WHERE id = 1").fetchone()
            finally:
                conn.close()
            if row:
                settings.update(dict(row))
        except sqlite3.Error as error:
            print("설정 DB를 읽지 못해 기본 설정을 사용합니다: %s" % error, file=sys.stderr)
    return settings


def launchd_plist(settings):
    # launchd는 이 Mac의 현지 시각을 쓰므로 KST 알람 시각을 변환한다.
    hour, minute = map(int, settings["alarm_time"].split(":"))
    local = datetime.combine(proverbs.now_kst().date(), time(hour, minute), proverbs.KST).astimezone()
    log = str(Path.home() / "Library" / "Logs" / "selahplan-alarm.log")
    plist = {
        "Label": LABEL,
        "ProgramArguments": [sys.executable, str(Path(__file__).resolve())],
        "StartCalendarInterval": {"Hour": local.hour, "Minute": local.minute},
        "StandardOutPath": log,
        "StandardErrorPath": log,
    }
    env = {k: v for k, v in (
        ("SELAHPLAN_DB_PATH", str(db_path()) if os.environ.get("SELAHPLAN_DB_PATH") else None),
        ("SELAHPLAN_WEBHOOK_URL", os.environ.get("SELAHPLAN_WEBHOOK_URL")),
    ) if v}
    if env:
        plist["EnvironmentVariables"] = env
    return plistlib.dumps(plist, sort_keys=False).decode("utf-8")


def notify_macos(title, subtitle, body):
    # 문구는 AppleScript 소스에 넣지 않고 인자로 넘겨 인용 문제를 없앤다.
    script = ('on run argv\n'
              'display notification (item 3 of argv) with title (item 1 of argv) '
              'subtitle (item 2 of argv) sound name "Glass"\n'
              'end run')
    subprocess.run(["osascript", "-e", script, title, subtitle, body],
                   check=True, timeout=20, capture_output=True, text=True)


def send_webhook(url, text):
    if not url.startswith(("https://", "http://")):
        raise ValueError("SELAHPLAN_WEBHOOK_URL은 http(s) 주소여야 합니다.")
    request = urllib.request.Request(
        url, data=json.dumps({"text": text}, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json; charset=utf-8"}, method="POST")
    with urllib.request.urlopen(request, timeout=10):
        pass


def main(argv=None):
    parser = argparse.ArgumentParser(description="SelahPlan 오늘의 잠언 알림")
    parser.add_argument("--dry-run", action="store_true", help="알림을 보내지 않고 내용만 출력")
    parser.add_argument("--date", type=date.fromisoformat, metavar="YYYY-MM-DD", help="특정 날짜의 말씀 (기본: KST 오늘)")
    parser.add_argument("--print-launchd", action="store_true", help="macOS LaunchAgent plist 출력")
    args = parser.parse_args(argv)

    settings = load_settings()
    if args.print_launchd:
        print(launchd_plist(settings), end="")
        return 0

    payload = proverbs.today_payload(settings, args.date)
    reading = payload["reading"]
    title = "%s 오늘의 잠언 · %s" % (settings["alarm_time"], reading["reference"])
    subtitle = "%s · %s" % (payload["message"], reading["theme"])
    text = "\n".join((title, subtitle, reading["verse"], "오늘의 적용: " + reading["team_prompt"]))

    if args.dry_run:
        print("[dry-run] %s (%s)" % (payload["date"], payload["status"]))
        print(text)
        return 0

    # 날짜를 직접 지정하면 테스트로 보고 항상 보낸다.
    if not args.date:
        if not settings["alarm_enabled"]:
            print("잠언 알람이 꺼져 있어 보내지 않았습니다.")
            return 0
        if payload["status"] != "active":
            print("%s — 오늘은 알림을 보내지 않습니다." % payload["message"])
            return 0

    failed = False
    if sys.platform == "darwin":
        try:
            notify_macos(title, subtitle, reading["verse"])
        except (OSError, subprocess.SubprocessError) as error:
            print("macOS 알림 실패: %s" % (getattr(error, "stderr", None) or error), file=sys.stderr)
            failed = True
    webhook = os.environ.get("SELAHPLAN_WEBHOOK_URL")
    if webhook:
        try:
            send_webhook(webhook, text)
        except (OSError, ValueError) as error:
            print("웹훅 전송 실패: %s" % error, file=sys.stderr)
            failed = True
    elif sys.platform != "darwin":
        print(text)
    print("%s %s %s" % (payload["date"], reading["reference"], "일부 실패" if failed else "전송 완료"))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
