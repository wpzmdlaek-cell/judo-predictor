/* 유도 승자예측 — service worker (v20)
   앱 셸(index.html·app.js·app.css)·데이터(JSON)는 '네트워크 우선',
   아이콘·이미지 같은 정적 자원만 '캐시 우선'.
   (네이버 인앱 브라우저가 옛 index.html·app.js를 계속 보여 주던 문제 해결) */
const VERSION = 'judo-predictor-v20';
const SHELL = [
  './', './index.html', './app.css?v=20', './app.js?v=20', './manifest.json',
  './assets/hero-judo.webp',
  './icons/icon-192.png', './icons/icon-512.png', './icons/favicon.svg',
];
/* 네트워크 우선 대상 — 문서·스크립트·스타일·데이터 */
const isFreshPath = (p) => p.endsWith('/') || p.endsWith('/index.html') || p.endsWith('index.html')
  || /\.(js|css|json|webmanifest)$/i.test(p) || p.includes('/data/');

self.addEventListener('install', (e) => {
  e.waitUntil(
    caches.open(VERSION)
      // 셸은 '설치 시점의 네트워크'에서 새로 받는다(HTTP 캐시 우회)
      .then((c) => Promise.all(SHELL.map((u) => fetch(new Request(u, { cache: 'no-store' }))
        .then((res) => (res && res.ok ? c.put(u, res) : null))
        .catch(() => null))))
      .then(() => self.skipWaiting())
  );
});

self.addEventListener('activate', (e) => {
  e.waitUntil(caches.keys().then((keys) =>
    Promise.all(keys.filter((k) => k !== VERSION).map((k) => caches.delete(k)))).then(() => self.clients.claim()));
});

self.addEventListener('fetch', (e) => {
  const req = e.request;
  if (req.method !== 'GET') return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;

  const isDoc = req.mode === 'navigate' || isFreshPath(url.pathname);

  if (isDoc) {
    // 네트워크 우선: 항상 새 파일을 받고, 성공하면 캐시를 갱신한다. 오프라인일 때만 캐시 폴백.
    e.respondWith(
      fetch(req, { cache: 'no-store' })
        .then((res) => {
          if (res && res.ok) {
            const copy = res.clone();
            caches.open(VERSION).then((c) => c.put(req, copy)).catch(() => {});
          }
          return res;
        })
        .catch(() => caches.match(req).then((hit) => hit
          || (req.mode === 'navigate' ? caches.match('./index.html') : null))
          .then((hit) => hit || Response.error()))
    );
    return;
  }

  // 아이콘·이미지 등 정적 자원은 캐시 우선(빠른 로딩), 없으면 네트워크.
  e.respondWith(
    caches.match(req).then((hit) => hit || fetch(req).then((res) => {
      if (res && res.ok) {
        const copy = res.clone();
        caches.open(VERSION).then((c) => c.put(req, copy)).catch(() => {});
      }
      return res;
    }).catch(() => Response.error()))
  );
});
