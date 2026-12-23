// The client app needs the network. This only shows a clear page when there is none, and never stores anyone's records.
const page = `<!doctype html><html lang="bn"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>অফলাইন</title><body style="font:18px/1.6 system-ui,sans-serif;display:grid;place-items:center;min-height:90vh;margin:0;padding:24px;text-align:center;background:#f3f6f4;color:#1b2624"><div><p><b>ইন্টারনেট সংযোগ নেই</b><br>No internet connection</p><button onclick="location.reload()" style="font:inherit;padding:10px 20px;border:0;border-radius:8px;background:#0f5c4d;color:#fff">আবার চেষ্টা</button></div>`
self.addEventListener('install', () => self.skipWaiting())
self.addEventListener('activate', e => e.waitUntil(self.clients.claim()))
self.addEventListener('fetch', e => {
  if (e.request.mode === 'navigate') e.respondWith(fetch(e.request).catch(() => new Response(page, { headers: { 'Content-Type': 'text/html; charset=utf-8' } })))
})
