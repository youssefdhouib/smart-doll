// Keeps the app's own files (not the child's data) so the app opens at once and can say "can't reach the server"
// instead of a browser error page. Parent data always comes fresh from the server and is never stored here.
"use strict";
const CACHE = "smart-doll-shell-v4";
const SHELL = ["./", "index.html", "app.js", "style.css", "manifest.json", "icon.svg", "icon-192.png", "icon-512.png", "icon-maskable-512.png"];

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(CACHE).then((cache) => cache.addAll(SHELL)).then(() => self.skipWaiting()));
});
self.addEventListener("activate", (event) => {
  event.waitUntil(caches.keys().then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k)))).then(() => self.clients.claim()));
});
self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  if (event.request.method !== "GET" || !url.pathname.startsWith("/app/")) return; // API calls go straight to the network
  // Network first, so a new version of the app shows up; the saved copy is only the fallback when the server is unreachable.
  event.respondWith(fetch(event.request).then((response) => {
    if (response.ok) { const copy = response.clone(); caches.open(CACHE).then((cache) => cache.put(event.request, copy)); }
    return response;
  }).catch(() => caches.match(event.request).then((hit) => hit || caches.match("index.html"))));
});
