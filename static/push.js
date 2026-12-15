// 휴대폰 알림(Web Push) 구독 관리. 서버 호출은 app.js의 api()를 받아서 쓴다.
// iPhone은 iOS 16.4+에서 '홈 화면에 추가'한 앱으로 열었을 때만 Web Push를 받을 수 있다.

import { store } from './alarm.js';

const ON_KEY = 'jfp_push_on';             // 이 기기에서 사용자가 켰는지
const MEMBER_CACHE = 'jenfloxplan-snapshot-push'; // sw.js가 pushsubscriptionchange 때 읽는다
const MEMBER_URL = '/__push__/member';
const READY_TIMEOUT = 8000;

let config = null;
let configPromise = null;
let active = false;
let syncing = null;

const ua = () => navigator.userAgent || '';
const isIOS = () => /iPad|iPhone|iPod/.test(ua()) || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);
const isInApp = () => /KAKAOTALK|NAVER\(inapp|Instagram|FBAN|FBAV|FB_IAB|Line\/|DaumApps|everytimeApp|; wv\)/i.test(ua());

export const isStandalone = () => Boolean(window.matchMedia?.('(display-mode: standalone)').matches || navigator.standalone === true);

/** 'ok' | 'ios-install'(Safari 탭: 홈 화면에 추가 필요) | 'inapp'(카카오톡 등) | 'unsupported' */
export function pushSupport() {
  if (isInApp()) return 'inapp';
  const capable = window.isSecureContext && 'serviceWorker' in navigator && 'PushManager' in window && 'Notification' in window;
  if (isIOS() && !isStandalone()) return 'ios-install';
  return capable ? 'ok' : 'unsupported';
}

export const getPushConfig = () => config;
export const isPushActive = () => active;
export const pushPermission = () => ('Notification' in window ? Notification.permission : 'unsupported');

/** 부팅 때 공개키를 미리 받아 둔다. 클릭 뒤 권한 요청 전에 네트워크를 기다리지 않게 하기 위해서다. */
export function loadPushConfig(api) {
  if (config) return Promise.resolve(config);
  if (!configPromise) {
    configPromise = api('/api/push/config', 'GET', undefined, { timeout: 8000 })
      .then(data => { config = { enabled: Boolean(data.enabled), public_key: data.public_key || '' }; return config; })
      .catch(error => { configPromise = null; throw error; });
  }
  return configPromise;
}

function urlKey(base64) {
  const padded = (base64 + '='.repeat((4 - (base64.length % 4)) % 4)).replace(/-/g, '+').replace(/_/g, '/');
  return Uint8Array.from(atob(padded), c => c.charCodeAt(0));
}

function sameKey(subscription, publicKey) {
  const current = subscription.options?.applicationServerKey;
  if (!current) return true; // 알 수 없으면 그대로 쓴다.
  const a = new Uint8Array(current);
  const b = urlKey(publicKey);
  return a.length === b.length && a.every((v, i) => v === b[i]);
}

function swReady() {
  return Promise.race([
    navigator.serviceWorker.ready,
    new Promise((_, reject) => setTimeout(() => reject(new Error('알림 서비스를 준비하지 못했어요. 앱을 새로 고쳐 주세요.')), READY_TIMEOUT)),
  ]);
}

async function rememberMember(memberId) {
  try {
    const cache = await caches.open(MEMBER_CACHE);
    if (memberId) await cache.put(MEMBER_URL, new Response(String(memberId)));
    else await cache.delete(MEMBER_URL);
  } catch { /* 캐시 사용 불가: 서버의 기존 연결을 그대로 쓴다 */ }
}

async function register(api, subscription, memberId) {
  const json = subscription.toJSON();
  const body = { endpoint: subscription.endpoint, keys: json.keys };
  if (memberId) body.member_id = memberId;
  await api('/api/push/subscribe', 'POST', body, { timeout: 10000 });
  rememberMember(memberId);
}

async function subscribe(registration, publicKey) {
  let subscription = await registration.pushManager.getSubscription();
  if (subscription && !sameKey(subscription, publicKey)) {
    await subscription.unsubscribe().catch(() => {});
    subscription = null;
  }
  return subscription || registration.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: urlKey(publicKey) });
}

/**
 * '휴대폰 알림 켜기' 클릭 처리. iOS는 사용자 제스처가 살아 있을 때 권한을 물어야 하므로
 * 이 함수의 첫 줄에서(앞에 await 없이) Notification.requestPermission()을 부른다.
 */
export function enablePush(api, memberId) {
  let asked;
  try {
    asked = 'Notification' in window ? Notification.requestPermission() : Promise.resolve('unsupported');
  } catch (error) {
    asked = Promise.reject(error);
  }
  return (async () => {
    const answer = (await asked) || Notification.permission;
    if (answer !== 'granted') {
      throw new Error(answer === 'denied'
        ? '알림이 차단되어 있어요. 휴대폰 설정 → 알림에서 JenfloxPlan을 허용해 주세요.'
        : '알림을 허용해야 휴대폰 알림을 받을 수 있어요.');
    }
    const cfg = await loadPushConfig(api);
    if (!cfg.enabled || !cfg.public_key) throw new Error('관리자가 아직 휴대폰 알림을 설정하지 않았어요.');
    const registration = await swReady();
    const subscription = await subscribe(registration, cfg.public_key);
    await register(api, subscription, memberId);
    store.set(ON_KEY, '1');
    active = true;
    return true;
  })();
}

export async function disablePush(api) {
  store.remove(ON_KEY);
  active = false;
  if (pushSupport() !== 'ok') return;
  const registration = await swReady();
  const subscription = await registration.pushManager.getSubscription();
  if (!subscription) return;
  const { endpoint } = subscription;
  await subscription.unsubscribe().catch(() => {});
  await api('/api/push/unsubscribe', 'POST', { endpoint }, { timeout: 8000 }).catch(() => {});
}

export async function testPush(api) {
  const registration = await swReady();
  const subscription = await registration.pushManager.getSubscription();
  if (!subscription) {
    active = false;
    throw new Error('이 기기는 휴대폰 알림이 꺼져 있어요. 먼저 켜 주세요.');
  }
  try {
    return await api('/api/push/test', 'POST', { endpoint: subscription.endpoint }, { timeout: 10000 });
  } catch (error) {
    if (error.status === 404 || error.status === 410) {
      active = false;
      await subscription.unsubscribe().catch(() => {});
      store.remove(ON_KEY);
    }
    throw error;
  }
}

/**
 * 부팅·팀원 전환·팀원 추가 때 호출: 이 기기의 구독을 서버와 맞춘다(현재 팀원 연결, 만료 복구, 키 교체).
 * 권한을 묻지 않으므로 제스처 없이 불러도 된다.
 */
export function syncPush(api, memberId) {
  const run = async () => {
    if (pushSupport() !== 'ok' || pushPermission() !== 'granted') { active = false; return false; }
    const cfg = await loadPushConfig(api);
    if (!cfg.enabled || !cfg.public_key) { active = false; return false; }
    const registration = await swReady();
    let subscription = await registration.pushManager.getSubscription();
    if (!subscription && store.get(ON_KEY) !== '1') { active = false; return false; }
    subscription = await subscribe(registration, cfg.public_key);
    await register(api, subscription, memberId);
    active = true;
    return true;
  };
  // 동시에 여러 번 불려도 순서대로 한 번씩만 서버에 보낸다.
  syncing = (syncing || Promise.resolve()).catch(() => {}).then(run);
  return syncing.catch(error => { console.warn('휴대폰 알림 동기화 실패', error); return false; });
}
