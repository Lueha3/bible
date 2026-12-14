# JenfloxPlan 디자인 시스템 (Notion 앱 벤치마킹 v2)

- **리디자인**: Gemini 4 Neon (High)
- **기준 목업**: [mockup.html](mockup.html) · **실구현**: [index.html](../static/index.html) · [styles.css](../static/styles.css)

### JenfloxPlan 로고

![JenfloxPlan 펼친 책](../static/icon.svg)

흰색(`#FFFFFF`) 바탕에 검은 선(`#111111`)으로 펼친 책과 중앙 책등을 그립니다. 앱 아이콘은 64×64 라운드 사각형에 책을 크게 배치합니다. 사이드바는 36px 박스에 24px 책과 15px 굵기 600 워드마크를 사용합니다. 상단 경로에서는 이름 앞에 22px 박스와 15px 책을 둡니다. 두 박스 모두 `1px solid #E5E5E3` 테두리를 사용합니다.

## 1. 핵심 방향 (Notion App Benchmark)

기존의 올리브그린·베이지 종이·산/일출 일러스트·세리프 로고를 모두 제거하고, 실제 **Notion 데스크톱·웹 앱** 특유의 극도로 정제된 현대적 워크스페이스 디자인으로 재구성했습니다.

- **순백 작업 캔버스 (`#FFFFFF`)** + **웜 스톤 사이드바 (`#F7F7F5`)** + **차콜 텍스트 (`#37352F`)**
- **Notion 블루 프라이머리 액션 (`#2383E2`)**, 슬림한 `28px` 높이 버튼과 `45px` 상단 브레드크럼 바
- **오늘의 잠언 → Notion Callout Block (`#F7F6F3`)**: 일러스트 대신 콤팩트하고 차분한 콜아웃 블록
- **투명 칸반 칼럼 + Notion 상태 필 + 하단 `+ 새 일정` 고스트 버튼**
- **Notion Side Peek 우측 드로어 (`440px`)**: 보더 없는 속성 행(hover 시 `#EFEFED` 하이라이트)과 `24px` 볼드 인라인 제목

## 2. 컬러 토큰

| 토큰 | 값 | 용도 |
|---|---|---|
| `--canvas` / `--surface` | `#FFFFFF` | 메인 작업 캔버스, 카드, 모달, Side Peek |
| `--sidebar` | `#F7F7F5` | 좌측 240px 내비게이션 |
| `--callout` | `#F7F6F3` | 오늘의 잠언 Callout 블록, 모달 인용구 |
| `--line` / `--line-soft` | `#E9E9E7` / `rgba(55,53,47,.09)` | 헤어라인 구분선 |
| `--ink` / `--muted` / `--faint` | `#37352F` / `#787774` / `#9B9A97` | 본문 / 보조 / 메타 |
| `--brand` / `--brand-hover` | `#2383E2` / `#1B72C9` | 새 일정 CTA, 체크박스, 포커스 링, 진행 바 |
| `--green` / `--red` | `#0F7B6C` / `#EB5757` | 실시간 연결 점 / 캘린더 오늘 날짜 원형 |

### 5대 카테고리 Notion 파스텔 필

| 키 | 레이블 | 배경 (`-tint`) | 텍스트 (`-text`) | 도트 |
|---|---|---|---|---|
| `upload` | 업로드 일정 | `#F5E0E9` | `#69314C` | `#C14C8A` |
| `dev` | 개발할 프로그램 | `#D3E5EF` | `#183347` | `#2383E2` |
| `assignment` | 과제 | `#DBEDDB` | `#1C3829` | `#0F7B6C` |
| `proposal` | 기획안 일정 | `#FDECC8` | `#402C1B` | `#CB912F` |
| `cutoff` | 프로젝트 커트라인 | `#FFE2DD` | `#B9382C` | `#E03E3E` |

### 보드 상태 필

| 상태 | 배경 | 텍스트 | 도트 |
|---|---|---|---|
| `todo` (예정) | `#E3E2E0` | `#37352F` | `#787774` |
| `in_progress` (진행 중) | `#D3E5EF` | `#183347` | `#2383E2` |
| `review` (검수) | `#FDECC8` | `#402C1B` | `#CB912F` |
| `done` (완료) | `#DBEDDB` | `#1C3829` | `#0F7B6C` |

## 3. 타이포그래피 & 간격

- **단일 현대 산세리프 체계** (`ui-sans-serif, -apple-system, BlinkMacSystemFont, "Segoe UI", "Inter", "Apple SD Gothic Neo", "Noto Sans KR", sans-serif`) + `tabular-nums`
- 페이지 제목 `30px` Bold (`-0.025em`) · 잠언 콜아웃 본문 `16.5px` SemiBold (`1.55`) · 카드 제목 `13.5px` Medium · 사이드바/표 `13.5px` · 메타/배지 `11–12px`
- 카드 그림자: `0 1px 2px rgba(15,15,15,.06), 0 0 0 1px rgba(55,53,47,.08)` (무거운 보더 대신 Notion 특유의 미세 1px 링 + 소프트 섀도)

## 4. 반응형 규칙

- **1280px+**: 240px 고정 사이드바 + 4열 보드 + 3열 커트라인 스트립 + 7열 캘린더/잠언 달력
- **1120px 이하**: 좌측 사이드바를 햄버거 드로어로 전환
- **820px 이하**: 2열 보드, 5열 잠언 달력, 컴팩트 리스트
- **620px 이하**: 1열 커트라인 스트립, 3열 잠언 달력, 2줄 상단 바
