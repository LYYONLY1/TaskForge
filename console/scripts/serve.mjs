import { createServer } from 'node:http'
import { readFile } from 'node:fs/promises'
const port = Number(process.env.PORT || 4286)
const host = '127.0.0.1'
createServer(async (req, res) => {
  if (!['/', '/index.html'].includes(req.url.split('?')[0])) {
    res.writeHead(404)
    res.end()
    return
  }
  try {
    const data = await readFile(new URL('../../site/index.html', import.meta.url))
    res.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8', 'Cache-Control': 'no-store' })
    res.end(data)
  } catch {
    res.writeHead(503)
    res.end('Run pnpm build first.')
  }
}).listen(port, host, () => console.log('http://' + host + ':' + port))
