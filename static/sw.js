'use strict';
// 화면 파일은 캐시에서 즉시 응답하고, 페이지를 열 때마다 백그라운드에서 전체를 새로 받아
// 모두 성공했을 때만 한꺼번에 교체한다. API는 절대 캐시하지 않는다.
const CACHE = 'jenfloxplan-v7';
const KEEP_PREFIX = 'jenfloxplan-snapshot-'; // app.js의 bootstrap 스냅샷 캐시
const SHELL = ['/', '/styles.css', '/app.js', '/alarm.js', '/push.js', '/manifest.json', '/icon.svg'];
const REFRESH_GAP = 30000;

self.addEventListener('install', event => {
  event.waitUntil(caches.open(CACHE).then(cache => cache.addAll(SHELL)).then(() => self.skipWaiting()));
});

self.addEventListener('activate', event => {
  event.waitUntil(
    caches.keys()
      .then(keys => Promise.all(keys
        .filter(key => key !== CACHE && !key.startsWith(KEEP_PREFIX))
        .map(key => caches.delete(key))))
      .then(() => self.clients.claim())
  );
});

let refreshing = null;
let lastRefresh = 0;

/** SHELL 전체를 받아 모두 성공했을 때만 캐시를 교체한다(일부만 바뀐 섞인 버전 방지). */
function refreshShell() {
  if (refreshing || Date.now() - lastRefresh < REFRESH_GAP) return refreshing || Promise.resolve();
  lastRefresh = Date.now();
  refreshing = (async () => {
    try {
      const responses = await Promise.all(SHELL.map(path => fetch(path, { cache: 'no-cache' })));
      if (!responses.every(response => response.ok)) return;
      const cache = await caches.open(CACHE);
      await Promise.all(responses.map((response, i) => cache.put(SHELL[i], response)));
    } catch { /* 오프라인 등: 기존 캐시 유지 */ } finally {
      refreshing = null;
    }
  })();
  return refreshing;
}

self.addEventListener('fetch', event => {
  const url = new URL(event.request.url);
  if (event.request.method !== 'GET' || url.origin !== location.origin || url.pathname.startsWith('/api/')) return;
  const key = url.pathname;
  if (!SHELL.includes(key)) return;
  if (event.request.mode === 'navigate') event.waitUntil(refreshShell());
  event.respondWith((async () => {
    const cache = await caches.open(CACHE);
    const cached = await cache.match(key);
    if (cached) return cached;
    try {
      const response = await fetch(event.request);
      if (response.ok) event.waitUntil(cache.put(key, response.clone()));
      return response;
    } catch {
      return Response.error();
    }
  })());
});

// ---------- 휴대폰 알림(Web Push) ----------

self.addEventListener('push', event => {
  let message = {};
  try { message = event.data ? event.data.json() : {}; } catch {
    message = { body: event.data ? event.data.text() : '' };
  }
  const title = message.title || 'JenfloxPlan';
  const data = message.data && typeof message.data === 'object' ? message.data : {};
  // iOS·Chrome은 푸시마다 알림을 반드시 보여 줘야 한다(조용한 푸시는 구독이 해지될 수 있다).
  event.waitUntil(self.registration.showNotification(title, {
    body: message.body || '',
    tag: message.tag || 'jenfloxplan',
    icon: '/icon-192.png',
    badge: '/icon-192.png',
    data,
  }));
});

/** 알림 데이터 → 열 주소. 일정은 드로어, 잠언 알람만 잠언 창, 요약·테스트는 앱만 연다. */
function targetUrl(target) {
  if (target.item) return `/?item=${encodeURIComponent(target.item)}`;
  if (target.alarm === 'verse') return '/?alarm=verse';
  return '/';
}

self.addEventListener('notificationclick', event => {
  event.notification.close();
  const target = event.notification.data || {};
  event.waitUntil((async () => {
    const windows = await self.clients.matchAll({ type: 'window', includeUncontrolled: true });
    if (windows.length) {
      await windows[0].focus();
      windows[0].postMessage({ type: 'notification-click', target });
    } else {
      await self.clients.openWindow(targetUrl(target));
    }
  })());
});

const b64url = buffer => buffer
  ? btoa(String.fromCharCode(...new Uint8Array(buffer))).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '')
  : '';

function urlKey(base64) {
  const padded = (base64 + '='.repeat((4 - (base64.length % 4)) % 4)).replace(/-/g, '+').replace(/_/g, '/');
  return Uint8Array.from(atob(padded), c => c.charCodeAt(0));
}

/** push.js가 저장한 현재 팀원 id(스냅샷 캐시 접두사라 버전 교체 때도 지워지지 않는다). */
async function savedMember() {
  try {
    const cached = await (await caches.open(`${KEEP_PREFIX}push`)).match('/__push__/member');
    const id = cached ? Number(await cached.text()) : 0;
    return Number.isInteger(id) && id > 0 ? id : null;
  } catch { return null; }
}

// 브라우저가 구독을 바꾸면 같은 출처 쿠키로 다시 등록한다. 실패하면 다음 실행 때 syncPush가 복구한다.
self.addEventListener('pushsubscriptionchange', event => {
  event.waitUntil((async () => {
    try {
      let subscription = event.newSubscription;
      if (!subscription) {
        const config = await (await fetch('/api/push/config', { credentials: 'same-origin', cache: 'no-store' })).json();
        if (!config.enabled || !config.public_key) return;
        subscription = await self.registration.pushManager.subscribe({
          userVisibleOnly: true, applicationServerKey: urlKey(config.public_key),
        });
      }
      const json = subscription.toJSON ? subscription.toJSON() : {};
      const keys = json.keys || { p256dh: b64url(subscription.getKey('p256dh')), auth: b64url(subscription.getKey('auth')) };
      const body = { endpoint: subscription.endpoint, keys };
      const memberId = await savedMember();
      if (memberId) body.member_id = memberId;
      await fetch('/api/push/subscribe', {
        method: 'POST', credentials: 'same-origin', cache: 'no-store',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      });
      if (event.oldSubscription && event.oldSubscription.endpoint !== subscription.endpoint) {
        await fetch('/api/push/unsubscribe', {
          method: 'POST', credentials: 'same-origin', cache: 'no-store',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ endpoint: event.oldSubscription.endpoint }),
        });
      }
    } catch { /* 다음 부팅의 syncPush가 다시 등록한다 */ }
  })());
});
