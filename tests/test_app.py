"""JenfloxPlan 통합 테스트: python3 -m unittest discover -s tests -v"""
import http.client
import importlib.util
import json
import os
import plistlib
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
from datetime import date, datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ["SELAHPLAN_QUIET"] = "1"
os.environ.pop("SELAHPLAN_NOW", None)
os.environ.pop("TEAM_ACCESS_CODE", None)

import server  # noqa: E402
from app import proverbs, stickers  # noqa: E402
from app.db import CATEGORIES, Database  # noqa: E402
from app.sse import Broker  # noqa: E402


def kst(text):
    return datetime.fromisoformat(text).replace(tzinfo=proverbs.KST)


def settings(**changes):
    return {**proverbs.DEFAULT_SETTINGS, **changes}


class ProverbsTest(unittest.TestCase):
    def today(self, day, **changes):
        return proverbs.today_payload(settings(**changes), date.fromisoformat(day), kst(day + "T12:00"))

    def test_upcoming_previews_day_one(self):
        for day, left in (("2026-12-11", 2), ("2026-12-12", 1)):
            payload = self.today(day)
            self.assertEqual((payload["status"], payload["days_until_start"], payload["day_number"]),
                             ("upcoming", left, 1))
        self.assertEqual(self.today("2026-12-11")["message"], "D-2 · 12월 13일(일) 07:00 잠언 1장 시작 예정")

    def test_every_day_maps_to_its_chapter(self):
        for n in range(31):
            payload = self.today((date(2026, 12, 13) + timedelta(days=n)).isoformat())
            self.assertEqual(payload["status"], "active")
            self.assertEqual(payload["reading"]["chapter"], n + 1)
        self.assertEqual(payload["date"], "2027-01-12")
        self.assertEqual(payload["reading"]["reference"], "잠언 31:25-26")
        self.assertEqual(payload["end_date"], "2027-01-12")

    def test_loop_and_completed(self):
        looped = self.today("2027-01-13")
        self.assertEqual((looped["status"], looped["day_number"], looped["cycle"]), ("active", 1, 2))
        self.assertEqual(looped["cycle_start_date"], "2027-01-13")
        done = self.today("2027-01-13", auto_loop=False)
        self.assertEqual((done["status"], done["day_number"]), ("completed", 31))
        self.assertIsNone(done["next_alarm_in_seconds"])

    def test_next_alarm(self):
        def left(now, **changes):
            return proverbs.today_payload(settings(**changes), now=kst(now))["next_alarm_in_seconds"]
        self.assertEqual(left("2026-12-13T06:59:30"), 30)
        self.assertEqual(left("2026-12-13T07:00:00"), 86400)
        self.assertEqual(left("2026-12-11T07:00:00"), 2 * 86400)  # 시작 전에는 시작일 07:00까지
        self.assertEqual(left("2026-12-13T07:00:00", alarm_time="07:10"), 600)
        self.assertIsNone(left("2026-12-13T06:00:00", alarm_enabled=False))
        self.assertEqual(left("2027-01-12T06:59:00", auto_loop=False), 60)
        self.assertIsNone(left("2027-01-12T07:00:00", auto_loop=False))

    def test_calendar(self):
        calendar = proverbs.calendar_payload(settings(), today=date(2026, 12, 14))
        self.assertEqual(len(calendar["days"]), 31)
        self.assertEqual([d["state"] for d in calendar["days"][:3]], ["past", "today", "upcoming"])
        self.assertEqual((calendar["days"][0]["weekday"], calendar["end_date"]), ("일", "2027-01-12"))
        second = proverbs.calendar_payload(settings(), today=date(2027, 1, 20))
        self.assertEqual((second["cycle"], second["start_date"]), (2, "2027-01-13"))

    def test_chapter_data_has_all_915_verses(self):
        raw = json.loads((ROOT / "data" / "proverbs_31.json").read_text(encoding="utf-8"))
        self.assertEqual([r["day"] for r in raw], list(range(1, 32)))
        self.assertEqual([r["chapter"] for r in raw], list(range(1, 32)))
        for r in raw:
            for key in ("reference", "theme", "verse", "team_prompt"):
                self.assertTrue(r[key].strip(), (r["day"], key))
            self.assertTrue(r["verses"], r["day"])
            self.assertTrue(all(isinstance(v, str) and v and v == v.strip() for v in r["verses"]), r["day"])
        self.assertEqual(sum(len(r["verses"]) for r in raw), 915)
        counts = [len(r["verses"]) for r in raw]
        self.assertEqual((counts[0], counts[2], counts[30]), (33, 35, 31))
        self.assertTrue(raw[0]["verses"][0].startswith("다윗의 아들 이스라엘 왕 솔로몬의 잠언이라"))

    def test_today_has_chapter_verses_but_calendar_stays_light(self):
        payload = self.today("2026-12-15")
        self.assertEqual(payload["reading"]["chapter"], 3)
        self.assertEqual(len(payload["reading"]["verses"]), 35)
        self.assertEqual(payload["verse_count"], 35)
        calendar = proverbs.calendar_payload(settings(), today=date(2026, 12, 15))
        for day in calendar["days"]:
            self.assertNotIn("verses", day)
            self.assertEqual(day["verse_count"], len(proverbs.READINGS[day["day_number"] - 1]["verses"]))
        self.assertLess(len(json.dumps(calendar, ensure_ascii=False)), 30000)

    def test_chapter_payload(self):
        first = proverbs.chapter_payload(1)
        self.assertEqual(set(first), {"day", "chapter", "reference", "theme", "verse", "team_prompt",
                                      "verse_count", "verses"})
        self.assertEqual((first["chapter"], first["reference"], first["verse_count"]), (1, "잠언 1:7", 33))
        self.assertEqual(len(first["verses"]), 33)
        self.assertEqual(proverbs.chapter_payload(31)["verse_count"], 31)
        for bad in (0, 32, -1, True, "1"):
            with self.assertRaises(ValueError):
                proverbs.chapter_payload(bad)
        first["verses"].append("x")  # 돌려준 목록을 바꿔도 원본은 그대로다
        self.assertEqual(len(proverbs.READINGS[0]["verses"]), 33)

    def test_kst_is_utc_plus_nine(self):
        self.assertEqual(proverbs.now_kst().utcoffset(), timedelta(hours=9))


class ServerCase(unittest.TestCase):
    NOW = "2026-12-13T07:05:00"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.set_now(self.NOW)
        self.db_path = Path(self.tmp.name) / "test.db"
        self.db = Database(self.db_path)
        self.server = server.SelahPlanServer(("127.0.0.1", 0), self.db, heartbeat=0.2)
        thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        thread.start()

        def stop():
            self.server.shutdown()
            self.server.server_close()
            thread.join()
        self.addCleanup(stop)

    def set_now(self, text):
        patcher = mock.patch.object(proverbs, "now_kst", lambda: kst(text))
        patcher.start()
        self.addCleanup(patcher.stop)

    def raw(self, method, path, body=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        try:
            conn.request(method, path, body, headers or {})
            response = conn.getresponse()
            return response.status, response.read(), response.headers
        finally:
            conn.close()

    def api(self, method, path, body=None, expect=200):
        data = None if body is None else json.dumps(body).encode()
        status, raw, _ = self.raw(method, path, data, {"Content-Type": "application/json"})
        self.assertEqual(status, expect, raw.decode())
        return json.loads(raw)

    def new_item(self, **changes):
        body = {"title": "새 일정", "category": "dev", "due_date": "2026-12-20", **changes}
        return self.api("POST", "/api/items", body, 201)["item"]


class ItemApiTest(ServerCase):
    def test_bootstrap_and_seed(self):
        data = self.api("GET", "/api/bootstrap")
        self.assertEqual([m["name"] for m in data["members"]], ["리더", "기획", "개발", "디자인"])
        self.assertEqual({i["category"] for i in data["items"]}, set(CATEGORIES))
        self.assertTrue(all("2026-12-11" <= i["due_date"] <= "2026-12-18" for i in data["items"]))
        cutoffs = {i["due_date"] for i in data["items"] if i["category"] == "cutoff" and i["status"] != "done"}
        self.assertLessEqual({"2026-12-12", "2026-12-13", "2026-12-14"}, cutoffs)  # 12-11 기준 D-1~D-3
        self.assertEqual(data["devotional"]["day_number"], 1)
        self.assertEqual(len(data["calendar"]["days"]), 31)

    def test_crud_persists(self):
        for category in CATEGORIES:
            item = self.new_item(category=category, title="생성 " + category)
            self.assertEqual((item["status"], item["due_time"], item["project"]), ("todo", "18:00", "공통"))
            updated = self.api("PATCH", "/api/items/%d" % item["id"], {
                "status": "done", "assignee_id": 2, "checklist": [{"text": "확인", "done": True}]})["item"]
            self.assertEqual((updated["status"], updated["assignee_name"]), ("done", "기획"))
            # 새 연결(재시작)에서도 남아 있고 시드가 다시 들어가지 않는다.
            again = Database(self.db_path).get_item(item["id"])
            self.assertEqual(again["checklist"], [{"text": "확인", "done": True}])
            self.api("DELETE", "/api/items/%d" % item["id"])
            self.api("GET", "/api/items/%d" % item["id"], expect=404)
        self.assertEqual(len(self.api("GET", "/api/items")["items"]), 13)

    def test_schedule_range(self):
        item = self.new_item(start_date="2026-12-15", due_date="2026-12-20")
        url = "/api/items/%d" % item["id"]
        self.assertEqual(item["start_date"], "2026-12-15")
        self.assertEqual(Database(self.db_path).get_item(item["id"])["start_date"], "2026-12-15")
        updated = self.api("PATCH", url, {"start_date": "2026-12-16"})["item"]
        self.assertEqual(updated["start_date"], "2026-12-16")
        self.api("PATCH", url, {"start_date": "2026-12-21"}, expect=400)
        self.api("PATCH", url, {"due_date": "2026-12-15"}, expect=400)
        self.assertEqual(self.api("GET", url)["item"]["start_date"], "2026-12-16")
        self.assertIsNone(self.api("PATCH", url, {"start_date": ""})["item"]["start_date"])
        self.assertIsNone(self.api("PATCH", url, {"start_date": "2026-12-20"})["item"]["start_date"])
        self.api("PATCH", url, {"start_date": "2026-12-16"})
        self.assertIsNone(self.api("PATCH", url, {"due_date": "2026-12-16"})["item"]["start_date"])

    def test_schedule_range_single_patch(self):
        # 드로어의 rangePatch()는 시작일·마감일을 한 번의 PATCH로 함께 보낸다.
        item = self.new_item(due_date="2026-12-15", due_time="18:00")
        url = "/api/items/%d" % item["id"]
        self.assertIsNone(item["start_date"])
        updated = self.api("PATCH", url, {"start_date": "2026-12-15", "due_date": "2026-12-20"})["item"]
        self.assertEqual((updated["start_date"], updated["due_date"], updated["due_time"]),
                         ("2026-12-15", "2026-12-20", "18:00"))
        # 순서가 뒤집혀 같은 날로 맞춘 경우: 하루 일정으로 정규화된다.
        same = self.api("PATCH", url, {"start_date": "2026-12-22", "due_date": "2026-12-22"})["item"]
        self.assertEqual((same["start_date"], same["due_date"]), (None, "2026-12-22"))
        self.api("PATCH", url, {"start_date": "2026-12-15", "due_date": "2026-12-20"})
        # 역전된 범위는 거부하고 기존 값을 그대로 둔다.
        self.api("PATCH", url, {"start_date": "2026-12-21", "due_date": "2026-12-20"}, expect=400)
        kept = self.api("GET", url)["item"]
        self.assertEqual((kept["start_date"], kept["due_date"]), ("2026-12-15", "2026-12-20"))
        self.assertEqual(Database(self.db_path).get_item(item["id"])["start_date"], "2026-12-15")

    def test_schedule_range_create_validation(self):
        body = {"title": "기간 일정", "category": "dev", "due_date": "2026-12-20"}
        for start in ("2026-12-21", "2026-02-30", "20261215", False):
            with self.subTest(start=start):
                self.api("POST", "/api/items", {**body, "start_date": start}, expect=400)
        for start in ("", None, "2026-12-20"):
            with self.subTest(start=start):
                self.assertIsNone(self.new_item(**body, start_date=start)["start_date"])

    def test_filters(self):
        def titles(query):
            return [i["title"] for i in self.api("GET", "/api/items?" + query)["items"]]
        self.new_item(title="100% 완성", project="특수", assignee_id=3)
        self.assertEqual(titles("q=100%25"), ["100% 완성"])
        self.assertEqual(titles("q=%25%25"), [])
        self.assertEqual(titles("project=%ED%8A%B9%EC%88%98&category=dev&assignee_id=3&status=todo"), ["100% 완성"])
        self.assertEqual(titles("category=upload&project=%ED%8A%B9%EC%88%98"), [])
        self.api("GET", "/api/items?category=nope", expect=400)

    def test_validation(self):
        good = {"title": "일정", "category": "dev", "due_date": "2026-12-20"}
        for bad in ({"title": "  "}, {"title": 3}, {"title": "가" * 101}, {"category": "x"}, {"category": []},
                    {"due_date": "2026-02-30"}, {"due_date": "20261220"}, {"due_time": "25:00"},
                    {"assignee_id": 999}, {"assignee_id": "1"}, {"assignee_id": True}, {"alarm_at": "내일"},
                    {"checklist": ["x"]}, {"status": "nope"}, {"title": "\ud800"}):
            with self.subTest(bad=repr(bad)):
                self.assertIn("error", self.api("POST", "/api/items", {**good, **bad}, 400))
        self.api("PATCH", "/api/items/1", {}, 400)
        self.api("PATCH", "/api/items/9999", {"title": "없음"}, 404)
        self.api("DELETE", "/api/items/9999", expect=404)
        self.assertEqual(self.raw("POST", "/api/items", b"{oops")[0], 400)
        self.assertEqual(self.raw("POST", "/api/items", b"[]")[0], 400)
        self.assertEqual(self.raw("POST", "/api/items", b" " * (300 * 1024))[0], 413)

    def test_sql_text_is_stored_verbatim(self):
        text = "'); DROP TABLE members;-- <script>alert(1)</script>"
        self.assertEqual(self.new_item(title=text)["title"], text)
        self.assertEqual(len(self.api("GET", "/api/members")["members"]), 4)

    def test_comments(self):
        item = self.new_item()
        path = "/api/items/%d/comments" % item["id"]
        comment = self.api("POST", path, {"member_id": 2, "body": "좋아요"}, 201)["comment"]
        self.assertEqual((comment["member_name"], comment["body"]), ("기획", "좋아요"))
        self.assertEqual(len(self.api("GET", path)["comments"]), 1)
        self.api("POST", path, {"member_id": 2, "body": " "}, 400)
        self.api("POST", path, {"body": "누구"}, 400)
        self.api("POST", "/api/items/9999/comments", {"member_id": 1, "body": "x"}, 404)
        self.assertIsNone(comment["sticker"])  # 텍스트만
        self.api("DELETE", "/api/items/%d" % item["id"])
        with sqlite3.connect(str(self.db_path)) as conn:
            left = conn.execute("SELECT COUNT(*) FROM item_comments WHERE item_id = ?", (item["id"],)).fetchone()[0]
        conn.close()
        self.assertEqual(left, 0)

    def test_comment_stickers(self):
        item = self.new_item()
        path = "/api/items/%d/comments" % item["id"]
        only = self.api("POST", path, {"member_id": 2, "sticker": "fox-04"}, 201)["comment"]
        self.assertEqual((only["sticker"], only["body"]), ("fox-04", "(스티커) 여우·메롱"))  # 대체 문구로 채운다
        blank = self.api("POST", path, {"member_id": 2, "body": "  ", "sticker": "cat-13"}, 201)["comment"]
        self.assertEqual(blank["body"], "(스티커) 고양이·무표정")
        both = self.api("POST", path, {"member_id": 3, "body": "좋아요", "sticker": "rabbit-03"}, 201)["comment"]
        self.assertEqual((both["sticker"], both["body"], both["member_name"]), ("rabbit-03", "좋아요", "개발"))
        listed = self.api("GET", path)["comments"]
        self.assertEqual([c["sticker"] for c in listed], ["fox-04", "cat-13", "rabbit-03"])
        rev = self.db.get_rev()
        for bad in ({"member_id": 2}, {"member_id": 2, "body": ""}, {"member_id": 2, "sticker": "dog-01"},
                    {"member_id": 2, "sticker": "cat-14"}, {"member_id": 2, "sticker": ""},
                    {"member_id": 2, "sticker": ["cat-01"]}, {"member_id": 2, "body": "x", "sticker": "CAT-01"},
                    {"sticker": "cat-01"}, {"member_id": 2, "body": "가" * 501, "sticker": "cat-01"}):
            with self.subTest(body=bad):
                self.api("POST", path, bad, 400)
        self.assertEqual(self.db.get_rev(), rev)  # 거절된 요청은 rev를 올리지 않는다
        self.assertEqual(self.api("GET", "/api/items/%d" % item["id"])["item"]["comment_count"], 3)

    def test_members(self):
        member = self.api("POST", "/api/members", {"name": " 새벽 ", "avatar_color": "#2F6260"}, 201)["member"]
        self.assertEqual((member["name"], member["role"]), ("새벽", "팀원"))
        self.api("POST", "/api/members", {"name": "새벽"}, 409)
        self.api("POST", "/api/members", {"name": ""}, 400)
        self.api("POST", "/api/members", {"name": "x", "avatar_color": "red;}"}, 400)

    def test_concurrent_writes(self):
        errors = []

        def work(n):
            try:
                self.new_item(title="동시 %d" % n)
            except BaseException as error:  # 스레드 안의 실패를 본 테스트로 전달
                errors.append(error)
        threads = [threading.Thread(target=work, args=(n,)) for n in range(12)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(errors, [])
        self.assertEqual(len(self.api("GET", "/api/items")["items"]), 25)


class StickerManifestTest(unittest.TestCase):
    def load_builder(self):
        spec = importlib.util.spec_from_file_location("build_stickers", ROOT / "scripts" / "build_stickers.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def test_catalog(self):
        self.assertEqual(len(stickers.KEYS), 65)
        self.assertEqual(len(stickers.KEY_SET), 65)
        self.assertEqual([c for c, _ in stickers.CHARACTERS], ["cat", "owl", "fox", "rabbit", "hamster"])
        for char, _ in stickers.CHARACTERS:
            self.assertEqual(len(stickers.EXPRESSIONS[char]), 13)
            self.assertEqual(stickers.EXPRESSIONS[char][stickers.NEUTRAL - 1], "무표정")
        self.assertEqual(stickers.KEYS[:2], ("cat-01", "cat-02"))
        self.assertEqual(stickers.label("cat-01"), "고양이·눈치")
        self.assertEqual(stickers.label("hamster-12"), "햄스터·눈치보기")
        self.assertEqual(stickers.fallback_text("owl-13"), "(스티커) 부엉이·무표정")
        self.assertEqual(sorted(stickers.source_number(k) for k in stickers.KEYS), list(range(1, 66)))
        self.assertEqual(stickers.source_number("rabbit-01"), 1)
        self.assertEqual(stickers.source_number("cat-01"), 5)
        for bad in ("cat-14", "cat-00", "dog-01", "cat-1", "", "CAT-01"):
            with self.subTest(key=bad), self.assertRaises(KeyError):
                stickers.label(bad)

    def test_assets_and_frontend_list_match_source(self):
        builder = self.load_builder()
        self.assertEqual(builder.check(), [])
        folder = ROOT / "static" / "stickers" / stickers.VERSION
        self.assertEqual(sorted(p.stem for p in folder.glob("*.png")), sorted(stickers.KEYS))
        js = (ROOT / "static" / "stickers.js").read_text(encoding="utf-8")
        self.assertEqual(js, builder.render_js())
        self.assertIn('export const STICKER_VERSION = "%s";' % stickers.VERSION, js)
        self.assertIn('"fox-04": "여우·메롱"', js)


class DayStickerApiTest(ServerCase):
    URL = "/api/day-stickers/2026-12-13"

    def put(self, path, body):
        return self.raw("PUT", path, json.dumps(body).encode(), {"Content-Type": "application/json"})

    def test_put_replace_delete_and_rev(self):
        rev = self.db.get_rev()
        status, raw, headers = self.put(self.URL, {"sticker": "cat-01", "member_id": 2})
        self.assertEqual(status, 200, raw)
        data = json.loads(raw)
        record = data["day_sticker"]
        self.assertEqual((record["target_date"], record["sticker"], record["member_id"]), ("2026-12-13", "cat-01", 2))
        self.assertTrue(record["updated_at"])
        self.assertEqual((data["rev"], headers["X-Sync-Rev"]), (rev + 1, str(rev + 1)))
        # 같은 날짜는 교체(날짜마다 하나), 팀원은 선택
        data = self.api("PUT", self.URL, {"sticker": "owl-13"})
        self.assertEqual((data["day_sticker"]["sticker"], data["day_sticker"]["member_id"], data["rev"]),
                         ("owl-13", None, rev + 2))
        self.api("PUT", "/api/day-stickers/2026-12-01", {"sticker": "hamster-05", "member_id": 1})
        listing = self.api("GET", "/api/day-stickers")["day_stickers"]
        self.assertEqual([(s["target_date"], s["sticker"]) for s in listing],
                         [("2026-12-01", "hamster-05"), ("2026-12-13", "owl-13")])
        # 삭제는 rev를 1 올리고, 없는 스티커 삭제는 rev를 올리지 않는다.
        status, raw, headers = self.raw("DELETE", self.URL)
        self.assertEqual((status, json.loads(raw)), (200, {"deleted": True, "date": "2026-12-13", "rev": rev + 4}))
        self.assertEqual(headers["X-Sync-Rev"], str(rev + 4))
        status, raw, headers = self.raw("DELETE", self.URL)
        self.assertEqual((status, json.loads(raw)), (200, {"deleted": False, "date": "2026-12-13", "rev": rev + 4}))
        self.assertIsNone(headers["X-Sync-Rev"])
        self.assertEqual(self.db.get_rev(), rev + 4)
        self.assertEqual(len(self.api("GET", "/api/day-stickers")["day_stickers"]), 1)

    def test_validation_and_methods(self):
        rev = self.db.get_rev()
        for body in ({}, {"sticker": ""}, {"sticker": None}, {"sticker": "cat-14"}, {"sticker": "dog-01"},
                     {"sticker": "CAT-01"}, {"sticker": ["cat-01"]}, {"sticker": 1},
                     {"sticker": "cat-01", "member_id": 999}, {"sticker": "cat-01", "member_id": "1"}):
            with self.subTest(body=body):
                self.assertEqual(self.put(self.URL, body)[0], 400)
        for path in ("/api/day-stickers/2026-13-01", "/api/day-stickers/2026-02-30", "/api/day-stickers/today",
                     "/api/day-stickers/2026-12-13%2F..", "/api/day-stickers/1999-12-13"):
            with self.subTest(path=path):
                self.assertEqual(self.put(path, {"sticker": "cat-01"})[0], 400)
                self.assertEqual(self.raw("DELETE", path)[0], 400)
        self.assertEqual(self.raw("PUT", self.URL, b"[1]", {"Content-Type": "application/json"})[0], 400)
        self.assertEqual(self.raw("PUT", self.URL, b"{oops", {"Content-Type": "application/json"})[0], 400)
        for method, path in (("POST", self.URL), ("PATCH", self.URL), ("GET", self.URL),
                             ("DELETE", "/api/day-stickers"), ("PUT", "/api/day-stickers")):
            with self.subTest(method=method, path=path):
                self.assertEqual(self.raw(method, path)[0], 405)
        self.assertEqual(self.raw("PUT", "/api/items/1", b"{}", {"Content-Type": "application/json"})[0], 405)
        self.assertEqual(self.db.get_rev(), rev)
        self.assertEqual(self.api("GET", "/api/day-stickers")["day_stickers"], [])
        body = json.dumps({"sticker": "cat-01"}).encode()
        self.assertEqual(self.raw("PUT", self.URL, body, {"Origin": "http://evil.example"})[0], 403)

    def test_bootstrap_and_conditional(self):
        boot = self.api("GET", "/api/bootstrap")
        self.assertEqual(boot["day_stickers"], [])
        rev, day = boot["rev"], boot["devotional"]["date"]
        self.api("PUT", self.URL, {"sticker": "rabbit-07", "member_id": 3})
        changed = self.api("GET", "/api/bootstrap?rev=%d&day=%s" % (rev, day))
        self.assertTrue(changed["changed"])
        self.assertEqual([(s["target_date"], s["sticker"], s["member_id"]) for s in changed["day_stickers"]],
                         [("2026-12-13", "rabbit-07", 3)])
        same = self.api("GET", "/api/bootstrap?rev=%d&day=%s" % (changed["rev"], day))
        self.assertIs(same["changed"], False)

    def test_member_delete_keeps_sticker(self):
        self.api("PUT", self.URL, {"sticker": "fox-10", "member_id": 4})
        with sqlite3.connect(str(self.db_path)) as conn:
            conn.execute("PRAGMA foreign_keys = ON")
            conn.execute("DELETE FROM members WHERE id = 4")
        conn.close()
        listing = self.api("GET", "/api/day-stickers")["day_stickers"]
        self.assertEqual([(s["sticker"], s["member_id"]) for s in listing], [("fox-10", None)])


class SqliteStickerMigrationTest(unittest.TestCase):
    def test_old_database_gets_day_stickers_and_comment_sticker(self):
        if sqlite3.sqlite_version_info < (3, 35):
            self.skipTest("DROP COLUMN needs SQLite 3.35+")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "old.db"
            Database(path)
            with sqlite3.connect(str(path)) as conn:  # 스티커 이전 스키마로 되돌린다
                conn.execute("DROP TABLE day_stickers")
                conn.execute("ALTER TABLE item_comments DROP COLUMN sticker")
                conn.execute("INSERT INTO item_comments (item_id, member_id, body, created_at)"
                             " VALUES (1, 1, '예전 댓글', '2026-12-01T09:00:00')")
                rev = conn.execute("SELECT rev FROM sync_state WHERE id = 1").fetchone()[0]
            conn.close()
            db = Database(path)
            with sqlite3.connect(str(path)) as conn:
                columns = [row[1] for row in conn.execute("PRAGMA table_info(item_comments)")]
                tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
            conn.close()
            self.assertIn("sticker", columns)
            self.assertIn("day_stickers", tables)
            self.assertEqual(db.get_rev(), rev)  # 마이그레이션은 rev를 올리지 않는다
            old = [c for c in db.list_comments(1) if c["body"] == "예전 댓글"]
            self.assertEqual(len(old), 1)
            self.assertIsNone(old[0]["sticker"])
            self.assertEqual(db.set_day_sticker("2026-12-13", {"sticker": "cat-02"})["sticker"], "cat-02")
            self.assertEqual(db.create_comment(1, {"member_id": 1, "sticker": "owl-01"})["body"], "(스티커) 부엉이·방긋")
            Database(path)  # 다시 열어도(이미 최신) 그대로
            self.assertEqual([s["sticker"] for s in db.list_day_stickers()], ["cat-02"])


class AlarmApiTest(ServerCase):
    def due(self):
        return [i["id"] for i in self.api("GET", "/api/alarms/due")["alarms"]]

    def test_due_and_ack(self):
        self.assertEqual(self.due(), [])  # 시드의 지난 알람은 울리지 않는다.
        item = self.new_item(due_date="2026-12-13", due_time="07:35")  # 기본: 30분 전 = 07:05
        later = self.new_item(due_date="2026-12-13", due_time="07:36")
        self.assertEqual(self.due(), [item["id"]])
        self.assertTrue(self.api("POST", "/api/alarms/%d/ack" % item["id"])["item"]["alarm_fired"])
        self.assertEqual(self.due(), [])
        self.set_now("2026-12-13T07:06:00")
        self.assertEqual(self.due(), [later["id"]])
        self.api("PATCH", "/api/items/%d" % later["id"], {"status": "done"})
        self.assertEqual(self.due(), [])
        self.api("POST", "/api/alarms/9999/ack", expect=404)

    def test_rescheduling_rearms(self):
        item = self.new_item(due_date="2026-12-13", due_time="08:00", alarm_at="2026-12-13T07:00")
        url = "/api/items/%d" % item["id"]
        self.api("POST", "/api/alarms/%d/ack" % item["id"])
        self.assertTrue(self.api("PATCH", url, {"title": "이름만 변경"})["item"]["alarm_fired"])
        moved = self.api("PATCH", url, {"due_date": "2026-12-14"})["item"]
        self.assertEqual((moved["alarm_at"], moved["alarm_fired"]), ("2026-12-14T07:00", False))
        self.assertFalse(self.api("PATCH", url, {"alarm_enabled": False})["item"]["alarm_enabled"])
        self.set_now("2026-12-14T09:00:00")
        self.assertNotIn(item["id"], self.due())
        self.api("PATCH", url, {"alarm_enabled": True})
        self.assertIn(item["id"], self.due())


class DevotionalApiTest(ServerCase):
    def test_today_and_calendar(self):
        today = self.api("GET", "/api/devotional/today")
        self.assertEqual((today["date"], today["reading"]["reference"]), ("2026-12-13", "잠언 1:7"))
        self.assertEqual(today["next_alarm_in_seconds"], 86400 - 300)
        self.assertEqual(self.api("GET", "/api/devotional/today?date=2027-01-12")["day_number"], 31)
        self.api("GET", "/api/devotional/today?date=bad", expect=400)
        self.assertEqual(len(self.api("GET", "/api/devotional/calendar")["days"]), 31)

    def test_today_and_bootstrap_include_only_todays_chapter(self):
        today = self.api("GET", "/api/devotional/today")
        self.assertEqual((len(today["reading"]["verses"]), today["verse_count"]), (33, 33))
        boot = self.api("GET", "/api/bootstrap")
        self.assertEqual(len(boot["devotional"]["reading"]["verses"]), 33)
        self.assertFalse(any("verses" in day for day in boot["calendar"]["days"]))
        self.assertEqual(sum(day["verse_count"] for day in boot["calendar"]["days"]), 915)

    def test_chapter_endpoint(self):
        first = self.api("GET", "/api/devotional/chapter/1")
        self.assertEqual((first["chapter"], first["verse_count"], len(first["verses"])), (1, 33, 33))
        last = self.api("GET", "/api/devotional/chapter/31")
        self.assertEqual((last["chapter"], last["theme"], len(last["verses"])), (31, proverbs.READINGS[30]["theme"], 31))
        for path in ("/api/devotional/chapter/0", "/api/devotional/chapter/32", "/api/devotional/chapter/999",
                     "/api/devotional/chapter/x", "/api/devotional/chapter/", "/api/devotional/chapter/1/2"):
            with self.subTest(path=path):
                self.assertEqual(self.raw("GET", path)[0], 404)
        self.assertEqual(self.raw("POST", "/api/devotional/chapter/1", b"{}",
                                  {"Content-Type": "application/json"})[0], 405)

    def test_checkin(self):
        url = "/api/devotional/checkin"
        self.api("POST", url, {"member_id": 2, "note": "감사"}, 201)
        again = self.api("POST", url, {"member_id": 2}, 201)["checkin"]
        self.assertEqual((again["note"], again["target_date"], again["day_number"]), ("감사", "2026-12-13", 1))
        self.api("POST", url, {"member_id": 3}, 201)
        self.assertEqual(len(self.api("GET", "/api/devotional/today")["checkins"]), 2)
        self.assertEqual(self.api("GET", "/api/devotional/calendar")["days"][0]["checkin_count"], 2)
        self.api("POST", url, {"member_id": 2, "target_date": "2026-12-14"}, 400)
        self.api("POST", url, {"member_id": 99}, 400)

    def test_settings(self):
        url = "/api/devotional/settings"
        saved = self.api("PATCH", url, {"alarm_time": "06:30", "start_date": "2026-12-12",
                                        "sound_enabled": False, "auto_loop": False})["settings"]
        self.assertEqual((saved["alarm_time"], saved["sound_enabled"], saved["alarm_enabled"]), ("06:30", False, True))
        self.assertEqual(self.api("GET", "/api/devotional/today")["day_number"], 2)
        self.assertEqual(Database(self.db_path).get_settings()["alarm_time"], "06:30")
        for bad in ({"alarm_time": "7:00"}, {"start_date": "x"}, {"auto_loop": "yes"}, {}):
            self.api("PATCH", url, bad, 400)


class HttpTest(ServerCase):
    def test_static_files(self):
        for path, kind in (("/", "text/html"), ("/styles.css", "text/css"), ("/app.js", "text/javascript"),
                           ("/alarm.js", "text/javascript"), ("/sw.js", "text/javascript"),
                           ("/manifest.json", "application/manifest+json"), ("/icon.svg", "image/svg+xml")):
            status, body, headers = self.raw("GET", path)
            self.assertEqual(status, 200, path)
            self.assertTrue(headers["Content-Type"].startswith(kind) and body)
        json.loads((ROOT / "static" / "manifest.json").read_text(encoding="utf-8"))
        status, body, _ = self.raw("HEAD", "/")
        self.assertEqual((status, body), (200, b""))
        status, body, _ = self.raw("GET", "/healthz")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body.decode("utf-8")), {"ok": True, "storage": "sqlite"})
        self.assertEqual(self.raw("HEAD", "/healthz")[0], 200)

    def test_path_traversal_is_blocked(self):
        for path in ("/../server.py", "/%2e%2e/server.py", "/..%2fserver.py", "/%2e%2e%2fdata%2fproverbs_31.json",
                     "/static/../../server.py", "//etc/passwd", "/%2Fetc%2Fpasswd", "/..%5cserver.py",
                     "/app.js%00.css", "/../static_evil/x.js"):
            with self.subTest(path=path):
                status, body, _ = self.raw("GET", path)
                self.assertEqual(status, 404)
                self.assertNotIn(b"SelahPlanServer", body)

    def test_sticker_assets_are_immutable_and_strict(self):
        status, body, headers = self.raw("GET", "/stickers/v1/cat-01.png")
        self.assertEqual((status, headers["Content-Type"]), (200, "image/png"))
        self.assertEqual(body[:8], b"\x89PNG\r\n\x1a\n")
        self.assertEqual(headers["Cache-Control"], "public, max-age=31536000, immutable")
        self.assertTrue(headers["Content-Security-Policy"])
        self.assertEqual(self.raw("HEAD", "/stickers/v1/hamster-13.png")[0], 200)
        status, _, headers = self.raw("GET", "/stickers.js")
        self.assertEqual((status, headers["Cache-Control"]), (200, "no-cache"))
        self.assertTrue(headers["Content-Type"].startswith("text/javascript"))
        self.assertEqual(self.raw("GET", "/icon-192.png")[2]["Cache-Control"], "public, max-age=86400")
        for path in ("/stickers/v1/cat-14.png", "/stickers/v1/dog-01.png", "/stickers/v2/cat-01.png",
                     "/stickers/v1/CAT-01.png", "/stickers/v1/cat-01.PNG", "/stickers/v1/cat-1.png",
                     "/stickers/v1/", "/stickers/v1", "/stickers/", "/stickers/v1/cat-01.png/",
                     "/stickers/v1/../../server.py", "/stickers/v1/%2e%2e/%2e%2e/server.py",
                     "/stickers/v1/..%2f..%2fserver.py", "/stickers/v1/cat-01.png%00.js",
                     "/stickers/v1/cat-01%2epng", "/stickers/v1/%63at-01.png", "/stickers/v1/./cat-01.png",
                     "/stickers/v1//cat-01.png", "/stickers/v1/cat-01.png.js"):
            with self.subTest(path=path):
                status, body, headers = self.raw("GET", path)
                self.assertEqual(status, 404)
                self.assertNotIn("immutable", headers["Cache-Control"] or "")

    def test_symlink_outside_static_is_blocked(self):
        root = Path(self.tmp.name).resolve() / "static"
        root.mkdir()
        (root / "ok.js").write_text("ok")
        (root / "leak.json").symlink_to(ROOT / "data" / "proverbs_31.json")
        with mock.patch.object(server, "STATIC_ROOT", root):
            self.assertEqual(self.raw("GET", "/ok.js")[0], 200)
            self.assertEqual(self.raw("GET", "/leak.json")[0], 404)

    def test_unknown_routes_and_origin(self):
        self.assertEqual(self.raw("GET", "/api/nope")[0], 404)
        self.assertEqual(self.raw("DELETE", "/api/members")[0], 405)
        self.assertEqual(self.raw("POST", "/")[0], 405)
        body = json.dumps({"name": "침입"}).encode()
        self.assertEqual(self.raw("POST", "/api/members", body, {"Origin": "http://evil.example"})[0], 403)
        self.assertEqual(
            self.raw("POST", "/api/members", body, {"Host": "evil.example", "Origin": "http://evil.example"})[0],
            403,
        )
        own = "http://127.0.0.1:%d" % self.server.server_port
        self.assertEqual(self.raw("POST", "/api/members", body, {"Origin": own})[0], 201)


class SseTest(ServerCase):
    def setUp(self):
        super().setUp()
        self.conn = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        self.addCleanup(self.conn.close)
        self.conn.request("GET", "/api/events")
        self.stream = self.conn.getresponse()
        self.assertTrue(self.stream.headers["Content-Type"].startswith("text/event-stream"))
        self.assertEqual(self.next_event()[0], "connected")

    def next_event(self):
        name = None
        while True:
            line = self.stream.readline().decode().rstrip("\n")
            if line.startswith("event: "):
                name = line[7:]
            elif line.startswith("data: "):
                return name, json.loads(line[6:])

    def expect(self, name):
        while True:
            event, data = self.next_event()
            if event != "heartbeat":
                self.assertEqual(event, name)
                return data

    def test_changes_are_broadcast(self):
        item = self.new_item(title="실시간")
        self.assertEqual(self.expect("item_created")["item"]["title"], "실시간")
        url = "/api/items/%d" % item["id"]
        self.api("PATCH", url, {"status": "review"})
        self.assertEqual(self.expect("item_updated")["item"]["status"], "review")
        self.api("POST", url + "/comments", {"member_id": 1, "body": "댓글"}, 201)
        self.assertEqual(self.expect("comment_created")["comment"]["body"], "댓글")
        self.api("POST", "/api/alarms/%d/ack" % item["id"])
        self.assertTrue(self.expect("item_updated")["item"]["alarm_fired"])
        self.api("DELETE", url)
        self.assertEqual(self.expect("item_deleted")["id"], item["id"])
        self.api("PATCH", "/api/devotional/settings", {"alarm_time": "06:50"})
        self.assertEqual(self.expect("settings_updated")["settings"]["alarm_time"], "06:50")
        self.api("POST", "/api/devotional/checkin", {"member_id": 1}, 201)
        self.assertEqual(self.expect("devotional_checked_in")["checkin"]["member_name"], "리더")
        self.api("POST", "/api/members", {"name": "새벽"}, 201)
        self.assertEqual(self.expect("member_created")["member"]["name"], "새벽")

    def test_day_sticker_events(self):
        put = self.api("PUT", "/api/day-stickers/2026-12-13", {"sticker": "cat-07", "member_id": 1})
        event = self.expect("day_sticker_updated")
        self.assertEqual(event, {"day_sticker": put["day_sticker"], "rev": put["rev"]})
        self.api("DELETE", "/api/day-stickers/2026-12-13")
        self.assertEqual(self.expect("day_sticker_deleted"), {"date": "2026-12-13", "rev": put["rev"] + 1})
        # 없는 스티커 삭제·잘못된 요청은 방송하지 않는다: 다음 이벤트는 바로 다음 변경이다.
        self.api("DELETE", "/api/day-stickers/2026-12-13")
        self.api("PUT", "/api/day-stickers/2026-12-13", {"sticker": "nope"}, 400)
        self.api("PUT", "/api/day-stickers/2026-12-14", {"sticker": "fox-01"})
        self.assertEqual(self.expect("day_sticker_updated")["day_sticker"]["target_date"], "2026-12-14")
        item = self.new_item()
        self.expect("item_created")
        self.api("POST", "/api/items/%d/comments" % item["id"], {"member_id": 1, "sticker": "owl-09"}, 201)
        comment = self.expect("comment_created")["comment"]
        self.assertEqual((comment["sticker"], comment["body"]), ("owl-09", "(스티커) 부엉이·궁금"))

    def test_heartbeat(self):
        self.assertEqual(self.next_event()[0], "heartbeat")


class BrokerTest(unittest.TestCase):
    def test_slow_subscriber_is_dropped(self):
        broker = Broker(max_pending=2)
        slow = broker.subscribe()
        for n in range(4):
            broker.publish("x", {"n": n})
        self.assertEqual(broker.subscriber_count, 0)
        self.assertIsNotNone(slow.get_nowait())
        self.assertIsNotNone(slow.get_nowait())
        self.assertIsNone(slow.get_nowait())


class AlarmScriptTest(unittest.TestCase):
    def run_script(self, *args, **env):
        with tempfile.TemporaryDirectory() as tmp:
            full = {**os.environ, "SELAHPLAN_DB_PATH": str(Path(tmp) / "none.db"), "PYTHONIOENCODING": "utf-8", **env}
            full.pop("SELAHPLAN_WEBHOOK_URL", None)
            return subprocess.run([sys.executable, str(ROOT / "scripts" / "proverbs_alarm.py"), *args],
                                  env=full, capture_output=True, encoding="utf-8", timeout=30)

    def test_dry_run(self):
        for day, reference in (("2026-12-13", "잠언 1:7"), ("2027-01-12", "잠언 31:25-26"), ("2027-01-13", "잠언 1:7")):
            result = self.run_script("--dry-run", "--date", day)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("[dry-run] " + day, result.stdout)
            self.assertIn(reference, result.stdout)

    def test_does_not_send_before_start(self):
        result = self.run_script(SELAHPLAN_NOW="2026-12-11T07:00:00")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("보내지 않습니다", result.stdout)

    def test_uses_saved_settings_and_prints_plist(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / "s.db")
            Database(path).update_settings({"start_date": "2026-12-12", "alarm_time": "06:40"})
            result = self.run_script("--dry-run", "--date", "2026-12-13", SELAHPLAN_DB_PATH=path)
            self.assertIn("06:40 오늘의 잠언 · 잠언 2:6", result.stdout)
            plist = plistlib.loads(self.run_script("--print-launchd", SELAHPLAN_DB_PATH=path, TZ="Asia/Seoul").stdout.encode())
            self.assertEqual(plist["StartCalendarInterval"], {"Hour": 6, "Minute": 40})
            utc = plistlib.loads(self.run_script("--print-launchd", SELAHPLAN_DB_PATH=path, TZ="UTC").stdout.encode())
            self.assertEqual(utc["StartCalendarInterval"], {"Hour": 21, "Minute": 40})
            self.assertTrue(Path(plist["ProgramArguments"][1]).is_file())

    def test_webhook(self):
        from scripts import proverbs_alarm
        received = []

        class Hook(BaseHTTPRequestHandler):
            def do_POST(self):
                received.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
                self.send_response(204)
                self.end_headers()

            def log_message(self, *args):
                pass
        hook = HTTPServer(("127.0.0.1", 0), Hook)
        self.addCleanup(hook.server_close)
        threading.Thread(target=hook.handle_request, daemon=True).start()
        proverbs_alarm.send_webhook("http://127.0.0.1:%d/" % hook.server_port, "잠언 1:7")
        self.assertEqual(received, [{"text": "잠언 1:7"}])
        with self.assertRaises(ValueError):
            proverbs_alarm.send_webhook("file:///etc/passwd", "x")


class VercelAndPostgresTest(unittest.TestCase):
    def test_sql_translation_and_url_detection(self):
        from app import db as db_mod
        self.assertEqual(
            db_mod._translate_sql_to_pg("SELECT * FROM items WHERE a = ? AND b LIKE '%?%' AND c = ?"),
            "SELECT * FROM items WHERE a = %s AND b LIKE '%?%' AND c = %s",
        )
        self.assertEqual(
            db_mod._translate_sql_to_pg("SELECT 10 % 3, ?"),
            "SELECT 10 %% 3, %s",
        )
        self.assertEqual(
            db_mod._normalize_pg_url("postgres://user:pw@ep.neon.tech/neondb?sslmode=require"),
            "postgresql://user:pw@ep.neon.tech/neondb?sslmode=require",
        )
        with mock.patch.dict(os.environ, {"DATABASE_URL": "postgresql://u:p@host/db"}, clear=False):
            self.assertEqual(db_mod._detect_postgres_url(), "postgresql://u:p@host/db")
            self.assertIsNone(db_mod._detect_postgres_url("/tmp/explicit.db"))

    def test_vercel_handler_poll_mode_and_origin(self):
        from api import index as vercel_api
        with tempfile.TemporaryDirectory() as tmp:
            db_path = str(Path(tmp) / "vercel.db")
            test_db = Database(db_path)
            with mock.patch.dict(os.environ, {"VERCEL": "1"}, clear=False), \
                 mock.patch.object(server, "_LAZY_DB", test_db):
                srv = HTTPServer(("127.0.0.1", 0), vercel_api.handler)
                self.addCleanup(srv.server_close)
                thread = threading.Thread(target=srv.serve_forever, daemon=True)
                thread.start()
                self.addCleanup(srv.shutdown)

                conn = http.client.HTTPConnection("127.0.0.1", srv.server_port, timeout=5)
                self.addCleanup(conn.close)

                conn.request("GET", "/healthz", headers={"Host": "selahplan.vercel.app"})
                res = conn.getresponse()
                self.assertEqual(res.status, 200)
                self.assertEqual(json.loads(res.read().decode()), {"ok": True, "storage": "sqlite"})

                conn.request("GET", "/api/index.py?__vercel_path=/healthz", headers={"Host": "selahplan.vercel.app"})
                res = conn.getresponse()
                self.assertEqual(res.status, 200)
                self.assertEqual(json.loads(res.read().decode()), {"ok": True, "storage": "sqlite"})

                conn.request(
                    "GET",
                    "/api/index.py?__vercel_path=/api/items&category=upload",
                    headers={"Host": "selahplan.vercel.app"},
                )
                res = conn.getresponse()
                self.assertEqual(res.status, 200)
                items_payload = json.loads(res.read().decode())
                self.assertTrue(items_payload["items"])
                self.assertTrue(all(i["category"] == "upload" for i in items_payload["items"]))

                conn.request("GET", "/api/bootstrap", headers={"Host": "selahplan.vercel.app"})
                res = conn.getresponse()
                self.assertEqual(res.status, 200)
                boot = json.loads(res.read().decode())
                self.assertEqual(boot["sync_mode"], "poll")
                self.assertEqual(boot["storage"], "sqlite")

                conn.request("GET", "/", headers={"Host": "selahplan.vercel.app"})
                res = conn.getresponse()
                self.assertEqual(res.status, 200)
                self.assertIn(b"JenfloxPlan", res.read())

                sticker = json.dumps({"sticker": "cat-03"}).encode()
                conn.request("PUT", "/api/day-stickers/2026-12-13", body=sticker, headers={
                    "Host": "selahplan.vercel.app",
                    "Origin": "https://selahplan.vercel.app",
                    "Content-Type": "application/json",
                })
                res = conn.getresponse()
                self.assertEqual(res.status, 200)
                self.assertEqual(json.loads(res.read().decode())["day_sticker"]["sticker"], "cat-03")
                conn.request("PUT", "/api/day-stickers/2026-12-13", body=sticker, headers={
                    "Host": "selahplan.vercel.app",
                    "Origin": "https://evil.example",
                    "Content-Type": "application/json",
                })
                res = conn.getresponse()
                self.assertEqual(res.status, 403)
                res.read()
                conn.request("DELETE", "/api/index.py?__vercel_path=/api/day-stickers/2026-12-13", headers={
                    "Host": "selahplan.vercel.app",
                    "Origin": "https://selahplan.vercel.app",
                })
                res = conn.getresponse()
                self.assertEqual(res.status, 200)
                self.assertIs(json.loads(res.read().decode())["deleted"], True)
                conn.request("GET", "/stickers/v1/fox-01.png", headers={"Host": "selahplan.vercel.app"})
                res = conn.getresponse()
                self.assertEqual((res.status, res.headers["Cache-Control"]), (200, "public, max-age=31536000, immutable"))
                res.read()

                body = json.dumps({"name": "클라우드"}).encode()
                conn.request("POST", "/api/members", body=body, headers={
                    "Host": "selahplan.vercel.app",
                    "Origin": "https://selahplan.vercel.app",
                    "Content-Type": "application/json",
                })
                res = conn.getresponse()
                self.assertEqual(res.status, 201)
                res.read()

                conn.request("POST", "/api/members", body=body, headers={
                    "Host": "selahplan.vercel.app",
                    "Origin": "https://evil.example",
                    "Content-Type": "application/json",
                })
                res = conn.getresponse()
                self.assertEqual(res.status, 403)
                res.read()



class SyncRevTest(ServerCase):
    def write(self, method, path, body=None):
        data = None if body is None else json.dumps(body).encode()
        return self.raw(method, path, data, {"Content-Type": "application/json"})

    def test_rev_increments_only_on_successful_writes(self):
        start = self.db.get_rev()
        status, _, headers = self.write("POST", "/api/items", {"title": "rev", "category": "dev", "due_date": "2026-12-20"})
        self.assertEqual(status, 201)
        self.assertEqual(self.db.get_rev(), start + 1)
        self.assertEqual(headers["X-Sync-Rev"], str(start + 1))
        # 트랜잭션 안에서 실패한 검증(없는 담당자)과 변경 없음은 rev를 올리지 않는다.
        for method, path, body in (("POST", "/api/items", {"title": "x", "category": "dev", "due_date": "2026-12-20", "assignee_id": 999}),
                                   ("PATCH", "/api/items/1", {}),
                                   ("PATCH", "/api/items/1", {"assignee_id": 999}),
                                   ("DELETE", "/api/items/9999", None),
                                   ("POST", "/api/members", {"name": "리더"})):
            with self.subTest(method=method, body=body):
                status, _, headers = self.write(method, path, body)
                self.assertGreaterEqual(status, 400)
                self.assertIsNone(headers["X-Sync-Rev"])
                self.assertEqual(self.db.get_rev(), start + 1)
        self.api("POST", "/api/devotional/checkin", {"member_id": 1}, 201)
        self.api("PATCH", "/api/devotional/settings", {"alarm_time": "06:45"})
        self.assertEqual(self.db.get_rev(), start + 3)

    def test_conditional_bootstrap(self):
        full = self.api("GET", "/api/bootstrap")
        self.assertTrue(full["changed"])
        rev, day = full["rev"], full["devotional"]["date"]
        self.assertEqual(day, "2026-12-13")
        same = self.api("GET", "/api/bootstrap?rev=%d&day=%s" % (rev, day))
        self.assertEqual(set(same), {"changed", "rev", "server_time"})
        self.assertEqual((same["changed"], same["rev"]), (False, rev))
        # 변경이 있으면 전체 응답
        self.new_item(title="변경")
        changed = self.api("GET", "/api/bootstrap?rev=%d&day=%s" % (rev, day))
        self.assertTrue(changed["changed"])
        self.assertEqual(changed["rev"], rev + 1)
        self.assertIn("변경", [i["title"] for i in changed["items"]])
        self.assertEqual(changed["checkins"], changed["devotional"]["checkins"])
        # 날짜가 다르면 rev가 같아도 전체 응답
        stale_day = self.api("GET", "/api/bootstrap?rev=%d&day=2026-12-12" % changed["rev"])
        self.assertTrue(stale_day["changed"])
        self.assertEqual(len(stale_day["calendar"]["days"]), 31)

    def test_bootstrap_matches_standalone_endpoints(self):
        self.api("POST", "/api/devotional/checkin", {"member_id": 2, "note": "감사"}, 201)
        boot = self.api("GET", "/api/bootstrap")
        today = self.api("GET", "/api/devotional/today")
        calendar = self.api("GET", "/api/devotional/calendar")
        self.assertEqual(boot["calendar"], calendar)
        for key in ("date", "day_number", "checkins", "settings", "reading"):
            self.assertEqual(boot["devotional"][key], today[key])
        counts = {i["id"]: i["comment_count"] for i in boot["items"]}
        self.assertEqual(counts[1], 1)
        self.assertEqual(self.api("GET", "/api/items/1")["item"]["comment_count"], 1)

    def test_explicit_alarm_far_before_due_is_not_dropped(self):
        far = self.new_item(due_date="2026-12-30", due_time="18:00", alarm_at="2026-12-13T07:00")
        near = self.new_item(due_date="2026-12-14", due_time="00:10")  # 기본 알람 12-13 23:40
        ids = [i["id"] for i in self.api("GET", "/api/alarms/due")["alarms"]]
        self.assertIn(far["id"], ids)
        self.assertNotIn(near["id"], ids)
        self.set_now("2026-12-13T23:41:00")
        ids = [i["id"] for i in self.api("GET", "/api/alarms/due")["alarms"]]
        self.assertIn(near["id"], ids)


class StaticCacheHeaderTest(ServerCase):
    def test_cdn_header_only_on_vercel(self):
        _, _, headers = self.raw("GET", "/app.js")
        self.assertIsNone(headers["Vercel-CDN-Cache-Control"])
        with mock.patch.dict(os.environ, {"VERCEL": "1"}):
            _, _, headers = self.raw("GET", "/app.js", headers={"Host": "x.vercel.app"})
        self.assertEqual(headers["Vercel-CDN-Cache-Control"], "public, s-maxage=86400, stale-while-revalidate=604800")
        self.assertEqual(headers["Cache-Control"], "no-cache")
        self.assertTrue(headers["Content-Security-Policy"])


class _FakeOperationalError(Exception):
    pass


class _FakeInterfaceError(Exception):
    pass


class _FakeServer:
    def __init__(self, ready=True):
        self.ready = ready
        self.rev = 0
        self.statements = []
        self.connections = []


class _FakeCursor:
    def __init__(self, conn):
        self.conn = conn
        self.rows = []
        self.rowcount = 0

    def execute(self, sql, params=None):
        conn, server = self.conn, self.conn.server
        if conn.closed:
            raise _FakeInterfaceError("connection already closed")
        if conn.fail_next:
            error, conn.fail_next = conn.fail_next, None
            conn.closed = 1
            raise error("server closed the connection unexpectedly")
        server.statements.append(sql)
        self.rows = []
        if "to_regclass" in sql:
            self.rows = [{"reg": "sync_state" if server.ready else None,
                          "day_stickers": "day_stickers" if server.ready else None,
                          "start_date": "start_date" if server.ready else None,
                          "sticker": "sticker" if server.ready else None}]
        elif sql.startswith("CREATE TABLE IF NOT EXISTS sync_state"):
            conn.pending_ready = True
        elif sql.startswith("UPDATE sync_state"):
            conn.pending_rev = (conn.pending_rev or server.rev) + 1
            self.rows = [{"rev": conn.pending_rev}]
        elif sql.startswith("SELECT rev FROM sync_state"):
            self.rows = [{"rev": server.rev}]
        elif sql.startswith("SELECT * FROM members"):
            self.rows = [{"id": 1, "name": "리더"}]
        elif "devotional_settings" in sql and sql.startswith("INSERT"):
            pass
        elif sql.startswith("SELECT 1 FROM members"):
            self.rows = [{"x": 1}]

    def fetchone(self):
        return self.rows[0] if self.rows else None

    def fetchall(self):
        return list(self.rows)


class _FakeConn:
    def __init__(self, server):
        self.server = server
        self.autocommit = False
        self.closed = 0
        self.fail_next = None
        self.fail_commit = None
        self.commits = 0
        self.pending_rev = None
        self.pending_ready = False

    def cursor(self, cursor_factory=None):
        return _FakeCursor(self)

    def commit(self):
        self.commits += 1
        if self.fail_commit:
            error, self.fail_commit = self.fail_commit, None
            self.closed = 1
            raise error("connection lost during commit")
        if self.pending_rev is not None:
            self.server.rev = self.pending_rev
        if self.pending_ready:
            self.server.ready = True
        self.pending_rev, self.pending_ready = None, False

    def rollback(self):
        if self.closed:
            raise _FakeInterfaceError("closed")
        self.pending_rev, self.pending_ready = None, False

    def close(self):
        self.closed = 1


class _FakeDriver:
    OperationalError = _FakeOperationalError
    InterfaceError = _FakeInterfaceError

    def __init__(self, server):
        self.server = server
        self.connect_kwargs = []

    def connect(self, url, **kwargs):
        self.connect_kwargs.append(kwargs)
        conn = _FakeConn(self.server)
        self.server.connections.append(conn)
        return conn


class PgPoolTest(unittest.TestCase):
    def make(self, ready=True):
        from app import db as db_mod
        self.server = _FakeServer(ready)
        self.driver = _FakeDriver(self.server)
        patcher = mock.patch.object(db_mod, "_load_pg_driver", return_value=("psycopg2", self.driver, None))
        patcher.start()
        self.addCleanup(patcher.stop)
        db = Database("postgresql://u:p@host/db")
        self.addCleanup(db.close)
        return db

    def test_lazy_init_and_probe_skip(self):
        db = self.make(ready=True)
        self.assertEqual(self.server.connections, [])  # 생성자는 DB I/O를 하지 않는다
        self.assertEqual(db.get_rev(), 0)
        self.assertEqual(db.list_members(), [{"id": 1, "name": "리더"}])
        self.assertEqual(len(self.server.connections), 1)  # 연결 재사용
        joined = "\n".join(self.server.statements)
        self.assertEqual(sum("to_regclass" in s for s in self.server.statements), 1)  # 프로브 1회
        self.assertNotIn("pg_advisory", joined)
        self.assertNotIn("CREATE", joined)
        kwargs = self.driver.connect_kwargs[0]
        self.assertEqual((kwargs["connect_timeout"], kwargs["keepalives"], kwargs["keepalives_idle"],
                          kwargs["keepalives_interval"], kwargs["keepalives_count"]), (5, 1, 30, 10, 3))
        self.assertTrue(self.server.connections[0].autocommit)  # 읽기는 autocommit

    def test_missing_sync_state_runs_migration_once(self):
        db = self.make(ready=False)
        db.get_rev()
        db.get_rev()
        joined = "\n".join(self.server.statements)
        self.assertEqual(sum("to_regclass" in s for s in self.server.statements), 1)  # 프로브 1회
        self.assertEqual(joined.count("pg_advisory_xact_lock"), 1)
        self.assertIn("CREATE TABLE IF NOT EXISTS sync_state", joined)
        self.assertIn("idx_items_alarm", joined)
        self.assertTrue(self.server.ready)
        self.assertEqual(self.server.connections[0].commits, 1)

    def test_write_bumps_rev_and_sets_thread_local(self):
        db = self.make()
        seen = []

        def fn(conn):
            seen.append(conn._raw.autocommit)
            return "ok"
        self.assertEqual(db._transact(fn), "ok")
        self.assertEqual(seen, [False])  # 쓰기는 트랜잭션
        self.assertEqual((self.server.rev, db.last_write_rev()), (1, 1))

        def bad(conn):
            from app.db import ValidationError
            raise ValidationError("x")
        db.clear_last_write_rev()
        with self.assertRaises(Exception):
            db._transact(bad)
        self.assertEqual((self.server.rev, db.last_write_rev()), (1, None))
        self.assertEqual(len(self.server.connections), 1)  # 검증 실패는 연결을 버리지 않는다

    def test_dead_pooled_connection_is_replaced_once(self):
        db = self.make()
        db.get_rev()
        first = self.server.connections[0]
        first.fail_next = _FakeOperationalError
        self.assertEqual(db.get_rev(), 0)
        self.assertEqual(len(self.server.connections), 2)
        self.assertTrue(first.closed)
        self.assertEqual(db._pool.idle_count, 1)
        # 재시도도 실패하면 그대로 올린다(무한 재시도 없음).
        calls = []

        def always_dead(conn):
            calls.append(1)
            raise _FakeOperationalError("down")
        with self.assertRaises(_FakeOperationalError):
            db._transact(always_dead)
        self.assertEqual(len(calls), 2)
        self.assertEqual(self.server.rev, 0)

    def test_error_before_commit_retries_write(self):
        db = self.make()
        calls = []

        def flaky(conn):
            calls.append(1)
            if len(calls) == 1:
                raise _FakeOperationalError("SSL connection has been closed unexpectedly")
            return "saved"
        self.assertEqual(db._transact(flaky), "saved")
        self.assertEqual((len(calls), self.server.rev), (2, 1))

    def test_commit_error_is_never_retried(self):
        db = self.make()
        db.get_rev()
        conn = self.server.connections[0]
        conn.fail_commit = _FakeOperationalError
        calls = []
        with self.assertRaises(_FakeOperationalError):
            db._transact(lambda c: calls.append(1))
        self.assertEqual((len(calls), conn.commits), (1, 1))
        self.assertEqual(len(self.server.connections), 1)
        self.assertEqual(db._pool.idle_count, 0)  # 죽은 연결은 풀로 돌아가지 않는다

    def test_pool_waits_when_exhausted(self):
        db = self.make()
        a = db._pool.acquire()
        b = db._pool.acquire()
        result = []
        worker = threading.Thread(target=lambda: result.append(db.list_members()))
        worker.start()
        worker.join(0.2)
        self.assertTrue(worker.is_alive())  # 최대 2개: 반납될 때까지 기다린다
        db._pool.release(a)
        worker.join(2)
        self.assertFalse(worker.is_alive())
        self.assertEqual(result, [[{"id": 1, "name": "리더"}]])
        self.assertEqual(len(self.server.connections), 2)
        db._pool.release(b)

    def test_idle_connections_expire(self):
        db = self.make()
        clock = [1000.0]
        db._pool._clock = lambda: clock[0]
        db.get_rev()
        clock[0] += 241
        db.get_rev()
        self.assertEqual(len(self.server.connections), 2)
        self.assertTrue(self.server.connections[0].closed)

    def test_session_reuses_one_connection(self):
        db = self.make()
        with db.session():
            db.get_rev()
            db.list_members()
            db._transact(lambda c: None)
            db.get_rev()
            self.assertEqual(db._pool.idle_count, 0)
        self.assertEqual(len(self.server.connections), 1)
        self.assertEqual(db._pool.idle_count, 1)
        self.assertTrue(self.server.connections[0].autocommit)


class EphemeralStorageTest(unittest.TestCase):
    """Vercel에서 DATABASE_URL이 빠지면 /tmp SQLite를 임시 저장소로 표시하고 경고한다."""

    NO_DB_ENV = ("DATABASE_URL", "POSTGRES_URL", "NEON_DATABASE_URL", "SELAHPLAN_DB_PATH")

    def setUp(self):
        from app import db as db_mod
        self.db_mod = db_mod
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        env = {k: v for k, v in os.environ.items() if k not in self.NO_DB_ENV}
        env["VERCEL"] = "1"
        patcher = mock.patch.dict(os.environ, env, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        tmp_db = mock.patch.object(db_mod, "VERCEL_TMP_DB", Path(self.tmp.name) / "tmp-selahplan.db")
        tmp_db.start()
        self.addCleanup(tmp_db.stop)

    def make_default(self):
        stderr = mock.patch("sys.stderr", new_callable=__import__("io").StringIO)
        captured = stderr.start()
        self.addCleanup(stderr.stop)
        database = Database()
        return database, captured.getvalue()

    def test_missing_database_url_is_ephemeral_with_stderr_warning(self):
        database, err = self.make_default()
        self.assertTrue(database.ephemeral)
        self.assertEqual(database.backend, "sqlite")
        self.assertEqual(database.path, self.db_mod.VERCEL_TMP_DB)
        self.assertIn("DATABASE_URL", err)
        self.assertEqual(server.storage_warning(database), "ephemeral")

    def test_explicit_path_and_env_path_are_not_ephemeral(self):
        explicit = Database(Path(self.tmp.name) / "explicit.db")
        self.assertFalse(explicit.ephemeral)
        with mock.patch.dict(os.environ, {"SELAHPLAN_DB_PATH": str(Path(self.tmp.name) / "env.db")}):
            self.assertFalse(Database().ephemeral)
        self.assertIsNone(server.storage_warning(explicit))

    def test_not_ephemeral_outside_vercel(self):
        with mock.patch.dict(os.environ, {"SELAHPLAN_DB_PATH": str(Path(self.tmp.name) / "local.db")}):
            os.environ.pop("VERCEL")
            self.assertFalse(Database().ephemeral)

    def test_postgres_url_is_not_ephemeral(self):
        import types
        fake = ("psycopg2", types.SimpleNamespace(), None)
        with mock.patch.object(self.db_mod, "_load_pg_driver", lambda: fake), \
                mock.patch.dict(os.environ, {"DATABASE_URL": "postgresql://u:p@host/db"}):
            database = Database()
        self.assertEqual(database.backend, "postgres")
        self.assertFalse(database.ephemeral)

    def serve(self, database):
        srv = server.SelahPlanServer(("127.0.0.1", 0), database, heartbeat=0.2)
        thread = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        thread.start()

        def stop():
            srv.shutdown()
            srv.server_close()
            thread.join()
        self.addCleanup(stop)

        def get(path):
            conn = http.client.HTTPConnection("127.0.0.1", srv.server_port, timeout=5)
            try:
                conn.request("GET", path)
                res = conn.getresponse()
                return res.status, json.loads(res.read())
            finally:
                conn.close()
        return get

    def test_healthz_and_bootstrap_report_warning(self):
        database, _ = self.make_default()
        get = self.serve(database)
        status, health = get("/healthz")
        self.assertEqual(status, 200)
        self.assertEqual(health["ok"], True)
        self.assertEqual(health["storage"], "sqlite")
        self.assertIs(health["ephemeral"], True)
        self.assertEqual(health["warning"], self.db_mod.EPHEMERAL_WARNING)
        status, boot = get("/api/bootstrap")
        self.assertEqual(status, 200)
        self.assertEqual(boot["storage_warning"], "ephemeral")
        status, same = get("/api/bootstrap?rev=%d&day=%s" % (boot["rev"], boot["devotional"]["date"]))
        self.assertEqual(status, 200)
        self.assertIs(same["changed"], False)
        self.assertEqual(same["storage_warning"], "ephemeral")

    def test_no_warning_keys_for_durable_storage(self):
        get = self.serve(Database(Path(self.tmp.name) / "durable.db"))
        self.assertEqual(get("/healthz"), (200, {"ok": True, "storage": "sqlite"}))
        _, boot = get("/api/bootstrap")
        self.assertNotIn("storage_warning", boot)
        _, same = get("/api/bootstrap?rev=%d&day=%s" % (boot["rev"], boot["devotional"]["date"]))
        self.assertIs(same["changed"], False)
        self.assertNotIn("storage_warning", same)


class RobotsTest(ServerCase):
    def test_robots_txt_disallows_everything(self):
        status, body, headers = self.raw("GET", "/robots.txt")
        self.assertEqual(status, 200)
        self.assertTrue(headers["Content-Type"].startswith("text/plain"))
        self.assertIn("Disallow: /", body.decode())
        self.assertIn("User-agent: *", body.decode())

    def test_index_is_noindex_and_headers_carry_robots_tag(self):
        status, body, headers = self.raw("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn(b'<meta name="robots" content="noindex, nofollow">', body)
        self.assertEqual(headers["X-Robots-Tag"], "noindex, nofollow")
        for path in ("/api/items", "/healthz", "/robots.txt"):
            self.assertEqual(self.raw("GET", path)[2]["X-Robots-Tag"], "noindex, nofollow", path)


class AccessGateTest(ServerCase):
    CODE = "team-code-1234567"

    def enable(self, code=CODE):
        patcher = mock.patch.dict(os.environ, {"TEAM_ACCESS_CODE": code})
        patcher.start()
        self.addCleanup(patcher.stop)

    def login(self, code=CODE, headers=None):
        body = json.dumps({"code": code}).encode()
        return self.raw("POST", "/api/access", body, {"Content-Type": "application/json", **(headers or {})})

    def cookie_from(self, headers):
        raw = headers["Set-Cookie"]
        return raw.split(";", 1)[0]

    def test_gate_off_keeps_existing_behavior(self):
        self.assertEqual(self.raw("GET", "/api/items")[0], 200)
        boot = self.api("GET", "/api/bootstrap")
        self.assertIs(boot["access_required"], False)
        status, body, headers = self.login("anything")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body), {"ok": True, "required": False})
        self.assertIsNone(headers["Set-Cookie"])
        self.api("POST", "/api/members", {"name": "게이트없음"}, 201)

    def test_unauthenticated_api_is_401(self):
        self.enable()
        for method, path in (("GET", "/api/bootstrap"), ("GET", "/api/items"), ("GET", "/api/events")):
            status, body, _ = self.raw(method, path)
            self.assertEqual(status, 401, path)
            self.assertEqual(json.loads(body)["error"], "입장 코드가 필요합니다.")
        body = json.dumps({"name": "침입자"}).encode()
        self.assertEqual(self.raw("POST", "/api/members", body, {"Content-Type": "application/json"})[0], 401)
        self.assertFalse(any(m["name"] == "침입자" for m in self.db.list_members()))

    def test_public_paths_stay_open(self):
        self.enable()
        for path in ("/", "/app.js", "/robots.txt", "/healthz", "/stickers.js", "/stickers/v1/cat-01.png"):
            self.assertEqual(self.raw("GET", path)[0], 200, path)

    def test_chapter_requires_access(self):
        self.enable()
        status, body, _ = self.raw("GET", "/api/devotional/chapter/1")
        self.assertEqual(status, 401)
        self.assertNotIn("verses", json.loads(body))
        pair = self.cookie_from(self.login()[2])
        status, body, _ = self.raw("GET", "/api/devotional/chapter/1", headers={"Cookie": pair})
        self.assertEqual(status, 200)
        self.assertEqual(len(json.loads(body)["verses"]), 33)
        self.assertEqual(self.raw("GET", "/api/devotional/chapter/32", headers={"Cookie": pair})[0], 404)

    def test_day_stickers_require_access(self):
        self.enable()
        body = json.dumps({"sticker": "cat-01"}).encode()
        for method, path, data in (("GET", "/api/day-stickers", None),
                                   ("PUT", "/api/day-stickers/2026-12-13", body),
                                   ("DELETE", "/api/day-stickers/2026-12-13", None)):
            with self.subTest(method=method):
                self.assertEqual(self.raw(method, path, data, {"Content-Type": "application/json"})[0], 401)
        self.assertEqual(self.db.list_day_stickers(), [])
        pair = self.cookie_from(self.login()[2])
        status, _, _ = self.raw("PUT", "/api/day-stickers/2026-12-13", body,
                                {"Content-Type": "application/json", "Cookie": pair})
        self.assertEqual(status, 200)
        self.assertEqual([s["sticker"] for s in self.db.list_day_stickers()], ["cat-01"])

    def test_wrong_code_bad_type_and_cross_origin_are_rejected(self):
        self.enable()
        with mock.patch.object(server.time, "sleep") as sleep:
            status, _, headers = self.login("wrong-code")
            self.assertEqual(status, 403)
            self.assertIsNone(headers["Set-Cookie"])
            sleep.assert_called_once_with(0.4)
            body = json.dumps({"code": 12345}).encode()
            self.assertEqual(self.raw("POST", "/api/access", body, {"Content-Type": "application/json"})[0], 403)
        self.assertEqual(self.raw("POST", "/api/access", b"{oops", {"Content-Type": "application/json"})[0], 400)
        status, _, headers = self.login(headers={"Origin": "https://evil.example"})
        self.assertEqual(status, 403)
        self.assertIsNone(headers["Set-Cookie"])
        self.assertEqual(self.raw("GET", "/api/access")[0], 405)

    def test_cookie_issued_and_accepted(self):
        self.enable()
        status, body, headers = self.login()
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body), {"ok": True, "required": True})
        cookie = headers["Set-Cookie"]
        self.assertIn("HttpOnly", cookie)
        self.assertIn("SameSite=Lax", cookie)
        self.assertIn("Path=/", cookie)
        self.assertIn("Max-Age=%d" % (180 * 86400), cookie)
        self.assertNotIn(self.CODE, cookie)
        self.assertNotIn("Secure", cookie)
        pair = self.cookie_from(headers)
        self.assertTrue(pair.startswith("jfp_access="))
        status, body, _ = self.raw("GET", "/api/bootstrap", headers={"Cookie": "other=1; " + pair})
        self.assertEqual(status, 200)
        self.assertIs(json.loads(body)["access_required"], True)
        body = json.dumps({"name": "쿠키팀원"}).encode()
        status, _, _ = self.raw("POST", "/api/members", body, {"Content-Type": "application/json", "Cookie": pair})
        self.assertEqual(status, 201)

    def test_secure_cookie_on_vercel_or_https(self):
        self.enable()
        with mock.patch.dict(os.environ, {"VERCEL": "1"}):
            self.assertIn("; Secure", self.login()[2]["Set-Cookie"])
        self.assertIn("; Secure", self.login(headers={"X-Forwarded-Proto": "https"})[2]["Set-Cookie"])

    def test_team_code_header_passes(self):
        self.enable()
        self.assertEqual(self.raw("GET", "/api/items", headers={"X-Team-Code": self.CODE})[0], 200)
        self.assertEqual(self.raw("GET", "/api/items", headers={"X-Team-Code": "nope"})[0], 401)
        self.assertEqual(self.raw("GET", "/api/items", headers={"Cookie": "jfp_access=forged"})[0], 401)

    def test_events_with_cookie_streams(self):
        self.enable()
        pair = self.cookie_from(self.login()[2])
        conn = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        self.addCleanup(conn.close)
        conn.request("GET", "/api/events", headers={"Cookie": pair})
        res = conn.getresponse()
        self.assertEqual(res.status, 200)
        self.assertTrue(res.headers["Content-Type"].startswith("text/event-stream"))

    def test_changing_code_invalidates_old_cookie(self):
        self.enable()
        pair = self.cookie_from(self.login()[2])
        self.assertEqual(self.raw("GET", "/api/items", headers={"Cookie": pair})[0], 200)
        with mock.patch.dict(os.environ, {"TEAM_ACCESS_CODE": "brand-new-code-9876"}):
            self.assertEqual(self.raw("GET", "/api/items", headers={"Cookie": pair})[0], 401)
            fresh = self.cookie_from(self.login("brand-new-code-9876")[2])
            self.assertNotEqual(fresh, pair)
            self.assertEqual(self.raw("GET", "/api/items", headers={"Cookie": fresh})[0], 200)


if __name__ == "__main__":
    unittest.main()
