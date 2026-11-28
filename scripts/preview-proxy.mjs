// Local preview edge for the built SPA: serves frontend/dist and proxies /api
// (including the SSE stream) to the FastAPI backend. Mirrors frontend/nginx.conf
// because `vite preview` ignores `server.proxy`.
//
// Usage: node scripts/preview-proxy.mjs [distDir] [port] [backendOrigin]
import http from 'node:http';
import fs from 'node:fs';
import path from 'node:path';

const DIST = process.argv[2] || 'frontend/dist';
const PORT = Number(process.argv[3] || 5200);
const BACKEND = process.argv[4] || 'http://127.0.0.1:8124';
const backendUrl = new URL(BACKEND);

const MIME = {
  '.html': 'text/html; charset=utf-8',
  '.js': 'application/javascript; charset=utf-8',
  '.mjs': 'application/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.json': 'application/json; charset=utf-8',
  '.svg': 'image/svg+xml',
  '.png': 'image/png',
  '.jpg': 'image/jpeg',
  '.jpeg': 'image/jpeg',
  '.webp': 'image/webp',
  '.ico': 'image/x-icon',
  '.woff': 'font/woff',
  '.woff2': 'font/woff2',
  '.map': 'application/json; charset=utf-8',
  '.txt': 'text/plain; charset=utf-8',
};

function proxy(req, res) {
  const upstream = http.request(
    {
      hostname: backendUrl.hostname,
      port: backendUrl.port,
      path: req.url,
      method: req.method,
      headers: { ...req.headers, host: `${backendUrl.hostname}:${backendUrl.port}` },
    },
    (upRes) => {
      res.writeHead(upRes.statusCode || 502, upRes.headers);
      upRes.pipe(res);
    }
  );
  upstream.on('error', (err) => {
    if (!res.headersSent) res.writeHead(502, { 'content-type': 'text/plain' });
    res.end(`proxy error: ${err.message}`);
  });
  req.pipe(upstream);
}

const server = http.createServer((req, res) => {
  const urlPath = decodeURIComponent((req.url || '/').split('?')[0]);
  if (urlPath.startsWith('/api')) {
    proxy(req, res);
    return;
  }
  const distRoot = path.resolve(DIST);
  const filePath = path.resolve(distRoot, `.${urlPath}`);
  if (!filePath.startsWith(distRoot)) {
    res.writeHead(403);
    res.end('forbidden');
    return;
  }
  if (fs.existsSync(filePath) && fs.statSync(filePath).isFile()) {
    res.writeHead(200, { 'content-type': MIME[path.extname(filePath)] || 'application/octet-stream' });
    fs.createReadStream(filePath).pipe(res);
    return;
  }
  // SPA fallback (hash routing still needs index.html for deep links).
  res.writeHead(200, { 'content-type': 'text/html; charset=utf-8' });
  fs.createReadStream(path.join(distRoot, 'index.html')).pipe(res);
});

server.listen(PORT, '127.0.0.1', () => {
  console.log(`preview edge on http://127.0.0.1:${PORT} -> ${BACKEND} (dist: ${DIST})`);
});
