import { test, expect } from '@playwright/test'

// As jade I open the app's pages and nothing else changed or leaked.
test('c4 app still routes normally', async ({ request }) => {
  // the new behaviour: a real top-level file is served, not the SPA index
  const fav = await request.get('/favicon.svg')
  expect(fav.headers()['content-type']).toMatch(/^image\/svg\+xml/)

  for (const p of ['/', '/rooms', '/lists', '/checklist/Alice', '/missing-file.png']) {
    const r = await request.get(p)
    expect(r.status(), p).toBe(200)
    expect(r.headers()['content-type'], p).toContain('text/html')
  }

  for (const p of ['/..%2Fpyproject.toml', '/%2e%2e/pyproject.toml', '/frontend/dist/favicon.svg', '/.env']) {
    const r = await request.get(p)
    const text = await r.text()
    expect([200, 404], p).toContain(r.status())
    expect(text, p).not.toContain('[project]')
    expect(text, p).not.toContain('requires-python')
    expect(text, p).not.toContain('<svg')
  }

  const rooms = await request.get('/api/rooms')
  expect(rooms.status()).toBe(200)
  expect(rooms.headers()['content-type']).toContain('json')
})
