/* Options Lab service worker.
 * Caches only the app shell (HTML, JS, CSS, icons) so the app opens quickly and installs.
 * API responses (prices, positions) are NEVER cached here: they always come from the server, so the
 * app cannot show old market data as if it were current. Offline, API calls fail and the app says so. */
const SHELL = "ol-shell-v1";
self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(SHELL).then((c) => c.addAll(["/m/", "/m/manifest.webmanifest", "/m/icons/icon-192.png"])));
  self.skipWaiting();
});
self.addEventListener("activate", (e) => {
  e.waitUntil(caches.keys().then((ks) => Promise.all(ks.filter((k) => k !== SHELL).map((k) => caches.delete(k)))));
  self.clients.claim();
});
self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  if (e.request.method !== "GET" || url.origin !== location.origin || url.pathname.startsWith("/api")) return;
  if (!url.pathname.startsWith("/m/")) return;
  if (e.request.mode === "navigate") {
    // network first for the page itself, cached shell as offline fallback
    e.respondWith(fetch(e.request).then((r) => { const c = r.clone(); caches.open(SHELL).then((s) => s.put("/m/", c)); return r; })
      .catch(() => caches.match("/m/")));
    return;
  }
  if (url.pathname.startsWith("/m/assets/") || url.pathname.startsWith("/m/icons/")) {
    // content-hashed files: cache first
    e.respondWith(caches.match(e.request).then((hit) => hit || fetch(e.request).then((r) => {
      const c = r.clone(); caches.open(SHELL).then((s) => s.put(e.request, c)); return r; })));
  }
});
