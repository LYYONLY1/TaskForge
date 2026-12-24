import esbuild from 'esbuild'
import postcss from 'postcss'
import tailwind from 'tailwindcss'
import { readFileSync, writeFileSync, existsSync } from 'node:fs'
const src = (f) => readFileSync(f, 'utf8')
const { css } = await postcss([
  tailwind({
    content: ['./src/**/*.{jsx,js}'],
    theme: { extend: { colors: { ink: '#0d0e11', muted: '#a0a1ab', accent: '#ff8256' } } },
  }),
]).process(src('src/theme.css') + '\n' + src('src/studio.css'), { from: 'src/theme.css' })
const style = (await esbuild.transform(css, { loader: 'css', minify: true })).code
const font = readFileSync(
  'node_modules/@fontsource-variable/manrope/files/manrope-latin-wght-normal.woff2',
).toString('base64')
const { outputFiles, metafile } = await esbuild.build({
  entryPoints: ['src/app.jsx'],
  write: false,
  minify: true,
  supported: { 'template-literal': false },
  charset: 'utf8',
  legalComments: 'inline',
  target: 'es2021',
  bundle: true,
  metafile: true,
  jsx: 'automatic',
  define: { 'process.env.NODE_ENV': '"production"' },
})
// Preserve notices in the portable HTML, including the locally embedded font.
const dirs = new Set(['node_modules/@fontsource-variable/manrope', 'node_modules/tailwindcss'])
for (const file of Object.keys(Object.values(metafile.outputs)[0].inputs)) {
  const dir = file.match(/^(.*node_modules\/(?:@[^/]+\/)?[^/]+)\//)?.[1]
  if (dir) dirs.add(dir)
}
const notices = new Map()
for (const d of dirs) {
  const file = [
    'LICENSE',
    'LICENSE.md',
    'LICENSE.txt',
    'LICENSE-MIT',
    'LICENCE',
    'license',
    'license.md',
  ].find((f) => existsSync(d + '/' + f))
  if (!file) continue
  const license = src(d + '/' + file).trim()
  const names = notices.get(license) || []
  names.push(JSON.parse(src(d + '/package.json')).name)
  notices.set(license, names)
}
const credits = Array.from(notices, ([license, names]) => names.join(', ') + '\n' + license)
  .join('\n\n')
  .replaceAll('--', '- -')
const code = outputFiles[0].text.replace(/<\/script/gi, '<\\/script')
const markup =
  '<!doctype html><html lang="zh-CN"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0"><meta name="color-scheme" content="dark"><meta name="theme-color" content="#0d0e11"><title>TaskForge · 运行概览</title><link rel="icon" href="data:image/svg+xml,%3Csvg xmlns=\'http://www.w3.org/2000/svg\' viewBox=\'0 0 32 32\'%3E%3Cpath d=\'M9 2h23l-5 7H4zm-6 10h19l-5 7H0zm-2 10h12l-6 8H1z\' fill=\'%23ff8051\'/%3E%3C/svg%3E"><style>@font-face{font-family:Manrope;font-style:normal;font-weight:200 800;font-display:swap;src:url(data:font/woff2;base64,' +
  font +
  ') format("woff2")}' +
  style +
  '</style></head><body><div id="root"></div><script>' +
  code +
  '</script></body></html>'
const html = markup + '\n<!-- Third-party notices\n' + credits.replace(/[ \t]+(?=\r?$)/gm, '') + '\n-->\n'
writeFileSync('../site/index.html', html)
console.log('Built self-contained index.html (' + Math.round(Buffer.byteLength(html) / 1024) + ' KiB)')
