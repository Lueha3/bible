'use strict';
// 화면 파일은 캐시에서 즉시 응답하고, 페이지를 열 때마다 백그라운드에서 전체를 새로 받아
// 모두 성공했을 때만 한꺼번에 교체한다. API는 절대 캐시하지 않는다.
const CACHE = 'jenfloxplan-v6';
const KEEP_PREFIX = 'jenfloxplan-snapshot-'; // app.js의 bootstrap 스냅샷 캐시
const SHELL = ['/', '/styles.css', '/app.js', '/alarm.js', '/manifest.json', '/icon.svg'];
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

self.addEventListener('notificationclick', event => {
  event.notification.close();
  const target = event.notification.data || {};
  event.waitUntil((async () => {
    const windows = await self.clients.matchAll({ type: 'window', includeUncontrolled: true });
    if (windows.length) {
      await windows[0].focus();
      windows[0].postMessage({ type: 'notification-click', target });
    } else {
      await self.clients.openWindow(target.item ? `/?item=${target.item}` : '/?alarm=verse');
    }
  })());
});
