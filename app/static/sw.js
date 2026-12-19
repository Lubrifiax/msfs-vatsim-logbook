/* Carnet de vol : l'interface reste disponible même si le serveur répond lentement.
   Les données (/api) ne sont jamais mises en cache : elles viennent toujours du serveur. */
const CACHE = "carnet-v1-6";
const SHELL = ["/", "/static/style.css", "/static/i18n.js", "/static/i18n-en.js", "/static/app.js", "/static/radio.js", "/static/listen.js", "/static/copilot.js", "/static/learn.js", "/static/fplan.js", "/static/taxi.js",
  "/static/vendor/leaflet.js", "/static/vendor/leaflet.css", "/static/vendor/chart.umd.js", "/static/vendor/topojson-client.min.js"];
self.addEventListener("install", (e) => { e.waitUntil(caches.open(CACHE).then((c) => c.addAll(SHELL)).then(() => self.skipWaiting())); });
self.addEventListener("activate", (e) => {
  e.waitUntil(caches.keys().then((ks) => Promise.all(ks.filter((k) => k !== CACHE).map((k) => caches.delete(k)))).then(() => self.clients.claim()));
});
self.addEventListener("fetch", (e) => {
  const u = new URL(e.request.url);
  if (e.request.method !== "GET" || u.origin !== location.origin || u.pathname.startsWith("/api/")) return;
  // réseau d'abord (pour avoir la dernière version), cache si le serveur ne répond pas
  e.respondWith(fetch(e.request).then((r) => {
    if (r.ok) { const copy = r.clone(); caches.open(CACHE).then((c) => c.put(e.request, copy)); }
    return r;
  }).catch(() => caches.match(e.request).then((r) => r || caches.match("/"))));
});
