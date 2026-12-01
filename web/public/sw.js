// 푸시 알림 수신 전용 서비스 워커. 화면이나 요청을 가로채지 않는다(캐시 없음).
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (event) => event.waitUntil(self.clients.claim()));

self.addEventListener("push", (event) => {
  let data = {};
  try {
    data = event.data ? event.data.json() : {};
  } catch {
    data = {};
  }
  event.waitUntil(
    self.registration.showNotification(data.title || "CUK Career AI", {
      body: data.body || "",
      icon: "/icons/icon-192.png",
      badge: "/icons/badge-72.png",
      tag: data.tag || "cuk-career",
      renotify: true,
      data: { url: data.url || "/notifications" },
    }),
  );
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  // 서버가 준 주소라도 우리 사이트 안의 경로로만 연다
  let target = "/notifications";
  try {
    const url = new URL(event.notification.data?.url || target, self.location.origin);
    target = url.pathname + url.search;
  } catch {
    target = "/notifications";
  }
  event.waitUntil(
    self.clients.matchAll({ type: "window", includeUncontrolled: true }).then((list) => {
      const open = list.find((c) => "focus" in c);
      return open ? open.navigate(target).then((c) => (c || open).focus()) : self.clients.openWindow(target);
    }),
  );
});
