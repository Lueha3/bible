'use strict';
// 화면 파일은 캐시에서 즉시 응답하고, 페이지를 열 때마다 백그라운드에서 전체를 새로 받아
// 모두 성공했을 때만 한꺼번에 교체한다. API는 절대 캐시하지 않는다.
const CACHE = 'jenfloxplan-v14';
const KEEP_PREFIX = 'jenfloxplan-snapshot-'; // app.js의 bootstrap 스냅샷 캐시
// 스티커 PNG(65종)는 화면 셸과 따로, 처음 쓸 때 한 장씩 담는다(버전 폴더째 바뀌므로 셸 교체와 무관하게 유지).
const STICKER_CACHE = 'jenfloxplan-stickers-v1';
const STICKER_PATH = /^\/stickers\/v1\/[a-z]+-\d{2}\.png$/;
const SHELL = ['/', '/styles.css', '/app.js', '/alarm.js', '/push.js', '/stickers.js', '/manifest.json', '/icon.svg'];
const REFRESH_GAP = 30000;
const CACHE_TIMEOUT = 2500; // iOS 캐시 스토리지가 멈추면 이 시간 뒤 네트워크로 넘어간다.

// 캐시·네트워크 모두 실패한 화면 이동용. 주소창 없는 iOS 홈 화면 앱이 영구 흰 화면이 되지 않게 한다(인라인 스크립트 없음).
const OFFLINE_HTML = `<!DOCTYPE html><html lang="ko"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>JenfloxPlan</title>
<style>body{margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;font-family:-apple-system,system-ui,sans-serif;background:#F6F6F6;color:#222}
main{text-align:center;padding:24px}h1{font-size:19px;margin:0 0 8px}p{color:#666;margin:0 0 20px;font-size:14px}
a{display:inline-block;padding:12px 20px;border-radius:10px;background:#222;color:#fff;text-decoration:none;font-weight:600}</style></head>
<body><main><h1>연결할 수 없어요</h1><p>인터넷 연결을 확인한 뒤 다시 불러와 주세요.</p><a href="/">다시 불러오기</a></main></body></html>`;

function offlineResponse() {
  return new Response(OFFLINE_HTML, { status: 503, headers: { 'Content-Type': 'text/html; charset=utf-8', 'Cache-Control': 'no-store' } });
}

/** cache.match가 iOS에서 응답 없이 멈추는 경우를 대비해 시간 제한을 둔다. */
function matchWithTimeout(cache, key) {
  return Promise.race([
    cache.match(key).catch(() => undefined),
    new Promise(resolve => setTimeout(() => resolve(undefined), CACHE_TIMEOUT)),
  ]);
}

/** 스티커: 캐시 우선. 정상 PNG(200·image/png)만 경로 키로 담고, 실패하면 오류 응답(앱이 대체 문구로 바꾼다). */
async function stickerResponse(event, key) {
  let cache = null;
  try {
    cache = await Promise.race([
      caches.open(STICKER_CACHE),
      new Promise(resolve => setTimeout(() => resolve(null), CACHE_TIMEOUT)),
    ]);
    const cached = cache && await matchWithTimeout(cache, key);
    if (cached) return cached;
  } catch { /* 캐시 실패: 네트워크로 */ }
  try {
    const response = await fetch(event.request);
    const type = response.headers.get('Content-Type') || '';
    if (cache && response.status === 200 && type.includes('image/png')) {
      event.waitUntil(cache.put(key, response.clone()).catch(() => {}));
    }
    return response;
  } catch {
    return Response.error();
  }
}

self.addEventListener('install', event => {
  event.waitUntil(caches.open(CACHE).then(cache => cache.addAll(SHELL)).then(() => self.skipWaiting()));
});

self.addEventListener('activate', event => {
  event.waitUntil(
    caches.keys()
      .then(keys => Promise.all(keys
        .filter(key => key !== CACHE && key !== STICKER_CACHE && !key.startsWith(KEEP_PREFIX))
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
  if (STICKER_PATH.test(key)) {
    event.respondWith(stickerResponse(event, key));
    return;
  }
  if (!SHELL.includes(key)) return;
  if (event.request.mode === 'navigate') event.waitUntil(refreshShell());
  const navigate = event.request.mode === 'navigate';
  event.respondWith((async () => {
    let cache = null;
    try {
      cache = await Promise.race([
        caches.open(CACHE),
        new Promise(resolve => setTimeout(() => resolve(null), CACHE_TIMEOUT)),
      ]);
      const cached = cache && await matchWithTimeout(cache, key);
      if (cached) return cached;
    } catch { /* 캐시 실패: 네트워크로 */ }
    try {
      const response = await fetch(event.request);
      if (response.ok && cache) event.waitUntil(cache.put(key, response.clone()).catch(() => {}));
      return response;
    } catch {
      return navigate ? offlineResponse() : Response.error();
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
    if (windows.length > 0) {
      // 메시지를 먼저 보낸다: iOS WebKit은 focus()를 거부(reject)할 수 있다(Bug 252544).
      windows[0].postMessage({ type: 'notification-click', target });
      try { await windows[0].focus(); } catch { /* iOS: 포커스 거부는 무시 */ }
    } else {
      try { await self.clients.openWindow(targetUrl(target)); } catch { /* 열 수 없는 환경 */ }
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
