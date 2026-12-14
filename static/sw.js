'use strict';
// 화면 파일은 네트워크 우선으로 받고, 서버가 꺼졌을 때만 캐시를 쓴다. API는 캐시하지 않는다.
const CACHE = 'jenfloxplan-v4';
const SHELL = ['/', '/styles.css', '/app.js', '/alarm.js', '/manifest.json', '/icon.svg'];

self.addEventListener('install', event => {
  event.waitUntil(caches.open(CACHE).then(cache => cache.addAll(SHELL)).then(() => self.skipWaiting()));
});

self.addEventListener('activate', event => {
  event.waitUntil(
    caches.keys()
      .then(keys => Promise.all(keys.filter(key => key !== CACHE).map(key => caches.delete(key))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener('fetch', event => {
  const url = new URL(event.request.url);
  if (event.request.method !== 'GET' || url.origin !== location.origin || url.pathname.startsWith('/api/')) return;
  const key = url.pathname;
  event.respondWith(
    fetch(event.request)
      .then(response => {
        if (response.ok && SHELL.includes(key)) {
          const copy = response.clone();
          event.waitUntil(caches.open(CACHE).then(cache => cache.put(key, copy)));
        }
        return response;
      })
      .catch(async () => (await caches.match(key)) || Response.error())
  );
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
