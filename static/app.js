import {
  AlarmEngine, chime, formatLeft, getVolume, kst, nextAlarm, notificationState,
  requestNotifications, setVolume, stopFlash, store, syncClock, unlockAudio,
} from './alarm.js';
import {
  disablePush, enablePush, getPushConfig, isPushActive, loadPushConfig, pushPermission, pushSupport, syncPush, testPush,
} from './push.js';
import { STICKER_CHARACTERS, STICKER_LABELS, STICKER_NEUTRAL, STICKER_VERSION } from './stickers.js';

// ---------- 도우미 ----------

const $ = id => document.getElementById(id);
// 모든 동적 문자열은 이 함수를 거쳐서만 HTML에 들어간다.
const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const pad = n => String(n).padStart(2, '0');
const dots = date => date.replaceAll('-', '.');
const shortDate = date => date.slice(5).replace('-', '.');
const WEEKDAYS = '일월화수목금토';
const utc = date => new Date(`${date}T00:00:00Z`);
const dayDiff = (a, b) => Math.round((utc(a) - utc(b)) / 86400000);
const today = () => kst().date;

const iconPaths = {
  board: '<rect x="3" y="4" width="18" height="16" rx="3"/><path d="M9 4v16m6-16v16"/>',
  calendar: '<rect x="3" y="5" width="18" height="16" rx="3"/><path d="M7 3v4m10-4v4M3 10h18"/>',
  flag: '<path d="M5 21V4c4-4 9 4 14 0v10c-5 4-10-4-14 0"/>',
  book: '<path d="M3 5c3-1 6 0 9 2 3-2 6-3 9-2v13c-3-1-6 0-9 2-3-2-6-3-9-2zM12 7v13"/>',
  search: '<circle cx="10" cy="10" r="6"/><path d="m15 15 6 6"/>',
  chevrons: '<path d="m8 9 4-4 4 4m-8 6 4 4 4-4"/>',
  sunrise: '<path d="M2 17h20M5 21h14M7 17a5 5 0 0 1 10 0M12 3v4M3 9l3 2m15-2-3 2"/>',
  bell: '<path d="M6 10a6 6 0 0 1 12 0c0 5 2 6 2 7H4c0-1 2-2 2-7M10 20h4"/>',
  plus: '<path d="M12 5v14M5 12h14"/>', arrow: '<path d="M4 12h15m-6-6 6 6-6 6"/>',
  check: '<path d="m4 12 5 5L20 6"/>', x: '<path d="m6 6 12 12M18 6 6 18"/>',
  menu: '<path d="M3 5h18M3 12h18M3 19h18"/>', layout: '<rect x="3" y="4" width="18" height="16" rx="3"/><path d="M9 4v16"/>',
  globe: '<circle cx="12" cy="12" r="9"/><ellipse cx="12" cy="12" rx="4" ry="9"/><path d="M3 12h18"/>',
  upload: '<path d="M12 15V3m-5 5 5-5 5 5M4 14v5a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-5"/>',
  dev: '<path d="m7 7-5 5 5 5m10-10 5 5-5 5M14 4l-4 16"/>', assignment: '<rect x="5" y="4" width="14" height="17" rx="2"/><path d="m8 12 3 3 5-6"/>',
  proposal: '<path d="M5 3h9l5 5v13H5zM14 3v5h5M8 12h8m-8 4h6"/>',
  chat: '<path d="M4 4h16v13H9l-5 4z"/>',
  left: '<path d="m15 5-7 7 7 7"/>', right: '<path d="m9 5 7 7-7 7"/>',
  up: '<path d="m5 15 7-7 7 7"/>', down: '<path d="m5 9 7 7 7-7"/>',
  sliders: '<path d="M3 7h3m5 0h10M3 17h10m5 0h3"/><circle cx="8.5" cy="7" r="2.5"/><circle cx="15.5" cy="17" r="2.5"/>',
  users: '<circle cx="9" cy="8" r="3.5"/><path d="M2.5 20c0-6 13-6 13 0M16 4.5a3.5 3.5 0 0 1 0 7M18.5 14.5c2 .8 3 2.6 3 5.5"/>',
  smile: '<circle cx="12" cy="12" r="9"/><path d="M8 14.2a4.8 4.8 0 0 0 8 0M9 9.6h.01M15 9.6h.01"/>',
};
const icon = name => `<svg class="ico" aria-hidden="true"><use href="#i-${name}"></use></svg>`;

const categories = { upload: '업로드 일정', dev: '개발할 프로그램', assignment: '과제', proposal: '기획안 일정', cutoff: '프로젝트 커트라인' };
const statuses = { todo: '예정', in_progress: '진행 중', review: '검수', done: '완료' };
const priorities = { urgent: '긴급', high: '높음', normal: '보통', low: '낮음' };
const views = {
  calendar: ['월간 캘린더', '월간 캘린더', 'calendar'], board: ['팀 일정 보드', '보드', 'board'],
  cutoffs: ['프로젝트 커트라인', '커트라인', 'flag'], readings: ['잠언 31일', '잠언 31일', 'book'],
};
const alarmChoices = { off: '사용 안 함', 10: '마감 10분 전', 30: '마감 30분 전', 60: '마감 1시간 전', custom: '직접 지정' };
// 아바타 글자색(DB 값) → 바탕색
const palette = {
  '#395835': '#DFE9D7', '#655177': '#E9E2F1', '#436172': '#DEE8ED', '#805134': '#F3DECF',
  '#8A3F55': '#F5DFE5', '#6B5A1E': '#F0E9CC', '#2F6260': '#D8EBE8', '#4F5568': '#E4E6EC',
};

const state = {
  ready: false, view: 'calendar', selectedDate: today(), layout: store.get('selahplan_layout') === 'list' ? 'list' : 'board',
  category: '', query: '', project: '', assignee: '',
  members: [], items: [], devotional: null, calendar: null, settings: null,
  memberId: Number(store.get('selahplan_member_id')) || null,
  year: 0, month: 0, itemId: null, comments: [],
  customAlarm: false, // 드로어에서 '직접 지정'을 골라 입력 칸을 연 상태
  reading: null, // 열려 있는 잠언 모달
  rev: null, // 마지막으로 전체를 받은 서버 동기화 리비전
  dataDay: null, // 그 데이터의 KST 날짜
  laneLimit: {}, listLimit: 0, // 보드 레인·목록에 그릴 개수(더보기)
  calWeek: false, // 모바일 달력을 1주 스트립으로 접은 상태
  dayStickers: new Map(), // 날짜 → 서버 확정 날짜 스티커 { target_date, sticker, member_id, updated_at }
};
// 600px 이하에서만 모바일 전용 마크업을 그린다(그 이상은 기존 데스크톱 화면 그대로).
const mobileQuery = window.matchMedia('(max-width: 600px)');
const isMobile = () => mobileQuery.matches;
const PAGE = 50;
const deletedIds = new Set();
const commentCache = new Map();
// 잠언 장 전문: 오늘 장은 state.devotional.reading.verses를 바로 쓰고, 다른 장만 처음 열 때 한 번 받아 둔다.
const chapterCache = new Map(); // 장 번호 → 절 문자열 배열
const chapterLoads = new Map(); // 장 번호 → 진행 중인 요청
const chapterFailed = new Set(); // 불러오지 못한 장(다시 불러오기 버튼을 보인다)
let chapterEpoch = 0; // 입장 코드가 바뀌면 진행 중이던 응답을 버린다
const seenComments = new Set();
// 서버 확정본과, 응답을 기다리는 로컬 변경(오버레이)을 분리한다.
const confirmedItems = new Map();
const pendingPatches = new Map(); // item id → [{ seq, patch }]
const pendingDeletes = new Set();
const patchQueues = new Map(); // item id → 직렬 전송 체인
const sendingComments = new Map(); // item id → [{ key, body, sticker, author, failed }]
// 날짜 스티커: 확정본(state.dayStickers) 위에 응답을 기다리는 로컬 값(null = 빼기)을 겹친다. 날짜별로 한 번에 하나만 보낸다.
const pendingDayStickers = new Map(); // 날짜 → 화면에 보일 값
const inFlightDayStickers = new Set(); // 요청이 진행 중인 날짜
const queuedDayStickers = new Map(); // 날짜 → 진행 중 요청 뒤에 보낼 최신 값
const dayStickerRevs = new Map(); // 날짜 → 마지막으로 반영한 서버 rev(늦게 온 응답·이벤트가 덮지 않게)
let dayStickerFloor = null; // 마지막 bootstrap rev: 그보다 오래된 변경은 버린다
let dayStickerGeneration = 0; // 상태를 비울 때마다 증가 → 그 전에 출발한 요청의 응답은 버린다
let patchSeq = 0;
let mutationEpoch = 0; // 쓰기 요청이 시작·끝날 때마다 증가 → 그 사이에 출발한 bootstrap 응답은 버린다
let drawerOrigin;
let validatedOnce = false; // 이번 실행에서 서버 응답으로 한 번이라도 검증됐는지

// ---------- API ----------

async function api(path, method = 'GET', body, { timeout = 0, retried = false } = {}) {
  const write = method !== 'GET';
  if (write) mutationEpoch++;
  const controller = timeout && typeof AbortController === 'function' ? new AbortController() : null;
  const timer = controller && setTimeout(() => controller.abort(), timeout);
  let response;
  let data;
  try {
    try {
      response = await fetch(path, {
        method, cache: 'no-store',
        headers: body ? { 'Content-Type': 'application/json' } : {},
        body: body ? JSON.stringify(body) : undefined,
        signal: controller?.signal,
      });
    } catch {
      throw new Error('서버에 연결할 수 없습니다. 잠시 뒤 다시 시도해 주세요.');
    }
    data = await response.json().catch(() => ({}));
  } finally {
    clearTimeout(timer);
    if (write) mutationEpoch++;
  }
  if (response.status === 401 && !retried) {
    // 입장 코드가 필요하다: 모든 요청이 같은 입력 창을 기다린 뒤 새 signal로 한 번만 다시 보낸다.
    handleUnauthorized();
    await requireAccess();
    return api(path, method, body, { timeout, retried: true });
  }
  if (write && response.ok) noteWriteRev(response.headers.get('X-Sync-Rev'));
  if (!response.ok) {
    const error = new Error(data.error || '요청을 처리하지 못했습니다.');
    error.status = response.status;
    throw error;
  }
  return data;
}

/** 내 쓰기가 서버 rev를 정확히 1 올렸다면 다음 폴링이 전체를 다시 받지 않게 바로 채택한다. */
function noteWriteRev(raw) {
  const rev = Number(raw);
  if (raw && Number.isInteger(rev) && state.rev !== null && rev === state.rev + 1) state.rev = rev;
}

/** 실패하면 안내를 띄우고 undefined를 돌려준다. */
async function attempt(task) {
  try { return await task(); } catch (error) { notify(error.message, 5000); return undefined; }
}

// ---------- 데이터 ----------

const member = id => state.members.find(m => m.id === id);
const me = () => member(state.memberId);
const findItem = id => state.items.find(i => i.id === id);
const isOpen = item => item.status !== 'done';
const dueOrder = (a, b) => `${a.due_date}${a.due_time}`.localeCompare(`${b.due_date}${b.due_time}`) || a.id - b.id;

const isRange = item => item.start_date && item.start_date < item.due_date;
const itemCoversDate = (item, key) => isRange(item)
  ? item.start_date <= key && key <= item.due_date
  : item.due_date === key;
const itemDates = item => `${isRange(item) ? `${shortDate(item.start_date)}~` : ''}${shortDate(item.due_date)}`;
const feedTime = item => `${isRange(item) ? `${itemDates(item)} · ` : ''}${item.due_time}`;
const rangeLabel = item => `${shortDate(item.start_date)} ~ ${shortDate(item.due_date)}`;

/** 주 단위 기간 막대가 그리는 최대 레인 수(그 아래 레인은 숨기고 +N으로 센다). */
const RANGE_LANES = 3;

/**
 * 일요일 weekStart부터 7일 동안의 기간 일정 막대 배치(모바일 월간·주간, 데스크톱 월간 공용 순수 계산).
 * 실제 시작일 ↑ → 실제 종료일 ↓ → id ↑ 순서로, 앞 구간이 끝난(laneEnd < 시작) 가장 낮은 레인에 넣는다.
 * 레인은 그 주 안에서 구간이 끝날 때까지 고정되고, 다음 주는 새로 계산한다.
 */
function rangeWeek(items, weekStart) {
  const weekEnd = addDays(weekStart, 6);
  const laneEnds = [];
  const segments = items
    .filter(i => isRange(i) && i.start_date <= weekEnd && i.due_date >= weekStart)
    .sort((a, b) => a.start_date.localeCompare(b.start_date) || b.due_date.localeCompare(a.due_date) || a.id - b.id)
    .map(item => {
      const start = item.start_date > weekStart ? item.start_date : weekStart;
      const end = item.due_date < weekEnd ? item.due_date : weekEnd;
      let lane = laneEnds.findIndex(laneEnd => laneEnd < start);
      if (lane < 0) lane = laneEnds.length;
      laneEnds[lane] = end;
      return {
        item, lane, start, end,
        from: dayDiff(start, weekStart), to: dayDiff(end, weekStart),
        head: item.start_date >= weekStart, tail: item.due_date <= weekEnd, // 실제 시작·종료가 이 주 안
      };
    });
  return { segments, lanes: laneEnds.length, shown: Math.min(RANGE_LANES, laneEnds.length) };
}
const segmentsOn = (week, key) => week.segments.filter(s => s.start <= key && key <= s.end);

// 기간 일정 막대 색: 담당자 아바타 잉크 기준(포인트·배경·글자). 기본 3색은 채도를 올린 포인트를 쓴다.
const rangeAccents = { '#395835': '#57965A', '#655177': '#926AC1', '#436172': '#508AC5' };
const NEUTRAL_RANGE = { accent: '#9298A1', tint: '#ECEEF1', ink: '#555C66' };
function rangeTone(item) {
  const color = member(item.assignee_id)?.avatar_color;
  if (!/^#[0-9a-f]{6}$/i.test(color ?? '')) return NEUTRAL_RANGE;
  const ink = color.toUpperCase();
  return { accent: rangeAccents[ink] || ink, tint: avatarTint(ink), ink };
}
const rangeStyle = item => { const t = rangeTone(item); return `--range-accent:${t.accent};--range-tint:${t.tint};--range-ink:${t.ink}`; };

/**
 * 시작일·마감일 중 하나를 바꿀 때 보낼 단일 PATCH. 순서가 뒤집히면 다른 쪽도 같은 날로 맞춘다.
 * 같은 날이면 서버와 overlay()가 start_date를 null로 정규화한다.
 */
function rangePatch(key, value, item) {
  let start = key === 'start_date' ? value : (item.start_date || item.due_date);
  let due = key === 'due_date' ? value : item.due_date;
  if (start > due) start = due = value;
  return { start_date: start, due_date: due };
}

/** 로컬 변경을 서버 확정본 위에 겹친 결과(화면에 보이는 값)를 계산한다. */
function overlay(item, patch) {
  const next = { ...item, ...patch };
  if (next.start_date === next.due_date) next.start_date = null;
  if ('assignee_id' in patch) next.assignee_name = member(patch.assignee_id)?.name ?? null;
  if (['alarm_at', 'due_date', 'due_time'].some(key => key in patch)) {
    next.effective_alarm_at = next.alarm_at || minutesBefore(next.due_date, next.due_time, 30);
  }
  return next;
}

function recomputeItems() {
  const items = [];
  for (const [id, item] of confirmedItems) {
    if (deletedIds.has(id) || pendingDeletes.has(id)) continue;
    let current = item;
    for (const { patch } of pendingPatches.get(id) || []) current = overlay(current, patch);
    items.push(current);
  }
  // 항상 새 배열을 만든다: 알람 엔진은 배열이 바뀐 것으로 후보를 다시 만든다.
  state.items = items.sort(dueOrder);
  engine.itemsChanged(); // 모듈 초기화 이후에만 호출된다
}

/** 댓글 수는 확정본과 화면 값을 함께 바꾼다(오버레이 재계산 때 잃지 않게). */
function setCommentCount(id, count) {
  const confirmed = confirmedItems.get(id);
  if (confirmed) confirmed.comment_count = count;
  const shown = findItem(id);
  if (shown) shown.comment_count = count;
}

function upsertItem(item) {
  if (deletedIds.has(item.id)) return;
  const existing = confirmedItems.get(item.id);
  if (!existing) confirmedItems.set(item.id, item);
  // 늦게 도착한 응답이 최신 변경을 덮지 않게 한다.
  else if (item.updated_at >= existing.updated_at) {
    const previousCount = existing.comment_count || 0;
    if (item.comment_count > previousCount) commentCache.delete(item.id);
    confirmedItems.set(item.id, { ...item, comment_count: Math.max(previousCount, item.comment_count || 0) });
  }
  recomputeItems();
}

function removeItem(id) {
  deletedIds.add(id);
  commentCache.delete(id);
  confirmedItems.delete(id);
  pendingPatches.delete(id);
  recomputeItems();
  if (state.itemId === id && $('drawer').open) {
    state.itemId = null;
    $('drawer').close();
    notify('이 일정은 삭제됐어요.');
  }
}

/** 전체 bootstrap 응답을 상태에 반영한다. fromSnapshot이면 시계는 맞추지 않는다. */
function applyBootstrap(data, { fromSnapshot = false } = {}) {
  if (!fromSnapshot) {
    syncClock(data.server_time);
    setStorageWarning(data.storage_warning);
  }
  const known = new Map(confirmedItems);
  const previousCounts = new Map(state.items.map(i => [i.id, i.comment_count]));
  confirmedItems.clear();
  for (const i of data.items) {
    if (deletedIds.has(i.id)) continue;
    const local = known.get(i.id);
    const item = local && local.updated_at > i.updated_at ? local : i;
    // 댓글은 추가만 가능하므로 늦게 도착한 응답의 낮은 수로 되돌리지 않는다.
    confirmedItems.set(i.id, { ...item, comment_count: Math.max(local?.comment_count || 0, i.comment_count || 0) });
  }
  recomputeItems();
  for (const [id, entry] of commentCache.entries()) {
    const item = findItem(id);
    if (!item || entry.failed || item.comment_count !== previousCounts.get(id)) commentCache.delete(id);
  }
  if (!state.year || (state.selectedDate === state.currentDate && state.currentDate !== today())) goToday();
  state.currentDate = today();
  Object.assign(state, {
    members: data.members, devotional: data.devotional, calendar: data.calendar, settings: data.settings,
    syncMode: data.sync_mode || state.syncMode || 'sse',
    rev: Number.isInteger(data.rev) ? data.rev : null,
    dataDay: data.devotional?.date ?? null,
  });
  applyBootstrapStickers(data.day_stickers ?? [], data.rev);
  if (!me()) state.memberId = data.members[0]?.id ?? null;
  if (state.itemId && !findItem(state.itemId) && !pendingDeletes.has(state.itemId)) removeItem(state.itemId);
  state.ready = true;
  renderSafely();
  syncDrawer();
  if (state.itemId && !commentCache.has(state.itemId)) loadComments(state.itemId);
}

/**
 * 서버와 맞춘다. conditional이면 rev·날짜가 같을 때 서버가 changed:false만 돌려주고 다시 그리지 않는다.
 * 요청 도중 로컬 쓰기가 있었으면 응답을 버리고 false를 돌려준다(호출한 쪽이 다시 요청).
 */
async function refresh({ conditional = false, timeout = 0, snapshot = null } = {}) {
  const epoch = mutationEpoch;
  const checkRev = snapshot ? (Number.isInteger(snapshot.rev) ? snapshot.rev : null) : state.rev;
  const checkDay = snapshot ? (snapshot.devotional?.date ?? null) : state.dataDay;
  const query = conditional && checkRev !== null && checkDay
    ? `?rev=${encodeURIComponent(checkRev)}&day=${encodeURIComponent(checkDay)}` : '';
  const data = await api(`/api/bootstrap${query}`, 'GET', undefined, { timeout });
  if (typeof data.access_required === 'boolean') setAccessRequired(data.access_required);
  if (epoch !== mutationEpoch) return false;
  if (data.changed === false) {
    if (snapshot && !state.ready && !accessProtected()) {
      try { applyBootstrap(snapshot, { fromSnapshot: true }); } catch {
        clearSnapshot();
        confirmedItems.clear();
        Object.assign(state, { ready: false, rev: null, dataDay: null });
      }
    }
    syncClock(data.server_time);
    setStorageWarning(data.storage_warning);
    // 응답을 기다리는 사이 화면을 비웠거나 rev를 버렸다면(입장 코드·복구) 전체를 다시 받게 한다.
    if (!state.ready || state.rev === null) return false;
    validatedOnce = true;
    return true;
  }
  applyBootstrap(data);
  validatedOnce = true;
  saveSnapshot(data);
  return true;
}

// ---------- 저장소 경고 ----------

function setStorageWarning(kind) {
  const box = $('storageWarning');
  if (!box) return;
  const on = kind === 'ephemeral';
  if (on && box.hidden) {
    box.innerHTML = '<b>임시 저장소 사용 중</b> · 서버에 DATABASE_URL이 없어 일정이 언제든 사라질 수 있어요. 관리자에게 알려 주세요.';
  }
  box.hidden = !on;
}

// ---------- 스냅샷 (다음 실행 때 네트워크를 기다리지 않고 바로 그린다) ----------

const SNAPSHOT_CACHE = 'jenfloxplan-snapshot-v1';
const SNAPSHOT_KEY = '/__snapshot__/bootstrap';

const ACCESS_FLAG = 'jfp_access_required';
const accessProtected = () => store.get(ACCESS_FLAG) === '1';
let snapshotWiped = false;

/** 보호 모드에서는 기기에 일정 스냅샷을 남기지 않는다. */
async function clearSnapshot() {
  snapshotWiped = true;
  try {
    if (typeof caches !== 'undefined') await caches.delete(SNAPSHOT_CACHE);
  } catch { /* 저장소 사용 불가 */ }
}

function setAccessRequired(on) {
  if (on) {
    if (!accessProtected() || !snapshotWiped) clearSnapshot();
    store.set(ACCESS_FLAG, '1');
  } else {
    store.remove(ACCESS_FLAG);
  }
}

async function saveSnapshot(data) {
  try {
    if (typeof caches === 'undefined' || data.access_required || accessProtected()) return;
    const cache = await caches.open(SNAPSHOT_CACHE);
    await cache.put(SNAPSHOT_KEY, new Response(JSON.stringify({ v: 1, data }), {
      headers: { 'Content-Type': 'application/json' },
    }));
  } catch { /* 저장 불가 환경은 조용히 건너뛴다 */ }
}

async function loadSnapshot() {
  try {
    if (typeof caches === 'undefined') return null;
    const response = await (await caches.open(SNAPSHOT_CACHE)).match(SNAPSHOT_KEY);
    if (!response) return null;
    const saved = await response.json();
    const data = saved?.v === 1 ? saved.data : null;
    return data && Array.isArray(data.items) && Array.isArray(data.members) && data.devotional && data.calendar
      && data.settings ? data : null;
  } catch {
    return null;
  }
}

async function refreshDevotional() {
  let devotional;
  let calendar;
  try {
    [devotional, calendar] = await Promise.all([api('/api/devotional/today'), api('/api/devotional/calendar')]);
  } catch (error) {
    // 다음 동기화가 조건부 응답(changed:false)으로 넘어가지 않고 전체를 다시 받게 한다.
    state.rev = null;
    // 진행 중인 폴링은 끝날 때 rev가 비어 있음을 보고 300ms 뒤 다시 받는다(예약을 덮어쓰지 않게).
    if (state.syncMode === 'poll' && !polling) schedulePoll(300);
    throw error;
  }
  Object.assign(state, { devotional, calendar, settings: devotional.settings });
  render();
}

function goToday() {
  selectDate(today());
}

// ---------- 조각 ----------

function countdown(date) {
  const n = dayDiff(date, today());
  return n === 0 ? 'D-Day' : n > 0 ? `D-${n}` : `D+${-n} 지연`;
}

/** 아바타 잉크(#RRGGBB 대문자)의 바탕색: 팔레트 짝, 없으면 흰색 84% 혼합. */
function avatarTint(ink) {
  const mix = i => Math.round(255 - (255 - parseInt(ink.slice(i, i + 2), 16)) * 0.16).toString(16).padStart(2, '0');
  return palette[ink] || `#${mix(1)}${mix(3)}${mix(5)}`;
}

function avatar(person) {
  const name = person?.name ?? person?.member_name ?? '미지정';
  const ink = /^#[0-9a-f]{6}$/i.test(person?.avatar_color) ? person.avatar_color.toUpperCase() : '#59665D';
  const background = avatarTint(ink);
  const initial = person ? [...name][0] : '–';
  return `<span class="avatar" style="--av-ink:${ink};--av-bg:${background}" title="${esc(name)}" role="img" aria-label="${esc(name)}">${esc(initial)}</span>`;
}

const tag = category => `<span class="tag ${category}">${icon(category === 'cutoff' ? 'flag' : category)}${categories[category]}</span>`;
const closeButton = () => `<button class="iconbtn close" type="button" data-close aria-label="닫기">${icon('x')}</button>`;
const options = (entries, chosen) => entries.map(([value, label]) => `<option value="${esc(value)}" ${String(chosen) === String(value) ? 'selected' : ''}>${esc(label)}</option>`).join('');
const objectOptions = (object, chosen) => options(Object.entries(object), chosen);
const memberOptions = chosen => options([['', '미지정'], ...state.members.map(m => [m.id, m.name])], chosen ?? '');
const projects = () => [...new Set(state.items.map(i => i.project))].sort((a, b) => a.localeCompare(b, 'ko'));
const projectList = id => `<datalist id="${id}">${projects().map(p => `<option value="${esc(p)}"></option>`).join('')}</datalist>`;
const checkedBy = (checkins, id) => checkins.some(c => c.member_id === id);
const checkedToday = () => checkedBy(state.devotional.checkins, state.memberId);
const addDays = (key, n) => new Date(utc(key).getTime() + n * 86400000).toISOString().slice(0, 10);
const dayLabel = key => { const d = utc(key); return `${d.getUTCMonth() + 1}월 ${d.getUTCDate()}일 ${WEEKDAYS[d.getUTCDay()]}요일`; };
/** 요소의 data-* 속성으로 다시 그린 뒤 같은 요소를 찾을 선택자를 만든다. */
const dataMarker = element => [...element.attributes].filter(a => a.name.startsWith('data-'))
  .map(a => `[${a.name}="${CSS.escape(a.value)}"]`).join('');

// ---------- 표정 스티커 (달력 날짜 · 댓글 공용) ----------

const RECENT_TAB = 'recent';
const RECENT_LIMIT = 13;
const stickerUrl = key => `/stickers/${STICKER_VERSION}/${key}.png`;
const isSticker = key => typeof key === 'string' && Object.hasOwn(STICKER_LABELS, key);
const stickerLabel = key => STICKER_LABELS[key] ?? '';
const stickerFallback = key => `(스티커) ${stickerLabel(key)}`;
const stickerChar = key => key.split('-')[0];
const stickerExpression = key => stickerLabel(key).split('·').slice(1).join('·');
// 불러오지 못한 PNG는 기억해 두고 다시 그릴 때 요청하지 않는다(대체 문구·스마일 아이콘으로 보인다).
const failedStickerUrls = new Set();
const loadedStickerUrls = new Set();
const stickerFailed = key => failedStickerUrls.has(stickerUrl(key));

/** 스티커 이미지(실패했던 PNG면 빈 문자열). 실패 처리는 아래 캡처 단계 error 리스너가 한다(CSP: 인라인 onerror 금지). */
function stickerImg(key, cls, size, alt = '') {
  if (!isSticker(key) || stickerFailed(key)) return '';
  return `<img class="stk-img ${cls}" src="${stickerUrl(key)}" alt="${esc(alt)}" width="${size}" height="${size}" decoding="async" draggable="false">`;
}

/** .stk-host 요소에 붙일 상태 클래스(실패·로드 완료). */
function stickerHostState(key) {
  if (!isSticker(key)) return '';
  if (stickerFailed(key)) return ' sticker-failed';
  return loadedStickerUrls.has(stickerUrl(key)) ? ' stk-loaded' : '';
}

document.addEventListener('error', event => {
  const img = event.target;
  if (!(img instanceof HTMLImageElement) || !img.classList.contains('stk-img')) return;
  failedStickerUrls.add(img.getAttribute('src'));
  img.classList.add('sticker-failed');
  img.hidden = true;
  const host = img.closest('.stk-host');
  if (host) { host.classList.add('sticker-failed'); host.classList.remove('stk-loaded'); }
}, true);
document.addEventListener('load', event => {
  const img = event.target;
  if (!(img instanceof HTMLImageElement) || !img.classList.contains('stk-img')) return;
  loadedStickerUrls.add(img.getAttribute('src'));
  img.closest('.stk-host')?.classList.add('stk-loaded');
}, true);
// 다시 연결되면 실패했던 PNG를 한 번 더 시도한다.
window.addEventListener('online', () => {
  if (!failedStickerUrls.size) return;
  failedStickerUrls.clear();
  if (state.ready) renderSafely();
});

// 최근 사용: 팀원별 localStorage(실패하면 메모리), 등록에 성공한 표정만 최신순 최대 13개.
const recentMemory = new Map();
const recentKey = memberId => `jfp_recent_stickers_${memberId ?? 0}`;

function recentStickers(memberId = state.memberId) {
  const key = recentKey(memberId);
  let list = null;
  try { list = JSON.parse(store.get(key) ?? 'null'); } catch { list = null; }
  if (!Array.isArray(list)) list = recentMemory.get(key) || [];
  return [...new Set(list.filter(isSticker))].slice(0, RECENT_LIMIT);
}

function rememberSticker(sticker, memberId = state.memberId) {
  if (!isSticker(sticker)) return;
  const key = recentKey(memberId);
  const list = [sticker, ...recentStickers(memberId).filter(k => k !== sticker)].slice(0, RECENT_LIMIT);
  recentMemory.set(key, list);
  store.set(key, JSON.stringify(list));
}

/** 피커 첫 탭: 지금 고른 표정의 캐릭터 → 최근 사용(있으면) → 고양이. */
function initialStickerTab(selected) {
  if (isSticker(selected)) return stickerChar(selected);
  return recentStickers().length ? RECENT_TAB : STICKER_CHARACTERS[0].id;
}

// ----- 날짜 스티커 상태 -----

const confirmedDaySticker = date => state.dayStickers.get(date)?.sticker ?? null;
/** 화면에 보일 날짜 스티커(응답을 기다리는 로컬 값 우선). */
const shownSticker = date => (pendingDayStickers.has(date) ? pendingDayStickers.get(date) : confirmedDaySticker(date));

/** 서버 확정값을 반영한다. 이미 반영한 것보다 오래된 rev면 버리고 false. */
function applyDayStickerChange(date, record, rev) {
  if (Number.isInteger(rev)) {
    const floor = Math.max(dayStickerRevs.get(date) ?? -Infinity, dayStickerFloor ?? -Infinity);
    if (rev < floor) return false;
    dayStickerRevs.set(date, rev);
  }
  if (record && isSticker(record.sticker)) state.dayStickers.set(date, record);
  else state.dayStickers.delete(date);
  return true;
}

/** bootstrap의 day_stickers로 확정본을 바꾼다. 그 rev보다 새로 반영한 날짜는 지금 값을 지킨다. */
function applyBootstrapStickers(list, rev) {
  const next = new Map();
  for (const record of Array.isArray(list) ? list : []) {
    if (record && typeof record.target_date === 'string' && isSticker(record.sticker)) next.set(record.target_date, record);
  }
  if (Number.isInteger(rev)) {
    for (const [date, known] of dayStickerRevs) {
      if (known <= rev) { dayStickerRevs.delete(date); continue; }
      const local = state.dayStickers.get(date);
      if (local) next.set(date, local); else next.delete(date);
    }
    dayStickerFloor = rev;
  }
  state.dayStickers = next;
}

function clearDayStickers() {
  state.dayStickers = new Map();
  pendingDayStickers.clear();
  inFlightDayStickers.clear();
  queuedDayStickers.clear();
  dayStickerRevs.clear();
  dayStickerFloor = null;
  dayStickerGeneration++;
}

/** 날짜 스티커를 바로 화면에 붙이고(null = 빼기), 같은 날짜의 요청은 하나씩 순서대로 보낸다. */
function setDaySticker(date, sticker) {
  if (shownSticker(date) === sticker) return;
  pendingDayStickers.set(date, sticker);
  renderSafely();
  if (inFlightDayStickers.has(date)) { queuedDayStickers.set(date, sticker); return; }
  sendDaySticker(date, sticker);
}

async function sendDaySticker(date, sticker) {
  inFlightDayStickers.add(date);
  const memberId = state.memberId;
  const generation = dayStickerGeneration;
  try {
    const path = `/api/day-stickers/${encodeURIComponent(date)}`;
    const result = sticker
      ? await api(path, 'PUT', { sticker, member_id: memberId })
      : await api(path, 'DELETE');
    if (generation !== dayStickerGeneration) return;
    applyDayStickerChange(date, sticker ? result.day_sticker : null, result.rev);
    if (sticker) rememberSticker(sticker, memberId);
  } catch (error) {
    if (generation !== dayStickerGeneration) return;
    // 이어서 보낼 값이 있으면 그 결과가 화면을 정한다. 아니면 서버 확정값으로 되돌리고 날짜와 함께 알린다.
    if (!queuedDayStickers.has(date)) {
      notify(`${dayLabel(date)} 스티커를 ${sticker ? '붙이지' : '빼지'} 못했어요. ${error.message}`, 5000);
    }
  }
  inFlightDayStickers.delete(date);
  if (queuedDayStickers.has(date)) {
    const next = queuedDayStickers.get(date);
    queuedDayStickers.delete(date);
    if (next !== confirmedDaySticker(date)) { sendDaySticker(date, next); return; }
  }
  pendingDayStickers.delete(date);
  renderSafely();
}

// ----- 공용 피커 -----

// day: 날짜 피커(모바일 바텀시트·데스크톱 대화상자), comment: 일정 상세 드로어 안 인라인 피커
const pickerState = {
  day: null, // { date, tab }
  comment: { open: false, tab: null, selected: null },
};

function stickerPicker(kind, tab, selected) {
  const prefix = kind === 'day' ? 'dayStk' : 'cmtStk';
  const tabs = [[RECENT_TAB, '최근 사용'], ...STICKER_CHARACTERS.map(c => [c.id, c.name])];
  const tabButtons = tabs.map(([id, name]) => {
    const on = id === tab;
    const neutral = `${id}-${pad(STICKER_NEUTRAL)}`;
    const face = id === RECENT_TAB
      ? '<span class="stk-tab-glyph" aria-hidden="true">◷</span>'
      : `${stickerImg(neutral, 'stk-tab-img', 30)}<span class="stk-text">${esc(name)}</span>`;
    return `<button type="button" role="tab" class="stk-tab stk-host${id === RECENT_TAB ? '' : stickerHostState(neutral)}" id="${prefix}Tab-${id}" data-sticker-tab="${id}" data-picker="${kind}" aria-selected="${on}" aria-controls="${prefix}Panel" tabindex="${on ? 0 : -1}" aria-label="${esc(name)}" title="${esc(name)}">${face}</button>`;
  }).join('');
  const character = STICKER_CHARACTERS.find(c => c.id === tab);
  const keys = character ? character.expressions.map((_, n) => `${character.id}-${pad(n + 1)}`) : recentStickers();
  const cells = keys.map(key => {
    const label = stickerLabel(key);
    return `<button type="button" class="stk-cell stk-host${stickerHostState(key)}" data-pick-sticker="${key}" data-picker="${kind}" aria-pressed="${key === selected}" aria-label="${esc(label)}" title="${esc(label)}">${stickerImg(key, 'stk-cell-img', 56)}<span class="stk-text">${esc(character ? stickerExpression(key) : label)}</span></button>`;
  }).join('');
  const body = cells ? `<div class="stk-grid">${cells}</div>` : '<p class="stk-empty">아직 최근 사용한 표정이 없어요.</p>';
  return `<div class="stk-tabs" role="tablist" aria-label="스티커 캐릭터">${tabButtons}</div>
 <div class="stk-panel" role="tabpanel" id="${prefix}Panel" aria-labelledby="${prefix}Tab-${tab}">${body}</div>`;
}

/** 선택일 헤더의 스티커 버튼: 스마일 아이콘을 늘 바닥에 두고, 붙인 스티커 PNG를 위에 겹친다(실패하면 스마일이 드러난다). */
function stickerTrigger(date) {
  const key = shownSticker(date);
  const label = key ? `${dayLabel(date)} 스티커 ${stickerLabel(key)} · 바꾸기` : `${dayLabel(date)} 스티커 붙이기`;
  return `<button type="button" class="stk-trigger stk-host${key ? ` has-stk${stickerHostState(key)}` : ''}" data-action="day-sticker" aria-haspopup="dialog" aria-label="${esc(label)}" title="${esc(label)}"><svg class="ico stk-smile" aria-hidden="true"><use href="#i-smile"></use></svg>${key ? stickerImg(key, 'stk-trigger-img', 32) : ''}</button>`;
}

function dayPickerContent() {
  const { date, tab } = pickerState.day;
  const current = shownSticker(date);
  const titleId = isMobile() ? 'mobileSheetTitle' : 'stickerDialogTitle';
  return `${closeButton()}<h2 id="${titleId}">${dayLabel(date)} 스티커</h2>
 <p class="stk-note">${current ? `지금 붙은 표정 · <b>${esc(stickerLabel(current))}</b>` : '날짜에 붙일 표정을 골라 주세요. 팀 모두에게 보여요.'}</p>
 ${stickerPicker('day', tab, current)}
 ${current ? '<button type="button" class="btn stk-remove" data-action="day-sticker-remove">스티커 빼기</button>' : ''}`;
}

let stickerDialogHtml = '';
function renderStickerDialog() {
  const dialog = $('stickerDialog');
  if (!pickerState.day) return;
  const html = dayPickerContent();
  if (html === stickerDialogHtml && dialog.innerHTML.trim()) return; // 같은 내용이면 그대로 둔다(이미지 깜빡임 방지)
  const focused = dialog.contains(document.activeElement) ? dataMarker(document.activeElement) : '';
  stickerDialogHtml = html;
  dialog.innerHTML = html;
  if (dialog.open) hostNotices();
  if (focused) dialog.querySelector(focused)?.focus({ preventScroll: true });
}

function focusPicker(root) {
  (root.querySelector('[data-pick-sticker][aria-pressed="true"]') || root.querySelector('[role=tab][aria-selected="true"]'))
    ?.focus({ preventScroll: true });
}

function openDayStickerPicker(date = state.selectedDate) {
  pickerState.day = { date, tab: initialStickerTab(shownSticker(date)) };
  if (isMobile()) { openSheet('sticker'); return; }
  stickerDialogHtml = '';
  renderStickerDialog();
  show($('stickerDialog'));
  focusPicker($('stickerDialog'));
}

function closeDayStickerPicker() {
  if ($('stickerDialog').open) $('stickerDialog').close();
  if ($('mobileSheet').open && sheetKind === 'sticker') $('mobileSheet').close();
}

/** 날짜 피커가 열려 있으면 다시 그린다(다른 팀원의 변경 반영). 내용이 같으면 건너뛴다. */
function refreshDayStickerPicker() {
  if (!pickerState.day) return;
  if ($('stickerDialog').open) renderStickerDialog();
}

function pickDaySticker(key) {
  if (!pickerState.day) return;
  const { date } = pickerState.day;
  // 다른 표정이면 바로 붙이고 닫는다. 같은 표정이면 요청 없이 닫기만 한다.
  if (shownSticker(date) !== key) setDaySticker(date, key);
  closeDayStickerPicker();
}

// ----- 댓글 스티커 (드로어 안 인라인 피커 + 입력바 위 미리보기) -----

function resetCommentSticker() {
  pickerState.comment = { open: false, tab: null, selected: null };
}

const commentPickerHtml = new WeakMap(); // 피커 요소 → 마지막으로 그린 내용(같으면 다시 그리지 않는다)

function renderCommentSticker() {
  const picker = $('commentStickerPicker');
  const preview = $('commentStickerPreview');
  if (!picker || !preview) return;
  const { open, tab, selected } = pickerState.comment;
  const toggle = $('drawer').querySelector('[data-action="comment-sticker"]');
  toggle?.setAttribute('aria-expanded', String(open));
  picker.hidden = !open;
  const html = open ? stickerPicker('comment', tab, selected) : '';
  if (commentPickerHtml.get(picker) !== html) { picker.innerHTML = html; commentPickerHtml.set(picker, html); }
  preview.hidden = !selected;
  preview.className = `stk-preview stk-host${selected ? stickerHostState(selected) : ''}`;
  preview.innerHTML = selected ? `${stickerImg(selected, 'stk-preview-img', 48, `스티커 ${stickerLabel(selected)}`)}<span class="stk-preview-name">${esc(stickerLabel(selected))}</span>
 <button type="button" class="iconbtn" data-action="comment-sticker-clear" aria-label="스티커 빼기">${icon('x')}</button>` : '';
}

function toggleCommentPicker(open = !pickerState.comment.open) {
  const current = pickerState.comment;
  pickerState.comment = { ...current, open, tab: open ? current.tab || initialStickerTab(current.selected) : current.tab };
  if (open) $('commentForm')?.elements.body.blur(); // 열 때 키보드를 내린다
  renderCommentSticker();
  if (open) $('commentStickerPicker')?.scrollIntoView({ block: 'nearest' });
}

function pickCommentSticker(key) {
  pickerState.comment = { ...pickerState.comment, open: false, selected: key };
  renderCommentSticker();
  $('drawer').querySelector('[data-action="comment-sticker"]')?.focus({ preventScroll: true });
}

/** 피커 탭 전환(클릭·방향키 공용). */
function selectStickerTab(kind, tab) {
  if (kind === 'day' && pickerState.day) {
    pickerState.day.tab = tab;
    if ($('stickerDialog').open) renderStickerDialog(); else if ($('mobileSheet').open) renderSheet();
  } else if (kind === 'comment') {
    pickerState.comment.tab = tab;
    renderCommentSticker();
  }
  const root = kind === 'comment' ? $('commentStickerPicker') : ($('stickerDialog').open ? $('stickerDialog') : $('mobileSheet'));
  root?.querySelector(`[data-sticker-tab="${CSS.escape(tab)}"]`)?.focus({ preventScroll: true });
}

// ---------- 화면 ----------

function filtered() {
  const q = state.query.trim().toLocaleLowerCase();
  return state.items.filter(i => (!state.category || i.category === state.category)
    && (!state.project || i.project === state.project)
    && (!state.assignee || String(i.assignee_id ?? 'none') === state.assignee)
    && (!q || [i.title, i.project, categories[i.category], member(i.assignee_id)?.name ?? ''].some(v => v.toLocaleLowerCase().includes(q))));
}

function renderSidebar() {
  $('memberAvatar').innerHTML = avatar(me());
  $('memberName').textContent = me()?.name ?? '팀원 없음';
  $('member').innerHTML = options([...state.members.map(m => [m.id, `${m.name} · ${m.role}`]), ['add', '+ 새 팀원 추가…']], state.memberId);
  $('sideViews').innerHTML = Object.entries(views).map(([id, [label, , symbol]]) => `<button class="nav" data-view="${id}" ${state.view === id ? 'aria-current="page"' : ''}>${icon(symbol)}${label}</button>`).join('');
  $('categories').innerHTML = Object.entries(categories).map(([id, label]) => `<button class="nav ${id}" data-category="${id}" aria-pressed="${state.category === id}"><i class="dot"></i>${label}<span class="count">${state.items.filter(i => i.category === id && isOpen(i)).length}</span></button>`).join('');
}

function renderHero() {
  const d = state.devotional;
  $('heroMeta').textContent = `잠언 ${d.reading.chapter}장`;
  $('startBadge').hidden = d.status === 'active';
  $('startBadge').textContent = d.message;
  $('heroVerse').textContent = d.reading.verse;
  $('previewLabel').textContent = `${state.settings?.alarm_time ?? ''} 미리보기 · 잠언 ${d.reading.chapter}장 전체 읽기`;
  $('heroPrompt').textContent = d.reading.team_prompt;
  $('checkStack').innerHTML = d.checkins.slice(0, 4).map(avatar).join('');
  $('checkCount').textContent = `${d.checkins.length}/${state.members.length}명`;
  const done = checkedToday();
  $('checkButton').innerHTML = icon('check') + (done ? '확인 완료' : '아멘');
  $('checkButton').disabled = done;
}

function renderAlarmPill() {
  const { settings } = state;
  if (!settings) return;
  $('alarmPill').dataset.on = settings.alarm_enabled;
  $('alarmLabel').textContent = settings.alarm_time;
  $('previewLabel').textContent = `${settings.alarm_time} 미리보기${state.devotional ? ` · 잠언 ${state.devotional.reading.chapter}장 전체 읽기` : ''}`;
  renderClock();
}

function renderClock() {
  const { date, time, seconds } = kst();
  const [y, m, d] = date.split('-').map(Number);
  $('clock').textContent = `${y}년 ${m}월 ${d}일 ${WEEKDAYS[utc(date).getUTCDay()]}요일 · ${time}:${seconds}`;
  const next = nextAlarm(state.settings, engine.beforeStart);
  const left = next ? formatLeft(next - kstNow()) : '';
  $('alarmPill').setAttribute('aria-label', `매일 ${state.settings.alarm_time} 잠언 알람 설정 · ${state.settings.alarm_enabled ? '켜짐' : '꺼짐'}`);
  $('alarmCountdown').textContent = left && `· ${left}`;
  $('alarmPill').title = left ? `다음 알람까지 ${left} · 눌러서 설정` : '눌러서 알람 설정';
  const label = $('settingsCountdown');
  if (label) label.textContent = left ? `다음 알람까지 ${left}` : state.settings.alarm_enabled ? '예정된 알람이 없습니다' : '알람이 꺼져 있습니다';
}
const kstNow = () => { const t = kst(); return Date.parse(`${t.date}T${t.time}:${t.seconds}+09:00`); };

// 동기화로 다시 그리면 열려 있는 드롭다운이 닫히는 select들
const RERENDERED_SELECT = 'select#member, select[data-filter]';
const SELECT_HOLD = 10000;
let selectTouchedAt = 0;
let deferredRender = null;
const selectHolding = () => Boolean(document.activeElement?.matches?.(RERENDERED_SELECT))
  && Date.now() - selectTouchedAt < SELECT_HOLD;

/** 방금 만진 select가 열려 있으면 다시 그리기를 잠시 미룬다(최대 SELECT_HOLD). */
function renderSafely() {
  if (selectHolding()) {
    if (!deferredRender) deferredRender = setTimeout(() => { deferredRender = null; renderSafely(); }, 1000);
    return;
  }
  clearTimeout(deferredRender);
  deferredRender = null;
  render();
}

function render() {
  if (!state.ready) return;
  // 실시간 갱신으로 다시 그려도 키보드 포커스를 잃지 않게 한다.
  const focused = document.activeElement?.closest('#view,#strip,#sideViews,#categories,#tabs') && document.activeElement;
  const marker = focused && [...focused.attributes].filter(a => a.name.startsWith('data-'))
    .map(a => `[${a.name}="${CSS.escape(a.value)}"]`).join('');
  const region = focused && focused.closest('#view,#strip,#sideViews,#categories,#tabs').id;

  renderSidebar();
  renderHero();
  renderAlarmPill();
  $('crumb').textContent = $('pageTitle').textContent = views[state.view][0];
  document.querySelector('.page-emoji').innerHTML = icon(views[state.view][2]);
  $('overview').hidden = !['calendar', 'board'].includes(state.view);
  $('overview').dataset.activeView = state.view;
  $('tabs').innerHTML = Object.entries(views).map(([id, [, label, symbol]]) => `<button class="tab" data-view="${id}" ${state.view === id ? 'aria-current="page"' : ''}>${icon(symbol)}${label}</button>`).join('');
  $('strip').innerHTML = cutoffPill('strip');
  renderView();

  if (marker) $(region).querySelector(marker)?.focus({ preventScroll: true });
}

function task(i) {
  const late = isOpen(i) && i.due_date <= today();
  return `<button class="task ${i.status}" data-item="${i.id}">${tag(i.category)}<strong>${esc(i.title)}</strong><span class="project">${esc(i.project)}</span><span class="task-foot"><span class="flex">${icon(i.status === 'done' ? 'check' : 'calendar')}${itemDates(i)} · ${esc(i.due_time)}</span>${late ? `<span class="dd late">${countdown(i.due_date)}</span>` : ''}${avatar(member(i.assignee_id))}</span></button>`;
}

function listRow(i) {
  const done = i.status === 'done';
  const late = !done && i.due_date <= today();
  return `<div class="list-row ${i.status}"><button class="tick" data-toggle="${i.id}" aria-pressed="${done}" aria-label="${esc(i.title)} 완료">${icon('check')}</button>
 <button class="list-main" data-item="${i.id}">${tag(i.category)}<span><strong>${esc(i.title)}</strong><small>${esc(i.project)} · ${statuses[i.status]}</small></span>${done ? '<span></span>' : `<span class="dd ${late ? 'late' : ''}">${countdown(i.due_date)}</span>`}<small class="when">${itemDates(i)} · ${esc(i.due_time)}</small>${avatar(member(i.assignee_id))}</button></div>`;
}

function viewHead(title, aside = '') {
  const active = state.category || state.query || state.project || state.assignee;
  const reset = active && state.view !== 'readings' ? `<button class="filterreset" data-action="reset">${state.category ? `${categories[state.category]} · ` : ''}필터 해제</button>` : '';
  return `<div class="viewhead"><div class="flex wrap"><h2 id="viewTitle">${title}</h2>${reset}</div>${aside}</div>`;
}

function filterControls() {
  return `<select data-filter="project" aria-label="프로젝트 필터">${options([['', '모든 프로젝트'], ...projects().map(p => [p, p])], state.project)}</select>
 <select data-filter="assignee" aria-label="담당자 필터">${options([['', '모든 담당자'], ...state.members.map(m => [m.id, m.name]), ['none', '미지정']], state.assignee)}</select>`;
}

/** 모바일 달력의 배치(같은 달·주·접힘인지)와, 스티커가 있는 주의 모양(칸 아래에 스티커 자리가 늘어나는 주). */
function mobileCalendarRange() {
  if (state.calWeek) return { start: addDays(state.selectedDate, -utc(state.selectedDate).getUTCDay()), length: 7 };
  const first = new Date(Date.UTC(state.year, state.month, 1));
  const last = new Date(Date.UTC(state.year, state.month + 1, 0)).getUTCDate();
  return {
    start: addDays(first.toISOString().slice(0, 10), -first.getUTCDay()),
    length: Math.ceil((first.getUTCDay() + last) / 7) * 7,
  };
}
const stickerWeeks = (start, length) => Array.from({ length: length / 7 }, (_, w) =>
  Array.from({ length: 7 }, (_, d) => shownSticker(addDays(start, w * 7 + d))).some(Boolean));

let calendarShape = null; // 마지막으로 그린 모바일 달력 { key, sig }

function renderView() {
  const list = filtered();
  // 스티커 때문에 주 높이가 바뀌면, 아젠다로 스크롤해 둔 사용자의 화면이 밀리지 않게 선택일 헤더 위치를 지킨다.
  const previousShape = calendarShape;
  const anchorTop = window.scrollY > 0 ? $('view').querySelector('.m-agenda-head')?.getBoundingClientRect().top : undefined;
  let html = { board: boardView, calendar: calendarView, cutoffs: cutoffView, readings: readingsView }[state.view](list);
  const mobile = isMobile();
  const strip = mobile && state.view !== 'readings';
  const scroll = strip ? $('view').querySelector('.m-people')?.scrollLeft || 0 : 0;
  if (mobile && ['board', 'cutoffs'].includes(state.view)) html = `<div class="m-content">${html}</div>`;
  $('view').innerHTML = (strip ? peopleStrip() : '') + html;
  if (scroll) $('view').querySelector('.m-people').scrollLeft = scroll;
  calendarShape = null;
  if (mobile && state.view === 'calendar') {
    const { start, length } = mobileCalendarRange();
    calendarShape = { key: `${start}:${length}`, sig: stickerWeeks(start, length).map(Number).join('') };
    // 달·주 이동과 접기/펼치기는 배치 키가 바뀌므로 보정하지 않는다.
    if (anchorTop !== undefined && previousShape?.key === calendarShape.key && previousShape.sig !== calendarShape.sig) {
      const head = $('view').querySelector('.m-agenda-head');
      if (head) window.scrollBy(0, head.getBoundingClientRect().top - anchorTop);
    }
  }
  if (state.view === 'calendar') {
    for (const item of list) {
      if (itemCoversDate(item, state.selectedDate) && item.comment_count && !commentCache.has(item.id)) loadComments(item.id);
    }
  }
  renderMobileChrome();
  refreshDayStickerPicker();
}

// ---------- 모바일 전용 화면 (≤600px) ----------

/** 모바일 상단바·잠언 슬림 바·하단 탭·열린 바텀시트를 현재 상태로 맞춘다. 데스크톱에서는 CSS로 숨겨진다. */
function renderMobileChrome() {
  if (!isMobile() || !state.ready || !state.devotional) return;
  const d = state.devotional;
  const done = checkedToday();
  $('mobileRitual').hidden = done || !['calendar', 'board'].includes(state.view);
  $('ritualRef').textContent = d.status === 'upcoming' ? '시작 예정' : `잠언 ${d.reading.chapter}장`;
  $('ritualText').textContent = d.status === 'upcoming' ? d.message : `${d.reading.theme} · ${d.reading.verse}`;
  $('mobileRitual').querySelector('.m-ritual-open').setAttribute('aria-label', `오늘의 잠언 ${d.reading.chapter}장 전체 읽기`);
  $('readingNotice').hidden = done;
  $('readingNotice').setAttribute('aria-label', done ? '' : '오늘 잠언 체크인 전');
  for (const tab of $('mobileTabbar').querySelectorAll('[data-view]')) {
    if (tab.dataset.view === state.view) tab.setAttribute('aria-current', 'page'); else tab.removeAttribute('aria-current');
  }
  $('mobileMe').innerHTML = avatar(me());
  $('mobileMe').setAttribute('aria-label', `현재 팀원 ${me()?.name ?? '없음'} · 팀원 전환`);
  const active = Boolean(state.category || state.project);
  $('mobileFilter').classList.toggle('active', active);
  $('mobileFilter').setAttribute('aria-label', active ? '일정 필터 · 적용 중' : '일정 필터');
  $('mobileFilter').hidden = state.view === 'readings';
  if ($('mobileSheet').open) renderSheet();
}

function peopleStrip() {
  const chip = (value, label, face) => `<button class="m-person" data-assignee="${esc(value)}" aria-pressed="${state.assignee === value}">${face}<span>${esc(label)}</span></button>`;
  const unassigned = state.assignee === 'none' || state.items.some(i => i.assignee_id == null) ? chip('none', '미지정', avatar(null)) : '';
  return `<div class="m-people" role="group" aria-label="담당자 필터">${chip('', '전체', icon('users'))}${state.members.map(m => chip(String(m.id), m.name, avatar(m))).join('')}${unassigned}</div>`;
}

function mobileCalendarView(list) {
  const sorted = list.slice().sort(dueOrder);
  const now = today();
  const selected = state.selectedDate;
  const week = state.calWeek;
  const { start, length } = mobileCalendarRange();
  const weeks = Array.from({ length: length / 7 }, (_, w) => rangeWeek(sorted, addDays(start, w * 7)));
  // 스티커가 하나라도 있는 주는 7칸 모두 아래쪽에 스티커 자리(--stk + 6px, 최대 46px)를 둔다. 날짜 원은 모든 주에서 위 4px에 고정.
  const stickered = stickerWeeks(start, length);
  const cells = Array.from({ length }, (_, n) => {
    const key = addDays(start, n);
    const date = utc(key);
    const rangeWeekData = weeks[Math.floor(n / 7)];
    const L = rangeWeekData.shown;
    const items = sorted.filter(i => itemCoversDate(i, key));
    const done = items.filter(i => !isOpen(i)).length;
    const covering = segmentsOn(rangeWeekData, key);
    const lanes = L ? `<span class="m-range-lanes" aria-hidden="true">${Array.from({ length: L }, (_, lane) => {
      const s = covering.find(x => x.lane === lane);
      if (!s) return '<i class="m-lane"></i>';
      const edge = `${s.head && s.start === key ? ' head' : ''}${s.tail && s.end === key ? ' tail' : ''}`;
      return `<i class="m-lane m-bar${edge}${isOpen(s.item) ? '' : ' done'}" style="${rangeStyle(s.item)}"></i>`;
    }).join('')}</span>` : '';
    // 점·체크는 단일 일정만. 숨은 기간 일정이 있거나 단일이 4건 이상이면 2개 + "+N".
    const singles = items.filter(i => !isRange(i));
    const hidden = covering.filter(s => s.lane >= RANGE_LANES).length;
    const crowded = hidden > 0 || singles.length > 3;
    const shown = crowded ? singles.slice(0, 2) : singles;
    const extra = hidden + singles.length - shown.length;
    const mark = i => (isOpen(i) ? `<i class="dot ${i.category}"></i>` : `<span class="m-tick ${i.category}">${icon('check')}</span>`);
    // 355px 이하에서 +100 이상이면 점을 하나로 줄인다(넓은 화면용·좁은 화면용 +N을 함께 두고 CSS가 고른다).
    const tight = shown.length === 2 && extra >= 100;
    const marks = shown.map(mark).join('')
      + (extra ? `<span class="m-more${tight ? ' m-wide' : ''}">+${extra}</span>` : '')
      + (tight ? `<span class="m-more m-narrow">+${extra + 1}</span>` : '');
    const dow = date.getUTCDay();
    const sticker = shownSticker(key);
    const classes = ['m-day', L ? `lanes-${L}` : '', stickered[Math.floor(n / 7)] ? 'stk' : '', date.getUTCMonth() !== state.month ? 'outside' : '', dow === 0 ? 'sun' : dow === 6 ? 'sat' : ''].filter(Boolean).join(' ');
    const stickerText = sticker ? `, 스티커 ${stickerLabel(sticker)}` : '';
    return `<button class="${classes}" data-select-date="${key}" aria-pressed="${key === selected}" ${key === now ? 'aria-current="date"' : ''} aria-label="${dayLabel(key)}${esc(stickerText)}, 일정 ${items.length}건, 완료 ${done}건"><span class="m-num">${date.getUTCDate()}</span>${lanes}<span class="m-marks${tight ? ' m-tight' : ''}" aria-hidden="true">${marks}</span>${sticker ? stickerImg(sticker, 'm-day-sticker', 40) : ''}</button>`;
  }).join('');
  const step = week ? 'week' : 'month';
  const nav = n => `<button class="iconbtn m-nav" data-${step}="${n}" aria-label="${n < 0 ? '이전' : '다음'} ${week ? '주' : '달'}">${icon(n < 0 ? 'left' : 'right')}</button>`;
  return `<div class="m-cal"><div class="m-month"><h1 id="viewTitle">${state.year}년 ${state.month + 1}월</h1><button class="m-pill" data-action="today"><span>오늘</span></button>${nav(-1)}${nav(1)}</div>
 <div class="m-grid">${Array.from(WEEKDAYS, (x, n) => `<span class="m-dow ${n === 0 ? 'sun' : n === 6 ? 'sat' : ''}" aria-hidden="true">${x}</span>`).join('')}${cells}</div>
 <button class="m-fold" data-action="fold" aria-expanded="${!week}" aria-label="${week ? '월간 달력 펼치기' : '주간 달력으로 접기'}">${icon(week ? 'down' : 'up')}</button>
 <section class="m-agenda" aria-labelledby="feedDate">${mobileAgenda(sorted.filter(i => itemCoversDate(i, selected)))}</section></div>`;
}

function mobileAgenda(items) {
  const key = state.selectedDate;
  const done = items.filter(i => !isOpen(i)).length;
  const active = state.category || state.query || state.project || state.assignee;
  const clear = active ? `<div class="m-chips"><button class="m-clear" data-action="reset"><span>${state.category ? `${esc(categories[state.category])} · ` : ''}필터 해제 ×</span></button></div>` : '';
  const groups = [...new Set(items.map(i => i.category))].map(category => `<section class="m-group ${category}" aria-label="${categories[category]}"><h3 class="m-cat"><i class="dot"></i>${categories[category]}</h3>${items.filter(i => i.category === category).map(mobileRow).join('')}</section>`).join('');
  const hasItems = state.items.some(i => itemCoversDate(i, key));
  // 추가 버튼은 일정 0건·1건 이상·필터 0건 모두 정확히 하나만 보인다.
  const add = `<button type="button" class="m-link" data-new-date="${key}">+ 이 날 일정 추가</button>`;
  // 스티커 버튼은 aria-live 영역 밖에 둔다(다시 그릴 때마다 버튼 이름을 반복해 읽지 않게).
  return `<div class="m-agenda-head"><div class="m-agenda-live" aria-live="polite"><div class="flex"><h2 id="feedDate" tabindex="-1">${dayLabel(key)}</h2>${key === today() ? '<span class="m-tag">오늘</span>' : ''}</div>
 <div class="m-progress"><i class="m-ring" style="--p:${Math.round(done / (items.length || 1) * 100)}%"></i>완료 ${done}/${items.length}</div></div>${stickerTrigger(key)}</div>${clear}
 ${groups ? `${groups}<div class="m-agenda-add">${add}</div>` : `<div class="empty m-empty"><p>${hasItems ? '필터에 맞는 일정이 없습니다.' : '이 날의 일정이 없습니다.'}</p>${add}</div>`}`;
}

function mobileRow(i) {
  const done = i.status === 'done';
  const entry = commentCache.get(i.id);
  const reply = i.comment_count || entry?.failed;
  return `<div class="m-row ${i.category} ${i.status}"><button class="m-check" data-toggle="${i.id}" aria-pressed="${done}" aria-label="${esc(i.title)} 완료"><span>${icon('check')}</span></button>
 <button class="m-open" data-item="${i.id}" data-slot="feed"><span class="m-line">${isRange(i) ? `<span class="m-title"><strong class="clip">${esc(i.title)}</strong><span class="m-range">${rangeLabel(i)}</span></span>` : `<strong class="clip">${esc(i.title)}</strong>`}<span class="m-time">${esc(i.due_time)}</span>${avatar(member(i.assignee_id))}</span>
 <span class="m-reply" ${reply ? '' : 'hidden'}><span class="feed-count">${icon('chat')}<span>${i.comment_count || 0}</span></span><span class="feed-preview">${commentPreview(entry)}</span></span></button>
 <button class="m-link feed-retry" data-retry-comments="${i.id}" ${entry?.failed ? '' : 'hidden'}>댓글 다시 불러오기</button></div>`;
}

function mobileReadingsView() {
  const { calendar, devotional: d, settings } = state;
  const r = d.reading;
  const done = checkedToday();
  const mine = calendar.days.filter(day => checkedBy(day.checkins, state.memberId)).length;
  const count = verseCount(r.chapter);
  const chapter = day => {
    const checked = checkedBy(day.checkins, state.memberId);
    const label = `잠언 ${day.day_number}장 · ${day.theme} · ${checked ? '확인 완료' : { today: '오늘', past: '지난 말씀', upcoming: '예정' }[day.state]}`;
    return `<button class="${checked ? 'checked' : ''} ${day.state}" data-day="${day.day_number}" aria-label="${esc(label)}" ${day.state === 'today' ? 'aria-current="date"' : ''}>${day.day_number}</button>`;
  };
  if (!chapterVerses(r.chapter)) ensureChapter(r.chapter);
  return `<section class="m-content m-readings"><div class="m-head"><h1 id="viewTitle">잠언 31일</h1><button class="m-alarm" data-action="settings" aria-haspopup="dialog" data-on="${settings.alarm_enabled}">${icon('bell')}${esc(settings.alarm_time)} 알람 설정</button></div>
 <p class="m-sub">${dots(calendar.start_date)} – ${dots(calendar.end_date)}${calendar.cycle > 1 ? ` · ${calendar.cycle}회차` : ''} · 매일 아침 ${esc(settings.alarm_time)}</p>
 <div class="m-reading"><div class="m-reading-meta"><b>${d.status === 'active' ? '오늘 · ' : ''}${dayLabel(d.status === 'upcoming' ? d.start_date : d.date)}</b><small>${esc(d.message)}</small></div>
 <div class="m-reading-title"><h2>잠언 ${r.chapter}장 <span>· ${esc(r.theme)}</span></h2>${count ? `<span class="verse-count">총 ${count}절</span>` : ''}</div>
 <div class="chapter-reader m-chapter-reader" data-chapter-reader="${r.chapter}" tabindex="0" role="region" aria-label="잠언 ${r.chapter}장 본문">${chapterBody(r, r.chapter)}</div>
 <button class="m-fullread" data-action="preview" aria-haspopup="dialog">${icon('sunrise')}전체 화면으로 읽기</button>
 <aside>${esc(r.team_prompt)}</aside>
 <div class="m-team"><b>팀 체크인 ${d.checkins.length}/${state.members.length}</b><span class="stack">${d.checkins.slice(0, 6).map(avatar).join('')}</span></div>
 <button class="m-primary" data-action="m-amen" ${done ? 'disabled' : ''}>${icon('check')}${done ? '아멘 · 체크인 완료' : '아멘'}</button>
 <button class="m-ghost" data-action="preview" aria-haspopup="dialog">한 줄 묵상 남기기</button></div>
 <h3>장별로 읽기<small>${esc(me()?.name ?? '')}님 ${mine}일 확인</small></h3><div class="m-chapters">${calendar.days.map(chapter).join('')}</div></section>`;
}

// ---------- 모바일 바텀시트 (필터 · 팀원 전환) ----------

let sheetKind = 'filters';
let sheetHtml = ''; // 마지막으로 그린 시트 내용(같으면 다시 그리지 않는다)

function openSheet(kind) {
  sheetKind = kind;
  sheetHtml = '';
  renderSheet();
  show($('mobileSheet'));
  const sheet = $('mobileSheet');
  if (kind === 'sticker') { focusPicker(sheet); return; }
  const first = kind === 'profile'
    ? sheet.querySelector('[data-switch-member][aria-pressed="true"]') || sheet.querySelector('[data-switch-member]')
    : sheet.querySelector('[data-category]');
  first?.focus({ preventScroll: true });
}

function renderSheet() {
  const sheet = $('mobileSheet');
  let title;
  let body;
  let html;
  if (sheetKind === 'sticker') {
    if (!pickerState.day) return;
    html = dayPickerContent();
  } else if (sheetKind === 'profile') {
    title = '팀원 전환';
    const { settings } = state;
    body = `<p class="m-note">댓글과 잠언 체크인에 사용할 팀원을 선택하세요.</p>
 ${state.members.map(m => `<button class="m-choice" data-switch-member="${m.id}" aria-pressed="${m.id === state.memberId}">${avatar(m)}<span><b>${esc(m.name)}</b><small>${esc(m.role)}</small></span>${m.id === state.memberId ? icon('check') : ''}</button>`).join('')}
 <button class="m-choice" data-action="m-add-member"><i class="m-ico">${icon('plus')}</i><span><b>+ 새 팀원 추가</b></span></button>
 <button class="m-choice" data-action="m-settings" aria-haspopup="dialog"><i class="m-ico">${icon('bell')}</i><span><b>${esc(settings.alarm_time)} 알람 설정</b><small>매일 아침 잠언 알람 · ${settings.alarm_enabled ? '켜짐' : '꺼짐'}</small></span></button>
 <h3>휴대폰 알림</h3><div class="m-push" id="sheetPush">${pushPanel()}</div>`;
  } else {
    title = '일정 필터';
    body = `<h3>카테고리</h3><div class="m-chipset">${Object.entries(categories).map(([id, label]) => `<button class="m-chip ${id}" data-category="${id}" aria-pressed="${state.category === id}"><i class="dot"></i>${label}</button>`).join('')}</div>
 <h3>프로젝트</h3><select class="input" data-filter="project" aria-label="프로젝트 필터">${options([['', '모든 프로젝트'], ...projects().map(p => [p, p])], state.project)}</select>
 <div class="m-sheet-foot"><button class="btn" data-action="reset">초기화</button><button class="btn primary" data-close>적용</button></div>
 <p class="m-online" id="sheetOnline" data-state="${esc($('online').dataset.state)}" role="status"><i class="dot"></i><span>${esc($('onlineText').textContent)}</span></p>`;
  }
  html ??= `${closeButton()}<h2 id="mobileSheetTitle">${title}</h2>${body}`;
  // 스티커 시트는 같은 내용이면 건너뛴다: 동기화로 자주 다시 그려도 이미지가 깜빡이지 않는다.
  // (다른 시트는 연결 상태·알림 패널을 DOM에서 직접 고치므로 늘 다시 그린다.)
  if (sheetKind === 'sticker' && html === sheetHtml && sheet.innerHTML.trim()) return;
  const focused = sheet.contains(document.activeElement) && document.activeElement !== sheet ? document.activeElement : null;
  const marker = focused && dataMarker(focused);
  const scroll = sheet.scrollTop;
  sheetHtml = html;
  sheet.innerHTML = html;
  if (sheet.open) hostNotices();
  sheet.scrollTop = scroll;
  if (marker) sheet.querySelector(marker)?.focus({ preventScroll: true });
}

function categoryLegend(extra = '') {
  const buttons = Object.entries(categories).map(([id, label]) => `<button class="${id}" data-category="${id}" aria-pressed="${state.category === id}"><i class="dot"></i>${label}</button>`).join('');
  return `<div class="legend ${extra}" aria-label="카테고리 필터">${buttons}</div>`;
}

function boardView(list) {
  const layout = `<div class="segment" role="group" aria-label="보기 방식"><button data-layout="board" aria-pressed="${state.layout === 'board'}">보드</button><button data-layout="list" aria-pressed="${state.layout === 'list'}">목록</button></div>`;
  const head = `${viewHead('팀 일정 보드', `<div class="filters"><span class="meta">전체 ${list.length}개 일정</span>${filterControls()}${layout}</div>`)}${categoryLegend('view-legend')}`;
  if (state.layout === 'list') {
    const ordered = [...list.filter(isOpen), ...list.filter(i => !isOpen(i))];
    const limit = state.listLimit || PAGE;
    const more = ordered.length > limit ? `<button class="lane-add" data-more-list="1">더보기 · ${ordered.length - limit}개 남음</button>` : '';
    return `${head}<div class="list">${ordered.slice(0, limit).map(listRow).join('') || '<p class="empty">일정이 없습니다</p>'}${more}</div>`;
  }
  return `${head}<div class="board">${Object.entries(statuses).map(([id, label]) => {
    const group = list.filter(i => i.status === id);
    // 대용량에서 DOM이 멈추지 않게 레인마다 처음 50건만 그린다.
    const limit = state.laneLimit[id] || PAGE;
    const more = group.length > limit ? `<button class="lane-add" data-more-lane="${id}">더보기 · ${group.length - limit}개 남음</button>` : '';
    return `<section class="lane ${id}"><h3 class="lane-title"><span class="status-pill"><i class="dot"></i>${label}</span><span class="count">${group.length}</span><button class="iconbtn" data-new-status="${id}" aria-label="${label} 일정 추가">${icon('plus')}</button></h3>${group.slice(0, limit).map(task).join('')}${more}<button class="lane-add" data-new-status="${id}" data-slot="foot">${icon('plus')}새 일정</button></section>`;
  }).join('')}</div>`;
}

function selectDate(key) {
  state.selectedDate = key;
  const date = utc(key);
  state.year = date.getUTCFullYear();
  state.month = date.getUTCMonth();
}

function cutoffPill(slot) {
  const hard = state.items.filter(i => i.category === 'cutoff' && isOpen(i)
    && dayDiff(i.due_date, today()) >= 0 && dayDiff(i.due_date, today()) <= 3).sort(dueOrder);
  const label = hard.length ? `커트라인 <b>${countdown(hard[0].due_date)}</b>${hard.length > 1 ? ` +${hard.length - 1}건` : ''}` : '커트라인 임박 0건';
  return `<button class="cutoff-pill" data-view="cutoffs" data-slot="${slot}">${icon('flag')}${label}</button>`;
}

function calendarView(list) {
  if (isMobile()) return mobileCalendarView(list);
  const first = new Date(Date.UTC(state.year, state.month, 1)).getUTCDay();
  const last = new Date(Date.UTC(state.year, state.month + 1, 0)).getUTCDate();
  const sorted = list.slice().sort(dueOrder);
  const now = today();
  const gridStart = addDays(`${state.year}-${pad(state.month + 1)}-01`, -first);
  const weeks = Array.from({ length: Math.ceil((first + last) / 7) }, (_, w) => {
    const weekStart = addDays(gridStart, w * 7);
    const week = rangeWeek(sorted, weekStart);
    const L = week.shown;
    const limit = Math.max(1, 3 - L);
    const cells = Array.from({ length: 7 }, (_, d) => {
      const key = addDays(weekStart, d);
      const date = utc(key);
      const selected = key === state.selectedDate;
      const covering = segmentsOn(week, key);
      // 막대 위치에 겹쳐 놓는 투명 버튼(실제 클릭·포커스 담당). 빈 레인은 같은 높이의 빈 칸.
      const slots = L ? `<div class="cal-range-slots">${Array.from({ length: L }, (_, lane) => {
        const s = covering.find(x => x.lane === lane);
        if (!s) return '<span class="cal-range-slot"></span>';
        const i = s.item;
        const label = esc(`${member(i.assignee_id)?.name ?? '미지정'} · ${i.title} · ${i.start_date} ~ ${i.due_date} · 마감 ${i.due_time}${i.status === 'done' ? ' · 완료' : ''}`);
        const edge = `${s.head && s.start === key ? ' head' : ''}${s.tail && s.end === key ? ' tail' : ''}`;
        return `<button class="cal-range-slot${edge}" data-item="${i.id}" data-slot="calendar" data-calendar-date="${key}" title="${label}" aria-label="${label}"></button>`;
      }).join('')}</div>` : '';
      const singles = sorted.filter(i => !isRange(i) && i.due_date === key);
      const chips = singles.slice(0, limit).map(i => {
        const label = esc(`${key} · ${i.due_time} · ${categories[i.category]} · ${i.title}`);
        return `<button class="calchip ${i.category} ${i.status}" data-item="${i.id}" data-slot="calendar" data-calendar-date="${key}" title="${label}" aria-label="${label}">${i.status === 'done' ? '<span class="caldone">✓</span>' : ''}<span class="caltime">${esc(i.due_time)}</span><span class="caltext">${esc(i.title)}</span></button>`;
      }).join('');
      const hidden = covering.filter(s => s.lane >= RANGE_LANES).length + Math.max(0, singles.length - limit);
      const more = hidden ? `<button class="calmore" data-select-date="${key}" data-slot="more">+${hidden}개 더보기</button>` : '';
      const sticker = shownSticker(key);
      const dayName = esc(sticker ? `${key}, 스티커 ${stickerLabel(sticker)}` : key);
      return `<div class="daycell ${key === now ? 'today' : ''} ${selected ? 'selected' : ''} ${date.getUTCMonth() !== state.month ? 'outside' : ''}"><button class="daynum" data-select-date="${key}" aria-label="${dayName}" aria-pressed="${selected}" ${key === now ? 'aria-current="date"' : ''}>${date.getUTCDate()}</button>${slots}${chips}${more}${sticker ? stickerImg(sticker, 'day-sticker', 44) : ''}</div>`;
    }).join('');
    // 보이는 막대: 주 단위 7열 오버레이. 클릭은 위 투명 버튼이 받는다.
    const bars = week.segments.filter(s => s.lane < RANGE_LANES).map(s => {
      const i = s.item;
      const cls = ['cal-range-bar', s.head ? 'head' : 'cont-left', s.tail ? 'tail' : 'cont-right', s.to === s.from ? 'short' : '', i.status === 'done' ? 'done' : ''].filter(Boolean).join(' ');
      return `<div class="${cls}" style="grid-column:${s.from + 1} / ${s.to + 2};grid-row:${s.lane + 1};${rangeStyle(i)}"><span class="cal-range-title">${i.status === 'done' ? '<span class="caldone">✓</span>' : ''}<span class="cal-range-text">${esc(i.title)}</span></span><span class="cal-range-dates">${shortDate(i.start_date)}~${shortDate(i.due_date)}</span></div>`;
    }).join('');
    return `<div class="cal-week">${cells}${bars ? `<div class="cal-range-layer" aria-hidden="true">${bars}</div>` : ''}</div>`;
  }).join('');
  const active = state.category || state.query || state.project || state.assignee;
  return `<div class="calendar-split"><section class="calendar-main" aria-labelledby="viewTitle"><div class="calendar-tools">
 <h1 id="viewTitle">${state.year}년 ${state.month + 1}월</h1><div class="flex month-nav"><button class="iconbtn" data-month="-1" aria-label="이전 달">${icon('left')}</button><button class="btn" data-action="today">오늘</button><button class="iconbtn" data-month="1" aria-label="다음 달">${icon('right')}</button></div>
 <div class="filters">${filterControls()}${active ? '<button class="btn" data-action="reset">초기화</button>' : ''}</div>${cutoffPill('tools')}
 </div><div class="month">${Array.from(WEEKDAYS, x => `<div class="weekday">${x}</div>`).join('')}${weeks}</div>${categoryLegend()}</section>
 <aside class="day-feed" aria-labelledby="feedDate" tabindex="-1">${calendarFeed(sorted.filter(i => itemCoversDate(i, state.selectedDate)))}</aside></div>`;
}

function calendarFeed(items) {
  const date = utc(state.selectedDate);
  const heading = `${date.getUTCMonth() + 1}월 ${date.getUTCDate()}일 ${WEEKDAYS[date.getUTCDay()]}요일`;
  const count = items.reduce((sum, item) => sum + (item.comment_count || 0), 0);
  const rows = items.map(i => {
    const person = member(i.assignee_id);
    return `<button class="feed-row ${i.category} ${i.status}" data-item="${i.id}" data-slot="feed">
 <span class="meta"><b>${esc(feedTime(i))}</b><i class="dot"></i>${categories[i.category]}<span class="feed-count">${icon('chat')} <span>${i.comment_count || 0}</span></span></span>
 <strong class="feed-title">${i.status === 'done' ? '✓ ' : ''}${esc(i.title)}</strong>
 <span class="meta">${avatar(person)}${esc(person?.name ?? '미지정')} · ${esc(i.project)}</span>
 <span class="feed-preview" ${i.comment_count || commentCache.get(i.id)?.failed ? '' : 'hidden'}>${commentPreview(commentCache.get(i.id))}</span></button>
 <button class="link feed-retry" data-retry-comments="${i.id}" ${commentCache.get(i.id)?.failed ? '' : 'hidden'}>댓글 다시 불러오기</button>`;
  }).join('');
  const hasItems = state.items.some(i => itemCoversDate(i, state.selectedDate));
  // 스티커 버튼은 aria-live 영역(.feed-heading) 바깥 형제로 둔다(VoiceOver 반복 낭독 방지).
  return `<div class="feed-head-row"><div class="calendar-tools feed-heading" aria-live="polite"><h2 id="feedDate">${heading}</h2>${state.selectedDate === today() ? '<span class="today-badge">오늘</span>' : ''}</div>${stickerTrigger(state.selectedDate)}</div>
 <div class="feed-summary" aria-live="polite"><span>일정 ${items.length}</span><span>${icon('chat')} 댓글 <span id="feedCommentTotal">${count}</span></span></div>
 ${rows || `<p class="empty">${hasItems ? '필터에 맞는 일정이 없습니다.' : '이 날의 일정이 없습니다.'}</p>`}
 <button class="btn feed-add" data-new-date="${state.selectedDate}">${icon('plus')}이 날 일정 추가</button>`;
}

function cutoffView(list) {
  const visible = new Set(list.map(i => i.project));
  const cuts = state.items.filter(i => i.category === 'cutoff' && visible.has(i.project));
  return `${viewHead('프로젝트별 마감', `<div class="filters"><span class="meta">마감일 빠른 순</span>${filterControls()}</div>`)}${categoryLegend('view-legend')}<div class="project-table"><div class="pr-row head"><span>프로젝트</span><span>일정 완료율</span><span>마감 일시</span><span>D-Day</span></div>${cuts.map(i => {
    const group = state.items.filter(t => t.project === i.project);
    const done = group.filter(t => !isOpen(t)).length;
    const pct = Math.round(done / group.length * 100);
    const late = isOpen(i) && i.due_date <= today();
    return `<button class="pr-row" data-item="${i.id}"><span><strong>${esc(i.project)}</strong><small>${esc(i.title)}</small></span><span><small>${pct}% · ${done}/${group.length}</small><span class="progress"><i style="width:${pct}%"></i></span></span><span>${itemDates(i)} · ${esc(i.due_time)}</span><span class="dd ${late ? 'late' : ''}">${isOpen(i) ? countdown(i.due_date) : '완료'}</span></button>`;
  }).join('') || '<p class="empty">해당하는 커트라인이 없습니다.</p>'}</div>`;
}

function readingsView() {
  if (isMobile()) return mobileReadingsView();
  const { calendar, devotional } = state;
  const mine = calendar.days.filter(d => checkedBy(d.checkins, state.memberId)).length;
  const passed = calendar.days.filter(d => d.state !== 'upcoming').length;
  const journey = `<div class="journey"><span>${esc(devotional.message)}</span><span class="progress"><i style="width:${Math.round(passed / calendar.total_days * 100)}%"></i></span><span>${esc(me()?.name)}님 ${mine}일 확인</span></div>`;
  const status = d => {
    if (checkedBy(d.checkins, state.memberId)) return d.state === 'today' ? '오늘 · 확인 완료' : '확인 완료';
    return { today: '오늘', past: '지난 말씀', upcoming: '예정' }[d.state];
  };
  return `${viewHead('잠언 읽기 달력', `<span class="meta">${dots(calendar.start_date)} – ${dots(calendar.end_date)}${calendar.cycle > 1 ? ` · ${calendar.cycle}회차` : ''}</span>`)}${journey}<div class="days">${calendar.days.map(d => `<button class="day-card ${d.state === 'today' ? 'current' : ''} ${checkedBy(d.checkins, state.memberId) ? 'checked' : ''}" data-day="${d.day_number}" aria-label="${esc(`잠언 ${d.chapter}장 · ${d.theme} · ${d.verse_count ? `${d.verse_count}절 · ` : ''}${status(d)}`)}"><small>Day ${pad(d.day_number)} · ${shortDate(d.date)} (${d.weekday})</small><strong>잠언 ${d.chapter}장${d.verse_count ? `<em> · ${d.verse_count}절</em>` : ''}</strong><span class="theme">${esc(d.theme)}</span>${d.checkin_count ? `<span class="team">팀원 ${d.checkin_count}명 체크인</span>` : ''}<small>${status(d)}</small></button>`).join('')}</div>`;
}

// ---------- 대화상자 · 안내 ----------

const dialogStack = [];
const toast = $('toast');
const banners = $('banners');

/** 모달이 열리면 바깥 요소는 조작할 수 없으므로, 알림 영역을 가장 위 모달로 옮긴다. */
function hostNotices() {
  const host = dialogStack[dialogStack.length - 1] || document.body;
  for (const element of [banners, toast]) if (element.parentNode !== host) host.append(element);
}

function show(dialog) {
  // 내용이 빈 dialog를 모달로 열면 iOS에서 클릭이 모두 막힌 흰 화면이 된다.
  if (!dialog || !dialog.innerHTML.trim()) return;
  if (!dialog.open) {
    try {
      dialog.showModal();
    } catch {
      const index = dialogStack.indexOf(dialog);
      if (index >= 0) dialogStack.splice(index, 1);
      hostNotices();
      return;
    }
  }
  if (!dialogStack.includes(dialog)) dialogStack.push(dialog);
  hostNotices();
}

/** 자동 알람이 덮어쓰면 안 되는 편집·설정 모달. */
const BUSY_DIALOGS = ['drawer', 'entry', 'settings', 'access', 'mobileSheet', 'stickerDialog'];
const AUTO_READING_MODES = new Set(['alarm', 'missed', 'snooze']);
let pendingAutoReading = null;

function busyDialogOpen() {
  return BUSY_DIALOGS.some(id => $(id)?.open);
}

/** 보류해 둔 자동 알람을 바쁜 모달이 모두 닫힌 뒤에 연다. */
function flushPendingReading() {
  if (!pendingAutoReading || busyDialogOpen() || !state.ready) return;
  const options = pendingAutoReading;
  pendingAutoReading = null;
  openReading(options);
}

/** iOS 복귀 시 내용이 비었거나 크기가 0인 채 열려 있는 모달(먹통 화면)을 닫는다. */
function recoverDialogs() {
  let fixed = false;
  for (const dialog of document.querySelectorAll('dialog[open]')) {
    if (dialog.id === 'access') continue;
    const rect = dialog.getBoundingClientRect();
    if (!dialog.innerHTML.trim() || rect.width === 0 || rect.height === 0) {
      try { dialog.close(); } catch { dialog.removeAttribute('open'); }
      const index = dialogStack.indexOf(dialog);
      if (index >= 0) dialogStack.splice(index, 1);
      fixed = true;
    }
  }
  for (let i = dialogStack.length - 1; i >= 0; i -= 1) if (!dialogStack[i].open) dialogStack.splice(i, 1);
  hostNotices();
  if (fixed) flushPendingReading();
}
window.addEventListener('pageshow', recoverDialogs);
document.addEventListener('visibilitychange', () => { if (!document.hidden) recoverDialogs(); });

document.querySelectorAll('dialog').forEach(dialog => dialog.addEventListener('close', () => {
  if (dialog.open) return; // 닫히자마자 다시 열린 경우
  const index = dialogStack.indexOf(dialog);
  if (index >= 0) dialogStack.splice(index, 1);
  hostNotices();
  if (dialog.id === 'drawer') {
    flushDrawer();
    state.itemId = null;
    resetCommentSticker();
    if (drawerOrigin) {
      const { id, slot, date } = drawerOrigin;
      // 기간 일정은 여러 날에 칩이 있으므로, 실제로 눌렀던 날짜의 칩으로 돌아간다.
      const selector = `[data-item="${id}"]${slot ? `[data-slot="${CSS.escape(slot)}"]` : ''}${date ? `[data-calendar-date="${CSS.escape(date)}"]` : ''}`;
      (document.querySelector(selector) || $('view').querySelector('[data-select-date][aria-pressed="true"]'))?.focus({ preventScroll: true });
      drawerOrigin = null;
    }
  }
  if (dialog.id === 'alarm') { state.reading = null; stopFlash(); }
  if (dialog.id === 'stickerDialog' || (dialog.id === 'mobileSheet' && sheetKind === 'sticker')) {
    pickerState.day = null;
    stickerDialogHtml = '';
    sheetHtml = '';
    // 피커를 닫으면 (다시 그려진) 선택일 헤더의 스티커 버튼으로 돌아간다. 스크롤은 움직이지 않는다.
    $('view').querySelector('[data-action="day-sticker"]')?.focus({ preventScroll: true });
  }
  // 입장 코드 창은 코드를 확인하기 전에는 닫히지 않는다(브라우저가 Esc로 강제로 닫은 경우 포함).
  if (dialog.id === 'access' && accessResolve) queueMicrotask(() => { if (accessResolve) show(dialog); });
  if (BUSY_DIALOGS.includes(dialog.id)) queueMicrotask(flushPendingReading);
}));
$('access').addEventListener('cancel', event => event.preventDefault());
// 첫 Esc는 열린 댓글 스티커 피커만 접고, 두 번째 Esc가 드로어를 닫는다.
$('drawer').addEventListener('cancel', event => {
  if (!pickerState.comment.open) return;
  event.preventDefault();
  toggleCommentPicker(false);
  $('drawer').querySelector('[data-action="comment-sticker"]')?.focus({ preventScroll: true });
});

let toastTimer;
function notify(message, duration = 2600) {
  clearTimeout(toastTimer);
  toast.textContent = message;
  toastTimer = setTimeout(() => { toast.textContent = ''; }, duration);
}

// ---------- 잠언 모달 ----------

/** mode: alarm | missed | snooze | test | open, day를 주면 달력의 해당 날짜를 연다. */
function openReading({ mode = 'open', day = null, blocked = false } = {}) {
  if (!state.ready) return;
  // 자동 알람은 편집 중인 모달을 덮어쓰지 않고, 그 모달이 닫힐 때 연다(직접 연 'open'·'test'는 즉시).
  if (AUTO_READING_MODES.has(mode) && busyDialogOpen()) {
    pendingAutoReading = { mode, day, blocked };
    return;
  }
  if (pendingAutoReading && mode !== 'test') pendingAutoReading = null;
  const d = state.devotional;
  const entry = day && state.calendar.days[day - 1];
  const isToday = !entry || entry.state === 'today';
  const reading = isToday ? d.reading : entry;
  const number = isToday ? d.day_number : entry.day_number;
  const preview = !isToday && entry.state === 'upcoming';
  const target = isToday ? d.date : entry.date;
  const chapter = reading.chapter;
  const time = state.settings.alarm_time;
  const shownDate = isToday && d.status === 'upcoming' ? d.start_date : target;
  const kicker = isToday ? (mode === 'missed' ? `오늘 아침 ${time} 말씀이 도착했어요` : `${time} 아침 잠언`)
    : (preview ? '예정된 말씀 · 미리 읽기' : '지난 말씀 다시 읽기');
  const count = verseCount(chapter);
  // 이미 열려 있는 팝업을 다시 그릴 때 쓰던 메모와 읽던 위치를 보존한다.
  const same = $('alarm').open && state.reading?.date === target;
  const note = same ? $('readingNote')?.value ?? '' : '';
  const scrollTop = same ? $('alarm').querySelector('.reading-scroll')?.scrollTop ?? 0 : 0;
  state.reading = { date: target, preview, chapter, source: reading };
  $('alarm').innerHTML = `${closeButton()}<header class="reading-head"><div class="reading-kicker">${icon('sunrise')}<span>${esc(kicker)}</span></div>
 ${isToday && d.status !== 'active' ? `<span class="startbadge">${esc(d.message)}</span>` : ''}
 <h2 id="alarmTitle">잠언 ${chapter}장 <span>· ${esc(reading.theme)}</span></h2>
 <div class="hero-meta reading-meta">${count ? `<span class="verse-count">총 ${count}절</span>` : ''}<span>Day ${pad(number)} / ${d.total_days} · ${dots(shownDate)}${isToday ? ` · ${d.cycle}회차` : ''}</span></div></header>
 <div class="reading-scroll chapter-reader" tabindex="0" role="region" aria-label="잠언 ${chapter}장 본문">
 <div data-chapter-reader="${chapter}">${chapterBody(reading, chapter)}</div>
 <div class="reading-people" id="readingPeople"></div></div>
 <footer class="reading-foot"><p class="prompt">${esc(reading.team_prompt)}</p>
 ${blocked ? `<button class="btn soundon" data-action="sound-on">${icon('bell')}소리 켜기</button>` : ''}
 ${preview ? '' : '<input class="input" id="readingNote" maxlength="300" aria-label="한 줄 묵상" placeholder="한 줄 묵상 남기기 (선택)">'}
 <div class="actions">${preview ? '<button class="btn" data-close>달력으로 돌아가기</button>'
    : `${isToday ? '<button class="btn" data-snooze="5">5분 뒤 다시 알림</button><button class="btn" data-snooze="10">10분 뒤</button>' : ''}<button class="btn primary" data-action="amen">${icon('check')}아멘, 확인했어요</button>`}</div></footer>`;
  if (note) $('readingNote').value = note;
  renderReadingPeople();
  show($('alarm'));
  if (!$('alarm').open) return;
  const scroller = $('alarm').querySelector('.reading-scroll');
  if (scroller) scroller.scrollTop = scrollTop;
  if (!chapterVerses(chapter)) ensureChapter(chapter);
  // 첫 포커스는 본문 영역: 아멘 버튼으로 바로 가면 모바일 키보드·스크롤이 하단으로 튄다.
  if (!same) (scroller || $('alarm').querySelector('[data-action=amen]'))?.focus({ preventScroll: true });
}

// ---------- 잠언 장 전문 리더 ----------

/** 장의 절 배열. 오늘 장은 부트스트랩에 들어 있고, 다른 장은 받아 둔 캐시에서 꺼낸다. 없으면 null. */
function chapterVerses(chapter) {
  const r = state.devotional?.reading;
  if (r && r.chapter === chapter && Array.isArray(r.verses) && r.verses.length) return r.verses;
  return chapterCache.get(chapter) ?? null;
}

/** 전문이 없어도 달력의 verse_count로 '총 M절'을 바로 보인다. */
function verseCount(chapter) {
  return chapterVerses(chapter)?.length
    || (state.devotional?.reading?.chapter === chapter ? state.devotional.verse_count : 0)
    || state.calendar?.days.find(day => day.chapter === chapter)?.verse_count || 0;
}

/** '잠언 3:5-6' → {5, 6}. 대표 구절을 본문 속에서 은은하게 강조한다. */
function keyVerses(reference) {
  const match = /:(\d+)(?:-(\d+))?/.exec(reference || '');
  const keys = new Set();
  if (!match) return keys;
  for (let n = Number(match[1]); n <= Number(match[2] || match[1]); n += 1) keys.add(n);
  return keys;
}

/** 리더 본문: 전문이 있으면 절 번호가 붙은 목록, 받는 중이면 대표 구절 + 안내, 실패하면 다시 불러오기. */
function chapterBody(reading, chapter) {
  const verses = chapterVerses(chapter);
  if (verses) {
    const keys = keyVerses(reading.reference);
    return `<ol class="chapter-verses">${verses.map((text, i) => `<li${keys.has(i + 1) ? ' class="key"' : ''}><span class="vn">${i + 1}</span><span class="vt">${esc(text)}</span></li>`).join('')}</ol>`;
  }
  const failed = chapterFailed.has(chapter);
  return `<div class="chapter-pending"><blockquote class="verse">${esc(reading.verse)}<cite>${esc(reading.reference)}</cite></blockquote>
 <p role="status">${failed ? `잠언 ${chapter}장 전문을 불러오지 못했어요. 연결을 확인하고 다시 시도해 주세요.` : `잠언 ${chapter}장 전문을 불러오는 중…`}</p>
 ${failed ? `<button class="btn" data-action="chapter-retry" data-chapter-num="${chapter}">다시 불러오기</button>` : ''}</div>`;
}

/** 오늘이 아닌 장을 한 번만 받아 캐시하고, 열려 있는 리더를 전문으로 바꾼다. */
function ensureChapter(chapter) {
  if (chapterVerses(chapter) || chapterLoads.has(chapter) || chapterFailed.has(chapter)) return chapterLoads.get(chapter);
  const epoch = chapterEpoch;
  const task = api(`/api/devotional/chapter/${chapter}`, 'GET', undefined, { timeout: 15000 })
    .then(data => {
      if (epoch !== chapterEpoch) return;
      if (!Array.isArray(data?.verses) || !data.verses.length) throw new Error('empty chapter');
      chapterCache.set(chapter, data.verses);
    })
    .catch(() => { if (epoch === chapterEpoch) chapterFailed.add(chapter); })
    .finally(() => {
      if (chapterLoads.get(chapter) === task) chapterLoads.delete(chapter);
      if (epoch === chapterEpoch) refreshChapterReaders(chapter);
    });
  chapterLoads.set(chapter, task);
  return task;
}

/** 화면에 열려 있는 같은 장의 리더(모달·모바일 카드)만 다시 그린다. 메모·스크롤은 그대로 둔다. */
function refreshChapterReaders(chapter) {
  if (!state.ready) return;
  for (const box of document.querySelectorAll(`[data-chapter-reader="${chapter}"]`)) {
    const reading = box.closest('#alarm') ? state.reading?.source : state.devotional.reading;
    if (reading?.chapter === chapter) box.innerHTML = chapterBody(reading, chapter);
  }
}

function checkinsOf(date) {
  if (date === state.devotional.date) return state.devotional.checkins;
  return state.calendar.days.find(d => d.date === date)?.checkins ?? [];
}

function renderReadingPeople() {
  const box = $('readingPeople');
  if (!box || !state.reading) return;
  const people = checkinsOf(state.reading.date);
  const amen = $('alarm').querySelector('[data-action=amen]');
  if (amen) {
    amen.disabled = checkedBy(people, state.memberId);
    amen.innerHTML = icon('check') + (amen.disabled ? '확인 완료' : '아멘, 확인했어요');
  }
  box.innerHTML = people.length ? `<span class="stack">${people.map(avatar).join('')}</span>${people.filter(c => c.note).map(c => `<p><strong>${esc(c.member_name)}</strong> ${esc(c.note)}</p>`).join('')}` : '';
}

async function checkin(date, note = '') {
  const person = me();
  if (!person) return false;
  const buttons = [$('checkButton'), $('alarm').querySelector('[data-action=amen]')].filter(Boolean);
  for (const button of buttons) { button.disabled = true; button.textContent = '저장 중…'; }
  const saved = await attempt(() => api('/api/devotional/checkin', 'POST', { member_id: person.id, target_date: date, note }));
  if (!saved) { renderHero(); renderReadingPeople(); return false; }
  engine.clearSnooze();
  notify(`${person.name}님의 말씀 확인을 기록했어요.`);
  await attempt(refreshDevotional);
  renderHero();
  renderReadingPeople();
  return true;
}

// ---------- 휴대폰 알림(Web Push) ----------

const INSTALL_HINT_KEY = 'jfp_ios_install_hint_closed';
const IOS_INSTALL_TEXT = 'iPhone은 Safari 아래쪽 공유 버튼 → ‘홈 화면에 추가’ 후, 홈 화면의 JenfloxPlan 아이콘으로 열어야 알림을 받을 수 있어요(iOS 16.4 이상).';
const IOS_SPLIT_TEXT = '홈 화면 앱은 Safari와 쿠키·저장소가 분리되어 있어, 처음 열 때 입장 코드와 팀원 선택을 한 번 더 해야 해요.';

function pushPanel() {
  const row = (label, hint, buttons = '') => `<div class="setrow push-row"><span>${label}<small>${hint}</small></span>${buttons ? `<span class="push-actions">${buttons}</span>` : ''}</div>`;
  const support = pushSupport();
  if (support === 'inapp') return row('사용할 수 없음', '카카오톡 등 앱 안의 브라우저에서는 알림을 받을 수 없어요. Safari나 Chrome으로 열어 주세요.');
  if (support === 'ios-install') return row('홈 화면에 추가 필요', `${IOS_INSTALL_TEXT} ${IOS_SPLIT_TEXT}`);
  if (support === 'unsupported') return row('지원하지 않음', '이 브라우저는 휴대폰 알림을 지원하지 않아요. HTTPS 주소의 최신 Safari·Chrome에서 열어 주세요.');
  const config = getPushConfig();
  if (!config) return row('확인 중…', '서버 설정을 불러오고 있어요.');
  if (!config.enabled) return row('준비 중', '관리자가 아직 휴대폰 알림(VAPID 키)을 설정하지 않았어요.');
  if (pushPermission() === 'denied') return row('차단됨', '휴대폰 설정 → 알림에서 JenfloxPlan(또는 이 사이트)을 허용한 뒤 다시 켜 주세요.');
  if (isPushActive()) {
    return row('켜짐', `${esc(me()?.name ?? '')} 담당 일정, 새 일정·댓글, 아침 잠언을 받아요.`,
      '<button class="btn" data-action="push-test">테스트</button><button class="btn" data-action="push-off">끄기</button>');
  }
  return row('꺼짐', '켜면 앱을 닫아도 휴대폰으로 알림이 와요.', '<button class="btn primary" data-action="push-on">휴대폰 알림 켜기</button>');
}

function renderPushPanels() {
  if ($('pushPanel')) $('pushPanel').innerHTML = pushPanel();
  if ($('sheetPush')) $('sheetPush').innerHTML = pushPanel();
}

function pushTask(button, pending, message) {
  if (button) button.disabled = true;
  return pending
    .then(() => notify(message, 4000))
    .catch(error => notify(error.message || '휴대폰 알림을 처리하지 못했어요.', 6000))
    .finally(() => {
      if (button?.isConnected) button.disabled = false;
      renderPushPanels();
    });
}

function resyncPush() {
  if (!state.ready) return;
  syncPush(api, state.memberId).then(renderPushPanels);
}

/** iOS Safari 일반 탭에서만, 닫기 전까지 한 번 보여 주는 '홈 화면에 추가' 안내. */
function showInstallHint() {
  const box = $('installHint');
  if (!box || pushSupport() !== 'ios-install' || store.get(INSTALL_HINT_KEY) === '1') return;
  box.innerHTML = `<p><b>휴대폰 알림 받기</b> · ${IOS_INSTALL_TEXT}<br><small>${IOS_SPLIT_TEXT}</small></p><button class="iconbtn" type="button" data-action="install-dismiss" aria-label="안내 닫기">${icon('x')}</button>`;
  box.hidden = false;
}

// ---------- 알람 설정 ----------

function openSettings() {
  if (!state.ready) return;
  const s = state.settings;
  const permission = notificationState();
  const toggle = (name, label, hint, on) => `<label class="setrow"><span>${label}${hint ? `<small>${hint}</small>` : ''}</span><input class="switch" type="checkbox" role="switch" name="${name}" ${on ? 'checked' : ''}></label>`;
  const permissionText = {
    granted: '허용됨', denied: '차단됨 — 브라우저의 사이트 설정에서 바꿀 수 있어요',
    default: '아직 허용하지 않았어요', unsupported: 'localhost 또는 HTTPS 주소에서만 쓸 수 있어요',
  }[permission];
  $('settings').innerHTML = `${closeButton()}<h2 id="settingsTitle">알람 설정</h2><p class="muted small" id="settingsCountdown"></p>
 <form id="settingsForm"><h3>팀 공통 설정</h3><p>저장하면 모든 팀원에게 적용됩니다.</p>
 ${toggle('alarm_enabled', '매일 잠언 알람', '', s.alarm_enabled)}
 <label class="setrow"><span>알람 시각 <small>한국 시간 기준</small></span><input class="input" type="time" name="alarm_time" value="${esc(s.alarm_time)}" required></label>
 <label class="setrow"><span>시작일 <small>이날이 잠언 1장입니다</small></span><input class="input" type="date" name="start_date" value="${esc(s.start_date)}" min="2000-01-01" max="2099-12-31" required></label>
 ${toggle('sound_enabled', '알람 소리', '', s.sound_enabled)}
 ${toggle('auto_loop', '31일 뒤 자동 순환', '잠언 1장부터 다시 시작합니다', s.auto_loop)}
 <div class="actions"><button class="btn primary">팀 설정 저장</button></div></form>
 <h3>이 브라우저</h3><p>바꾸면 바로 적용되며 이 기기에만 저장됩니다.</p>
 <label class="setrow"><span>소리 크기</span><input type="range" id="volume" min="0" max="1" step="0.05" value="${getVolume()}"></label>
 <label class="setrow"><span>시작일 전에도 팝업 띄우기<small>시작 전에 매일 알람을 시험합니다</small></span><input class="switch" type="checkbox" role="switch" id="beforeStart" ${engine.beforeStart ? 'checked' : ''}></label>
 <div class="setrow"><span>브라우저 알림<small>${permissionText}</small></span>${permission === 'default' ? '<button class="btn" data-action="permission">알림 허용</button>' : ''}</div>
 <h3>휴대폰 알림</h3><p>앱을 닫아도 일정·잠언 알림을 이 기기로 받아요.</p>
 <div id="pushPanel">${pushPanel()}</div>
 <div class="actions"><button class="btn" data-action="sound-test">${icon('bell')}소리 테스트</button><button class="btn" data-action="verse-test">${icon('sunrise')}${esc(s.alarm_time)} 잠언 알람 지금 테스트</button></div>`;
  show($('settings'));
  renderClock();
}

// ---------- 일정 작성 ----------

/** 마감 일시 입력: 1행 [시작일] ~ [마감일], 2행 [마감 시각]. 드로어와 새 일정 폼이 함께 쓴다. */
function whenFields(start, due, time) {
  const day = 'class="input" type="date" min="2000-01-01" max="2099-12-31"';
  return `<div class="when-fields"><input ${day} ${start} aria-label="시작일"><span class="when-sep" aria-hidden="true">~</span><input ${day} ${due} aria-label="마감일"><input class="input when-time" type="time" ${time} aria-label="마감 시각"></div>`;
}

/** 새 일정 폼의 날짜 순서를 자동으로 맞추고, 두 칸이 비지 않게 한다(iOS 빈 date 칸 방지). */
function syncEntryRange(field) {
  const { start_date: start, due_date: due } = field.form.elements;
  if (!field.value) { field.value = (field === start ? due : start).value; return; }
  const next = rangePatch(field.name, field.value, { start_date: start.value || due.value, due_date: due.value || start.value });
  start.value = next.start_date;
  due.value = next.due_date;
}

function openEntry(status = 'todo', date = today()) {
  if (!state.ready) return;
  $('entry').innerHTML = `${closeButton()}<h2 id="entryTitle">새 일정</h2><form id="entryForm"><div class="formgrid">
 <label class="full">일정 제목<input class="input" name="title" autofocus required maxlength="100"></label>
 <label>카테고리<select class="input" name="category">${objectOptions(categories, state.category || 'upload')}</select></label>
 <label>담당 팀원<select class="input" name="assignee_id">${memberOptions(state.memberId)}</select></label>
 <label class="full">프로젝트<input class="input" name="project" list="entryProjects" value="${esc(state.project || '공통')}" required maxlength="70">${projectList('entryProjects')}</label>
 <div class="full when-group" role="group" aria-labelledby="entryWhen"><span class="when-label" id="entryWhen">마감 일시</span>${whenFields(
    `name="start_date" value="${esc(date)}" required`, `name="due_date" value="${esc(date)}" required`, 'name="due_time" value="18:00" required')}</div>
 <label>상태<select class="input" name="status">${objectOptions(statuses, status)}</select></label><label>우선순위<select class="input" name="priority">${objectOptions(priorities, 'normal')}</select></label>
 <label class="full">일정 알람<select class="input" name="alarm">${options(Object.entries(alarmChoices).filter(([k]) => k !== 'custom'), '30')}</select></label>
 <label class="full">메모<textarea class="input" name="description" maxlength="5000"></textarea></label>
 </div><div class="actions"><button class="btn" type="button" data-close>취소</button><button class="btn primary">일정 추가</button></div></form>`;
  show($('entry'));
}

function openMemberForm() {
  $('entry').innerHTML = `${closeButton()}<h2 id="entryTitle">새 팀원</h2><form id="memberForm"><div class="formgrid">
 <label>이름<input class="input" name="name" autofocus required maxlength="20"></label><label>역할<input class="input" name="role" maxlength="30" placeholder="팀원"></label>
 <div class="full swatches" role="radiogroup" aria-label="아바타 색상">${Object.entries(palette).map(([ink, background], n) => `<label><input type="radio" name="avatar_color" value="${ink}" aria-label="색상 ${n + 1}" ${n === state.members.length % 8 ? 'checked' : ''}><span class="avatar" style="--av-ink:${ink};--av-bg:${background}">가</span></label>`).join('')}</div>
 </div><div class="actions"><button class="btn" type="button" data-close>취소</button><button class="btn primary">팀원 추가</button></div></form>`;
  show($('entry'));
}

// ---------- 일정 알람 값 변환 ----------

const wallMs = stamp => Date.parse(`${stamp}:00Z`);
const minutesBefore = (date, time, minutes) => new Date(wallMs(`${date}T${time}`) - minutes * 60000).toISOString().slice(0, 16);

function alarmChoice(item) {
  if (!item.alarm_enabled) return 'off';
  const lead = (wallMs(`${item.due_date}T${item.due_time}`) - wallMs(item.effective_alarm_at)) / 60000;
  return [10, 30, 60].includes(lead) ? String(lead) : 'custom';
}

function alarmPatch(choice, item) {
  if (choice === 'off') return { alarm_enabled: false };
  if (choice === '30') return { alarm_enabled: true, alarm_at: null };
  return { alarm_enabled: true, alarm_at: minutesBefore(item.due_date, item.due_time, Number(choice)) };
}

// ---------- 상세 드로어 ----------

function openDrawer(id) {
  const item = findItem(id);
  if (!item) return;
  if ($('drawer').open) flushDrawer();
  state.itemId = id;
  state.comments = [];
  state.customAlarm = false;
  resetCommentSticker(); // 다른 일정으로 바뀌면 고르던 댓글 스티커를 버린다
  const property = (name, value, wide) => `<dt${wide ? ' class="wide"' : ''}>${name}</dt><dd${wide ? ' class="wide"' : ''}>${value}</dd>`;
  const select = (label, key, choices) => `<select class="input" data-property="${key}" aria-label="${label}">${choices}</select>`;
  $('drawer').innerHTML = `${closeButton()}<span id="drawerTag"></span><h2 class="sr" id="drawerTitle">일정 상세</h2>
 <textarea class="title-input" data-property="title" rows="1" maxlength="100" aria-label="일정 제목"></textarea><dl class="props">
 ${property('카테고리', select('카테고리', 'category', objectOptions(categories)))}
 ${property('프로젝트', `<input class="input" data-property="project" list="drawerProjects" maxlength="70" aria-label="프로젝트">${projectList('drawerProjects')}`)}
 ${property('담당 팀원', select('담당 팀원', 'assignee_id', memberOptions()))}
 ${property('상태', select('상태', 'status', objectOptions(statuses)))}
 ${property('우선순위', select('우선순위', 'priority', objectOptions(priorities)))}
 ${property('마감 일시', whenFields('data-property="start_date"', 'data-property="due_date"', 'data-property="due_time"'), true)}
 ${property('일정 알람', `${select('일정 알람', 'alarm', objectOptions(alarmChoices))}<input class="input" type="datetime-local" data-property="alarm_at" aria-label="알람 일시" style="margin-top:6px" hidden>`)}
 </dl><hr class="divider"><h3>상세 메모</h3><textarea class="input" data-property="description" maxlength="5000" placeholder="아직 작성된 메모가 없습니다." aria-label="상세 메모"></textarea>
 <h3>체크리스트 <span class="muted small" id="checkProgress"></span></h3><div id="checklist"></div>
 <form class="inline-form" id="checklistForm"><input class="input grow" name="text" aria-label="체크리스트 항목" placeholder="할 일 추가…" required maxlength="200"><button class="btn">추가</button></form>
 <hr class="divider"><h3>팀 댓글 <span class="muted small" id="commentCount"></span></h3><div id="commentList"></div>
 <div class="stk-preview stk-host" id="commentStickerPreview" hidden></div>
 <form id="commentForm" class="inline-form comment-form"><input class="input grow" name="body" aria-label="팀 댓글" placeholder="팀 댓글 작성…" maxlength="500"><button class="iconbtn stk-toggle" type="button" data-action="comment-sticker" aria-expanded="false" aria-controls="commentStickerPicker" aria-label="표정 스티커" title="표정 스티커">${icon('smile')}</button><button class="btn" type="submit">등록</button></form>
 <div class="stk-inline-picker" id="commentStickerPicker" hidden></div>
 <hr class="divider"><button class="btn danger" data-action="delete">일정 삭제</button>`;
  show($('drawer'));
  syncDrawer();
  renderComments();
  renderCommentSticker();
  loadComments(id);
}

function drawerValues(item) {
  return {
    title: item.title, category: item.category, project: item.project, assignee_id: String(item.assignee_id ?? ''),
    status: item.status, priority: item.priority, start_date: item.start_date || item.due_date, due_date: item.due_date, due_time: item.due_time,
    alarm: alarmChoice(item), alarm_at: item.effective_alarm_at, description: item.description,
  };
}

/** 서버 값을 드로어에 반영한다. 지금 입력 중인 칸은 건드리지 않는다. */
function syncDrawer() {
  const item = findItem(state.itemId);
  if (!item || !$('drawer').open) return;
  const values = drawerValues(item);
  if (state.customAlarm && item.alarm_enabled) values.alarm = 'custom';
  const focusedId = document.activeElement?.id;
  $('drawerTag').innerHTML = tag(item.category);
  $('drawer').querySelectorAll('[data-property]').forEach(field => {
    const key = field.dataset.property;
    if (key === 'alarm_at') field.hidden = values.alarm !== 'custom';
    if (key === 'assignee_id' && field !== document.activeElement) field.innerHTML = memberOptions(item.assignee_id);
    const editing = field === document.activeElement && field.dataset.saved !== undefined && field.value !== field.dataset.saved;
    if (!editing) field.value = values[key];
    field.dataset.saved = values[key];
  });
  growTitle();
  const done = item.checklist.filter(c => c.done).length;
  $('checkProgress').textContent = item.checklist.length ? `${done}/${item.checklist.length}` : '';
  $('checklist').innerHTML = item.checklist.map((c, n) => `<div class="check ${c.done ? 'done' : ''}"><input type="checkbox" id="check${n}" data-check="${n}" ${c.done ? 'checked' : ''}><span><label for="check${n}">${esc(c.text)}</label></span><button class="iconbtn" data-uncheck="${n}" aria-label="${esc(c.text)} 항목 삭제">${icon('x')}</button></div>`).join('');
  if (focusedId?.startsWith('check')) $(focusedId)?.focus();
}

function growTitle() {
  const title = $('drawer').querySelector('.title-input');
  if (!title) return;
  title.style.height = 'auto';
  title.style.height = `${title.scrollHeight + 2}px`;
}

function fieldPatch(key, value, item) {
  if (key === 'assignee_id') return { assignee_id: value ? Number(value) : null };
  if (key === 'alarm') return value === 'custom' ? { alarm_enabled: true, alarm_at: item.effective_alarm_at } : alarmPatch(value, item);
  if (key === 'alarm_at') return { alarm_enabled: true, alarm_at: value };
  if (key === 'start_date' || key === 'due_date') return rangePatch(key, value, item);
  return { [key]: value };
}

function itemsUpdated() {
  render();
  syncDrawer();
  engine.checkItems();
}

/**
 * 변경을 즉시 화면에 겹쳐 보여 주고, 같은 일정의 변경은 순서대로 하나씩 보낸다.
 * 실패하면 그 변경만 빼고 다시 계산한다(롤백). request를 주면 PATCH 대신 그 요청을 보낸다.
 */
function patchItem(id, patch, message, request) {
  const entry = { seq: ++patchSeq, patch };
  pendingPatches.set(id, [...(pendingPatches.get(id) || []), entry]);
  recomputeItems();
  itemsUpdated();
  const send = request || (() => api(`/api/items/${id}`, 'PATCH', patch));
  const run = (patchQueues.get(id) || Promise.resolve()).then(async () => {
    let result;
    try {
      result = await send();
      upsertItem(result.item);
      if (message) notify(message);
    } catch (error) {
      notify(error.message, 5000);
      result = undefined;
    }
    const left = (pendingPatches.get(id) || []).filter(e => e !== entry);
    if (left.length) pendingPatches.set(id, left); else pendingPatches.delete(id);
    recomputeItems();
    itemsUpdated();
    return result;
  });
  const tail = run.then(() => {}, () => {});
  patchQueues.set(id, tail);
  tail.then(() => { if (patchQueues.get(id) === tail) patchQueues.delete(id); });
  return run;
}

async function saveField(field) {
  const item = findItem(state.itemId);
  const key = field.dataset.property;
  const value = key === 'title' || key === 'project' ? field.value.trim() : field.value;
  if (!item) return;
  if (key === 'alarm') {
    state.customAlarm = value === 'custom';
    if (state.customAlarm && item.alarm_enabled) {
      // 시각은 그대로 두고 입력 칸만 연다.
      syncDrawer();
      $('drawer').querySelector('[data-property=alarm_at]').focus();
      return;
    }
  }
  if ((!value && ['title', 'start_date', 'due_date', 'due_time', 'alarm_at'].includes(key)) || !field.checkValidity()) {
    field.value = field.dataset.saved;
    return;
  }
  if (value === field.dataset.saved) return;
  field.dataset.saved = value;
  await patchItem(item.id, fieldPatch(key, value, item));
}

/** 포커스가 남은 채 닫혀도 글을 잃지 않게 저장한다. */
function flushDrawer() {
  if (!findItem(state.itemId)) return;
  $('drawer').querySelectorAll('textarea[data-property],input[data-property]:not([hidden])').forEach(field => {
    if (field.value !== field.dataset.saved) saveField(field);
  });
}

function commentPreview(entry) {
  const last = entry?.comments?.at(-1);
  if (last) return `<strong>${esc(last.member_name ?? '알 수 없음')}</strong><span>${esc(last.body)}</span>`;
  return entry?.failed ? '댓글을 불러오지 못했습니다.' : '댓글을 불러오는 중…';
}

function updateFeedPreview(id) {
  const item = findItem(id);
  if (state.view !== 'calendar' || !item || !itemCoversDate(item, state.selectedDate)) return;
  const row = $('view').querySelector(`[data-slot="feed"][data-item="${id}"]`);
  if (!row) return;
  const entry = commentCache.get(id);
  const preview = row.querySelector('.feed-preview');
  const reply = row.querySelector('.m-reply'); // 모바일 행은 댓글 줄 전체를 숨긴다
  (reply || preview).hidden = !item.comment_count && !entry?.failed;
  preview.innerHTML = commentPreview(entry);
  row.querySelector('.feed-count span').textContent = item.comment_count || 0;
  const retry = $('view').querySelector(`[data-retry-comments="${id}"]`);
  if (retry) retry.hidden = !entry?.failed;
  const total = $('feedCommentTotal');
  if (total) total.textContent = filtered().reduce((sum, i) =>
    sum + (itemCoversDate(i, state.selectedDate) ? i.comment_count || 0 : 0), 0);
}

function loadComments(id) {
  const cached = commentCache.get(id);
  if (cached?.pending) return cached.pending;
  const entry = {};
  commentCache.set(id, entry);
  // 각 요청은 자신의 캐시 항목이 유효할 때만 화면과 댓글 수를 갱신한다.
  entry.pending = api(`/api/items/${id}/comments`).then(({ comments }) => {
    const item = findItem(id);
    if (!item || commentCache.get(id) !== entry) return;
    entry.comments = comments;
    setCommentCount(id, comments.length);
    if (state.itemId === id && $('drawer').open) {
      state.comments = comments;
      renderComments();
    }
  }).catch(error => {
    if (commentCache.get(id) !== entry) return;
    entry.failed = true;
    if (state.itemId === id && $('drawer').open) notify(error.message, 5000);
  }).finally(() => {
    if (commentCache.get(id) !== entry) return;
    delete entry.pending;
    updateFeedPreview(id);
  });
  return entry.pending;
}

function addComment(comment) {
  const id = comment.item_id;
  if (deletedIds.has(id) || seenComments.has(comment.id)) return;
  seenComments.add(comment.id);
  const item = findItem(id);
  if (item) setCommentCount(id, (item.comment_count || 0) + 1);
  commentCache.delete(id);
  const drawerOpen = id === state.itemId && $('drawer').open;
  const visibleInFeed = state.view === 'calendar' && item && itemCoversDate(item, state.selectedDate);
  if (drawerOpen || visibleInFeed) loadComments(id);
  if (!drawerOpen || state.comments.some(c => c.id === comment.id)) return;
  state.comments = [...state.comments, comment];
  renderComments();
}

/**
 * 댓글 본문: 작성자·시각 → 스티커 이미지 → (4px) → 실제 본문.
 * 스티커만 보낸 댓글의 대체 문구('(스티커) 고양이·눈치')는 숨겨 두고, 이미지를 못 불러오면 .sticker-failed가 다시 보여 준다.
 */
function commentContent(c) {
  const text = c.body ?? '';
  const sticker = isSticker(c.sticker) ? c.sticker : null;
  if (!sticker) return `<p>${esc(text)}</p>`;
  const fallback = stickerFallback(sticker);
  const only = !text.trim() || text.trim() === fallback;
  return `${stickerImg(sticker, 'comment-sticker', 84, `스티커 ${stickerLabel(sticker)}`)}<p class="stk-fallback">${esc(fallback)}</p>${only ? '' : `<p>${esc(text)}</p>`}`;
}
const commentHost = c => (isSticker(c.sticker) ? ` has-stk stk-host${stickerHostState(c.sticker)}` : '');

function renderComments() {
  if (!$('commentList')) return;
  $('commentCount').textContent = state.comments.length || '';
  const sent = state.comments.map(c => `<div class="comment${commentHost(c)}">${avatar(c.member_name ? c : null)}<div><strong>${esc(c.member_name ?? '알 수 없음')}</strong><time>${shortDate(c.created_at.slice(0, 10))} ${esc(c.created_at.slice(11, 16))}</time>${commentContent(c)}</div></div>`).join('');
  const sending = (sendingComments.get(state.itemId) || []).map(e => `<div class="comment ${e.failed ? 'failed' : 'sending'}${commentHost(e)}" style="opacity:${e.failed ? 1 : 0.6}">${avatar(e.author)}<div><strong>${esc(e.author?.name ?? '나')}</strong><time>${e.failed ? '전송 실패' : '전송 중…'}</time>${commentContent(e)}${e.failed ? `<button class="link" type="button" data-resend-comment="${e.key}">다시 보내기</button>` : ''}</div></div>`).join('');
  $('commentList').innerHTML = (sent + sending) || '<p class="small muted">첫 댓글을 남겨 주세요.</p>';
}

/** 댓글을 즉시 '전송 중…'으로 보여 주고, 실패하면 본문과 다시 보내기 버튼을 남긴다. */
async function sendComment(itemId, entry) {
  const list = sendingComments.get(itemId) || [];
  if (!list.includes(entry)) list.push(entry);
  sendingComments.set(itemId, list);
  entry.failed = false;
  renderComments();
  try {
    const memberId = entry.author?.id ?? state.memberId;
    const body = { member_id: memberId, body: entry.body };
    if (entry.sticker) body.sticker = entry.sticker;
    const result = await api(`/api/items/${itemId}/comments`, 'POST', body);
    const rest = (sendingComments.get(itemId) || []).filter(e => e !== entry);
    if (rest.length) sendingComments.set(itemId, rest); else sendingComments.delete(itemId);
    if (entry.sticker) rememberSticker(entry.sticker, memberId);
    addComment(result.comment);
  } catch (error) {
    entry.failed = true;
    notify(error.message, 5000);
  }
  renderComments();
}

let disarmTimer;
async function deleteItem(button) {
  if (!('armed' in button.dataset)) {
    button.dataset.armed = '';
    button.textContent = '한 번 더 누르면 삭제됩니다';
    clearTimeout(disarmTimer);
    disarmTimer = setTimeout(() => { delete button.dataset.armed; button.textContent = '일정 삭제'; }, 3500);
    return;
  }
  clearTimeout(disarmTimer);
  const id = state.itemId;
  if (pendingDeletes.has(id)) return;
  // 바로 숨기고, 서버가 거절하면 되살린다.
  pendingDeletes.add(id);
  recomputeItems();
  $('drawer').close();
  render();
  engine.checkItems();
  try {
    await api(`/api/items/${id}`, 'DELETE');
    removeItem(id);
  } catch (error) {
    if (error.status === 404) removeItem(id);
    else notify(error.message, 5000);
  } finally {
    pendingDeletes.delete(id);
    recomputeItems();
    render();
    engine.checkItems();
  }
}

// ---------- 일정 알람 배너 ----------

function renderBanners(items) {
  banners.innerHTML = items.slice(0, 4).map(i => `<div class="banner ${i.category}">${tag(i.category)}<strong>${esc(i.title)}</strong><small>${esc(i.project)} · 마감 ${itemDates(i)} ${esc(i.due_time)} · ${countdown(i.due_date)}</small>
 <div class="actions"><button class="btn primary" data-ack="${i.id}">${icon('check')}확인</button><button class="btn" data-item-snooze="${i.id}">5분 뒤</button><button class="btn" data-item="${i.id}">일정 열기</button></div></div>`).join('')
    + (items.length > 4 ? `<div class="banner"><small>일정 알람 ${items.length - 4}건이 더 있어요.</small></div>` : '');
}

async function ackAlarm(id) {
  if (confirmedItems.has(id)) {
    patchItem(id, { alarm_fired: true }, undefined, () => api(`/api/alarms/${id}/ack`, 'POST'));
    return;
  }
  // 화면 목록에 아직 없는(서버가 알려 준) 알람
  const result = await attempt(() => api(`/api/alarms/${id}/ack`, 'POST'));
  if (!result) return;
  upsertItem(result.item);
  render();
  engine.checkItems();
}

// ---------- 팀 입장 코드 ----------

let accessPromise = null;
let accessResolve = null;

/** 입장 코드가 확인될 때까지 기다린다. 동시에 401을 받은 요청들은 같은 Promise를 공유한다. */
function requireAccess() {
  if (!accessPromise) {
    accessPromise = new Promise(resolve => { accessResolve = resolve; });
    openAccess();
  }
  return accessPromise;
}

function grantAccess() {
  const resolve = accessResolve;
  accessResolve = null;
  accessPromise = null;
  if ($('access').open) $('access').close();
  resolve?.();
}

/** 이 기기는 아직(또는 더 이상) 인가되지 않았다: 스냅샷을 지우고, 검증 전 화면이면 비운다. */
function handleUnauthorized() {
  setAccessRequired(true);
  if (validatedOnce) return;
  clearTimeout(deferredRender);
  deferredRender = null;
  confirmedItems.clear();
  pendingPatches.clear();
  commentCache.clear();
  chapterCache.clear();
  chapterLoads.clear();
  chapterFailed.clear();
  chapterEpoch += 1;
  clearDayStickers();
  pickerState.day = null;
  resetCommentSticker();
  state.itemId = null;
  Object.assign(state, {
    ready: false, items: [], members: [], devotional: null, calendar: null, settings: null,
    rev: null, dataDay: null, comments: [], reading: null,
  });
  for (const dialog of document.querySelectorAll('dialog[open]')) if (dialog.id !== 'access') dialog.close();
  $('overview').hidden = true;
  $('mobileRitual').hidden = true;
  for (const id of ['memberAvatar', 'member', 'sideViews', 'categories', 'strip', 'tabs', 'mobileMe']) $(id).innerHTML = '';
  $('memberName').textContent = '';
  banners.innerHTML = '';
  $('view').innerHTML = '<p class="loading" role="status">팀 입장 코드를 입력하면 일정을 불러옵니다.</p>';
}

function openAccess() {
  const dialog = $('access');
  dialog.classList.add('access');
  dialog.innerHTML = `<h2 id="accessTitle">팀 입장 코드</h2><p>팀에서 받은 입장 코드를 입력해 주세요. 이 기기에서는 180일 동안 다시 묻지 않아요.</p>
 <form id="accessForm"><input class="input" name="code" type="password" autocomplete="current-password" required maxlength="200" aria-label="팀 입장 코드" placeholder="입장 코드">
 <p class="access-error" role="alert"></p><div class="actions"><button class="btn primary">입장</button></div></form>`;
  show(dialog);
  dialog.querySelector('input[name=code]').focus();
}

// ---------- 알람 엔진 연결 ----------

let dayRetry;
async function reloadDay() {
  clearTimeout(dayRetry);
  try { await refresh(); } catch { /* 아래에서 다시 시도 */ }
  if (state.devotional?.date !== today()) dayRetry = setTimeout(reloadDay, 15000);
}

/** 알림 클릭 → 일정은 드로어, 잠언 알람만 잠언 창. 요약·테스트 알림은 앱만 앞으로 가져온다. */
function openTarget(target = {}) {
  if (target.item) openDrawer(Number(target.item));
  else if (target.alarm === 'verse') openReading();
  else window.focus();
}

const engine = new AlarmEngine({
  getState: () => state,
  isDeleted: id => deletedIds.has(id),
  onTick: () => { if (state.ready) renderClock(); },
  onDayChange: reloadDay,
  onVerse: openReading,
  onItems: renderBanners,
  onOpen: openTarget,
  pushActive: isPushActive,
  fetchDue: async () => (await api('/api/alarms/due', 'GET', undefined, { timeout: 8000 })).alarms,
});

// ---------- 실시간 동기화 ----------

function setOnline(online) {
  $('online').title = online ? '실시간 연결됨' : '재연결 중';
  $('online').dataset.state = online ? 'online' : 'offline';
  $('onlineText').textContent = online ? '실시간 연결됨' : '재연결 중';
  const mirror = $('sheetOnline'); // 모바일 필터 시트의 연결 상태
  if (mirror) {
    mirror.dataset.state = $('online').dataset.state;
    mirror.lastElementChild.textContent = $('onlineText').textContent;
  }
}

let source;
let lastSignal = 0;
let pollTimer;
let polling = false; // 탭당 동시 폴링은 최대 1개
let pollFailures = 0;
let syncStarted = false;
let lastActivity = Date.now();
const IDLE_AFTER = 60000;

function pollDelay() {
  if (pollFailures) return Math.min(60000, 5000 * 2 ** pollFailures); // 실패 시 지수 백오프
  return Date.now() - lastActivity > IDLE_AFTER ? 15000 : 5000; // 유휴 시 완화
}

function schedulePoll(delay = pollDelay()) {
  clearTimeout(pollTimer);
  if (state.syncMode === 'poll') pollTimer = setTimeout(pollTick, delay);
}

/** 이전 요청이 끝난 뒤에만 다음 요청을 예약한다(setInterval 중첩 방지). */
async function pollTick() {
  clearTimeout(pollTimer);
  if (!syncStarted || polling || state.syncMode !== 'poll') return;
  if (document.hidden) return; // 탭으로 돌아오면 visibilitychange에서 바로 다시 시작한다.
  // 다시 그리면 닫히는 select를 방금 열었을 때만 잠시 미룬다(최대 SELECT_HOLD, 그 밖의 입력 중에는 계속 동기화).
  if (selectHolding()) { schedulePoll(1000); return; }
  polling = true;
  let stale = false;
  try {
    stale = !(await refresh({ conditional: true, timeout: 8000 }));
    pollFailures = 0;
    setOnline(true);
  } catch {
    pollFailures++;
    setOnline(false);
  } finally {
    polling = false;
  }
  // 요청 도중 로컬 쓰기가 있어 응답을 버렸다면 곧바로 다시 받는다.
  schedulePoll(stale ? 300 : pollDelay());
}

function startPolling() {
  source?.close();
  source = null;
  setOnline(true);
  schedulePoll();
}

function noteActivity(event) {
  if (event?.target?.closest?.('select')?.matches?.(RERENDERED_SELECT)) selectTouchedAt = Date.now();
  const wasIdle = Date.now() - lastActivity > IDLE_AFTER;
  lastActivity = Date.now();
  if (wasIdle && state.ready) pollTick();
}
for (const name of ['pointerdown', 'keydown']) document.addEventListener(name, noteActivity, { passive: true, capture: true });

let reconnectTimer;

function scheduleReconnect(delay = 3000) {
  clearTimeout(reconnectTimer);
  if (state.syncMode !== 'poll') reconnectTimer = setTimeout(reconnect, delay);
}

/** 끊긴 SSE를 닫고, 인증·데이터를 bootstrap 한 번으로 확인한 뒤 다시 연결한다. */
async function reconnect() {
  clearTimeout(reconnectTimer);
  source?.close();
  source = null;
  if (state.syncMode === 'poll') { startPolling(); return; }
  try {
    // 401이면 api()가 입장 코드를 받은 뒤 한 번 다시 시도한다.
    await refresh({ conditional: true, timeout: 8000 });
  } catch {
    setOnline(false);
    scheduleReconnect();
    return;
  }
  if (state.syncMode === 'poll') { startPolling(); return; }
  connect();
}

function connect() {
  syncStarted = true;
  clearTimeout(reconnectTimer);
  if (state.syncMode === 'poll') {
    startPolling();
    return;
  }
  source?.close();
  const stream = new EventSource('/api/events');
  source = stream;
  lastSignal = Date.now();
  const on = (name, handler) => stream.addEventListener(name, event => {
    lastSignal = Date.now();
    handler(JSON.parse(event.data));
  });
  const itemChanged = ({ item }) => { upsertItem(item); renderSafely(); syncDrawer(); engine.checkItems(); };

  // 연결될 때마다 전체를 다시 읽어 끊긴 동안의 변경을 채운다.
  on('connected', data => { syncClock(data.server_time); setOnline(true); refresh({ conditional: true }).catch(() => {}); });
  on('mode', data => { if (data.sync_mode === 'poll') { state.syncMode = 'poll'; startPolling(); } });
  on('heartbeat', data => syncClock(data.server_time));
  on('item_created', itemChanged);
  on('item_updated', itemChanged);
  on('item_deleted', ({ id }) => { removeItem(id); renderSafely(); engine.checkItems(); });
  on('comment_created', ({ comment }) => addComment(comment));
  on('day_sticker_updated', ({ day_sticker: record, rev }) => {
    if (record?.target_date && applyDayStickerChange(record.target_date, record, rev)) renderSafely();
  });
  on('day_sticker_deleted', ({ date, rev }) => {
    if (typeof date === 'string' && applyDayStickerChange(date, null, rev)) renderSafely();
  });
  on('member_created', ({ member: added }) => {
    if (!member(added.id)) state.members.push(added);
    renderSafely();
    syncDrawer();
  });
  on('settings_updated', ({ settings }) => { applySettings(settings); attempt(refreshDevotional); });
  on('devotional_checked_in', async () => {
    await attempt(refreshDevotional);
    renderReadingPeople();
  });
  stream.onerror = () => {
    if (source !== stream || state.syncMode === 'poll') return; // 이미 교체됐거나 폴링으로 바뀐 연결
    setOnline(false);
    // 401 등으로 닫히면 브라우저가 다시 잇지 않으므로 bootstrap으로 인증을 확인한 뒤 다시 연결한다.
    if (stream.readyState === EventSource.CLOSED) scheduleReconnect();
  };
}

document.addEventListener('visibilitychange', () => {
  if (!document.hidden && state.ready && state.syncMode === 'poll') pollTick();
});

// 절전에서 깨어나는 등 조용히 끊긴 연결은 20초 heartbeat가 멈춘 것으로 찾아낸다.
setInterval(() => {
  if (state.syncMode === 'poll') return;
  if (source?.readyState === EventSource.OPEN && Date.now() - lastSignal > 50000) { setOnline(false); reconnect(); }
}, 10000);

function applySettings(settings) {
  engine.settingsChanged(state.settings, settings);
  state.settings = settings;
  renderAlarmPill();
}

// ---------- 이벤트 ----------

function go(view) {
  state.view = view;
  if ($('mobileNav').open) $('mobileNav').close();
  render();
}

function resetFilters() {
  Object.assign(state, { query: '', category: '', project: '', assignee: '' });
  $('search').value = '';
}

function showSearch(open = true) {
  $('searchField').hidden = !open;
  const button = document.querySelector('[data-action="search"]');
  button.setAttribute('aria-expanded', String(open));
  (open ? $('search') : button).focus();
}

function newItem() {
  openEntry('todo', state.view === 'calendar' ? state.selectedDate : today());
}

const actions = {
  menu: () => show($('mobileNav')),
  settings: openSettings,
  preview: () => openReading(),
  new: newItem,
  search: () => showSearch($('searchField').hidden),
  checkin: () => checkin(state.devotional.date),
  amen: async () => {
    const { date } = state.reading;
    if (await checkin(date, $('readingNote').value)) $('alarm').close();
  },
  'chapter-retry': button => {
    const chapter = Number(button.dataset.chapterNum);
    if (!chapter) return;
    chapterFailed.delete(chapter);
    refreshChapterReaders(chapter);
    ensureChapter(chapter);
  },
  'sound-on': async button => { if (await chime(2)) button.remove(); },
  'sound-test': async () => { if (!(await chime())) notify('브라우저가 소리를 막고 있어요. 사이트의 소리 설정을 확인해 주세요.', 5000); },
  'verse-test': () => { $('settings').close(); engine.ringVerse('test'); },
  permission: async () => { await requestNotifications(); openSettings(); },
  today: () => { goToday(); renderView(); $('view').querySelector('[data-action=today]')?.focus(); },
  reset: button => {
    resetFilters();
    render();
    // 모바일 '필터 해제 ×'는 사라지므로, 스크롤을 움직이지 않고 같은 자리의 날짜 제목으로 포커스를 넘긴다.
    if (isMobile() && button?.closest('#view')) $('feedDate')?.focus({ preventScroll: true });
  },
  delete: deleteItem,
  fold: () => {
    state.calWeek = !state.calWeek;
    renderView();
    $('view').querySelector('[data-action=fold]')?.focus({ preventScroll: true });
  },
  'm-amen': async button => {
    if (!state.devotional || button.disabled) return;
    button.disabled = true;
    await checkin(state.devotional.date);
    if (button.isConnected) button.disabled = false;
    renderMobileChrome();
  },
  'm-filters': () => openSheet('filters'),
  'm-profile': () => openSheet('profile'),
  'm-add-member': () => { $('mobileSheet').close(); openMemberForm(); },
  'm-settings': () => { $('mobileSheet').close(); openSettings(); },
  // enablePush는 첫 줄에서 권한을 묻는다. 그 앞에 await를 두면 iOS가 제스처를 잃어 권한 창이 뜨지 않는다.
  'push-on': button => pushTask(button, enablePush(api, state.memberId), '휴대폰 알림을 켰어요. 테스트로 확인해 보세요.'),
  'push-off': button => pushTask(button, disablePush(api), '이 기기의 휴대폰 알림을 껐어요.'),
  'push-test': button => pushTask(button, testPush(api), '테스트 알림을 보냈어요. 잠시 뒤 휴대폰을 확인해 주세요.'),
  'day-sticker': () => openDayStickerPicker(state.selectedDate),
  'day-sticker-remove': () => {
    if (!pickerState.day) return;
    const { date } = pickerState.day;
    setDaySticker(date, null);
    closeDayStickerPicker();
  },
  'comment-sticker': () => toggleCommentPicker(),
  'comment-sticker-clear': () => {
    pickerState.comment = { ...pickerState.comment, selected: null };
    renderCommentSticker();
    $('drawer').querySelector('[data-action="comment-sticker"]')?.focus({ preventScroll: true });
  },
  'install-dismiss': () => {
    store.set(INSTALL_HINT_KEY, '1');
    $('installHint').hidden = true;
  },
};

document.addEventListener('click', event => {
  const button = event.target.closest('button');
  if (!button) {
    if (event.target instanceof HTMLDialogElement && event.target.id !== 'access') {
      const r = event.target.getBoundingClientRect();
      if (event.clientX < r.left || event.clientX > r.right || event.clientY < r.top || event.clientY > r.bottom) event.target.close();
    }
    return;
  }
  const d = button.dataset;
  if ('close' in d) { button.closest('dialog').close(); return; }
  if (!state.ready && d.action !== 'menu') return;
  if (d.pickSticker) {
    if (!isSticker(d.pickSticker)) return;
    if (d.picker === 'comment') pickCommentSticker(d.pickSticker); else pickDaySticker(d.pickSticker);
  } else if (d.stickerTab) selectStickerTab(d.picker, d.stickerTab);
  else if (d.view) {
    go(d.view);
    if (!isMobile()) $('tabs').querySelector(`[data-view=${d.view}]`)?.focus({ preventScroll: true });
    else if (button.closest('#mobileTabbar')) window.scrollTo(0, 0);
  } else if ('assignee' in d) {
    // 모바일 팀원 스위처: 1탭으로 담당자 필터 전환(다시 누르면 전체)
    state.assignee = state.assignee === d.assignee ? '' : d.assignee;
    renderView();
    $('view').querySelector(`[data-assignee="${CSS.escape(state.assignee)}"]`)?.focus({ preventScroll: true });
  } else if (d.switchMember) {
    state.memberId = Number(d.switchMember);
    store.set('selahplan_member_id', d.switchMember);
    $('mobileSheet').close();
    render();
    resyncPush();
    notify(`${me()?.name ?? ''}님으로 전환했어요.`);
  } else if (d.week) {
    selectDate(addDays(state.selectedDate, 7 * Number(d.week)));
    renderView();
    $('view').querySelector(`[data-week="${d.week}"]`)?.focus({ preventScroll: true });
  }
  else if (d.category) { state.category = state.category === d.category ? '' : d.category; go(state.view === 'readings' ? 'calendar' : state.view); }
  else if (d.selectDate) {
    selectDate(d.selectDate);
    renderView();
    if (d.slot === 'more' && window.matchMedia('(width < 960px)').matches) $('view').querySelector('.day-feed').focus();
    else $('view').querySelector('[data-select-date][aria-pressed="true"]')?.focus({ preventScroll: true });
  } else if (d.item) {
    const id = Number(d.item);
    const item = findItem(id);
    if (!item) return;
    drawerOrigin = { id, slot: d.slot, date: d.calendarDate };
    if (d.slot === 'calendar') { selectDate(d.calendarDate); renderView(); }
    openDrawer(id);
  } else if (d.retryComments) loadComments(Number(d.retryComments));
  else if (d.moreLane) { state.laneLimit[d.moreLane] = (state.laneLimit[d.moreLane] || PAGE) + PAGE; renderView(); }
  else if (d.moreList) { state.listLimit = (state.listLimit || PAGE) + PAGE; renderView(); }
  else if (d.resendComment) {
    const entry = (sendingComments.get(state.itemId) || []).find(e => String(e.key) === d.resendComment);
    if (entry) sendComment(state.itemId, entry);
  }
  else if (d.day) openReading({ day: Number(d.day) });
  else if (d.newStatus || d.newDate) openEntry(d.newStatus, d.newDate);
  else if (d.layout) { state.layout = d.layout; store.set('selahplan_layout', d.layout); renderView(); }
  else if (d.month) {
    const date = new Date(Date.UTC(state.year, state.month + Number(d.month), 1));
    selectDate(date.toISOString().slice(0, 10));
    renderView();
    $('view').querySelector(`[data-month="${d.month}"]`)?.focus({ preventScroll: true });
  } else if (d.toggle) {
    const item = findItem(Number(d.toggle));
    patchItem(item.id, { status: isOpen(item) ? 'done' : 'todo' });
  } else if (d.ack) ackAlarm(Number(d.ack));
  else if (d.itemSnooze) engine.snoozeItem(Number(d.itemSnooze), 5);
  else if (d.snooze) {
    engine.snoozeVerse(Number(d.snooze));
    $('alarm').close();
    notify(`${d.snooze}분 뒤에 아침 잠언을 다시 알려드릴게요.`);
  } else if (d.uncheck) {
    const item = findItem(state.itemId);
    patchItem(item.id, { checklist: item.checklist.filter((_, n) => n !== Number(d.uncheck)) });
  } else if (d.action) actions[d.action]?.(button);
});

document.addEventListener('change', event => {
  const field = event.target;
  if (field.matches?.(RERENDERED_SELECT)) selectTouchedAt = 0; // 고른 뒤에는 동기화를 바로 다시 허용한다.
  const d = field.dataset;
  if (field.id === 'member') {
    if (field.value === 'add') { field.value = state.memberId; openMemberForm(); return; }
    state.memberId = Number(field.value);
    store.set('selahplan_member_id', field.value);
    render();
    resyncPush();
  } else if (field.id === 'beforeStart') { engine.beforeStart = field.checked; renderClock(); }
  else if (d.filter) { state[d.filter] = field.value; renderView(); $('view').querySelector(`[data-filter=${d.filter}]`)?.focus(); }
  else if (d.property) saveField(field);
  else if (field.form?.id === 'entryForm' && ['start_date', 'due_date'].includes(field.name)) syncEntryRange(field);
  else if (d.check) {
    const item = findItem(state.itemId);
    patchItem(item.id, { checklist: item.checklist.map((c, n) => (n === Number(d.check) ? { ...c, done: field.checked } : c)) });
  }
});

const forms = {
  // 401 재귀를 피하려고 api()를 거치지 않는다. 화면이 준비되지 않았어도(state.ready === false) 제출된다.
  async accessForm(form, data) {
    const error = form.querySelector('.access-error');
    error.textContent = '';
    let response;
    try {
      response = await fetch('/api/access', {
        method: 'POST', cache: 'no-store', credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ code: data.code || '' }),
      });
    } catch {
      error.textContent = '서버에 연결할 수 없습니다. 잠시 뒤 다시 시도해 주세요.';
      return;
    }
    const result = await response.json().catch(() => ({}));
    if (!response.ok) {
      error.textContent = result.error || '입장 코드를 확인하지 못했습니다.';
      form.elements.code.select();
      return;
    }
    grantAccess();
  },
  async commentForm(form, data) {
    // 텍스트만 / 스티커만 / 텍스트+스티커 모두 보낼 수 있다.
    const sticker = pickerState.comment.selected;
    const text = (data.body || '').trim() ? data.body : '';
    if ((!text && !sticker) || !state.itemId) return;
    form.reset();
    resetCommentSticker();
    renderCommentSticker();
    // 모바일에서 스티커만 보낸 뒤에는 입력창에 포커스를 주지 않는다(키보드가 저절로 올라오지 않게).
    if (text || !isMobile()) form.elements.body.focus();
    else form.querySelector('[data-action="comment-sticker"]')?.focus({ preventScroll: true });
    sendComment(state.itemId, { key: ++patchSeq, body: text, sticker, author: me(), failed: false });
  },
  async checklistForm(form, data) {
    const item = findItem(state.itemId);
    if (!data.text.trim() || !item) return;
    patchItem(item.id, { checklist: [...item.checklist, { text: data.text, done: false }] });
    form.reset();
    form.elements.text.focus();
  },
  async entryForm(form, { alarm, ...data }) {
    const body = { ...data, ...alarmPatch(alarm, data), assignee_id: data.assignee_id ? Number(data.assignee_id) : null, created_by: state.memberId };
    if (!body.start_date || body.start_date === body.due_date) delete body.start_date; // 하루 일정
    const result = await attempt(() => api('/api/items', 'POST', body));
    if (!result) return;
    $('entry').close();
    upsertItem(result.item);
    selectDate(result.item.due_date);
    // 방금 만든 일정이 필터에 가려지지 않게 한다.
    if (!filtered().some(i => i.id === result.item.id)) resetFilters();
    go(state.view === 'readings' ? 'calendar' : state.view);
    engine.checkItems();
    notify('팀 일정이 추가됐어요.');
  },
  async memberForm(form, data) {
    const result = await attempt(() => api('/api/members', 'POST', data));
    if (!result) return;
    if (!member(result.member.id)) state.members.push(result.member);
    state.memberId = result.member.id;
    store.set('selahplan_member_id', String(result.member.id));
    $('entry').close();
    render();
    resyncPush();
    notify(`${result.member.name}님이 팀에 합류했어요.`);
  },
  async settingsForm(form, data) {
    const result = await attempt(() => api('/api/devotional/settings', 'PATCH', {
      alarm_time: data.alarm_time.slice(0, 5), start_date: data.start_date,
      ...Object.fromEntries(['alarm_enabled', 'sound_enabled', 'auto_loop'].map(name => [name, form.elements[name].checked])),
    }));
    if (!result) return;
    applySettings(result.settings);
    await attempt(refreshDevotional);
    $('settings').close();
    notify('알람 설정을 저장했어요.');
  },
};

document.addEventListener('submit', async event => {
  const form = event.target;
  if (!Object.hasOwn(forms, form.id)) return;
  event.preventDefault();
  if (form.dataset.busy) return; // 두 번 눌러 중복 저장되는 것을 막는다.
  form.dataset.busy = '1';
  // 서버 응답으로 확정하는 폼은 제출 버튼에 바로 '저장 중…'을 보여 준다.
  const submit = ['entryForm', 'memberForm', 'settingsForm', 'accessForm'].includes(form.id) && form.querySelector('.actions .btn.primary');
  const label = submit && submit.innerHTML;
  if (submit) { submit.disabled = true; submit.textContent = '저장 중…'; }
  try { await forms[form.id](form, Object.fromEntries(new FormData(form))); } finally {
    delete form.dataset.busy;
    if (submit && submit.isConnected) { submit.disabled = false; submit.innerHTML = label; }
  }
});

$('search').addEventListener('input', event => {
  state.query = event.target.value;
  if (!state.ready) return;
  if (state.view === 'readings') go('calendar'); else renderView();
});

document.addEventListener('input', event => {
  if (event.target.id === 'volume') setVolume(Number(event.target.value));
  if (event.target.classList.contains('title-input')) growTitle();
});

// 스티커 피커 탭: 좌우 방향키(Home/End)로 옮기며 바로 연다.
document.addEventListener('keydown', event => {
  const tab = event.target.closest?.('[role=tab][data-sticker-tab]');
  if (!tab || event.isComposing || !['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return;
  const tabs = [...tab.parentElement.querySelectorAll('[role=tab][data-sticker-tab]')];
  const index = tabs.indexOf(tab);
  const next = { ArrowLeft: index - 1, ArrowRight: index + 1, Home: 0, End: tabs.length - 1 }[event.key];
  event.preventDefault();
  selectStickerTab(tab.dataset.picker, tabs[(next + tabs.length) % tabs.length].dataset.stickerTab);
});

document.addEventListener('keydown', event => {
  if (event.target.classList?.contains('title-input') && event.key === 'Enter' && !event.isComposing) {
    event.preventDefault();
    event.target.blur();
    return;
  }
  if (event.key === 'Escape' && event.target.id === 'search') { event.preventDefault(); showSearch(false); return; }
  if (!state.ready || event.isComposing || event.ctrlKey || event.metaKey || event.altKey || document.querySelector('dialog[open]') || event.target.closest?.('input,textarea,select,[contenteditable]')) return;
  // 한글 입력 상태에서도 동작하도록 물리 키를 본다.
  const run = { Slash: () => showSearch(), KeyN: newItem, KeyB: () => openReading() }[event.code];
  if (run) { event.preventDefault(); run(); }
});

for (const name of ['pointerdown', 'keydown']) document.addEventListener(name, unlockAudio, { once: true, capture: true });
window.addEventListener('focus', () => { if (!$('alarm').open) stopFlash(); });

// ---------- 시작 ----------

const onViewport = () => {
  // 날짜 스티커 피커는 모바일에선 바텀시트, 데스크톱에선 대화상자다: 경계를 넘으면 열린 쪽을 닫는다.
  if (isMobile() && $('stickerDialog').open) $('stickerDialog').close();
  if (!isMobile() && $('mobileSheet').open) $('mobileSheet').close();
  if (state.ready) renderSafely();
};
if (mobileQuery.addEventListener) mobileQuery.addEventListener('change', onViewport); else mobileQuery.addListener?.(onViewport);

$('icons').innerHTML = Object.entries(iconPaths).map(([name, path]) => `<symbol id="i-${name}" viewBox="0 0 24 24">${path}</symbol>`).join('');
document.querySelectorAll('[data-i]').forEach(element => { element.outerHTML = icon(element.dataset.i); });

let pendingNotificationTarget = null;

if ('serviceWorker' in navigator) {
  navigator.serviceWorker.register('/sw.js').catch(() => {});
  navigator.serviceWorker.addEventListener('message', event => {
    if (event.data?.type !== 'notification-click') return;
    // 부팅 검증 전에 도착한 알림 클릭은 버리지 않고 start()가 끝난 뒤 연다.
    if (state.ready) openTarget(event.data.target);
    else pendingNotificationTarget = event.data.target || {};
  });
}

(async function start() {
  // 1) 스냅샷은 서버 인증 확인 전에는 화면에 그리지 않는다(보호 모드 전환 시 선노출 방지).
  let snapshot = null;
  if (accessProtected()) clearSnapshot(); else snapshot = await loadSnapshot();
  // 2) 서버에 인증·최신 여부를 먼저 검증한다. 스냅샷과 같으면 changed:false(58B) 직후 스냅샷으로 즉시 렌더한다.
  let validated = false;
  while (!validated) {
    try {
      const candidate = accessProtected() ? null : snapshot;
      validated = await refresh({ conditional: Boolean(candidate), snapshot: candidate });
    } catch (error) {
      if (!state.ready) $('view').innerHTML = `<p class="loading" role="status">${esc(error.message)} 3초 뒤 다시 시도합니다.</p>`;
      setOnline(false);
      await new Promise(done => setTimeout(done, 3000));
    }
  }
  // 3) 검증이 끝난 뒤에만 실시간 연결과 알람을 시작한다(오래된 스냅샷으로 알람이 울리지 않게).
  connect();
  engine.start();
  const params = new URLSearchParams(location.search);
  if (params.has('item') || params.has('alarm')) {
    openTarget({ item: params.get('item'), alarm: params.get('alarm') });
    history.replaceState(null, '', '/');
  }
  if (pendingNotificationTarget) {
    const target = pendingNotificationTarget;
    pendingNotificationTarget = null;
    openTarget(target);
  }
  // 4) 휴대폰 알림: 공개키를 미리 받아 두고(클릭 뒤 바로 권한 요청), 이 기기 구독을 현재 팀원과 맞춘다.
  loadPushConfig(api).catch(() => {}).finally(() => resyncPush());
  showInstallHint();
}());
