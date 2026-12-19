import { test, expect } from '@playwright/test'

// As jade I load the app and the browser tab icon is the broom.
test('c1 tab icon is the broom', async ({ request }) => {
  const home = await request.get('/')
  expect(home.status()).toBe(200)
  expect(home.headers()['content-type']).toContain('text/html')
  expect(await home.text()).toMatch(/<link rel="icon"[^>]*href="\/favicon\.svg"/)

  const icon = await request.get('/favicon.svg')
  expect(icon.status()).toBe(200)
  expect(icon.headers()['content-type']).toMatch(/^image\/svg\+xml/)
  const body = await icon.text()
  expect(body.trimStart().startsWith('<svg')).toBe(true)
  expect(body).toContain('#8b5cf6')
  expect(body).toContain('rotate(30')
  expect(body).not.toContain('placeholder')
})
