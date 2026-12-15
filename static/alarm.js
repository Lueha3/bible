// 알람 엔진: KST 시계, 매일 잠언 알람, 일정 알람, 스누즈, 차임벨, 브라우저 알림.
// 화면은 그리지 않고 생성자에 받은 콜백으로만 app.js에 알린다.

const KST_OFFSET = 9 * 3600 * 1000;
const DAY = 86400000;
const ON_TIME_WINDOW_MIN = 2; // 백그라운드 탭의 타이머 지연까지 정시로 본다.
// 서버 알람 목록 폴링 간격. 화면의 일정으로는 매초 직접 계산하므로 서버 조회는 보조 수단이다.
const DUE_VISIBLE = 60000;
const DUE_HIDDEN = 120000;
const DUE_MAX = 300000; // 실패 시 지수 백오프 상한
const DUE_RESUME_GAP = 15000; // 탭으로 돌아왔을 때 이보다 오래됐으면 바로 다시 조회

const pad = n => String(n).padStart(2, '0');

// ---------- 저장소 (사생활 보호 모드에서도 앱이 멈추지 않게) ----------

export const store = {
  get(key) { try { return localStorage.getItem(key); } catch { return null; } },
  set(key, value) { try { localStorage.setItem(key, value); } catch { /* 저장 불가 */ } },
  remove(key) { try { localStorage.removeItem(key); } catch { /* 저장 불가 */ } },
};

// ---------- 시계 ----------

let clockOffset = 0;

/** 팀원 PC 시계가 틀려도 같은 순간에 울리도록 서버 시각에 맞춘다. */
export function syncClock(serverTime) {
  if (Number.isFinite(serverTime)) clockOffset = serverTime - Date.now();
}

export const now = () => Date.now() + clockOffset;

export function kst(ms = now()) {
  const d = new Date(ms + KST_OFFSET);
  return {
    date: `${d.getUTCFullYear()}-${pad(d.getUTCMonth() + 1)}-${pad(d.getUTCDate())}`,
    time: `${pad(d.getUTCHours())}:${pad(d.getUTCMinutes())}`,
    seconds: pad(d.getUTCSeconds()),
  };
}

export const kstToMs = (date, time) => Date.parse(`${date}T${time}:00+09:00`);

/** 다음 자동 알람 시각(ms). 꺼졌거나 31일을 완주했으면 null. */
export function nextAlarm(settings, beforeStart = false, ms = now()) {
  if (!settings?.alarm_enabled) return null;
  const today = kst(ms).date;
  let next = kstToMs(today, settings.alarm_time);
  if (next <= ms) next += DAY;
  if (!beforeStart) next = Math.max(next, kstToMs(settings.start_date, settings.alarm_time));
  const lastDay = kstToMs(settings.start_date, settings.alarm_time) + 30 * DAY;
  return !settings.auto_loop && next > lastDay ? null : next;
}

export function formatLeft(ms) {
  const s = Math.max(0, Math.ceil(ms / 1000));
  const days = Math.floor(s / 86400);
  const clock = `${pad(Math.floor(s / 3600) % 24)}:${pad(Math.floor(s / 60) % 60)}:${pad(s % 60)}`;
  return days ? `${days}일 ${clock}` : clock;
}

// ---------- 차임벨 (Web Audio) ----------

let audio;

function audioContext() {
  const Context = window.AudioContext || window.webkitAudioContext;
  if (!audio && Context) audio = new Context();
  return audio;
}

export const getVolume = () => {
  const raw = store.get('selahplan_volume');
  const value = Number(raw);
  return raw !== null && value >= 0 && value <= 1 ? value : 0.6;
};
export const setVolume = value => store.set('selahplan_volume', String(value));

/** 첫 클릭/키 입력 때 호출해 자동재생 제한을 푼다. */
export function unlockAudio() {
  const ctx = audioContext();
  if (ctx && ctx.state !== 'running') ctx.resume().catch(() => {});
}

/** C5–E5–G5–C6 사인파 차임. 브라우저가 소리를 막았으면 false. */
export async function chime(repeat = 1) {
  const ctx = audioContext();
  if (!ctx) return false;
  if (ctx.state !== 'running') {
    // 차단된 resume()은 끝나지 않을 수 있어 짧게만 기다린다.
    await Promise.race([ctx.resume().catch(() => {}), new Promise(done => setTimeout(done, 250))]);
    if (ctx.state !== 'running') return false;
  }
  const master = ctx.createGain();
  master.gain.value = getVolume() * 0.5;
  master.connect(ctx.destination);
  for (let round = 0; round < repeat; round++) {
    [523.25, 659.25, 783.99, 1046.5].forEach((frequency, i) => {
      const start = ctx.currentTime + 0.03 + round * 1.9 + i * 0.19;
      const tone = ctx.createOscillator();
      const gain = ctx.createGain();
      tone.type = 'sine';
      tone.frequency.value = frequency;
      gain.gain.setValueAtTime(0, start);
      gain.gain.linearRampToValueAtTime(0.5, start + 0.015);
      gain.gain.exponentialRampToValueAtTime(0.001, start + 0.8);
      tone.connect(gain).connect(master);
      tone.start(start);
      tone.stop(start + 0.85);
    });
  }
  return true;
}

// ---------- 브라우저 알림 ----------

export function notificationState() {
  if (!('Notification' in window) || !window.isSecureContext) return 'unsupported';
  return Notification.permission;
}

export async function requestNotifications() {
  if (notificationState() === 'default') await Notification.requestPermission();
  return notificationState();
}

async function notifyOS(title, body, target, onClick) {
  if (notificationState() !== 'granted') return;
  const options = { body, tag: target.item ? `item-${target.item}` : 'verse', icon: '/icon-192.png', data: target };
  try {
    const registration = await navigator.serviceWorker?.getRegistration();
    if (registration?.active) {
      await registration.showNotification(title, options);
      return;
    }
    const notification = new Notification(title, options);
    notification.onclick = () => { window.focus(); notification.close(); onClick(target); };
  } catch (error) {
    console.warn('브라우저 알림을 표시하지 못했습니다.', error);
  }
}

// ---------- 탭 제목 깜빡임 ----------

let flashTimer;
let originalTitle;

export function flashTitle(message) {
  stopFlash();
  originalTitle = document.title;
  let on = false;
  flashTimer = setInterval(() => { on = !on; document.title = on ? message : originalTitle; }, 1000);
}

export function stopFlash() {
  if (!flashTimer) return;
  clearInterval(flashTimer);
  flashTimer = null;
  document.title = originalTitle;
}

// ---------- 엔진 ----------

const SNOOZE_KEY = 'selahplan_snooze_until';
const RUNG_KEY = 'selahplan_items_rung';
const shownKey = date => `selahplan_verse_shown_${date}`;

export class AlarmEngine {
  /**
   * getState(): { settings, devotional, items, memberId }
   * onTick(), onDayChange(), onVerse({ mode, blocked }), onItems(items), onOpen(target)
   * fetchDue(): Promise<item[]>
   * pushActive(): boolean — 휴대폰 알림(Web Push)이 켜져 있으면 같은 알람을 서버 푸시가 OS 알림으로 보내므로
   *   이 탭은 로컬 OS 알림을 만들지 않는다(인앱 팝업·소리·배너는 그대로).
   */
  constructor(handlers) {
    this.h = handlers;
    this.serverDue = [];
    this.itemSnooze = new Map(); // item id → 다시 알릴 시각
    this.bannerKey = '';
    this.day = kst().date;
    this.candidateSource = null;
    this.candidateIds = new Set();
    this.candidateList = [];
    this.started = false; // 서버로 검증되기 전(스냅샷 화면)에는 일정 알람을 울리지 않는다.
    this.dueTimer = null;
    this.duePolling = false;
    this.dueFailures = 0;
    this.lastDue = 0;
  }

  /** 서버 푸시가 같은 알람을 보내는 중이면 로컬 OS 알림은 생략한다. */
  notify(title, body, target) {
    if (this.h.pushActive?.()) return;
    notifyOS(title, body, target, this.h.onOpen);
  }

  start() {
    this.started = true;
    this.tick();
    setInterval(() => this.tick(), 1000);
    this.pollDue();
    document.addEventListener('visibilitychange', () => {
      if (document.hidden) return;
      this.tick();
      if (Date.now() - this.lastDue > DUE_RESUME_GAP) this.pollDue(); // duePolling이 중복 요청을 막는다.
    });
    // 다른 탭이 먼저 울렸다면 이 탭은 소리 없이 같은 말씀을 띄운다.
    window.addEventListener('storage', event => {
      if (event.key === shownKey(kst().date) && event.newValue) this.h.onVerse({ mode: 'alarm', blocked: false });
    });
  }

  get beforeStart() { return store.get('selahplan_before_start') === '1'; }
  set beforeStart(on) { on ? store.set('selahplan_before_start', '1') : store.remove('selahplan_before_start'); }

  tick() {
    const { date, time } = kst();
    if (date !== this.day) {
      this.day = date;
      this.h.onDayChange();
    }
    this.h.onTick();
    this.checkSnooze();
    this.checkVerse(date, time);
    this.checkItems();
  }

  checkVerse(date, time) {
    const { settings, devotional, memberId } = this.h.getState();
    if (!settings?.alarm_enabled || devotional?.date !== date || time < settings.alarm_time) return;
    if (devotional.status === 'completed') return;
    if (devotional.status === 'upcoming' && !this.beforeStart) return;
    if (store.get(shownKey(date))) return;
    const late = (kstToMs(date, time) - kstToMs(date, settings.alarm_time)) / 60000;
    const onTime = late < ON_TIME_WINDOW_MIN;
    store.set(shownKey(date), String(Date.now()));
    this.dropOldMarkers(date);
    // 다른 기기에서 이미 확인했다면 뒤늦은 보정 팝업은 띄우지 않는다.
    if (!onTime && devotional.checkins.some(c => c.member_id === memberId)) return;
    this.ringVerse(onTime ? 'alarm' : 'missed');
  }

  dropOldMarkers(today) {
    try {
      Object.keys(localStorage)
        .filter(key => key.startsWith(shownKey('')) && key !== shownKey(today))
        .forEach(key => localStorage.removeItem(key));
    } catch { /* 저장소 사용 불가 */ }
  }

  /** 알람 시각을 오늘의 남은 시각으로 바꾸면 오늘 다시 울릴 수 있게 한다. */
  settingsChanged(before, after) {
    if (!before || before.alarm_time === after.alarm_time) return;
    const { date, time } = kst();
    if (after.alarm_time > time) store.remove(shownKey(date));
  }

  async ringVerse(mode) {
    const { settings, devotional } = this.h.getState();
    this.h.onVerse({ mode, blocked: false });
    flashTitle(`${settings.alarm_time} 오늘의 잠언`);
    const { reading } = devotional;
    this.notify(`${settings.alarm_time} 오늘의 잠언 · ${reading.reference}`, reading.verse, { alarm: 'verse' });
    if (settings.sound_enabled && !(await chime(2))) this.h.onVerse({ mode, blocked: true });
  }

  snoozeVerse(minutes) { store.set(SNOOZE_KEY, String(now() + minutes * 60000)); }
  clearSnooze() { store.remove(SNOOZE_KEY); }

  checkSnooze() {
    const until = Number(store.get(SNOOZE_KEY));
    if (!until || until > now()) return;
    this.clearSnooze();
    const { devotional } = this.h.getState();
    if (devotional && kst(until).date === kst().date) this.ringVerse('snooze');
  }

  dueDelay() {
    const base = document.hidden ? DUE_HIDDEN : DUE_VISIBLE;
    return this.dueFailures ? Math.min(DUE_MAX, base * 2 ** this.dueFailures) : base;
  }

  /** 이전 요청이 끝난 뒤에만 다음 조회를 예약한다(setTimeout 체인, 동시 요청 최대 1개). */
  async pollDue() {
    if (this.duePolling) return;
    this.duePolling = true;
    clearTimeout(this.dueTimer);
    try {
      this.serverDue = await this.h.fetchDue();
      this.dueFailures = 0;
    } catch {
      this.serverDue = [];
      this.dueFailures++;
    } finally {
      this.lastDue = Date.now();
      this.duePolling = false;
      clearTimeout(this.dueTimer);
      this.dueTimer = setTimeout(() => this.pollDue(), this.dueDelay());
    }
    this.checkItems();
  }

  /** 일정 목록이 바뀌었음을 알린다. 다음 검사 때 알람 후보를 다시 만든다. */
  itemsChanged() { this.candidateSource = null; }

  /** 켜져 있고 아직 울리지 않은 미완료 일정만 캐시한다. items 배열이 바뀔 때만 다시 만든다. */
  candidates() {
    const { items } = this.h.getState();
    if (this.candidateSource !== items) {
      this.candidateSource = items;
      this.candidateIds = new Set(items.map(item => item.id));
      this.candidateList = items.filter(i => i.alarm_enabled && !i.alarm_fired && i.status !== 'done');
    }
    return this.candidateList;
  }

  /** 서버가 알려 준 알람과 화면의 일정으로 직접 계산한 알람을 합친다. */
  dueItems() {
    const list = this.candidates();
    const current = kst();
    const stamp = `${current.date}T${current.time}`;
    const isDue = i => i.alarm_enabled && !i.alarm_fired && i.status !== 'done' && i.effective_alarm_at <= stamp;
    const extra = this.serverDue.filter(item => !this.candidateIds.has(item.id) && !this.h.isDeleted(item.id));
    return [...list, ...extra]
      .filter(item => isDue(item) && !(this.itemSnooze.get(item.id) > now()))
      .sort((a, b) => a.effective_alarm_at.localeCompare(b.effective_alarm_at));
  }

  async checkItems() {
    if (!this.started) return;
    const due = this.dueItems();
    const key = JSON.stringify(due.map(i => [i.id, i.updated_at]));
    if (key === this.bannerKey) return;
    this.bannerKey = key;
    this.h.onItems(due);

    // 새로고침하거나 탭을 여러 개 열어도 같은 알람 소리는 한 번만 낸다.
    let rung = [];
    try { rung = JSON.parse(store.get(RUNG_KEY)) || []; } catch { /* 손상된 값은 버린다 */ }
    const mark = i => `${i.id}@${i.effective_alarm_at}@${this.itemSnooze.get(i.id) || ''}`;
    const fresh = due.filter(i => !rung.includes(mark(i)));
    if (!fresh.length) return;
    store.set(RUNG_KEY, JSON.stringify([...rung, ...fresh.map(mark)].slice(-200)));
    if (document.hidden) flashTitle(`일정 알람 ${fresh.length}건`);
    for (const item of fresh) {
      this.notify(`일정 알람 · ${item.title}`, `${item.project} · 마감 ${item.due_date.slice(5).replace('-', '.')} ${item.due_time}`,
        { item: item.id });
    }
    if (this.h.getState().settings?.sound_enabled) await chime();
  }

  snoozeItem(id, minutes) {
    this.itemSnooze.set(id, now() + minutes * 60000);
    this.checkItems();
  }
}
