# SelahPlan — 시스템 아키텍처 및 기술 설계서 (ARCHITECTURE)

- **설계**: Gemini 4 Neon (High)
- **설계 원칙**: **Zero-Dependency, 즉시 실행 가능, 실시간 팀 공유, 확실한 07:00 알람**

---

## 1. 기술 스택 선정 이유

실행 환경(macOS Python 3.9+, SQLite3 내장, Node 미설치 환경 포함)에서도 별도 빌드나 패키지 설치 없이 단 1초 만에 구동되고, 로컬 네트워크·사내 서버·클라우드 어디서나 배포 가능한 경량 풀스택 구조를 채택합니다.

- **Backend**: Python 3.9+ 표준 라이브러리 (`http.server.ThreadingHTTPServer`, `sqlite3`, `json`, `threading`, `queue`, `datetime`, `zoneinfo`/`timezone(timedelta(hours=9))`)
  - 외부 pip 의존성 **0개**
  - SQLite WAL 모드(`PRAGMA journal_mode=WAL`)로 다수 팀원의 동시 읽기/쓰기 안정성 확보
  - **Server-Sent Events (`GET /api/events`)**로 별도 WebSocket 라이브러리 없이 팀원 간 실시간 변경 브로드캐스트
- **Frontend**: Vanilla ES6+ SPA (`static/index.html`, `static/styles.css`, `static/app.js`, `static/alarm.js`) + PWA (`static/manifest.json`, `static/sw.js`)
  - 외부 npm/번들러 의존성 **0개**
  - CSS Custom Properties 기반 디자인 토큰 (`docs/DESIGN_SYSTEM.md` & `docs/mockup.html`과 1:1 일치)
  - Web Audio API 차임벨 합성기 + Browser Notification API + 탭 타이틀 깜빡임 폴백
- **OS 백그라운드 알람 보조**: `scripts/proverbs_alarm.py` (macOS `osascript` 알림 + 선택적 Webhook 전송, `launchd` plist 생성 지원)

---

## 2. 디렉토리 구조

```text
bible/
├── README.md                    # 실행 방법, 기능 소개, macOS 07:00 백그라운드 알람 가이드
├── server.py                    # HTTP 서버 + REST API + SSE 브로커 + 정적 파일 서빙 진입점
├── app/
│   ├── __init__.py
│   ├── db.py                    # SQLite 스키마 초기화, 시드 데이터, CRUD 함수
│   ├── proverbs.py              # 잠언 31일 스케줄 엔진 (2026-12-13 시작, KST 계산, 순환 로직)
│   └── sse.py                   # Thread-safe SSE 클라이언트 구독/브로드캐스트 브로커
├── data/
│   └── proverbs_31.json         # 잠언 1장~31장 전체 핵심 성경 구절 + 묵상 포인트
├── static/
│   ├── index.html               # SPA 진입점
│   ├── styles.css               # 디자인 시스템 토큰 & 반응형 UI 스타일
│   ├── app.js                   # 상태 관리, 멀티 뷰 렌더링, CRUD, SSE 실시간 동기화
│   ├── alarm.js                 # 07:00 잠언 스케줄러, 일정 알람 폴러, Web Audio 차임벨, 스누즈
│   ├── manifest.json            # PWA 매니페스트
│   └── sw.js                    # Service Worker (오프라인 캐시 & 알림 클릭 포커스)
├── scripts/
│   └── proverbs_alarm.py        # 브라우저 종료 상태에서도 매일 07:00 macOS/Webhook 알림 발송
├── tests/
│   └── test_app.py              # DB, 잠언 31일 날짜 매핑, REST API, 알람 상태, SSE 통합 테스트
└── docs/
    ├── PRD.md                   # 제품 기획서 & 대중 플래너 벤치마킹 (Neon High)
    ├── ARCHITECTURE.md          # 시스템 아키텍처 & API 명세 (Neon High)
    ├── DESIGN_SYSTEM.md         # 컬러·타이포·컴포넌트 토큰 (Astra 6.2 High)
    └── mockup.html              # 인터랙티브 고충실도 디자인 목업 (Astra 6.2 High)
```

---

## 3. SQLite 데이터베이스 스키마

DB 파일 경로: `data/selahplan.db` (환경변수 `SELAHPLAN_DB_PATH`로 테스트/배포 시 오버라이드 가능, `.gitignore`에 포함)

### 3.1 `members` (팀원)
```sql
CREATE TABLE IF NOT EXISTS members (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    role TEXT NOT NULL DEFAULT '팀원',
    avatar_color TEXT NOT NULL DEFAULT '#4F46E5',
    created_at TEXT NOT NULL
);
```
기본 시드 팀원: `리더`, `기획`, `개발`, `디자인` (UI에서 자유롭게 추가/선택 가능)

### 3.2 `schedule_items` (5대 카테고리 공유 일정 & 커트라인)
```sql
CREATE TABLE IF NOT EXISTS schedule_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    category TEXT NOT NULL CHECK(category IN ('upload','dev','assignment','proposal','cutoff')),
    project TEXT NOT NULL DEFAULT '공통',
    assignee_id INTEGER REFERENCES members(id) ON DELETE SET NULL,
    status TEXT NOT NULL DEFAULT 'todo' CHECK(status IN ('todo','in_progress','review','done')),
    priority TEXT NOT NULL DEFAULT 'normal' CHECK(priority IN ('urgent','high','normal','low')),
    due_date TEXT NOT NULL,           -- YYYY-MM-DD (KST 기준)
    due_time TEXT DEFAULT '18:00',    -- HH:MM
    alarm_enabled INTEGER NOT NULL DEFAULT 1,
    alarm_at TEXT,                    -- YYYY-MM-DDTHH:MM (KST 기준 개별 알람 시각, NULL이면 당일 due_time 30분 전)
    alarm_fired INTEGER NOT NULL DEFAULT 0,
    description TEXT NOT NULL DEFAULT '',
    checklist_json TEXT NOT NULL DEFAULT '[]',
    created_by INTEGER REFERENCES members(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
```

### 3.3 `item_comments` (팀원 일정 코멘트)
```sql
CREATE TABLE IF NOT EXISTS item_comments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id INTEGER NOT NULL REFERENCES schedule_items(id) ON DELETE CASCADE,
    member_id INTEGER REFERENCES members(id) ON DELETE SET NULL,
    body TEXT NOT NULL,
    created_at TEXT NOT NULL
);
```

### 3.4 `devotional_settings` (잠언 알람 전역 설정 — 단일 row `id=1`)
```sql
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
```

### 3.5 `devotional_checkins` (팀원별 일일 말씀 확인/아멘 기록)
```sql
CREATE TABLE IF NOT EXISTS devotional_checkins (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    target_date TEXT NOT NULL,        -- YYYY-MM-DD (KST)
    day_number INTEGER NOT NULL,      -- 1..31
    member_id INTEGER NOT NULL REFERENCES members(id) ON DELETE CASCADE,
    note TEXT NOT NULL DEFAULT '',
    checked_at TEXT NOT NULL,
    UNIQUE(target_date, member_id)
);
```

---

## 4. 잠언 31일 스케줄 계산 규칙 (`app/proverbs.py`)

모든 날짜·시각 계산은 **KST (`UTC+09:00`)**를 명시적으로 사용합니다 (`datetime.timezone(datetime.timedelta(hours=9))` — Python 3.9에서 `tzdata` 없이도 100% 동작).

- `start_date`: 기본 `'2026-12-13'`
- 임의의 KST 날짜 `d`에 대해 `delta = (d - start_date).days`:
  - `delta < 0` (예: `2026-12-11`, `2026-12-12`):
    - 상태: `upcoming` (`days_until_start = -delta`)
    - 오늘의 프리뷰 구절: Day 1 (잠언 1장) 미리보기 제공 + `"2026-12-13 07:00 시작 예정 (D-2)"` 배지 표시
  - `0 <= delta < 31` (`2026-12-13` ~ `2027-01-12`):
    - 상태: `active`
    - `day_number = delta + 1` → 잠언 `(delta + 1)`장 구절 반환
  - `delta >= 31`:
    - `auto_loop == 1`이면 `day_number = (delta % 31) + 1`, `cycle = (delta // 31) + 1`
    - `auto_loop == 0`이면 상태 `completed`, Day 31 표시
- 31일 전체 일정 목록 API(`GET /api/devotional/calendar`)는 `start_date`부터 31일간의 날짜, 요일, 장·절, 구절 요약, 팀원 체크인 수를 함께 반환합니다.

---

## 5. REST API & SSE 명세

| Method | Endpoint | 설명 |
|---|---|---|
| `GET` | `/api/bootstrap` | 초기 로드 일괄 응답 (팀원, 일정 목록, 오늘의 잠언, 설정, 오늘 체크인) |
| `GET` | `/api/members` | 팀원 목록 조회 |
| `POST` | `/api/members` | 팀원 추가 (`name`, `role`, `avatar_color`) |
| `GET` | `/api/items` | 일정 목록 조회 (`category`, `status`, `project`, `assignee_id`, `q` 필터) |
| `POST` | `/api/items` | 일정 생성 → SSE `item_created` 브로드캐스트 |
| `PATCH` | `/api/items/<id>` | 일정 부분 수정(상태 변경, 알람 토글, 체크리스트 등) → SSE `item_updated` |
| `DELETE` | `/api/items/<id>` | 일정 삭제 → SSE `item_deleted` |
| `GET` | `/api/items/<id>/comments` | 일정 코멘트 목록 |
| `POST` | `/api/items/<id>/comments` | 코멘트 작성 → SSE `comment_created` |
| `GET` | `/api/devotional/today` | 오늘(또는 `?date=YYYY-MM-DD`)의 잠언 구절, 상태, 체크인 목록, 다음 알람까지 남은 초 |
| `GET` | `/api/devotional/calendar` | 31일 전체 잠언 스케줄 + 일자별 체크인 현황 |
| `PATCH` | `/api/devotional/settings` | 알람 시각(`07:00`), 시작일(`2026-12-13`), 사운드/자동순환 설정 변경 → SSE `settings_updated` |
| `POST` | `/api/devotional/checkin` | 특정 날짜의 팀원 말씀 확인(아멘) + 짧은 묵상 메모 저장 → SSE `devotional_checked_in` |
| `GET` | `/api/alarms/due` | 현재 KST 시각 기준 발송 필요한 일정 알람 목록 |
| `POST` | `/api/alarms/<id>/ack` | 일정 알람 확인 처리 (`alarm_fired = 1`) |
| `GET` | `/api/events` | **SSE 스트림** (`text/event-stream`, 20초 heartbeat) |

---

## 6. 클라이언트 알람 엔진 설계 (`static/alarm.js`)

1. **1초/10초 정밀 시계 루프**:
   - 매 1초마다 KST 현재 시각(`HH:MM:SS`) 계산 및 헤더의 **"다음 07:00 말씀까지 HH:MM:SS"** 카운트다운 갱신.
   - `alarm_enabled == true`이고 현재 KST 시각이 설정된 `alarm_time` (`07:00`) 이상이며, `localStorage`의 `selahplan_verse_shown_<YYYY-MM-DD>`가 기록되지 않은 경우 **자동으로 잠언 알람 모달 트리거**!
     - `2026-12-13` 이전(`upcoming`)에는 정시 자동 강제 팝업을 띄우지 않고(사용자가 "지금 테스트" 또는 "사전 미리보기" 클릭 시에만 모달 표시), **2026-12-13 07:00부터 매일 자동으로 팝업**되도록 정확히 제어 (단, 설정에서 `시작일 전에도 매일 07:00 테스트 팝업` 옵션도 선택 가능).
2. **스누즈(Snooze)**:
   - `5분 뒤` 또는 `10분 뒤` 클릭 시 `snoozeUntil` 타임스탬프 저장 → 해당 시각 도달 시 모달 + 차임벨 재실행.
3. **일정/커트라인 알람**:
   - 매 15초마다 `alarm_enabled = 1 && alarm_fired = 0 && status != 'done'`인 일정의 `alarm_at`이 현재 KST 시각 이하인지 검사 → 우측 상단 알람 배너 + 차임벨 + 브라우저 Notification 표시 + 확인 시 `POST /api/alarms/<id>/ack`.
4. **Web Audio API 차임벨**:
   - 사용자 첫 인터랙션 시 `AudioContext` unlock. C5 → E5 → G5 → C6 부드러운 사인파 아르페지오(0.8초 페이드아웃) 재생. 브라우저 자동재생 정책으로 오디오가 차단된 경우 시각적 "소리 켜기" 버튼과 타이틀 깜빡임으로 우아하게 폴백.

---

## 7. 보안 및 안정성 기준
- SQLite 모든 쿼리는 **파라미터 바인딩(`?`)**만 사용 (SQL Injection 원천 차단).
- 프론트엔드 모든 사용자 입력 텍스트는 `textContent` 또는 엄격한 HTML 이스케이프 헬퍼로 렌더링 (XSS 차단).
- 정적 파일 서빙은 `static/` 디렉토리 경계(`Path.resolve().is_relative_to(...)`) 검증으로 Path Traversal 차단.
- 서버 바인딩은 기본 `127.0.0.1:8787`, 환경변수 `HOST=0.0.0.0 PORT=8787`로 팀 내 LAN 공유 즉시 전환 가능.
