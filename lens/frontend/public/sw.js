// Lens on the phone (2026-12-15): installable (Android "Install app", iPhone "Add to Home Screen") and its notifications (Web Push).
// Page loads: the network first, a small offline page when there is none. It never touches /api/* or files, so an update reaches the
// installed app at its next open and nothing of the person's data is kept on the phone.
const OFFLINE = "/offline.html";
self.addEventListener("install", e => { e.waitUntil(caches.open("lens-offline-v1").then(c => c.add(OFFLINE))); self.skipWaiting(); });
self.addEventListener("activate", e => { e.waitUntil(self.clients.claim()); });
self.addEventListener("fetch", e => {
  if (e.request.mode !== "navigate") return;
  e.respondWith(fetch(e.request).catch(() => caches.match(OFFLINE)));
});
// a message from Lens (end-to-end encrypted by the server for this phone): its words, the Lens icon, a tap opens the notice
self.addEventListener("push", e => {
  let m = {};
  try { m = e.data ? e.data.json() : {}; } catch { m = { title: "Lens", body: e.data ? e.data.text() : "" }; }
  e.waitUntil(self.registration.showNotification(m.title || "Lens", {
    body: m.body || "", icon: "/icons/icon-192.png", badge: "/icons/badge-96.png", tag: m.tag || undefined, renotify: !!m.tag,
    // a failure that needs you (owner 2026-12-15: "ring like a call"): stays until opened, a long call-like vibration
    requireInteraction: !!m.urgent, vibrate: m.urgent ? [800, 400, 800, 400, 800, 400, 800, 400, 800] : [200],
    data: { url: typeof m.url === "string" && m.url.startsWith("/") ? m.url : "/inbox" } }));
});
self.addEventListener("notificationclick", e => {
  e.notification.close();
  const url = (e.notification.data && e.notification.data.url) || "/inbox";
  e.waitUntil(self.clients.matchAll({ type: "window", includeUncontrolled: true }).then(ws => {
    for (const w of ws) { if (new URL(w.url).origin === self.location.origin) { return w.navigate(url).then(x => (x || w).focus()); } }
    return self.clients.openWindow(url);
  }));
});
