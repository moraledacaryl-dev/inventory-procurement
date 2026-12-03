import http, { type Server } from "node:http";
// A real connection outage avoids WebKit's setOffline/service-worker emulation
// bug: https://github.com/microsoft/playwright/issues/42775 . Test origins only.
export async function offlineOrigin(target: string) {
  const upstream = new URL(target);
  if (!["127.0.0.1", "localhost"].includes(upstream.hostname)) throw new Error("Offline fault proxy requires an isolated loopback application");
  let server: Server, port = 0;
  async function start() {
    server = http.createServer((request, response) => {
      const forwarded = http.request(new URL(request.url || "/", upstream), { method: request.method, headers: { ...request.headers, host: upstream.host } }, result => {
        response.writeHead(result.statusCode || 502, result.headers); result.pipe(response);
      });
      forwarded.on("error", () => { response.destroy(); }); request.pipe(forwarded);
    });
    await new Promise<void>((resolve, reject) => { server.once("error", reject); server.listen(port, "127.0.0.1", () => resolve()); });
    const address = server.address(); if (!address || typeof address === "string") throw new Error("Fault proxy did not bind"); port = address.port;
  }
  async function stop() { if (!server?.listening) return; server.closeAllConnections(); await new Promise<void>(resolve => server.close(() => resolve())); }
  await start();
  return { url: `http://127.0.0.1:${port}`, start, stop };
}
