import { test, expect } from '@playwright/test'
import { inflateSync } from 'node:zlib'

type Png = { w: number; h: number; px: (x: number, y: number) => number[] }

function decode(buf: Buffer): Png {
  expect(buf.subarray(0, 8).toString('hex')).toBe('89504e470d0a1a0a')
  let off = 8, w = 0, h = 0
  const idat: Buffer[] = []
  while (off < buf.length) {
    const len = buf.readUInt32BE(off)
    const type = buf.subarray(off + 4, off + 8).toString('ascii')
    const data = buf.subarray(off + 8, off + 8 + len)
    if (type === 'IHDR') {
      w = data.readUInt32BE(0); h = data.readUInt32BE(4)
      expect(data[8]).toBe(8)
      expect(data[9]).toBe(6)
    } else if (type === 'IDAT') idat.push(data)
    off += 12 + len
  }
  const raw = inflateSync(Buffer.concat(idat))
  const stride = w * 4
  const out = Buffer.alloc(h * stride)
  for (let y = 0; y < h; y++) {
    const f = raw[y * (stride + 1)]
    const src = raw.subarray(y * (stride + 1) + 1, (y + 1) * (stride + 1))
    for (let i = 0; i < stride; i++) {
      const a = i >= 4 ? out[y * stride + i - 4] : 0
      const b = y > 0 ? out[(y - 1) * stride + i] : 0
      const c = i >= 4 && y > 0 ? out[(y - 1) * stride + i - 4] : 0
      let v = src[i]
      if (f === 1) v += a
      else if (f === 2) v += b
      else if (f === 3) v += (a + b) >> 1
      else if (f === 4) {
        const p = a + b - c, pa = Math.abs(p - a), pb = Math.abs(p - b), pc = Math.abs(p - c)
        v += pa <= pb && pa <= pc ? a : pb <= pc ? b : c
      }
      out[y * stride + i] = v & 255
    }
  }
  return { w, h, px: (x, y) => [...out.subarray(y * stride + x * 4, y * stride + x * 4 + 4)] }
}

const PURPLE = [139, 92, 246]
const isPurple = (p: number[]) => p[3] === 255 && PURPLE.every((c, i) => Math.abs(p[i] - c) <= 24)

// As jade I can install the app and its icons are brooms.
test('c2 install manifest and icons', async ({ request }) => {
  const html = await (await request.get('/')).text()
  expect(html).toMatch(/<link rel="manifest"[^>]*href="\/manifest\.webmanifest"/)
  expect(html.match(/<meta name="theme-color"/g) ?? []).toHaveLength(1)

  const res = await request.get('/manifest.webmanifest')
  expect(res.status()).toBe(200)
  expect(res.headers()['content-type']).toContain('json')
  const m = await res.json()
  expect(m.name).toBe('Chore Tracker')
  expect(m.short_name).toBe('Chores')
  expect(m.display).toBe('standalone')
  expect(m.start_url).toBe('/')

  const icons: { src: string; sizes: string; type?: string; purpose?: string }[] = m.icons
  expect(icons.some((i) => i.sizes === '192x192' && i.type === 'image/png')).toBe(true)
  expect(icons.some((i) => i.sizes === '512x512' && i.type === 'image/png')).toBe(true)
  expect(icons.some((i) => i.purpose === 'maskable')).toBe(true)

  for (const i of icons) {
    const r = await request.get(i.src)
    expect(r.status(), i.src).toBe(200)
    expect(r.headers()['content-type'], i.src).toMatch(/^image\//)
    if (i.type === 'image/png') {
      const png = decode(await r.body())
      expect(`${png.w}x${png.h}`, i.src).toBe(i.sizes)
    }
  }

  const big = decode(await (await request.get('/icon-512.png')).body())
  expect(isPurple(big.px(256, 256))).toBe(false)
  expect(isPurple(big.px(324, 138))).toBe(false)
  const mask = decode(await (await request.get('/icon-maskable-512.png')).body())
  expect(isPurple(mask.px(10, 256))).toBe(true)
})
