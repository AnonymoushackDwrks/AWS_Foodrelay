/* SantaRelay Service Worker — Enables real Android/Desktop Notification Center Alerts */
self.addEventListener("install", () => {
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(self.clients.claim());
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const targetUrl = (event.notification.data && event.notification.data.url) || "/";
  event.waitUntil(
    self.clients.matchAll({ type: "window", includeUncontrolled: true }).then((clients) => {
      for (const client of clients) {
        if ("focus" in client) {
          client.focus();
          return;
        }
      }
      if (self.clients.openWindow) {
        return self.clients.openWindow(targetUrl);
      }
    })
  );
});

self.addEventListener("message", (event) => {
  const data = event.data || {};
  if (data.type === "SHOW_NOTIFICATION" && self.registration?.showNotification) {
    event.waitUntil(
      self.registration.showNotification(data.title || "SantaRelay", {
        body: data.body || "",
        tag: data.tag || `sr-${Date.now()}`,
        renotify: true,
        requireInteraction: Boolean(data.requireInteraction),
        vibrate: [200, 90, 200],
        data: { url: "/" },
      })
    );
  }
});
