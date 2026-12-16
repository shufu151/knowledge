import { chromium, expect, test as baseTest } from '@playwright/test'

const cdpEndpoint = process.env.PLAYWRIGHT_CHROMIUM_CDP_ENDPOINT
const test = cdpEndpoint
  ? baseTest.extend({
      browser: async ({}, use) => {
        // Connect to a separately started browser when direct local launch fails.
        const browser = await chromium.connectOverCDP(cdpEndpoint)
        try {
          await use(browser)
        } finally {
          await browser.close()
        }
      },
    })
  : baseTest

test('login page validates registration confirmation and signs in', async ({ page }) => {
  const requests = []
  let registered = false
  page.on('request', request => {
    if (request.url().includes('/api/v1/auth/')) requests.push(request)
  })
  await page.route('**/api/v1/auth/register', async route => {
    registered = true
    await route.fulfill({ status: 201, contentType: 'application/json', body: JSON.stringify({ id: 'user-1', username: 'user1', admin: false }) })
  })
  await page.route('**/api/v1/auth/me', async route => {
    await route.fulfill({
      status: registered ? 200 : 401,
      contentType: 'application/json',
      body: JSON.stringify(registered ? { id: 'user-1', username: 'user1', admin: false } : { detail: '请先登录。' }),
    })
  })

  await page.goto('/')
  await page.getByRole('button', { name: '创建新用户' }).click()
  await page.getByPlaceholder('用户名，至少 3 个字符').fill('user1')
  await page.getByPlaceholder('密码，至少 8 个字符').fill('password-123')
  await page.getByPlaceholder('再次输入密码').fill('different-password')
  await page.getByRole('button', { name: '注册' }).click()
  await expect(page.getByText('两次输入的密码不一致。')).toBeVisible()
  expect(requests.some(request => request.url().endsWith('/auth/register'))).toBe(false)
  await page.getByRole('button', { name: '确定' }).click()

  await page.getByPlaceholder('再次输入密码').fill('password-123')
  await page.getByRole('button', { name: '注册' }).click()
  await expect(page.getByRole('heading', { name: '康尚知识问答助手' })).toBeVisible()
  expect(requests.some(request => request.url().endsWith('/auth/register'))).toBe(true)
})


test('workspace supports desktop chat and mobile navigation', async ({ page }) => {
  const errors = []
  page.on('pageerror', error => errors.push(error.message))
  const responses = {
    'auth/me': { id: 'user-1', username: 'user1', admin: false },
    models: { chat_models: [{ id: 'qwen', name: 'qwen-flash' }], reasoning_modes: ['simple'] },
    conversations: [],
    preferences: {},
    indexes: [{ id: 1, supported_file_types: ['.pdf'] }],
    'indexes/1/files': [{ id: 'guide', name: 'guide.pdf', owned_by_me: true, visibility: 'private', file_available: true }],
    'indexes/1/jobs': [],
  }
  await page.route('**/api/v1/**', async route => {
    const path = new URL(route.request().url()).pathname.split('/api/v1/')[1]
    if (path === 'conversations' && route.request().method() === 'POST') {
      return route.fulfill({ json: { id: 'chat-1', name: 'Untitled' } })
    }
    if (path === 'conversations/chat-1/chat/advanced') {
      const events = [
        ['token', '42 **mm**'],
        ['evidence', [{ file_id: 'guide', source: 'guide.pdf', page: 2, excerpt: '42 mm' }]],
        ['done', { message: '42 **mm**' }],
      ]
      return route.fulfill({
        contentType: 'text/event-stream',
        body: events.map(([name, data]) => `event: ${name}\ndata: ${JSON.stringify(data)}\n\n`).join(''),
      })
    }
    return route.fulfill({ json: responses[path] ?? null })
  })
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/chat')
  const sidebar = page.locator('#chat-history')
  const context = page.locator('#retrieval-panel')
  const composer = page.locator('.composer')
  await expect(sidebar).toBeVisible()
  await expect(context).toBeVisible()
  await expect(page.getByRole('combobox', { name: '聊天模型' })).toHaveValue('qwen')
  await sidebar.locator('.collapse').click()
  await expect(sidebar).toHaveClass(/collapsed/)
  await sidebar.locator('.collapse').click()
  const rightSeparator = await page.locator('.right-resizer').boundingBox()
  const initialWidth = (await context.boundingBox()).width
  await page.mouse.move(rightSeparator.x + 3, rightSeparator.y + 60)
  await page.mouse.down()
  await page.mouse.move(rightSeparator.x - 34, rightSeparator.y + 60)
  await page.mouse.up()
  expect((await context.boundingBox()).width).toBeGreaterThan(initialWidth)
  await composer.locator('textarea').fill('test question')
  await composer.locator('textarea').press('Enter')
  await expect(page.locator('.bubble.assistant strong')).toHaveText('mm')
  await page.locator('.evidence-card summary').click()
  await expect(page.locator('.evidence-card a')).toHaveAttribute('href', '/api/v1/indexes/1/files/guide/download')
  await expect(page.locator('.evidence-card blockquote')).toHaveText('42 mm')

  await page.setViewportSize({ width: 390, height: 844 })
  await expect(sidebar).toBeHidden()
  await expect(context).toBeHidden()
  await page.locator('[aria-controls="chat-history"]').click()
  await expect(sidebar).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(sidebar).toBeHidden()
  await page.locator('[aria-controls="retrieval-panel"]').click()
  await expect(context).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(context).toBeHidden()
  await page.getByRole('button', { name: '知识库', exact: true }).click()
  await expect(page).toHaveURL(/\/knowledge$/)
  await expect(page.getByRole('link', { name: 'guide.pdf' })).toBeVisible()
  await page.getByRole('button', { name: '设置', exact: true }).click()
  await expect(page).toHaveURL(/\/settings$/)
  await expect(page.locator('.settings-tabs')).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390)
  expect(errors).toEqual([])
})
