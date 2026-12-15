"""휴대폰 알림(Web Push)·홈 화면 아이콘 테스트: python3 -m unittest discover -s tests -v"""
import base64
import importlib.util
import inspect
import json
import logging
import os
import re
import struct
import sys
import tempfile
import threading
import time
import types
import unittest
import zlib
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
os.environ["SELAHPLAN_QUIET"] = "1"

import server  # noqa: E402
from app import db as db_mod  # noqa: E402
from app import proverbs, push, stickers  # noqa: E402
from app.db import Database, ValidationError  # noqa: E402
from test_app import ServerCase, kst  # noqa: E402

STATIC = ROOT / "static"
logging.getLogger("jenfloxplan.push").addHandler(logging.NullHandler())  # 의도한 실패 로그를 숨긴다
logging.getLogger("jenfloxplan.push").propagate = False
VAPID_ENV = {"VAPID_PUBLIC_KEY": "BPublicKeyForTests", "VAPID_PRIVATE_KEY": "privateKeyForTests"}


def b64(raw):
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def sub_data(n, member_id=None, host="fcm.googleapis.com"):
    data = {"endpoint": "https://%s/fcm/send/device-%d" % (host, n),
            "keys": {"p256dh": b64(b"\x04" + bytes([n % 256]) * 64), "auth": b64(bytes([n % 256]) * 16)}}
    if member_id is not None:
        data["member_id"] = member_id
    return data


class FakeDelivery:
    """push._deliver 대역: 엔드포인트별 상태 코드·지연을 정하고 보낸 내용을 기록한다."""

    def __init__(self, default=201):
        self.default = default
        self.status = {}
        self.delay = 0.0
        self.calls = []
        self.lock = threading.Lock()

    def __call__(self, sub, payload, ttl, urgency, timeout=3):
        with self.lock:
            self.calls.append({"endpoint": sub["endpoint"], "payload": json.loads(payload.decode()),
                               "ttl": ttl, "urgency": urgency, "timeout": timeout})
        if self.delay:
            time.sleep(self.delay)
        result = self.status.get(sub["endpoint"], self.default)
        if isinstance(result, Exception):
            raise result
        return result

    def endpoints(self, tag_prefix=None):
        return sorted(c["endpoint"] for c in self.calls
                      if tag_prefix is None or c["payload"]["tag"].startswith(tag_prefix))


class PushEnv:
    def enable_push(self, deliver=None):
        patcher = mock.patch.dict(os.environ, VAPID_ENV)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.deliver = deliver or FakeDelivery()
        patcher = mock.patch.object(push, "_deliver", self.deliver)
        patcher.start()
        self.addCleanup(patcher.stop)
        return self.deliver


# ---------- 1. 홈 화면 아이콘 ----------

def read_png(path):
    raw = Path(path).read_bytes()
    assert raw[:8] == b"\x89PNG\r\n\x1a\n"
    pos, chunks = 8, {}
    while pos < len(raw):
        length, kind = struct.unpack(">I4s", raw[pos:pos + 8])
        data = raw[pos + 8:pos + 8 + length]
        crc = struct.unpack(">I", raw[pos + 8 + length:pos + 12 + length])[0]
        assert crc == zlib.crc32(kind + data)
        chunks.setdefault(kind, b"")
        chunks[kind] += data
        pos += 12 + length
    width, height, depth, color, _, _, interlace = struct.unpack(">IIBBBBB", chunks[b"IHDR"])
    pixels = zlib.decompress(chunks[b"IDAT"])
    stride = width * 3 + 1
    rows = []
    for y in range(height):
        row = pixels[y * stride:(y + 1) * stride]
        assert row[0] == 0  # 필터 없음(생성기가 쓰는 형식)
        rows.append(row[1:])
    return {"width": width, "height": height, "depth": depth, "color": color, "interlace": interlace,
            "pixel": lambda x, y: tuple(rows[y][x * 3:x * 3 + 3])}


class IconTest(unittest.TestCase):
    SIZES = {"apple-touch-icon.png": 180, "icon-192.png": 192, "icon-512.png": 512, "icon-maskable-512.png": 512}

    def test_png_ihdr_size_and_opaque_rgb(self):
        for name, size in self.SIZES.items():
            png = read_png(STATIC / name)
            self.assertEqual((png["width"], png["height"]), (size, size), name)
            self.assertEqual((png["depth"], png["color"], png["interlace"]), (8, 2, 0), name)  # 8비트 RGB, 알파 없음
            for corner in ((0, 0), (size - 1, 0), (0, size - 1), (size - 1, size - 1)):
                self.assertEqual(png["pixel"](*corner), (255, 255, 255), name)  # 모서리까지 흰 배경(rx 없음)
            self.assertEqual(png["pixel"](size // 2, int(size * 0.75)), (0x11,) * 3, name)  # 책등(#111111)

    def test_maskable_fits_safe_zone(self):
        png = read_png(STATIC / "icon-maskable-512.png")
        radius = 0.4 * 512
        dark = 0
        for y in range(0, 512, 2):
            for x in range(0, 512, 2):
                value = png["pixel"](x, y)
                if value != (255, 255, 255):
                    dark += 1
                    self.assertLessEqual((x + 0.5 - 256) ** 2 + (y + 0.5 - 256) ** 2, radius ** 2, (x, y))
        self.assertGreater(dark, 500)

    def test_generator_matches_svg_and_uses_stdlib(self):
        spec = importlib.util.spec_from_file_location("make_icons", ROOT / "scripts" / "make_icons.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "small.png"
            path.write_bytes(module.render(32))
            self.assertEqual(read_png(path)["width"], 32)
        source = (ROOT / "scripts" / "make_icons.py").read_text()
        self.assertIn("M2 4.5Q7 3 12 6Q17 3 22 4.5V19Q17 17.5 12 20.5Q7 17.5 2 19ZM12 6V20.5", source)
        self.assertEqual((module.OFFSET, module.SCALE), (5.0, 2.25))
        svg = (STATIC / "icon.svg").read_text()
        self.assertIn('translate(5 5) scale(2.25)', svg)

    def test_html_manifest_and_service_worker(self):
        html = (STATIC / "index.html").read_text()
        for tag in ('<link rel="apple-touch-icon" sizes="180x180" href="/apple-touch-icon.png">',
                    '<link rel="icon" type="image/png" sizes="192x192" href="/icon-192.png">',
                    '<meta name="apple-mobile-web-app-capable" content="yes">',
                    '<meta name="mobile-web-app-capable" content="yes">',
                    '<meta name="apple-mobile-web-app-status-bar-style" content="default">',
                    '<meta name="apple-mobile-web-app-title" content="JenfloxPlan">',
                    '<link rel="modulepreload" href="/push.js">',
                    '<link rel="modulepreload" href="/stickers.js">',
                    '<dialog class="entry sticker-dialog" id="stickerDialog" aria-labelledby="stickerDialogTitle"></dialog>'):
            self.assertIn(tag, html)
        manifest = json.loads((STATIC / "manifest.json").read_text())
        self.assertEqual(manifest["id"], "/")
        icons = {i["src"]: i for i in manifest["icons"]}
        self.assertEqual(icons["/icon-maskable-512.png"]["purpose"], "maskable")
        self.assertEqual({icons[s]["purpose"] for s in ("/icon.svg", "/icon-192.png", "/icon-512.png")}, {"any"})
        sw = (STATIC / "sw.js").read_text()
        self.assertIn("const CACHE = 'jenfloxplan-v15';", sw)
        self.assertIn("'/push.js'", sw)
        for needle in ("addEventListener('push'", "showNotification(title", "icon: '/icon-192.png'",
                       "badge: '/icon-192.png'", "'pushsubscriptionchange'", "/?alarm=verse"):
            self.assertIn(needle, sw)
        vercel = json.loads((ROOT / "vercel.json").read_text())
        self.assertEqual(vercel["crons"], [{"path": "/api/cron/daily", "schedule": "0 22 * * *"}])
        self.assertIn("pywebpush==1.14.1", (ROOT / "requirements.txt").read_text())

    def test_service_worker_sticker_cache(self):
        sw = (STATIC / "sw.js").read_text()
        self.assertIn("const STICKER_CACHE = 'jenfloxplan-stickers-v1';", sw)
        shell = sw[sw.index("const SHELL = ["):]
        shell = shell[:shell.index("];") + 2]
        self.assertIn("'/stickers.js'", shell)
        self.assertNotIn(".png", shell)  # 스티커 PNG 65장은 셸 설치에 넣지 않는다(처음 쓸 때 한 장씩)
        self.assertIn("key !== CACHE && key !== STICKER_CACHE && !key.startsWith(KEEP_PREFIX)", sw)
        # 서비스 워커의 경로 규칙이 서버의 스티커 경로와 같은 집합을 고른다.
        literal = re.search(r"const STICKER_PATH = /(.+)/;", sw).group(1).replace("\\/", "/")
        pattern = re.compile(literal)
        for key in stickers.KEYS:
            self.assertTrue(pattern.search("/stickers/%s/%s.png" % (stickers.VERSION, key)), key)
        for path in ("/stickers/v2/cat-01.png", "/stickers/v1/cat-1.png", "/stickers/v1/cat-01.png.js",
                     "/x/stickers/v1/cat-01.png", "/stickers/v1/Cat-01.png"):
            self.assertIsNone(pattern.search(path), path)
        handler = sw[sw.index("async function stickerResponse"):sw.index("self.addEventListener('install'")]
        self.assertIn("caches.open(STICKER_CACHE)", handler)
        self.assertIn("matchWithTimeout(cache, key)", handler)
        self.assertIn("response.status === 200 && type.includes('image/png')", handler)
        self.assertIn("cache.put(key, response.clone())", handler)
        self.assertIn("return Response.error();", handler)
        fetch = sw[sw.index("self.addEventListener('fetch'"):]
        self.assertLess(fetch.index("STICKER_PATH.test(key)"), fetch.index("if (!SHELL.includes(key)) return;"))

    def test_frontend_sticker_wiring(self):
        app = (STATIC / "app.js").read_text()
        css = (STATIC / "styles.css").read_text()
        html = (STATIC / "index.html").read_text()
        self.assertIn("from './stickers.js';", app)
        busy = re.search(r"const BUSY_DIALOGS = \[(.*?)\];", app).group(1)
        self.assertIn("'stickerDialog'", busy)
        self.assertIn("'mobileSheet'", busy)
        # CSP(default-src 'self'): 인라인 onerror 대신 캡처 단계 리스너로 실패 이미지를 처리한다.
        self.assertIsNone(re.search(r"""\bon(error|load)\s*=\s*["'\\$]""", app + html))  # 인라인 처리기 속성 없음
        self.assertIn("document.addEventListener('error', event => {", app)
        self.assertIn("}, true);", app[app.index("document.addEventListener('error'"):])
        self.assertIn("jfp_recent_stickers_", app)
        self.assertIn("on('day_sticker_updated'", app)
        self.assertIn("on('day_sticker_deleted'", app)
        self.assertIn("data.day_stickers ?? []", app)
        self.assertIn('aria-controls="commentStickerPicker"', app)
        form = app[app.index('<form id="commentForm"'):]
        form = form[:form.index("</form>")]
        self.assertNotIn("required", form)  # 스티커만 보낼 수 있다
        self.assertIn('data-action="day-sticker"', app)
        self.assertNotIn("showModal", app[app.index("function toggleCommentPicker"):app.index("function pickCommentSticker")])
        self.assertIn("container: daycell / inline-size;", css)
        self.assertNotIn("@container daycell (width < 51px)", css)
        self.assertIn("stickerImg(sticker, 'day-sticker', 44) : ''}</div>`", app)
        self.assertIn("stickerImg(sticker, 'm-day-sticker', 40) : ''}</button>`", app)
        self.assertIn("--stk: clamp(32px, 10.25vw, 40px);", css)
        self.assertIn(".m-day.stk { height: calc(var(--base) + var(--stk) + 6px); }", css)
        agenda = app[app.index("function mobileAgenda"):app.index("function mobileRow")]
        self.assertEqual(agenda.count('data-new-date='), 1)
        self.assertIn("max-height: min(320px, 45dvh)", css)
        daycell_rules = re.findall(r"\.daycell\s*\{([^}]*)\}", css)
        self.assertFalse(any("contain:" in rule or "overflow" in rule for rule in daycell_rules))

    def test_notificationclick_posts_before_focus_and_tolerates_rejection(self):
        sw = (STATIC / "sw.js").read_text()
        handler = sw[sw.index("addEventListener('notificationclick'"):]
        handler = handler[:handler.index("\n});") + 4]
        post = handler.index("postMessage({ type: 'notification-click', target })")
        focus = handler.index("try { await windows[0].focus(); } catch")
        self.assertLess(post, focus)
        self.assertIn("try { await self.clients.openWindow(targetUrl(target)); } catch", handler)
        # 기존 창이 있으면 openWindow를 호출하지 않는다.
        self.assertLess(focus, handler.index("} else {"))
        self.assertLess(handler.index("} else {"), handler.index("openWindow("))

    def test_fetch_cache_timeout_and_offline_html(self):
        sw = (STATIC / "sw.js").read_text()
        self.assertIn("const CACHE_TIMEOUT = 2500;", sw)
        self.assertIn("Promise.race([", sw)
        self.assertIn("navigate ? offlineResponse() : Response.error()", sw)
        offline = sw[sw.index("const OFFLINE_HTML"):sw.index("function offlineResponse")]
        self.assertIn('<a href="/">다시 불러오기</a>', offline)
        self.assertNotIn("<script", offline)


class IconServeTest(ServerCase):
    def test_png_type_and_long_cache(self):
        status, body, headers = self.raw("GET", "/apple-touch-icon.png")
        self.assertEqual((status, headers["Content-Type"]), (200, "image/png"))
        self.assertEqual(headers["Cache-Control"], "public, max-age=86400")
        self.assertEqual(body[:8], b"\x89PNG\r\n\x1a\n")
        _, _, headers = self.raw("GET", "/push.js")
        self.assertEqual(headers["Cache-Control"], "no-cache")  # 나머지는 매번 재검증


# ---------- 2. DB: 구독 검증·상한·선점 ----------

class PushDbTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = Database(Path(self.tmp.name) / "push.db")

    def test_endpoint_validation(self):
        ok = ("https://fcm.googleapis.com/fcm/send/abc", "https://web.push.apple.com/QH1x",
              "https://updates.push.services.mozilla.com/wpush/v2/x", "https://wns2-sg2p.notify.windows.com/w/?token=x",
              "https://fcm.googleapis.com:443/fcm/send/abc")
        for endpoint in ok:
            self.assertEqual(db_mod.push_endpoint(endpoint), endpoint)
        bad = ("http://fcm.googleapis.com/x", "https://fcm.googleapis.com:8443/x", "https://user@fcm.googleapis.com/x",
               "https://u:p@web.push.apple.com/x", "https://fcm.googleapis.com.evil.com/x", "https://evilpush.apple.com/x",
               "https://push.apple.com/x", "https://evil.com/.push.apple.com/x", "https://notify.windows.com/x",
               "https://127.0.0.1/x", "https://fcm.googleapis.com/" + "a" * 1000, "https://fcm.googleapis.com/a b",
               "https://evil.com\\@fcm.googleapis.com/x", "https://a..push.apple.com/x", "", None, 5)
        for endpoint in bad:
            with self.assertRaises(ValidationError, msg=repr(endpoint)):
                db_mod.push_endpoint(endpoint)

    def test_key_validation(self):
        good = sub_data(1)
        self.db.upsert_push_subscription(good)
        for keys in ({"p256dh": good["keys"]["p256dh"][:-4], "auth": good["keys"]["auth"]},
                     {"p256dh": b64(b"\x05" + b"a" * 64), "auth": good["keys"]["auth"]},
                     {"p256dh": good["keys"]["p256dh"], "auth": b64(b"a" * 15)},
                     {"p256dh": good["keys"]["p256dh"] + "!", "auth": good["keys"]["auth"]},
                     {"p256dh": good["keys"]["p256dh"]}):
            with self.assertRaises(ValidationError):
                self.db.upsert_push_subscription({**good, "keys": keys})

    def test_push_writes_never_bump_rev(self):
        rev = self.db.get_rev()
        self.db.upsert_push_subscription(sub_data(1, member_id=1))
        self.db.upsert_push_subscription(sub_data(1, member_id=2))
        self.assertTrue(self.db.claim_push("k"))
        self.db.release_push("k")
        self.db.claim_push_cooldown("t", 10)
        self.db.prune_push_log("2999-01-01")
        self.db.delete_push_subscriptions([sub_data(1)["endpoint"]])
        self.assertEqual(self.db.get_rev(), rev)

    def test_upsert_list_and_exclude(self):
        self.db.upsert_push_subscription(sub_data(1, member_id=1))
        self.db.upsert_push_subscription(sub_data(2, member_id=2))
        self.db.upsert_push_subscription(sub_data(3))
        self.db.upsert_push_subscription(sub_data(1, member_id=3))  # 같은 기기 → 팀원만 바뀐다
        subs = self.db.list_push_subscriptions()
        self.assertEqual(len(subs), 3)
        self.assertEqual({s["endpoint"]: s["member_id"] for s in subs}[sub_data(1)["endpoint"]], 3)
        others = self.db.list_push_subscriptions(exclude_member_id=3)
        self.assertEqual(sorted(s["member_id"] is None for s in others), [False, True])  # NULL 팀원은 포함
        self.assertEqual([s["member_id"] for s in self.db.list_push_subscriptions(member_ids=[2])], [2])
        self.assertEqual(self.db.list_push_subscriptions(member_ids=[]), [])
        # member_id 없이 재등록(서비스 워커)하면 기존 팀원 연결을 지킨다.
        self.db.upsert_push_subscription(sub_data(1))
        self.assertEqual(self.db.get_push_subscription(sub_data(1)["endpoint"])["member_id"], 3)
        self.assertEqual(self.db.delete_push_subscriptions([sub_data(1)["endpoint"], "nope"]), 1)
        self.assertIsNone(self.db.get_push_subscription(sub_data(1)["endpoint"]))

    def test_cap_of_200_under_concurrency(self):
        with mock.patch.object(db_mod, "PUSH_MAX_SUBSCRIPTIONS", 20):
            for n in range(15):
                self.db.upsert_push_subscription(sub_data(n))
            errors = []

            def add(n):
                try:
                    self.db.upsert_push_subscription(sub_data(n))
                except Exception as error:  # pragma: no cover
                    errors.append(error)
            threads = [threading.Thread(target=add, args=(n,)) for n in range(100, 130)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            self.assertEqual(errors, [])
            endpoints = {s["endpoint"] for s in self.db.list_push_subscriptions()}
            self.assertEqual(len(endpoints), 20)
            self.assertNotIn(sub_data(0)["endpoint"], endpoints)  # 가장 오래된 구독부터 정리
        self.assertEqual(db_mod.PUSH_MAX_SUBSCRIPTIONS, 200)

    def test_claim_is_atomic(self):
        results = []
        barrier = threading.Barrier(12)

        def claim():
            barrier.wait()
            results.append(self.db.claim_push("verse:2026-12-13"))
        threads = [threading.Thread(target=claim) for _ in range(12)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(results.count(True), 1)
        self.db.release_push("verse:2026-12-13")
        self.assertTrue(self.db.claim_push("verse:2026-12-13"))
        self.assertEqual(self.db.prune_push_log("2999-01-01"), 1)
        self.assertTrue(self.db.claim_push("verse:2026-12-13"))

    def test_cooldown_claim(self):
        with mock.patch.object(proverbs, "now_kst", lambda: kst("2026-12-13T07:00:00")):
            self.assertTrue(self.db.claim_push_cooldown("test:x", 10))
        with mock.patch.object(proverbs, "now_kst", lambda: kst("2026-12-13T07:00:09")):
            self.assertFalse(self.db.claim_push_cooldown("test:x", 10))
        with mock.patch.object(proverbs, "now_kst", lambda: kst("2026-12-13T07:00:10")):
            self.assertTrue(self.db.claim_push_cooldown("test:x", 10))

    def test_push_due_items_window(self):
        def item(**fields):
            return self.db.create_item({"title": "t", "category": "dev", "due_date": "2026-12-13", **fields})
        inside = item(alarm_at="2026-12-13T07:00")
        acked = item(alarm_at="2026-12-13T06:00")
        self.db.ack_alarm(acked["id"])
        default = item(due_time="07:30")                          # 기본 알람 07:00
        old = item(alarm_at="2026-12-13T01:05")                   # 정확히 6시간 전 → 제외
        future = item(alarm_at="2026-12-13T07:06")
        done = item(alarm_at="2026-12-13T07:00", status="done")
        off = item(alarm_at="2026-12-13T07:00", alarm_enabled=False)
        yesterday = item(due_date="2026-12-12", alarm_at="2026-12-13T05:00")  # 마감일과 무관하게 alarm_at
        ids = [i["id"] for i in self.db.push_due_items(kst("2026-12-13T07:05"))]
        mine = {inside["id"], acked["id"], default["id"], old["id"], future["id"], done["id"], off["id"], yesterday["id"]}
        self.assertEqual([i for i in ids if i in mine], [yesterday["id"], acked["id"], inside["id"], default["id"]])


# ---------- 3. 발송 모듈 ----------

class PushModuleTest(PushEnv, unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = Database(Path(self.tmp.name) / "push.db")

    def test_enabled_requires_both_keys(self):
        with mock.patch.dict(os.environ, {"VAPID_PUBLIC_KEY": "a", "VAPID_PRIVATE_KEY": ""}):
            self.assertFalse(push.enabled())
        with mock.patch.dict(os.environ, {"VAPID_PUBLIC_KEY": "", "VAPID_PRIVATE_KEY": "b"}):
            self.assertFalse(push.enabled())
        with mock.patch.dict(os.environ, {"VAPID_PUBLIC_KEY": "a", "VAPID_PRIVATE_KEY": "b"}):
            os.environ.pop("VAPID_SUBJECT", None)
            self.assertTrue(push.enabled())
            self.assertEqual(push.subject(), "mailto:admin@jenflox-plan.vercel.app")

    def test_comment_body_with_stickers(self):
        self.assertEqual(push.comment_body({"body": "확인했어요"}), "확인했어요")
        self.assertEqual(push.comment_body({"body": "(스티커) 여우·메롱", "sticker": "fox-04"}), "(스티커) 여우·메롱")
        self.assertEqual(push.comment_body({"body": "좋아요", "sticker": "cat-03"}), "좋아요 (스티커)")
        self.assertEqual(push.comment_body({"body": "좋아요", "sticker": "dog-01"}), "좋아요")  # 미등록 키는 무시
        self.assertEqual(push.comment_body({"body": None, "sticker": None}), "")
        message = push.comment_message({"id": 7, "title": "편집"},
                                       {"member_name": "기획", "body": "좋아요", "sticker": "owl-01"})
        self.assertEqual((message["body"], message["tag"], message["data"]), ("좋아요 (스티커)", "comment-7", {"item": 7}))

    def test_payload_shape_and_body_limit(self):
        payload = json.loads(push.build_payload({"title": "t", "body": "가" * 500, "tag": "x", "data": {"item": 3}}))
        self.assertEqual(set(payload), {"title", "body", "tag", "data"})
        self.assertEqual(len(payload["body"]), 300)
        self.assertEqual(payload["data"], {"item": 3})

    def test_fanout_counts_and_removes_gone(self):
        deliver = self.enable_push()
        subs = [self.db.upsert_push_subscription(sub_data(n)) for n in range(5)]
        deliver.status = {subs[1]["endpoint"]: 410, subs[2]["endpoint"]: 404, subs[3]["endpoint"]: 500,
                          subs[4]["endpoint"]: ConnectionError("boom")}
        result = push.fanout(self.db, subs, {"title": "t", "body": "b", "tag": "x", "data": {}})
        self.assertEqual(result, {"sent": 1, "failed": 2, "gone": 2, "timed_out": 0})
        left = {s["endpoint"] for s in self.db.list_push_subscriptions()}
        self.assertEqual(left, {subs[0]["endpoint"], subs[3]["endpoint"], subs[4]["endpoint"]})
        self.assertEqual({c["timeout"] for c in deliver.calls}, {0.8})

    def test_fanout_timeout_does_not_block(self):
        deliver = self.enable_push()
        deliver.delay = 2.0
        subs = [self.db.upsert_push_subscription(sub_data(n)) for n in range(3)]
        started = time.monotonic()
        result = push.fanout(self.db, subs, {"title": "t"}, budget=0.3)
        self.assertLess(time.monotonic() - started, 1.0)
        self.assertEqual(result["timed_out"], 3)
        self.assertEqual({c["timeout"] for c in deliver.calls}, {0.5})  # min(3, max(0.5, budget))
        source = inspect.getsource(push.fanout)
        self.assertNotIn("with ThreadPoolExecutor", source)
        self.assertIn("shutdown(wait=False, cancel_futures=True)", source)

    def test_fanout_disabled_or_empty_is_noop(self):
        with mock.patch.dict(os.environ, {"VAPID_PUBLIC_KEY": "", "VAPID_PRIVATE_KEY": ""}):
            self.assertEqual(push.fanout(self.db, [sub_data(1)], {"title": "t"})["sent"], 0)
        self.enable_push()
        self.assertEqual(push.fanout(self.db, [], {"title": "t"}),
                         {"sent": 0, "failed": 0, "gone": 0, "timed_out": 0})
        self.assertEqual(self.deliver.calls, [])

    def test_deliver_uses_fresh_claims_and_blocks_redirects(self):
        seen, posts = [], []

        class WebPushException(Exception):
            def __init__(self, message, response=None):
                super().__init__(message)
                self.response = response

        def webpush(info, data=None, vapid_private_key=None, vapid_claims=None, ttl=0, timeout=None,
                    headers=None, requests_session=None, **_):
            seen.append((id(vapid_claims), dict(vapid_claims)))
            vapid_claims["aud"] = "https://" + info["endpoint"].split("/")[2]  # pywebpush처럼 dict를 바꾼다
            vapid_claims["exp"] = 1
            response = requests_session.post(info["endpoint"], data=data, headers=headers, timeout=timeout)
            if response.status_code > 202:
                raise WebPushException("fail", response=response)
            return response

        class Session:
            def post(self, url, **kwargs):
                posts.append((url, kwargs))
                return SimpleNamespace(status_code=410 if "gone" in url else 201)

            def close(self):
                pass

        fake_webpush = types.ModuleType("pywebpush")
        fake_webpush.webpush, fake_webpush.WebPushException = webpush, WebPushException
        fake_requests = types.ModuleType("requests")
        fake_requests.Session = Session
        with mock.patch.dict(sys.modules, {"pywebpush": fake_webpush, "requests": fake_requests}), \
                mock.patch.dict(os.environ, VAPID_ENV):
            first = {"endpoint": "https://fcm.googleapis.com/a", "p256dh": "k", "auth": "a"}
            second = {"endpoint": "https://web.push.apple.com/gone", "p256dh": "k", "auth": "a"}
            self.assertEqual(push._deliver(first, b"{}", 60, "high", timeout=1.5), 201)
            self.assertEqual(push._deliver(second, b"{}", 60, "normal"), 410)
        self.assertNotEqual(seen[0][0], seen[1][0])
        self.assertEqual(seen[1][1], {"sub": "mailto:admin@jenflox-plan.vercel.app"})  # 이전 aud가 새지 않는다
        self.assertTrue(all(kwargs["allow_redirects"] is False for _, kwargs in posts))
        self.assertEqual(posts[0][1]["headers"]["Urgency"], "high")
        self.assertEqual(posts[0][1]["timeout"], 1.5)


# ---------- 4. API ----------

class PushApiTest(PushEnv, ServerCase):
    def test_disabled_config_and_503(self):
        with mock.patch.dict(os.environ, {"VAPID_PUBLIC_KEY": "", "VAPID_PRIVATE_KEY": ""}):
            self.assertEqual(self.api("GET", "/api/push/config"), {"enabled": False, "public_key": ""})
            self.api("POST", "/api/push/subscribe", sub_data(1), 503)
            self.api("POST", "/api/push/test", {"endpoint": sub_data(1)["endpoint"]}, 503)
            self.new_item()  # 비활성이어도 일정 생성은 그대로

    def test_subscribe_unsubscribe_without_rev_change(self):
        self.enable_push()
        self.assertEqual(self.api("GET", "/api/push/config"), {"enabled": True, "public_key": "BPublicKeyForTests"})
        rev = self.api("GET", "/api/bootstrap")["rev"]
        self.assertEqual(self.api("POST", "/api/push/subscribe", sub_data(1, member_id=2), 201), {"subscribed": True})
        self.api("POST", "/api/push/subscribe", {**sub_data(2), "endpoint": "https://evil.example/x"}, 400)
        self.assertEqual(self.api("GET", "/api/bootstrap?rev=%d&day=2026-12-13" % rev)["changed"], False)
        sub = self.db.get_push_subscription(sub_data(1)["endpoint"])
        self.assertEqual(sub["member_id"], 2)
        for _ in range(2):  # 멱등
            self.assertEqual(self.api("POST", "/api/push/unsubscribe", {"endpoint": sub_data(1)["endpoint"]}),
                             {"subscribed": False})
        self.assertEqual(self.db.list_push_subscriptions(), [])

    def test_subscribe_requires_team_code_and_same_origin(self):
        self.enable_push()
        with mock.patch.dict(os.environ, {"TEAM_ACCESS_CODE": "correct-horse-battery"}):
            self.api("POST", "/api/push/subscribe", sub_data(1), 401)
            self.api("GET", "/api/push/config", None, 401)
        status, _, _ = self.raw("POST", "/api/push/subscribe", json.dumps(sub_data(1)).encode(),
                                {"Origin": "https://evil.example", "Content-Type": "application/json"})
        self.assertEqual(status, 403)

    def test_new_item_and_comment_notify_others(self):
        deliver = self.enable_push()
        for n, member_id in ((1, 1), (2, 2), (3, None)):
            self.db.upsert_push_subscription(sub_data(n, member_id=member_id))
        item = self.new_item(created_by=1, assignee_id=2, title="편집본 검토")
        self.assertEqual(deliver.endpoints(), sorted([sub_data(2)["endpoint"], sub_data(3)["endpoint"]]))
        payload = deliver.calls[0]["payload"]
        self.assertEqual((payload["tag"], payload["data"]), ("item-%d" % item["id"], {"item": item["id"]}))
        self.assertIn("편집본 검토", payload["title"])
        deliver.calls.clear()
        self.api("POST", "/api/items/%d/comments" % item["id"], {"member_id": 2, "body": "확인했어요"}, 201)
        self.assertEqual(deliver.endpoints(), sorted([sub_data(1)["endpoint"], sub_data(3)["endpoint"]]))
        self.assertEqual(deliver.calls[0]["payload"]["data"], {"item": item["id"]})

    def test_sticker_comment_push_body(self):
        deliver = self.enable_push()
        self.db.upsert_push_subscription(sub_data(1, member_id=1))
        item = self.new_item(created_by=2, assignee_id=2)
        deliver.calls.clear()
        path = "/api/items/%d/comments" % item["id"]
        self.api("POST", path, {"member_id": 2, "sticker": "fox-04"}, 201)
        self.api("POST", path, {"member_id": 2, "body": "확인했어요", "sticker": "cat-01"}, 201)
        self.api("POST", path, {"member_id": 2, "body": "텍스트만"}, 201)
        bodies = [c["payload"]["body"] for c in deliver.calls]
        self.assertEqual(bodies, ["(스티커) 여우·메롱", "확인했어요 (스티커)", "텍스트만"])
        self.assertTrue(all(c["payload"]["title"].startswith("기획님의 댓글") for c in deliver.calls))

    def test_day_sticker_sends_no_push(self):
        deliver = self.enable_push()
        self.db.upsert_push_subscription(sub_data(1, member_id=1))
        self.db.upsert_push_subscription(sub_data(2))
        self.api("PUT", "/api/day-stickers/2026-12-13", {"sticker": "hamster-03", "member_id": 2})
        self.api("DELETE", "/api/day-stickers/2026-12-13")
        self.assertEqual(deliver.calls, [])

    def test_slow_push_does_not_delay_api(self):
        deliver = self.enable_push()
        deliver.delay = 3.0
        for n in range(4):
            self.db.upsert_push_subscription(sub_data(n, member_id=2))
        started = time.monotonic()
        self.new_item(created_by=1)
        self.assertLess(time.monotonic() - started, 1.6)  # 0.8초 예산 뒤 바로 응답

    def test_push_failure_never_breaks_api(self):
        self.enable_push(FakeDelivery(default=RuntimeError("push service down")))
        self.db.upsert_push_subscription(sub_data(1, member_id=2))
        self.new_item(created_by=1)
        with mock.patch.object(self.db, "list_push_subscriptions", side_effect=RuntimeError("db down")), \
                mock.patch.object(server.traceback, "print_exc") as printed:
            self.new_item(created_by=1)
        printed.assert_called_once()

    def test_test_push_404_429_410(self):
        deliver = self.enable_push()
        endpoint = sub_data(1)["endpoint"]
        self.api("POST", "/api/push/test", {"endpoint": endpoint}, 404)
        self.db.upsert_push_subscription(sub_data(1, member_id=1))
        self.db.upsert_push_subscription(sub_data(2, member_id=1))
        self.assertEqual(self.api("POST", "/api/push/test", {"endpoint": endpoint}), {"sent": True})
        self.assertEqual(deliver.endpoints(), [endpoint])  # 해당 기기 한 곳에만
        self.assertEqual(deliver.calls[0]["payload"]["data"], {"kind": "test"})
        self.api("POST", "/api/push/test", {"endpoint": endpoint}, 429)
        self.set_now("2026-12-13T07:05:11")
        deliver.status[endpoint] = 410
        self.api("POST", "/api/push/test", {"endpoint": endpoint}, 410)
        self.assertIsNone(self.db.get_push_subscription(endpoint))
        self.assertEqual(len(deliver.calls), 2)


# ---------- 5. 크론 ----------

class CronTest(PushEnv, ServerCase):
    SECRET = "cron-secret-for-tests-123"

    def cron(self, path, token=SECRET, expect=200, extra=None):
        headers = {"Authorization": "Bearer " + token} if token is not None else {}
        headers.update(extra or {})
        status, raw, _ = self.raw("GET", path, None, headers)
        self.assertEqual(status, expect, raw.decode())
        return json.loads(raw)

    def setUp(self):
        super().setUp()
        patcher = mock.patch.dict(os.environ, {"CRON_SECRET": self.SECRET})
        patcher.start()
        self.addCleanup(patcher.stop)

    def logged(self, prefix):
        def run(conn):
            return sorted(r["key"] for r in conn.execute("SELECT key FROM push_log"))
        return [k for k in self.db._read(run) if k.startswith(prefix)]

    def test_cron_auth(self):
        self.enable_push()
        with mock.patch.dict(os.environ, {"CRON_SECRET": ""}):
            self.cron("/api/cron/daily", expect=503)
        self.cron("/api/cron/daily", token=None, expect=401)
        self.cron("/api/cron/daily", token="wrong", expect=401)
        self.cron("/api/cron/nope", expect=404)
        with mock.patch.dict(os.environ, {"TEAM_ACCESS_CODE": "correct-horse-battery"}):
            # 팀 입장 코드를 알아도 크론은 열리지 않고, 크론 토큰만 있으면 입장 코드 없이 열린다.
            self.cron("/api/cron/due", token=None, expect=401, extra={"X-Team-Code": "correct-horse-battery"})
            self.assertTrue(self.cron("/api/cron/due")["ok"])

    def test_daily_sends_verse_and_summaries_once(self):
        deliver = self.enable_push()
        for n, member_id in ((1, 1), (2, 2), (3, None)):
            self.db.upsert_push_subscription(sub_data(n, member_id=member_id))
        report = self.cron("/api/cron/daily")
        self.assertTrue(report["enabled"])
        verse = [c for c in deliver.calls if c["payload"]["tag"] == "verse"]
        self.assertEqual(len(verse), 3)
        self.assertEqual(verse[0]["payload"]["data"], {"alarm": "verse"})
        self.assertIn("잠언 1", verse[0]["payload"]["title"])
        summaries = [c for c in deliver.calls if c["payload"]["tag"].startswith("summary-")]
        self.assertEqual(len(summaries), 3)
        self.assertTrue(all(c["payload"]["data"] == {"view": "calendar"} for c in summaries))  # 잠언 모달 아님
        self.assertTrue(all(len(c["payload"]["body"]) <= 300 for c in summaries))
        self.assertEqual(self.logged("summary:"), ["summary:2026-12-13:1", "summary:2026-12-13:2",
                                                   "summary:2026-12-13:team"])
        deliver.calls.clear()
        self.cron("/api/cron/daily")
        self.cron("/api/cron/due")
        self.assertEqual([c for c in deliver.calls if not c["payload"]["tag"].startswith("item-")], [])

    def test_verse_waits_for_alarm_time(self):
        deliver = self.enable_push()
        self.db.upsert_push_subscription(sub_data(1, member_id=1))
        self.db.update_settings({"alarm_time": "07:30"})
        self.assertEqual(push.run_daily(self.db, kst("2026-12-13T07:05"))["verse"], {"skipped": "before_alarm_time"})
        self.assertEqual(push.run_due(self.db, kst("2026-12-13T07:29"))["verse"], {"skipped": "before_alarm_time"})
        self.assertEqual(self.logged("verse:"), [])
        self.assertEqual([c for c in deliver.calls if c["payload"]["tag"] == "verse"], [])
        self.assertEqual(push.run_due(self.db, kst("2026-12-13T07:30"))["verse"]["sent"], 1)
        self.assertEqual(self.logged("verse:"), ["verse:2026-12-13"])
        self.db.update_settings({"alarm_enabled": False})
        self.assertEqual(push.send_verse(self.db, kst("2026-12-14T08:00")), {"skipped": "alarm_disabled"})
        self.db.update_settings({"alarm_enabled": True, "start_date": "2026-12-20"})
        self.assertEqual(push.send_verse(self.db, kst("2026-12-14T08:00")), {"skipped": "upcoming"})
        self.assertEqual(push.send_summaries(self.db, kst("2026-12-14T06:59")), {"skipped": "before_summary_time"})

    def test_failed_verse_is_released_and_retried(self):
        deliver = self.enable_push(FakeDelivery(default=500))
        self.db.upsert_push_subscription(sub_data(1, member_id=1))
        result = push.send_verse(self.db, kst("2026-12-13T07:05"))
        self.assertTrue(result["released"])
        self.assertEqual(self.logged("verse:"), [])
        deliver.default = 201
        self.assertEqual(push.send_verse(self.db, kst("2026-12-13T07:10"))["sent"], 1)
        self.assertEqual(push.send_verse(self.db, kst("2026-12-13T07:15")), {"skipped": "already_sent"})
        # 장 전문(verses)은 앱에서 읽고, 푸시는 대표 구절 한 줄만 보낸다.
        payload = deliver.calls[-1]["payload"]
        self.assertEqual(payload["body"], proverbs.READINGS[0]["verse"])
        self.assertNotIn(proverbs.READINGS[0]["verses"][0], payload["body"])

    def test_partial_summary_failure_only_retries_failed_member(self):
        deliver = self.enable_push()
        self.db.upsert_push_subscription(sub_data(1, member_id=1))
        self.db.upsert_push_subscription(sub_data(2, member_id=2))
        deliver.status[sub_data(1)["endpoint"]] = 500
        push.send_summaries(self.db, kst("2026-12-13T07:05"))
        self.assertEqual(self.logged("summary:"), ["summary:2026-12-13:2"])
        deliver.calls.clear()
        deliver.status.clear()
        push.send_summaries(self.db, kst("2026-12-13T07:10"))
        self.assertEqual(deliver.endpoints(), [sub_data(1)["endpoint"]])
        self.assertEqual(self.logged("summary:"), ["summary:2026-12-13:1", "summary:2026-12-13:2"])

    def test_due_cron_targets_assignee_or_everyone_once(self):
        deliver = self.enable_push()
        for n, member_id in ((1, 1), (2, 2), (3, None)):
            self.db.upsert_push_subscription(sub_data(n, member_id=member_id))
        mine = self.new_item(assignee_id=2, due_date="2026-12-13", alarm_at="2026-12-13T07:00")
        cutoff = self.new_item(assignee_id=2, category="cutoff", due_date="2026-12-13", alarm_at="2026-12-13T07:01")
        nobody = self.new_item(due_date="2026-12-13", alarm_at="2026-12-13T07:02")
        deliver.calls.clear()
        push.send_due(self.db, kst("2026-12-13T07:05"))
        by_tag = {}
        for call in deliver.calls:
            by_tag.setdefault(call["payload"]["tag"], []).append(call)
        self.assertEqual([c["endpoint"] for c in by_tag["item-%d" % mine["id"]]], [sub_data(2)["endpoint"]])
        self.assertEqual(len(by_tag["item-%d" % cutoff["id"]]), 3)
        self.assertEqual(len(by_tag["item-%d" % nobody["id"]]), 3)
        first = by_tag["item-%d" % mine["id"]][0]
        self.assertEqual((first["urgency"], first["ttl"], first["payload"]["data"]), ("high", 3600, {"item": mine["id"]}))
        self.assertIn("due:%d:2026-12-13T07:00" % mine["id"], self.logged("due:"))
        deliver.calls.clear()
        push.send_due(self.db, kst("2026-12-13T07:10"))
        self.assertEqual(deliver.calls, [])
        # 알람 시각을 바꾸면 새 키로 다시 보낸다.
        self.api("PATCH", "/api/items/%d" % mine["id"], {"alarm_at": "2026-12-13T07:08"})
        push.send_due(self.db, kst("2026-12-13T07:10"))
        self.assertEqual(deliver.endpoints(), [sub_data(2)["endpoint"]])

    def test_cron_disabled_push_is_noop(self):
        with mock.patch.dict(os.environ, {"VAPID_PUBLIC_KEY": "", "VAPID_PRIVATE_KEY": ""}):
            self.assertEqual(self.cron("/api/cron/daily"), {"ok": True, "enabled": False})
            self.assertEqual(self.cron("/api/cron/due"), {"ok": True, "enabled": False})
        self.assertEqual(self.logged(""), [])

    def test_daily_prunes_old_log(self):
        self.enable_push()
        with mock.patch.object(proverbs, "now_kst", lambda: kst("2026-11-20T07:00")):
            self.db.claim_push("verse:2026-11-20")
        with mock.patch.object(proverbs, "now_kst", lambda: kst("2026-12-10T07:00")):
            self.db.claim_push("verse:2026-12-10")
        push.run_daily(self.db, kst("2026-12-13T07:05"))
        self.assertEqual(self.logged("verse:2026-1"), ["verse:2026-12-10"])


# ---------- 6. 구버전 PostgreSQL 마이그레이션 ----------

class _PgState:
    def __init__(self, tables, rev, start_date, sticker=True):
        self.start_date = start_date
        self.sticker = sticker
        self.tables = set(tables)
        self.rev = rev
        self.statements = []
        self.log = set()
        self.connections = []


class _PgCursor:
    def __init__(self, conn):
        self.conn = conn
        self.rows = []
        self.rowcount = 0

    def execute(self, sql, params=None):
        state = self.conn.state
        state.statements.append(sql)
        self.rows, self.rowcount = [], 0
        if "to_regclass" in sql:
            name = sql.split("'public.")[1].split("'")[0]
            self.rows = [{"reg": name if name in state.tables else None,
                          "day_stickers": "day_stickers" if "day_stickers" in state.tables else None,
                          "start_date": "start_date" if state.start_date else None,
                          "sticker": "sticker" if state.sticker else None}]
        elif sql.startswith("ALTER TABLE item_comments ADD COLUMN IF NOT EXISTS sticker"):
            self.conn.pending_sticker = True
        elif sql.startswith("CREATE TABLE IF NOT EXISTS"):
            self.conn.pending_tables.add(sql.split()[5])
        elif sql.startswith("UPDATE sync_state"):
            state.rev += 1
            self.rows = [{"rev": state.rev}]
        elif sql.startswith("SELECT rev FROM sync_state"):
            self.rows = [{"rev": state.rev}]
        elif sql.startswith("SELECT 1 FROM members"):
            self.rows = [{"x": 1}]
        elif sql.startswith("INSERT INTO push_log"):
            key = params[0]
            self.rowcount = 0 if key in state.log else 1
            state.log.add(key)

    def fetchone(self):
        return self.rows[0] if self.rows else None

    def fetchall(self):
        return list(self.rows)


class _PgConn:
    def __init__(self, state):
        self.state = state
        self.autocommit = False
        self.closed = 0
        self.pending_tables = set()
        self.pending_sticker = False

    def cursor(self, cursor_factory=None):
        return _PgCursor(self)

    def commit(self):
        self.state.tables |= self.pending_tables
        self.state.sticker = self.state.sticker or self.pending_sticker
        self.pending_tables = set()
        self.pending_sticker = False

    def rollback(self):
        self.pending_tables = set()
        self.pending_sticker = False

    def close(self):
        self.closed = 1


class _PgDriver:
    OperationalError = type("OperationalError", (Exception,), {})
    InterfaceError = type("InterfaceError", (Exception,), {})

    def __init__(self, state):
        self.state = state

    def connect(self, url, **kwargs):
        conn = _PgConn(self.state)
        self.state.connections.append(conn)
        return conn


class PgMigrationTest(unittest.TestCase):
    OLD_TABLES = ("members", "schedule_items", "item_comments", "devotional_settings", "devotional_checkins",
                  "sync_state")
    CURRENT_TABLES = OLD_TABLES + ("day_stickers", "push_log", "push_subscriptions")

    def make(self, tables, rev, start_date=True, sticker=True):
        self.state = _PgState(tables, rev, start_date, sticker)
        patcher = mock.patch.object(db_mod, "_load_pg_driver",
                                    return_value=("psycopg2", _PgDriver(self.state), None))
        patcher.start()
        self.addCleanup(patcher.stop)
        db = Database("postgresql://u:p@host/db")
        self.addCleanup(db.close)
        return db

    def test_old_database_gets_push_tables_without_rev_change(self):
        db = self.make(self.OLD_TABLES, rev=41)
        self.assertEqual(db.get_rev(), 41)
        joined = "\n".join(self.state.statements)
        self.assertIn("to_regclass('public.push_subscriptions')", joined)
        self.assertEqual(joined.count("pg_advisory_xact_lock(7070707)"), 1)
        self.assertIn("CREATE TABLE IF NOT EXISTS push_log", joined)
        self.assertIn("idx_push_member", joined)
        self.assertNotIn("UPDATE sync_state", joined)
        self.assertLessEqual({"push_log", "push_subscriptions"}, self.state.tables)
        creates = [s.split()[5] for s in self.state.statements if s.startswith("CREATE TABLE")]
        self.assertEqual(creates[-1], "push_subscriptions")  # 프로브 대상이 마지막 테이블
        # 선점·해제도 rev를 올리지 않는다.
        self.assertTrue(db.claim_push("verse:2026-12-13"))
        self.assertFalse(db.claim_push("verse:2026-12-13"))
        self.assertTrue(any("ON CONFLICT (key) DO NOTHING" in s for s in self.state.statements))
        self.assertEqual((self.state.rev, db.get_rev()), (41, 41))

    def test_database_with_push_tables_gets_schedule_start_date(self):
        db = self.make(self.CURRENT_TABLES, rev=41, start_date=False)
        self.assertEqual(db.get_rev(), 41)
        self.assertEqual(db.get_rev(), 41)
        joined = "\n".join(self.state.statements)
        self.assertEqual(sum("to_regclass" in s for s in self.state.statements), 1)  # 프로브 1회
        self.assertEqual(joined.count("ALTER TABLE schedule_items ADD COLUMN IF NOT EXISTS start_date TEXT"), 1)

    def test_database_without_stickers_gets_day_stickers_and_comment_column(self):
        db = self.make(self.OLD_TABLES + ("push_log", "push_subscriptions"), rev=19, sticker=False)
        self.assertEqual(db.get_rev(), 19)
        self.assertEqual(db.get_rev(), 19)
        joined = "\n".join(self.state.statements)
        probe = next(s for s in self.state.statements if "to_regclass" in s)
        self.assertIn("to_regclass('public.day_stickers')", probe)
        self.assertIn("table_name = 'item_comments' AND column_name = 'sticker'", probe)
        self.assertEqual(sum("to_regclass" in s for s in self.state.statements), 1)  # 프로브 1회
        self.assertEqual(joined.count("pg_advisory_xact_lock(7070707)"), 1)
        self.assertEqual(joined.count("ALTER TABLE item_comments ADD COLUMN IF NOT EXISTS sticker TEXT"), 1)
        self.assertIn("day_stickers", self.state.tables)
        self.assertTrue(self.state.sticker)
        creates = [s.split()[5] for s in self.state.statements if s.startswith("CREATE TABLE")]
        self.assertLess(creates.index("day_stickers"), creates.index("push_log"))
        self.assertEqual(creates[-1], "push_subscriptions")
        self.assertNotIn("UPDATE sync_state", joined)
        self.assertEqual(self.state.rev, 19)

    def test_missing_comment_sticker_column_alone_triggers_migration(self):
        db = self.make(self.CURRENT_TABLES, rev=5, sticker=False)
        db.get_rev()
        joined = "\n".join(self.state.statements)
        self.assertEqual(joined.count("ALTER TABLE item_comments ADD COLUMN IF NOT EXISTS sticker TEXT"), 1)
        self.assertTrue(self.state.sticker)
        self.assertEqual(self.state.rev, 5)

    def test_missing_day_stickers_alone_triggers_migration(self):
        tables = tuple(t for t in self.CURRENT_TABLES if t != "day_stickers")
        db = self.make(tables, rev=8)
        db.get_rev()
        self.assertIn("CREATE TABLE IF NOT EXISTS day_stickers", "\n".join(self.state.statements))
        self.assertIn("day_stickers", self.state.tables)
        self.assertEqual(self.state.rev, 8)

    def test_current_database_skips_migration(self):
        db = self.make(self.CURRENT_TABLES, rev=3)
        db.get_rev()
        db.get_rev()
        joined = "\n".join(self.state.statements)
        self.assertEqual(sum("to_regclass" in s for s in self.state.statements), 1)  # 프로브 1회
        self.assertNotIn("CREATE", joined)

    def test_pg_upsert_serializes_cap_with_advisory_lock(self):
        db = self.make(self.CURRENT_TABLES, rev=0)
        try:
            db.upsert_push_subscription(sub_data(1))
        except Exception:
            pass  # 가짜 드라이버는 SELECT 결과를 만들지 않는다: 잠금 순서만 확인한다.
        statements = [s for s in self.state.statements
                      if ("push_subscriptions" in s or "advisory" in s) and "to_regclass" not in s]
        self.assertIn("pg_advisory_xact_lock(7070708)", statements[0])


if __name__ == "__main__":
    unittest.main()
