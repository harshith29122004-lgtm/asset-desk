import { createServer, request } from 'node:http'
import { readFile } from 'node:fs/promises'

const backend = process.env.API_ORIGIN || 'http://127.0.0.1:8000'
const files = {
  '/': ['index.html', 'text/html; charset=utf-8'],
  '/app.js': ['app.js', 'text/javascript; charset=utf-8'],
  '/style.css': ['style.css', 'text/css; charset=utf-8'],
}

createServer(async (req, res) => {
  const path = req.url.split('?')[0]
  if (path.startsWith('/api/')) {
    const target = new URL(backend)
    target.pathname = path
    target.search = req.url.slice(path.length)
    const headers = { ...req.headers, host: target.host }
    const upstream = request(target, { method: req.method, headers }, response => {
      res.writeHead(response.statusCode, response.headers)
      response.pipe(res)
    })
    upstream.setTimeout(12000, () => upstream.destroy())
    upstream.on('error', () => {
      if (res.headersSent) return res.destroy()
      res.writeHead(502, { 'Content-Type': 'application/json' })
      res.end(JSON.stringify({ detail: 'The inventory service is unavailable. Try again shortly.' }))
    })
    res.on('close', () => upstream.destroy())
    return req.pipe(upstream)
  }
  const file = Object.hasOwn(files, path) ? files[path] : null
  if (!file) {
    res.writeHead(404)
    return res.end('Page not found')
  }
  try {
    const body = await readFile(new URL(`./public/${file[0]}`, import.meta.url))
    res.writeHead(200, { 'Content-Type': file[1], 'X-Content-Type-Options': 'nosniff' })
    res.end(body)
  } catch {
    res.writeHead(500)
    res.end('Unable to load the page')
  }
}).listen(Number(process.env.PORT || 3000), '0.0.0.0')
