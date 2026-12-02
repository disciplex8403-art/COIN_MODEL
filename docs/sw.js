// 최소 서비스워커: 앱 설치 조건 충족용. 데이터는 항상 최신을 받도록 캐시하지 않음.
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", e => e.waitUntil(self.clients.claim()));
self.addEventListener("fetch", () => {});
