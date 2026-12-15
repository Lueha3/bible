"""표정 이모티콘(스티커) 65종의 단일 진실 원천. 순수 데이터만 둔다(app.db를 불러오지 않는다).

- 키 형식: "<캐릭터>-<01..13>" (예: "cat-01"). 13번은 모든 캐릭터의 무표정이다.
- 에셋: static/stickers/<VERSION>/<키>.png (scripts/build_stickers.py가 만든다).
- 프런트엔드 목록: static/stickers.js (같은 스크립트가 이 모듈에서 생성한다).
"""

VERSION = "v1"

# 피커 탭 순서
CHARACTERS = (
    ("cat", "고양이"),
    ("owl", "부엉이"),
    ("fox", "여우"),
    ("rabbit", "토끼"),
    ("hamster", "햄스터"),
)

# 원본 zip 전역 번호 NN의 캐릭터 순서: (NN - 1) % 5
ZIP_ORDER = ("rabbit", "hamster", "fox", "owl", "cat")

EXPRESSIONS = {
    "cat": ("눈치", "한숨", "흐뭇", "분노", "빵터짐", "흥", "반했어", "공포", "냠냠", "씨익", "극혐", "멍", "무표정"),
    "owl": ("방긋", "충격", "감동", "의심", "고민", "어질어질", "뿌듯", "호통", "궁금", "민망", "정색", "어이없음", "무표정"),
    "fox": ("깔깔", "폭발", "뽀뽀", "메롱", "깜짝", "머쓱", "자신만만", "실연", "지루함", "폭소", "음흉함", "현타", "무표정"),
    "rabbit": ("신남", "비명", "하트", "의욕", "부탁", "엉엉", "윙크", "질색", "하품", "헉", "감탄", "의기양양", "무표정"),
    "hamster": ("당황", "오열", "수줍", "얼음", "군침", "삐짐", "기대", "걱정", "쿨쿨", "안도", "동공지진", "눈치보기", "무표정"),
}

NEUTRAL = 13
MIDDOT = "·"
CHARACTER_NAMES = dict(CHARACTERS)

KEYS = tuple("%s-%02d" % (char, n) for char, _ in CHARACTERS for n in range(1, len(EXPRESSIONS[char]) + 1))
KEY_SET = frozenset(KEYS)


def _split(key):
    if key not in KEY_SET:
        raise KeyError(key)
    char, number = key.split("-")
    return char, int(number)


def label(key):
    """"cat-01" → "고양이·눈치"."""
    char, number = _split(key)
    return "%s%s%s" % (CHARACTER_NAMES[char], MIDDOT, EXPRESSIONS[char][number - 1])


def fallback_text(key):
    """스티커만 보낸 댓글의 본문(푸시·구버전 화면·이미지 실패 시 보이는 대체 문구)."""
    return "(스티커) " + label(key)


def source_number(key):
    """원본 zip 전역 번호(1~65)."""
    char, number = _split(key)
    return (number - 1) * len(ZIP_ORDER) + ZIP_ORDER.index(char) + 1
