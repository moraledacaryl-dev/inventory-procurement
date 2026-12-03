/* Only the offline counting shell and immutable static assets are cached.
 * API responses, sign-in pages and credentials never enter this cache. */
const CACHE = 'hidden-oasis-count-shell-v1';
const SHELL = '/counts/offline';
let preparing;
async function cacheShell() {
  if (preparing) return preparing;
  preparing = (async () => {
    const response = await fetch(SHELL, { cache: 'reload' });
    if (!response.ok || new URL(response.url).pathname !== SHELL) throw new Error('Reconnect and open Offline counting before preparing a copy.');
    const html = await response.clone().text();
    const paths = new Set([...html.matchAll(/(?:src|href)="([^"#]+)"/g)].map(match => match[1].replace(/&amp;/g, '&')).filter(path => path.startsWith('/_next/static/')));
    if (!paths.size) throw new Error('The offline page did not include its required files. Reload and try again.');
    const cache = await caches.open(CACHE);
    await Promise.all([...paths].map(async path => {
      const asset = await fetch(path, { cache: 'reload' }); if (!asset.ok) throw new Error('A page file could not be downloaded. Try Prepare again.');
      if ((asset.headers.get('content-type') || '').includes('text/css')) {
        const css = await asset.clone().text();
        const fonts = [...css.matchAll(/url\(["']?([^\)"']+)["']?\)/g)].map(match => new URL(match[1], new URL(path, self.location.origin)));
        await Promise.all(fonts.filter(url => url.origin === self.location.origin && url.pathname.startsWith('/_next/static/')).map(async url => { const font = await fetch(url); if (!font.ok) throw new Error('A page font could not be downloaded.'); await cache.put(url, font); }));
      }
      await cache.put(path, asset);
    }));
    // Publish HTML only after every required file is safely cached.
    await cache.put(SHELL, response);
  })().finally(() => { preparing = undefined; });
  return preparing;
}
self.addEventListener('install', event => { event.waitUntil(cacheShell().then(() => self.skipWaiting())); });
self.addEventListener('activate', event => { event.waitUntil(self.clients.claim()); });
self.addEventListener('message', event => {
  if (event.data?.type !== 'PREPARE_COUNTS') return;
  event.waitUntil(cacheShell().then(() => event.ports[0]?.postMessage({ ok: true })).catch(error => event.ports[0]?.postMessage({ ok: false, error: error.message })));
});
self.addEventListener('fetch', event => {
  const url = new URL(event.request.url);
  if (event.request.method !== 'GET' || url.origin !== self.location.origin) return;
  if (event.request.mode === 'navigate' && url.pathname === SHELL) {
    event.respondWith(fetch(event.request).catch(async () => {
      const cached = await (await caches.open(CACHE)).match(SHELL);
      return cached || new Response('Reconnect once to prepare this offline counting page.', { status: 503, headers: { 'Content-Type': 'text/plain' } });
    }));
  } else if (url.pathname.startsWith('/_next/static/')) {
    event.respondWith((async () => { const cache = await caches.open(CACHE); const cached = await cache.match(event.request); if (cached) return cached; const response = await fetch(event.request); if (response.ok) await cache.put(event.request, response.clone()); return response; })());
  }
});
