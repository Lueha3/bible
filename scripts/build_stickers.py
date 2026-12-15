#!/usr/bin/env python3
"""표정 이모티콘 65종 에셋과 프런트엔드 목록을 만든다(원천: app/stickers.py).

    python3 scripts/build_stickers.py --zip <원본.zip>   # 512px 원본 → static/stickers/v1/*.png(160px) + static/stickers.js
    python3 scripts/build_stickers.py --js-only           # static/stickers.js만 다시 만든다
    python3 scripts/build_stickers.py --check             # 생성물 검증만(sips·zip 불필요, CI/테스트용)

원본 zip은 레포에 넣지 않는다. 압축은 풀지 않고(extractall 금지) 항목을 하나씩 읽어 검증한 뒤
macOS 기본 도구 sips로 줄인다.
"""
import argparse
import json
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import unicodedata
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import stickers  # noqa: E402

STATIC = ROOT / "static"
OUT_DIR = STATIC / "stickers" / stickers.VERSION
JS_PATH = STATIC / "stickers.js"
SOURCE_SIZE = 512
TARGET_SIZE = 160
MAX_BYTES = 64 * 1024
MAX_SOURCE_BYTES = 4 * 1024 * 1024
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
ENTRY = re.compile(r"([^/]+)/([0-9]{2})_([^/_]+)_([^/_]+)\.png")


class BuildError(Exception):
    pass


def png_info(raw):
    """PNG 시그니처와 IHDR만 읽어 (가로, 세로, 비트 깊이, 색 형식)을 돌려준다."""
    if len(raw) < 33 or raw[:8] != PNG_SIGNATURE or raw[12:16] != b"IHDR":
        raise BuildError("PNG 형식이 아닙니다.")
    width, height, depth, color = struct.unpack(">IIBB", raw[16:26])
    return width, height, depth, color


def is_rgba(raw, size):
    width, height, depth, color = png_info(raw)
    return (width, height, depth, color) == (size, size, 8, 6)


def key_for(folder, number, char_label, expression):
    """zip 항목 이름 조각 → 스티커 키. 폴더·번호·캐릭터·표정이 app/stickers.py와 모두 맞아야 한다."""
    names = {name: char for char, name in stickers.CHARACTERS}
    char = names.get(folder)
    if char is None or char_label != folder:
        raise BuildError("알 수 없는 캐릭터 폴더: %s" % folder)
    if not 1 <= number <= len(stickers.ZIP_ORDER) * stickers.NEUTRAL:
        raise BuildError("번호 범위를 벗어났습니다: %02d" % number)
    if stickers.ZIP_ORDER[(number - 1) % len(stickers.ZIP_ORDER)] != char:
        raise BuildError("번호 %02d는 %s 차례가 아닙니다." % (number, folder))
    index = (number - 1) // len(stickers.ZIP_ORDER) + 1
    if stickers.EXPRESSIONS[char][index - 1] != expression:
        raise BuildError("표정 이름이 다릅니다: %02d %s (기대: %s)"
                         % (number, expression, stickers.EXPRESSIONS[char][index - 1]))
    key = "%s-%02d" % (char, index)
    assert stickers.source_number(key) == number
    return key


def read_sources(zip_path):
    """zip에서 65개 원본을 메모리로 읽는다(디스크에 풀지 않는다)."""
    sources = {}
    with zipfile.ZipFile(zip_path) as zf:
        for info in zf.infolist():
            name = unicodedata.normalize("NFC", info.filename)
            if info.is_dir() or name.startswith("__MACOSX/") or name.rsplit("/", 1)[-1].startswith("."):
                continue
            match = ENTRY.fullmatch(name)
            if not match:
                raise BuildError("예상하지 못한 항목: %s" % name)
            if info.file_size > MAX_SOURCE_BYTES:
                raise BuildError("원본이 너무 큽니다: %s" % name)
            folder, number, char_label, expression = match.groups()
            key = key_for(folder, int(number), char_label, expression)
            if key in sources:
                raise BuildError("중복 항목: %s" % name)
            raw = zf.read(info)
            if not is_rgba(raw, SOURCE_SIZE):
                raise BuildError("%s는 %dx%d RGBA PNG가 아닙니다: %r" % (name, SOURCE_SIZE, SOURCE_SIZE, png_info(raw)))
            sources[key] = raw
    missing = [key for key in stickers.KEYS if key not in sources]
    if missing:
        raise BuildError("빠진 스티커: %s" % ", ".join(missing))
    return sources


def resize(sources):
    if not shutil.which("sips"):
        raise BuildError("sips(macOS)가 필요합니다. 생성물 검증만 하려면 --check를 쓰세요.")
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for old in OUT_DIR.glob("*.png"):
        if old.stem not in stickers.KEY_SET:
            old.unlink()
    with tempfile.TemporaryDirectory() as tmp:
        for key in stickers.KEYS:
            source = Path(tmp) / ("%s.png" % key)
            source.write_bytes(sources[key])
            target = OUT_DIR / ("%s.png" % key)
            subprocess.run(["sips", "-Z", str(TARGET_SIZE), str(source), "--out", str(target)],
                           check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)


def render_js():
    """static/stickers.js 내용(순수 함수: 같은 입력이면 항상 같은 문자열)."""
    def js(value):
        return json.dumps(value, ensure_ascii=False)
    characters = [{"id": char, "name": name, "expressions": list(stickers.EXPRESSIONS[char])}
                  for char, name in stickers.CHARACTERS]
    labels = {key: stickers.label(key) for key in stickers.KEYS}
    lines = [
        "// 자동 생성 파일: python3 scripts/build_stickers.py --js-only (원천: app/stickers.py). 직접 고치지 마세요.",
        "export const STICKER_VERSION = %s;" % js(stickers.VERSION),
        "export const STICKER_NEUTRAL = %d;" % stickers.NEUTRAL,
        "export const STICKER_MIDDOT = %s;" % js(stickers.MIDDOT),
        "export const STICKER_CHARACTERS = Object.freeze(%s);" % js(characters),
        "export const STICKER_LABELS = Object.freeze(%s);" % js(labels),
        "",
    ]
    return "\n".join(lines)


def write_js():
    JS_PATH.write_text(render_js(), encoding="utf-8")


def check():
    """생성물이 app/stickers.py와 맞는지 확인한다. 문제 목록을 돌려준다(비면 통과)."""
    problems = []
    if not OUT_DIR.is_dir():
        return ["%s 폴더가 없습니다." % OUT_DIR.relative_to(ROOT)]
    found = {path.stem for path in OUT_DIR.iterdir() if path.suffix == ".png"}
    extra = sorted(found - stickers.KEY_SET)
    if extra:
        problems.append("등록되지 않은 PNG: %s" % ", ".join(extra))
    others = sorted(path.name for path in OUT_DIR.iterdir() if path.suffix != ".png")
    if others:
        problems.append("PNG가 아닌 파일: %s" % ", ".join(others))
    for key in stickers.KEYS:
        path = OUT_DIR / ("%s.png" % key)
        if not path.is_file():
            problems.append("없음: %s" % path.name)
            continue
        raw = path.read_bytes()
        try:
            if not is_rgba(raw, TARGET_SIZE):
                problems.append("%s는 %dx%d RGBA가 아닙니다: %r" % (path.name, TARGET_SIZE, TARGET_SIZE, png_info(raw)))
        except BuildError as error:
            problems.append("%s: %s" % (path.name, error))
        if len(raw) > MAX_BYTES:
            problems.append("%s가 %d바이트로 64KB를 넘습니다." % (path.name, len(raw)))
    if not JS_PATH.is_file() or JS_PATH.read_text(encoding="utf-8") != render_js():
        problems.append("static/stickers.js가 app/stickers.py와 다릅니다(--js-only로 다시 만드세요).")
    return problems


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--js-only", action="store_true", help="static/stickers.js만 다시 만든다")
    mode.add_argument("--check", action="store_true", help="생성물만 검증한다")
    parser.add_argument("--zip", type=Path, help="512px 원본 PNG가 든 zip")
    args = parser.parse_args(argv)
    try:
        if args.check:
            problems = check()
            for problem in problems:
                print("✗", problem, file=sys.stderr)
            if problems:
                return 1
            print("✓ 스티커 %d종(%s) 검증 통과" % (len(stickers.KEYS), stickers.VERSION))
            return 0
        if not args.js_only:
            if not args.zip:
                parser.error("--zip 경로가 필요합니다(또는 --js-only / --check).")
            resize(read_sources(args.zip))
        write_js()
        problems = check() if not args.js_only else []
        for problem in problems:
            print("✗", problem, file=sys.stderr)
        if problems:
            return 1
        print("✓ 생성 완료: %s" % ("static/stickers.js" if args.js_only else "static/stickers/%s/*.png + static/stickers.js"
                                   % stickers.VERSION))
        return 0
    except (BuildError, zipfile.BadZipFile, subprocess.CalledProcessError) as error:
        print("✗", error, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
