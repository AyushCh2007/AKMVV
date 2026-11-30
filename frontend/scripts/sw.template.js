const prefix = "akmvv-static-";
const cacheName = prefix + "__CACHE_VERSION__";
const staticUrls = new Set(__STATIC_URLS__);
const shellRoute = /^\/(?:$|(?:inventory|khata|history|purchases|expenses|more|settings|shop|new)(?:\/|$))/;

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(cacheName).then((cache) =>
    cache.addAll([...staticUrls].map((url) => new Request(url, { cache: "reload" })))));
});

self.addEventListener("message", (event) => {
  const reply = event.ports[0];
  if (event.data?.type !== "AKMVV_ACTIVATE_UPDATE" || !reply || !event.source?.id) return;
  event.waitUntil((async () => {
    const windows = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
    if (windows.some((client) => client.id !== event.source.id && shellRoute.test(new URL(client.url).pathname))) {
      reply.postMessage({ error: "Close the other AKMVV tabs or windows, then try again." });
      return;
    }
    await self.skipWaiting();
  })().catch(() => reply.postMessage({ error: "The update could not be activated. Try again." })));
});

self.addEventListener("activate", (event) => {
  event.waitUntil((async () => {
    const versions = await caches.keys();
    await Promise.all(versions.filter((name) => name.startsWith(prefix) && name !== cacheName)
      .map((name) => caches.delete(name)));
    await self.clients.claim();
  })());
});

self.addEventListener("fetch", (event) => {
  const { request } = event;
  const url = new URL(request.url);
  if (request.method !== "GET" || url.origin !== self.location.origin) return;
  const path = request.mode === "navigate" && shellRoute.test(url.pathname) ? "/index.html" :
    !url.search && staticUrls.has(url.pathname) ? url.pathname : undefined;
  if (!path) return;
  event.respondWith((async () => {
    const cache = await caches.open(cacheName);
    return (await cache.match(path)) ?? fetch(request);
  })());
});
