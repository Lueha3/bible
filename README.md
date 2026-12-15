# SelahPlan (셀라플랜)

팀이 함께 쓰는 일정·커트라인 플래너입니다. 매일 아침 07:00(한국 시간)에 잠언을 한 장씩, 31일 동안 알려 줍니다.

- 잠언 31일: **2026-12-13(1장) ~ 2027-01-12(31장)**, 이후 1장부터 자동 순환
- Python 3.9 이상만 있으면 됩니다. pip·npm 패키지를 설치하지 않습니다.

## 빠른 실행

```bash
python3 server.py
```

브라우저에서 <http://localhost:8787>을 엽니다. 첫 실행 때 `data/selahplan.db`와 예시 일정이 만들어지고, `Ctrl+C`로 종료합니다.

| 환경변수 | 기본값 | 설명 |
|---|---|---|
| `HOST` | `127.0.0.1` | 접속을 받을 주소 |
| `PORT` | `8787` | 포트 |
| `SELAHPLAN_DB_PATH` | `data/selahplan.db` | SQLite DB 파일 |
| `SELAHPLAN_NOW` | 없음 | 시험용 시작 시각(KST). 예: `2026-12-13T06:59:50` |
| `TEAM_ACCESS_CODE` | 없음 | 설정하면 팀 입장 코드를 입력한 기기만 일정 API를 쓸 수 있습니다. 비워 두면 지금처럼 링크만으로 접속합니다. |

예시 일정을 포함해 처음부터 다시 시작하려면 서버를 끄고 `data/selahplan.db*` 파일을 지우세요.

## 공개 링크로 24시간 배포하기 (Vercel + Neon Postgres 추천)

무료로 24시간 무절전·영구 저장되는 팀 공유 링크(`https://<프로젝트명>.vercel.app`)를 만들 수 있습니다.

1. **Neon 프로젝트 준비**
   - [Neon 콘솔](https://console.neon.tech)에서 프로젝트를 만들고 **Connection string**(`postgresql://...`)을 복사합니다. *(또는 Vercel 대시보드 Storage 탭에서 Neon을 1클릭 연동하면 환경변수가 자동 등록됩니다.)*
2. **Vercel 프로젝트 연결**
   - [Vercel 대시보드](https://vercel.com/new) → **Import Git Repository** → `Lueha3/bible` 선택
   - **Environment Variables**에 아래 하나를 추가합니다:
     - `DATABASE_URL` = 복사한 Neon `postgresql://...` 주소 *(Vercel Marketplace로 Neon을 붙이면 자동 입력됨)*
   - **Deploy** 클릭 (약 1분 완료)
3. **연결 확인**
   - 배포된 주소 뒤 `/healthz`를 열었을 때 `{"ok": true, "storage": "postgres"}`가 보이면 Neon DB 영구 저장 연동 완료입니다.
   - `"storage": "sqlite"`와 `"ephemeral": true`가 보이면 `DATABASE_URL`이 빠진 상태입니다. 이때는 Vercel의 임시 `/tmp` SQLite에 저장되어 데이터가 사라질 수 있으며, 앱 상단에도 경고 배너가 표시됩니다.
   - 첫 접속 시 스키마와 예시 일정이 Neon에 자동 생성되며, Vercel 환경에서는 5초 자동 동기화로 팀원 화면이 함께 갱신됩니다.

### Render 원클릭 배포 (대안)

팀원 누구나 인터넷 주소(`https://selahplan.onrender.com` 형태)로 접속하고 실시간 동기화·브라우저 OS 알림까지 쓰려면 Render에 바로 배포할 수 있습니다.

[![Deploy to Render](https://render.com/images/deploy-to-render-button.svg)](https://render.com/deploy?repo=https://github.com/Lueha3/bible)

1. 위 버튼(또는 <https://render.com/deploy?repo=https://github.com/Lueha3/bible>)을 눌러 GitHub 계정으로 로그인합니다.
2. `render.yaml` 설정이 자동으로 불러와집니다. **Apply / Create Blueprint**를 누르면 약 1분 뒤 HTTPS 공개 링크가 생성됩니다.
3. Railway·Fly.io·Koyeb 등 다른 클라우드에서도 루트의 `Dockerfile`로 바로 배포할 수 있습니다.

> **참고 (데이터 영속성)**
> - **Render 무료 플랜(Free)**은 15분간 접속이 없으면 절전 모드에 들어가 첫 접속에 20~30초 걸릴 수 있고, 서버 재시작/재배포 시 로컬 SQLite 파일이 초기화됩니다.
> - 팀 일정을 재배포 후에도 영구 보존하려면 Render에서 **Persistent Disk**를 `/var/data`에 마운트하고 환경변수 `SELAHPLAN_DB_PATH=/var/data/selahplan.db`를 설정하세요. (Railway·Fly.io 볼륨 마운트도 동일)
> - 로그인·비밀번호 없이 링크로 바로 편집할 수 있도록 설정되어 있으므로, 링크는 팀원에게만 공유하는 것을 권장합니다.

## 팀 입장 코드 (`TEAM_ACCESS_CODE`, 선택)

공개 링크가 퍼질 걱정이 있으면 환경변수 `TEAM_ACCESS_CODE`를 설정하세요(Vercel: Settings → Environment Variables).

- **12자 이상의 무작위 코드**를 권장합니다. 예: `python3 -c "import secrets; print(secrets.token_urlsafe(12))"`
- 처음 접속한 기기는 입장 코드를 한 번 입력하면 180일 동안 유지되는 `HttpOnly` 쿠키를 받습니다. 쿠키에는 코드 원문이 아니라 코드에서 파생한 HMAC만 담깁니다.
- 코드를 바꾸면 기존 쿠키는 모두 무효가 되어 팀원 전원이 새 코드를 다시 입력해야 합니다.
- 틀린 코드는 0.4초 늦게 응답하지만, 이는 사람의 연속 오입력을 늦출 뿐 **병렬 대입 공격을 막는 기능이 아닙니다.** 그래서 짧은 코드는 쓰지 마세요.
- 화면·정적 파일(`/`, `/app.js` 등), `/robots.txt`, `/healthz`는 코드 없이 열리고, `/api/*`와 `/api/events`만 보호됩니다. 사이트는 `noindex`·`robots.txt`로 검색 노출도 막습니다.
- **롤아웃 순서**: ① 팀원에게 코드를 먼저 안내 → ② 환경변수 설정 후 재배포 → ③ 각 팀원이 새로고침해 코드 입력. 보호 모드가 켜지면 앱은 기기에 저장해 두던 일정 스냅샷(빠른 첫 화면용 캐시)을 지우고 더 이상 저장하지 않습니다. 이미 받아 둔 서비스 워커 화면 파일에는 일정 데이터가 들어 있지 않습니다.

## 휴대폰 알림 (iPhone·Android Web Push, 선택)

앱을 닫아도 휴대폰으로 **아침 잠언**, **오늘의 일정 요약**, **새 일정·댓글**, (선택) **일정 알람**을 받습니다.

### 1. VAPID 키 만들기 (한 번만)

```bash
npx web-push generate-vapid-keys        # Public Key / Private Key 두 줄이 나옵니다
# 또는 Python: pip install py-vapid && vapid --gen && vapid --applicationServerKey
```

### 2. Vercel 환경변수 (Settings → Environment Variables)

| 이름 | 값 |
| --- | --- |
| `VAPID_PUBLIC_KEY` | 위에서 만든 Public Key (base64url) |
| `VAPID_PRIVATE_KEY` | 위에서 만든 Private Key (base64url, **절대 공개 금지**) |
| `VAPID_SUBJECT` | 연락처, 기본값 `mailto:admin@jenflox-plan.vercel.app` |
| `CRON_SECRET` | 16자 이상 무작위 문자열. Vercel Cron이 `Authorization: Bearer <CRON_SECRET>`으로 호출합니다 |

두 VAPID 키가 모두 있어야 켜집니다. 없으면 설정 화면에 '준비 중'으로 표시되고 서버는 아무것도 보내지 않습니다. 키를 바꾸면 기존 구독은 다음 실행 때 새 키로 자동 재등록됩니다. 발송에는 `requirements.txt`의 `pywebpush`를 씁니다(로컬 실행·테스트에는 필요 없음).

### 3. 크론

- **Vercel Hobby 일일 크론**: `vercel.json`의 `0 22 * * *`(UTC) = 매일 **07:00 KST**에 `/api/cron/daily`가 실행되어 잠언(알람 시각이 지났을 때만)과 팀원별 일정 요약을 보내고 14일 지난 발송 기록을 정리합니다. Hobby 크론은 지정한 시(hour) 안의 아무 때나 실행될 수 있습니다.
- **선택: 외부 5분 크론** — 정확한 일정 알람과, 07:00보다 늦은 잠언 알람 시각까지 챙기려면 cron-job.org 같은 외부 서비스에서 5분마다 아래를 호출하세요.

  ```bash
  curl -H "Authorization: Bearer $CRON_SECRET" https://<배포 주소>/api/cron/due
  ```

  알람 시각이 된 일정을 담당자(커트라인·미배정은 전원)에게 보내고, 아직 못 보낸 오늘 잠언·요약도 보강합니다. 같은 알림은 DB 선점(`push_log`)으로 한 번만 보내집니다.
- `CRON_SECRET`이 없으면 크론 API는 503, 토큰이 틀리면 401을 돌려줍니다. 크론 API는 팀 입장 코드와 무관하게 이 토큰으로만 인증합니다.

### 4. 팀원 휴대폰에서 켜기

- **iPhone (iOS 16.4+)**: Safari로 접속 → 공유 버튼 → **홈 화면에 추가** → 홈 화면의 JenfloxPlan 아이콘으로 열기 → 팀원 선택 → 알람 설정(모바일은 프로필 시트)의 **휴대폰 알림 켜기** → 허용 → **테스트**.
  - 홈 화면 앱은 Safari와 쿠키·저장소가 분리되어 입장 코드와 팀원 선택을 한 번 더 해야 합니다.
  - 카카오톡 등 앱 내 브라우저에서는 쓸 수 없습니다.
- **Android Chrome**: 그대로 **휴대폰 알림 켜기**를 누르면 됩니다(홈 화면 추가 권장).
- 팀원을 바꾸면 이 기기 구독이 새 팀원에게 자동으로 연결됩니다. 휴대폰 알림이 켜진 기기에서는 같은 알람의 브라우저 OS 알림을 중복으로 만들지 않습니다(앱 안 팝업·소리는 그대로).

## 팀과 함께 쓰기 (같은 네트워크)

```bash
HOST=0.0.0.0 python3 server.py
```

팀원은 `http://<서버 컴퓨터의 IP>:8787`로 접속합니다. macOS에서는 `ipconfig getifaddr en0`으로 IP를 확인할 수 있습니다.

- **로그인 기능이 없습니다.** 주소를 아는 사람은 누구나 일정을 보고 바꿀 수 있으니 믿을 수 있는 네트워크에서만 쓰고, 인터넷에 직접 공개하지 마세요.
- 브라우저 알림과 앱 설치는 브라우저 정책상 `localhost` 또는 HTTPS에서만 됩니다. `http://IP` 주소로 접속한 팀원에게는 팝업과 소리만 동작합니다.

## 기능

- **5가지 일정**: 업로드, 개발할 프로그램, 과제, 기획안, 프로젝트 커트라인
- **4가지 화면**: 보드(목록 전환), 월간 캘린더, 프로젝트 커트라인, 잠언 31일
- **상세 편집**: 담당자, 상태, 우선순위, 마감, 알람, 메모, 체크리스트, 댓글. 바꾸면 바로 저장됩니다.
- **실시간 공유**: 다른 팀원의 변경과 말씀 확인이 새로고침 없이 나타납니다.
- **단축키**: `N` 새 일정, `/` 검색, `B` 오늘의 말씀

### 잠언 알람

상단의 `매일 07:00 잠언 알람 ON`을 누르면 시각, 시작일, 소리, 자동 순환을 바꾸거나 **소리 테스트**와 **잠언 알람 지금 테스트**를 실행할 수 있습니다.

- 앱이 열려 있으면 정해진 시각에 팝업과 차임벨이 울립니다.
- 그 시각을 놓쳤다면, 그날 처음 앱을 열 때 팝업이 뜹니다. 이미 말씀을 확인했다면 뜨지 않습니다.
- 5분·10분 뒤 다시 알림을 고를 수 있고, `아멘, 확인했어요`를 누르면 팀 화면에 표시됩니다.
- 시작일 전에는 자동으로 뜨지 않습니다. 알람 설정의 `시작일 전에도 팝업 띄우기`로 미리 시험할 수 있습니다.
- 브라우저는 페이지를 한 번 클릭하기 전까지 소리를 막을 수 있습니다. 이때는 팝업에 `소리 켜기` 버튼이 나타납니다.

일정 알람은 기본으로 마감 30분 전에 울립니다. 한 명이 `확인`을 누르면 팀 전체에서 해제됩니다.

## 브라우저를 꺼도 울리는 알람 (macOS)

먼저 내용을 확인하고 알림을 하나 보내 봅니다.

```bash
python3 scripts/proverbs_alarm.py --dry-run
python3 scripts/proverbs_alarm.py --date 2026-12-13
```

매일 자동으로 실행되게 등록합니다.

```bash
mkdir -p ~/Library/LaunchAgents
python3 scripts/proverbs_alarm.py --print-launchd > ~/Library/LaunchAgents/com.selahplan.proverbs.plist
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.selahplan.proverbs.plist
```

해제:

```bash
launchctl bootout gui/$(id -u)/com.selahplan.proverbs
rm ~/Library/LaunchAgents/com.selahplan.proverbs.plist
```

- 앱에서 **알람 시각을 바꾸거나 프로젝트 폴더를 옮기면** 해제한 뒤 다시 등록하세요.
- Mac이 잠자고 있었다면 깨어난 뒤에 알림이 옵니다. 전원이 꺼져 있었다면 그날 알림은 오지 않습니다.
- 알림이 보이지 않으면 시스템 설정 → 알림에서 `스크립트 편집기`를 허용하세요.
- 프로젝트가 데스크탑이나 문서 폴더에 있으면 macOS가 백그라운드 접근을 막을 수 있습니다. 기록은 `~/Library/Logs/selahplan-alarm.log`에 남습니다.

Slack 등으로도 보내려면 등록 명령 앞에 `SELAHPLAN_WEBHOOK_URL=https://...`을 붙입니다. `{"text": "..."}` 형식으로 전송하며, 주소가 plist 파일에 저장되므로 파일을 공유하지 마세요.

## 구조

```text
server.py                 HTTP 서버, REST API, SSE, 정적 파일
app/db.py                 SQLite 스키마, 예시 데이터, 입력 검증, CRUD
app/proverbs.py           날짜 → 잠언 장 계산 (KST)
app/sse.py                실시간 이벤트 브로커
app/push.py               휴대폰 알림(Web Push) 발송·크론
static/app.js             화면과 편집
static/alarm.js           시계, 알람, 스누즈, 차임벨
static/push.js            휴대폰 알림 구독(켜기·끄기·테스트·동기화)
static/sw.js              오프라인 캐시, 푸시 표시, 알림 클릭
scripts/make_icons.py     홈 화면 아이콘 PNG 생성(표준 라이브러리만)
scripts/proverbs_alarm.py macOS·웹훅 알림
data/proverbs_31.json     잠언 31일 본문
```

브라우저는 `/api/bootstrap`으로 전체 상태를 읽고 `/api/events`(SSE)로 변경을 받습니다. 연결이 끊기면 사이드바에 `재연결 중`이 표시되고, 다시 연결되면 전체 상태를 새로 읽습니다.

자세한 내용: [제품 기획](docs/PRD.md) · [아키텍처와 API](docs/ARCHITECTURE.md) · [디자인 시스템](docs/DESIGN_SYSTEM.md)

## 테스트

```bash
python3 -m unittest discover -s tests -v
```

임시 DB와 임시 포트를 쓰므로 실제 데이터에 영향을 주지 않습니다.
