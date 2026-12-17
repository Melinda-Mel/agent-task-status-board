// Agent任务栏状态看板 —— Service Worker
// 只缓存页面外壳（HTML / manifest / 图标），让 Edge 把它当可安装应用，
// 并在本机服务没起来时还能看到上次的页面。接口 /api/* 一律直连，不缓存。
//
// v3：外壳改成「缓存先给、后台再更新」——第二次打开秒开，不再等慢网络。

const CACHE = "wb-board-shell-v8";
const QS = self.location.search || "";   // 线上托管要求子资源也带 ?sharecode=…，沿用注册脚本里的参数
const SHELL = [
  "/",
  "/manifest.webmanifest",
  "/icons/icon-192.png",
  "/icons/icon-512.png",
  "/icons/icon-maskable-512.png"
].map((u) => u + QS);

self.addEventListener("install", (e) => {
  e.waitUntil(
    caches.open(CACHE)
      .then((c) => c.addAll(SHELL.map((u) => new Request(u, { cache: "reload" }))))
      .catch(() => {})
      .then(() => self.skipWaiting())
  );
});

self.addEventListener("activate", (e) => {
  e.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (e) => {
  const req = e.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;
  if (url.pathname.startsWith("/api/")) return;   // 数据接口：直连
  if (url.pathname === "/sw.js") return;           // 自身脚本：直连

  const isNav = req.mode === "navigate" || req.destination === "document";

  // 网络请求＋顺手更新缓存
  const net = fetch(req).then((res) => {
    if (res && res.ok) {
      const copy = res.clone();
      caches.open(CACHE).then((c) => c.put(req, copy)).catch(() => {});
    }
    return res;
  });

  if (isNav) {
    // 页面导航：缓存里有就先给（秒开），后台静默拉新版更新缓存；没有缓存再等网络
    e.respondWith(
      caches.match(req).then((hit) => {
        if (hit) {
          e.waitUntil(net.catch(() => {}));
          return hit;
        }
        return caches.match(SHELL[0]).then((home) => {
          if (home) {
            e.waitUntil(net.catch(() => {}));
            return home;
          }
          return net.catch(() => home);
        });
      })
    );
    return;
  }

  // 其他外壳资源：网络优先，拿不到用缓存
  e.respondWith(
    net.catch(() => caches.match(req))
  );
});
