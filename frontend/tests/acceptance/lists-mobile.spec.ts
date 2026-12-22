import { expect, test } from '@playwright/test'

const LONG = 'Organic boneless skinless chicken thighs, family pack'

test.describe('lists on a phone', () => {
  let list: string

  test.beforeEach(async ({ page, request }) => {
    list = `Mobile ${Date.now()}`
    expect((await request.post('/api/lists', { data: { name: list } })).ok()).toBeTruthy()
    for (const item of ['Milk', LONG]) {
      const res = await request.post(`/api/lists/${encodeURIComponent(list)}/items`, { data: { item } })
      expect(res.ok()).toBeTruthy()
    }
    await page.goto('/lists')
  })

  test.afterEach(async ({ request }) => {
    await request.delete(`/api/lists/${encodeURIComponent(list)}`)
  })

  const itemNames = async (request: import('@playwright/test').APIRequestContext) => {
    const all: { name: string; items: { name: string }[] }[] = await (await request.get('/api/lists')).json()
    return all.find((l) => l.name === list)?.items.map((i) => i.name)
  }

  test('long item names are shown in full', async ({ page }) => {
    const card = page.locator('[data-slot=card]', { hasText: list })
    const label = card.locator('label', { hasText: LONG })
    await expect(label).toBeVisible()
    expect(await label.evaluate((el) => el.scrollWidth <= el.clientWidth && el.clientWidth > 200)).toBe(true)
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true)
  })

  test('the actions menu moves, renames, picks a photo and removes', async ({ page, request }) => {
    const card = page.locator('[data-slot=card]', { hasText: list })
    const act = async (item: string, action: string) => {
      await card.getByRole('button', { name: `Actions for ${item}` }).click()
      await page.getByRole('menuitem', { name: action }).click()
    }

    await act(LONG, 'Move up')
    await expect.poll(() => itemNames(request)).toEqual([LONG, 'Milk'])

    const chooser = page.waitForEvent('filechooser')
    await act('Milk', 'Add photo')
    await chooser

    await act('Milk', 'Rename')
    const input = card.locator('form input').first()
    await expect(input).toBeFocused()
    await input.fill('Oat milk')
    await input.press('Enter')
    await expect.poll(() => itemNames(request)).toEqual([LONG, 'Oat milk'])

    await act(LONG, 'Remove')
    await expect.poll(() => itemNames(request)).toEqual(['Oat milk'])
  })
})
