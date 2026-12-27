// 성씨·본관 지도 서비스 워커: 앱으로 설치했을 때 인터넷 없이도 열리게 한다.
// - 설치할 때 화면과 지도·인구 자료를 받아 둔다.
// - 같은 사이트의 파일은 받아 둔 것을 먼저 보여주고, 뒤에서 새 파일을 받아 다음에 열 때 쓴다.
// - 본관 설명(data/info/*.js)은 처음 볼 때 받아 두고, 화면의 "전부 받아 두기"로 한꺼번에 받을 수도 있다.
// - 글꼴(Google Fonts)도 한 번 받으면 다시 쓴다.
const VERSION = 'v1';
const APP = `app-${VERSION}`;
const FONTS = `fonts-${VERSION}`;
const CORE = [
  './', 'index.html', 'manifest.webmanifest',
  'data/stats.js', 'data/map.js',
  'icons/icon-192.png', 'icons/icon-512.png', 'icons/apple-touch-icon.png', 'icons/favicon-32.png',
];

self.addEventListener('install', e => {
  e.waitUntil(caches.open(APP).then(c => c.addAll(CORE)).then(() => self.skipWaiting()));
});

self.addEventListener('activate', e => {
  e.waitUntil(
    caches.keys()
      .then(keys => Promise.all(keys.filter(k => k !== APP && k !== FONTS).map(k => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener('fetch', e => {
  const req = e.request;
  if (req.method !== 'GET') return;
  const url = new URL(req.url);
  if (url.origin === location.origin) {
    // 페이지 주소(#… 포함)는 모두 같은 화면이다
    const key = req.mode === 'navigate' ? new Request(new URL('./', location.href)) : req;
    e.respondWith(staleWhileRevalidate(e, APP, key, req));
  } else if (url.hostname === 'fonts.googleapis.com' || url.hostname === 'fonts.gstatic.com') {
    e.respondWith(cacheFirst(FONTS, req));
  }
});

async function staleWhileRevalidate(e, name, key, req) {
  const cache = await caches.open(name);
  const hit = await cache.match(key, {ignoreSearch: true});
  if (hit && self.navigator.onLine === false) return hit;  // 인터넷이 끊겼으면 새로 받아 보지 않는다
  const update = fetch(req).then(res => {
    if (res.ok) return cache.put(key, res.clone()).then(() => res);
    return res;
  });
  if (hit) {
    e.waitUntil(update.catch(() => {}));
    return hit;
  }
  return update;
}

async function cacheFirst(name, req) {
  const cache = await caches.open(name);
  const hit = await cache.match(req);
  if (hit) return hit;
  const res = await fetch(req);
  if (res.ok || res.type === 'opaque') await cache.put(req, res.clone());
  return res;
}
