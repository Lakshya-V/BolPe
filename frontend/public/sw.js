// BolPe service worker: offline app shell only. Ledger data (/api/*) is never cached.
const CACHE = "bolpe-shell-v4";
const SHELL = [
  "/", "/manifest.json", "/icon.svg", "/icon-maskable.svg", "/icons/icon-192.png", "/icons/icon-512.png",
];

self.addEventListener("install", (event) => {
  event.waitUntil(Promise.all([
    caches.open(CACHE).then((cache) => cache.addAll(SHELL)),
    self.skipWaiting(),
  ]));
});

self.addEventListener("activate", (event) => {
  event.waitUntil(Promise.all([
    caches.keys().then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k)))),
    self.clients.claim(),
  ]));
});

self.addEventListener("fetch", (event) => {
  const { request } = event;
  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;

  // Never touch /api/*: the browser sends it straight to the server. Routing the PIN, ledger
  // writes and multipart audio uploads through the worker adds a hop and can break XHR upload
  // progress and request bodies on some mobile browsers; API responses carry no cache headers.
  if (url.pathname === "/api" || url.pathname.startsWith("/api/")) return;

  if (request.method !== "GET") return;

  if (request.mode === "navigate" || url.pathname === "/") {
    // Network first so new builds show up; cached shell when offline.
    event.respondWith(
      fetch(request, { cache: "no-store" })
        .then((response) => {
          // Only a good HTML page may replace the offline shell.
          if (response.ok && (response.headers.get("content-type") || "").includes("text/html")) {
            const copy = response.clone();
            event.waitUntil(caches.open(CACHE).then((cache) => cache.put("/", copy)));
          }
          return response;
        })
        .catch(() => caches.match("/")),
    );
    return;
  }

  if (url.pathname.startsWith("/assets/")) {
    // Hashed build files never change: cache first.
    event.respondWith(
      caches.match(request).then(
        (cached) =>
          cached ||
          fetch(request).then((response) => {
            if (response.ok) {
              const copy = response.clone();
              caches.open(CACHE).then((cache) => cache.put(request, copy));
            }
            return response;
          }),
      ),
    );
    return;
  }

  event.respondWith(fetch(request).catch(() => caches.match(request)));
});
