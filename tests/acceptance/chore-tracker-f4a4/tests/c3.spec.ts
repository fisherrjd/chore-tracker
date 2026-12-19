import { test, expect } from '@playwright/test'

// As jade I add the app to my iPhone home screen and get a broom icon named Chores.
test('c3 iPhone home-screen icon', async ({ page, request }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto('/')
  await expect(page).toHaveTitle('Chore Tracker')

  const href = await page.locator('link[rel="apple-touch-icon"]').getAttribute('href')
  expect(href).toBe('/apple-touch-icon.png')
  await expect(page.locator('meta[name="apple-mobile-web-app-title"]')).toHaveAttribute('content', 'Chores')
  await expect(page.locator('meta[name="apple-mobile-web-app-capable"]')).toHaveAttribute('content', 'yes')

  const res = await request.get(href!)
  expect(res.status()).toBe(200)
  const body = await res.body()
  expect(body.subarray(0, 8).toString('hex')).toBe('89504e470d0a1a0a')
  expect(body.readUInt32BE(16)).toBe(180)
  expect(body.readUInt32BE(20)).toBe(180)

  // the icon page renders as an image
  await page.goto(href!)
  await expect(page.locator('img')).toHaveCount(1)
})
