# GPT-6.2 Sol 구현 지시서 · JenfloxPlan v4

[목업](mockup.html)과 [디자인 시스템](DESIGN_SYSTEM.md)을 기준으로 작업한다. 목업은 2026-12-14 KST와 예시 팀을 고정한 로컬 시연용이다. 저장·실시간 연결·알림 발송·스누즈 타이머는 실제 앱 코드를 유지한다. 목업의 인라인 이벤트나 샘플 데이터를 운영 코드로 옮기지 않는다.

## 1. 변경 범위와 순서

1. `static/index.html`에서 theme-color를 #FFFFFF로 바꾼다. 원본 책·JenfloxPlan, 헤더, 탭, 스트립, #view 순으로 구성한다. 기존 #sidebar는 모든 폭에서 #mobileNav 안에 한 번만 마운트하고 메뉴 버튼을 노출한다. #member와 #online은 헤더로 이동하고 작은 화면은 이니셜과 상태 점에 접근성 이름을 준다. #search는 검색 버튼으로 펼치고 / 단축키도 먼저 펼친 뒤 포커스한다. #pageTitle 등 중복 제목은 .sr 처리한다. #overview는 적어도 calendar와 board에서 보이게 한다. #heroVerse를 누르는 preview 버튼에 #previewLabel을 연결한다. #heroPrompt와 전체 메타는 말씀 모달에서도 읽게 한다.
2. `static/styles.css`에서 기존 고정 240px 열과 색상·그림자·반응형 덮어쓰기를 교체한다. .shell은 단일 열, .month는 repeat(7,minmax(0,1fr)), 자식 min-width 0. #view 안에 도구 행을 포함한 달력과 aside를 형제로 둔다. 960px 미만은 같은 aside를 아래로 흐르게 한다. .brandmark 36/22px와 기존 SVG path를 유지한다. [hidden]과 :focus-visible, reduced-motion을 존중한다.
3. `static/app.js`의 views 순서를 calendar, board, cutoffs, readings로 바꾸고 state.view = 'calendar', state.selectedDate = today()로 초기화한다. 기존 layout과 selahplan_layout, selahplan_member_id는 유지한다. moveMenu()의 1121px 분기와 change 리스너를 새 메뉴 구조에 맞게 함께 정리한다. 숨겨진 메뉴 밖에도 여는 동작이 있어야 한다. render()의 board 전용 overview 조건을 수정하고 #strip은 기존 hard 조건을 dueOrder로 정렬해 가장 빠른 마감과 추가 건수 또는 0건을 data-view="cutoffs" 필 하나로 표현한다. 탭과 범례는 기존 이벤트 위임을 사용한다.
4. `static/sw.js`에서 CACHE를 정확히 `jenfloxplan-v4`로 올린다. SHELL, 네트워크 우선, API 캐시 제외, 이전 버전 정리, notificationclick 경로를 보존한다. icon.svg, alarm.js, API, DB, 테스트는 변경하지 않는다.

## 2. 선택일과 렌더링

- 날짜 키는 KST YYYY-MM-DD. 첫 refresh()에서 syncClock(data.server_time) 후 goToday()가 year·0 기반 month·selectedDate를 함께 설정한다. 이후 refresh()와 탭 왕복에서는 선택을 유지한다. 자정에는 어제를 따라가던 선택만 오늘로 이동한다. 다른 날짜 탐색은 보존한다. state.calendar는 잠언 31일 데이터 전용이다.
- calendarView(list)는 filtered() 결과를 dueOrder로 정렬해 due_date별 Map으로 묶고 그리드와 선택일 피드에 같은 배열을 쓴다. new Date(Date.UTC(...))와 UTC getter로 주의 앞뒤 날짜, 윤년, 연도 경계를 처리한다. 이전·다음은 대상 월 1일, 오늘은 goToday(), 전후 달 셀은 해당 날짜와 월을 선택한다.
- 날짜 버튼에 새 data-select-date="YYYY-MM-DD", aria-pressed, 오늘에 aria-current="date". ::after로 빈 셀까지 클릭 영역을 늘리고 형제 일정 버튼을 위에 놓는다. 더보기는 같은 선택 훅과 data-slot="more". data-day는 잠언 전용이다. document click 위임에서 d.selectDate를 처리하고 renderView() 후 선택 버튼의 포커스를 복원한다. 모바일 더보기는 피드로 이동한다. 피드 제목·건수에 aria-live="polite"를 적용한다.
- 바는 data-item과 data-slot="calendar", 피드 행은 data-item과 data-slot="feed". d.item 분기에서 calendar 슬롯만 findItem(id).due_date를 먼저 선택하고 렌더한 뒤 openDrawer(id)를 한 번 호출한다. data-select-date를 같은 버튼에 넣지 않는다. 배너·보드·목록·커트라인의 기존 열기 경로는 유지한다. 드로어 닫기 후 원래 슬롯으로 포커스를 돌려준다.
- + 이 날 일정 추가에 data-new-date를 부여한다. openEntry(status = 'todo', date = today())의 두 번째 인자로 전달한다. 월간의 상단 새 일정과 N도 선택일을 사용한다. 저장 후 실제 result.item.due_date로 이동하고 가리는 필터는 기존처럼 해제한다. 취소 시 선택과 필터를 보존한다. 편집으로 날짜가 변경되면 원래 피드에서 빠지고 새 셀에 반영된다.
- 검색·카테고리·프로젝트·담당자(미지정 포함)·초기화는 그리드와 피드를 동시에 갱신한다. 일정 0건, 필터로 0건, 댓글 없음, 로딩 실패와 재시도를 구분한다. 폼 입력·스크롤·모달을 렌더마다 초기화하지 않는다. 모든 외부 문자열은 esc() 또는 textContent로 처리한다.

## 3. 댓글과 실시간 동기화

1. 일정의 comment_count로 행별 수와 합계를 먼저 보여준다. 선택일에 댓글이 있는 일정만 GET /api/items/{id}/comments로 조회해 최신 댓글 한 개를 표시한다. 전체 월 선조회는 피한다. id별 캐시와 진행 중 요청을 공유하고 응답의 날짜·대상 id를 확인한다. 피드 응답은 해당 미리보기만 갱신한다. state.comments와 loadComments()는 열린 드로어 전용으로 유지한다.
2. 기존 addComment()는 열린 itemId 외에는 즉시 반환한다. 그 분기 앞에서 POST 성공과 SSE comment_created를 공통 함수로 처리한다. comment.id 중복을 제거하고 캐시 무효화 후 해당 일정 댓글을 다시 읽어 배열 길이로 수를 맞춘다. POST와 SSE가 겹쳐도 이중 증가하지 않아야 한다. 늦은 응답은 요청 세대로 걸러낸다. 삭제 시 캐시를 비운다.
3. /api/bootstrap 재수신 시 comment_count가 달라진 캐시를 갱신한다. /api/events의 connected, mode, heartbeat, item_created, item_updated, item_deleted, comment_created, member_created, settings_updated, devotional_checked_in, 재연결과 poll 모드 5초 대체 경로, visibilitychange와 입력 중 poll 보류를 보존한다. deletedIds, updated_at 비교, syncDrawer(), flushDrawer(), render()의 data 속성 기반 포커스 복원을 유지한다.

## 4. 기존 DOM 계약

아래 이름은 대소문자까지 보존한다. 동적 id는 해당 뷰·폼이 열릴 때 한 번만 생성한다. 고정 dialog는 시작 시 close 리스너가 연결되므로 노드 자체를 교체하지 않는다.

| 영역 | id |
|---|---|
| 아이콘·메뉴 | icons, i-${name}, shell, sidebar, online, onlineText, memberAvatar, memberName, member, sideViews, categories, mobileNav |
| 헤더·본문 | crumb, search, alarmPill, alarmLabel, alarmCountdown, previewLabel, pageTitle, clock, overview, heroMeta, startBadge, heroVerse, heroPrompt, checkStack, checkCount, checkButton, strip, tabs, view, viewTitle |
| 말씀·설정 | alarm, alarmTitle, readingNote, readingPeople, settings, settingsTitle, settingsForm, settingsCountdown, beforeStart, volume |
| 상세 | drawer, drawerTitle, drawerTag, drawerProjects, checkProgress, checklist, check${n}, checklistForm, commentCount, commentList, commentForm |
| 생성·안내 | entry, entryTitle, entryForm, entryProjects, memberForm, banners, toast |

- 공통 훅은 data-i, data-close, data-state(online/offline), data-on, data-view(calendar/board/cutoffs/readings), data-category(upload/dev/assignment/proposal/cutoff), data-filter(project/assignee), data-layout(board/list), data-month(-1/1), data-day(1~31), data-item, data-toggle, data-new-status(todo/in_progress/review/done), data-new-date, data-slot(기존 foot 포함).
- data-action 값은 menu, settings, preview, new, checkin, amen, sound-on, sound-test, verse-test, permission, today, reset, delete. 알람 훅은 data-ack, data-item-snooze, data-snooze(5/10).
- 편집 훅은 data-property(title/category/project/assignee_id/status/priority/due_date/due_time/alarm/alarm_at/description), data-check, data-uncheck, data-saved, data-armed, data-busy. .page-emoji와 .title-input은 JS가 직접 찾는다. 삭제 2단계 확인, 한글 조합 중 Enter 보호, /·N·B, ESC와 바깥 클릭 닫기를 유지한다.
- form name도 유지한다. entryForm은 title, category, assignee_id, project, due_date, due_time, status, priority, alarm, description. memberForm은 name, role, avatar_color. checklistForm은 text, commentForm은 body. settingsForm은 alarm_time, start_date, alarm_enabled, sound_enabled, auto_loop. 팀원 select의 add 값과 생성 후 자동 전환을 보존한다.

## 5. alarm.js 연동

- 기존 import 전부와 단일 AlarmEngine을 유지한다. getState → state, isDeleted → deletedIds, onTick → renderClock, onDayChange → reloadDay, onVerse → openReading, onItems → renderBanners, onOpen → openTarget, fetchDue → /api/alarms/due의 alarms. refresh 성공 후 connect()와 engine.start()는 한 번씩만 호출한다.
- kst, syncClock, nextAlarm, formatLeft, engine.beforeStart, settingsChanged, checkItems를 유지한다. 표시 시각은 settings.alarm_time(기본 매일 07:00 Asia/Seoul)을 따른다. 첫 pointerdown/keydown의 unlockAudio, chime, 볼륨, 알림 권한, stopFlash, 소리 차단 복구와 설정 테스트를 보존한다.
- preview → openReading(), 테스트 → engine.ringVerse('test'). alarm/missed/snooze/test/open 모드, 예정·진행·완주·자동 반복, 지난 날짜 메모와 미래 날짜 읽기 전용을 유지한다. 스트립 checkin은 state.devotional.date, 모달 amen은 state.reading.date와 readingNote를 사용한다. 성공 시 clearSnooze(), refreshDevotional(). 체크인 완료 버튼은 비활성화한다.
- 잠언 5/10분 snoozeVerse, 일정 5분 snoozeItem, /api/alarms/{id}/ack, 일정 알람 끄기·10/30/60분 전·직접 지정, hostNotices와 dialogStack을 보존한다. SW notification-click 메시지와 ?item= / ?alarm=verse 진입도 확인한다.

## 6. 인수 기준

- 레포 루트에서 `python3 -m unittest discover -s tests -v` 실행. 기존 32개 전부 OK, 실패·오류·건너뜀 0. 이 테스트만으로 화면 동작은 검증되지 않는다.
- 1280px에서 좌우, 728px와 390px에서 상하. 가로 스크롤 없이 7열, 긴 제목·댓글, 6주 달력, 월 경계, 오늘과 선택일 분리, 빈 날 생성·취소, 더보기, 필터 초기화와 키보드 포커스를 확인한다.
- 보드 4상태·목록 완료 전환, 프로젝트별 마감과 완료율, 31일 잠언, 팀원 추가·교체, 상세 수정·삭제·체크리스트·댓글을 확인한다. 두 창에서 SSE와 poll 각각 댓글 중복·갱신·작성 중 입력 보존을 확인한다.
- 알람 미리보기와 테스트, 스누즈, 아멘, 소리 거부, 일정 배너 확인, 알림 딥링크, 재접속 후 캐시 v4 활성화와 v3 제거를 확인한다. 실제 알람 시각과 팀 설정을 시험 후 복원한다.
