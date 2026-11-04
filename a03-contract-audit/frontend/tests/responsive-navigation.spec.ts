import { expect, test, type Page } from '@playwright/test'

async function prepareNavigation(page: Page, summaryFailed = false) {
  await page.addInitScript(() => {
    localStorage.setItem('token', 'navigation-test')
    localStorage.setItem('username', 'admin')
    localStorage.setItem('role', 'admin')
  })
  await page.route('**/api/v1/**', async route => {
    const path = new URL(route.request().url()).pathname
    if (path.endsWith('/dashboard/summary')) {
      return route.fulfill(summaryFailed
        ? { status: 503, json: { detail: '合成测试：汇总暂不可用' } }
        : { json: { total_contracts: 0, total_risks: 0, review_status: {}, contract_status: {} } })
    }
    return route.fulfill({ json: path.endsWith('/runtime/status')
      ? { status: 'online', checked_at: new Date().toISOString(), processing_mode: 'rules_fallback' }
      : [] })
  })
}

async function expectNoHorizontalOverflow(page: Page) {
  expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(0)
}

for (const viewport of [
  { width: 390, height: 844 },
  { width: 768, height: 768 },
  { width: 1024, height: 768 },
  { width: 1180, height: 768 },
  { width: 1280, height: 720 },
]) {
  test(`${viewport.width}px 导航不挤走业务首屏且没有横向溢出`, async ({ page }) => {
    await page.setViewportSize(viewport)
    await prepareNavigation(page)
    await page.goto('/dashboard')
    await expect(page.getByRole('heading', { name: '工作台', exact: true })).toBeVisible()
    const content = await page.locator('main.shell-content').boundingBox()
    expect(content?.y).toBeLessThanOrEqual(120)
    expect(content?.height).toBeGreaterThan(300)
    await expectNoHorizontalOverflow(page)
    if (viewport.width <= 1180) {
      await expect(page.getByRole('button', { name: '打开导航菜单', exact: true })).toBeVisible()
      await expect(page.locator('#app-sidebar')).toHaveAttribute('inert')
      await expect.poll(async () => {
        const sidebar = await page.locator('#app-sidebar').boundingBox()
        return sidebar ? sidebar.x + sidebar.width : Infinity
      }).toBeLessThanOrEqual(1)
    } else {
      await expect(page.getByRole('button', { name: '打开导航菜单', exact: true })).toHaveCount(0)
      await expect(page.getByRole('menuitem', { name: '工作台', exact: true })).toBeVisible()
    }
    await page.screenshot({ path: test.info().outputPath(`navigation-${viewport.width}.png`), animations: 'disabled' })
  })
}

for (const width of [390, 1024, 1180]) {
  test(`${width}px 抽屉隔离背景、约束 Tab 并在 Escape 后恢复焦点`, async ({ page }) => {
    await page.setViewportSize({ width, height: 768 })
    await prepareNavigation(page)
    await page.goto('/dashboard')
    const opener = page.getByRole('button', { name: '打开导航菜单', exact: true })
    await opener.click()
    const sidebar = page.locator('#app-sidebar')
    await expect(sidebar).toContainText('工作台')
    await expect(page.locator('.shell-main')).toHaveAttribute('inert')
    await expect(sidebar).toHaveAttribute('role', 'dialog')
    await expect(sidebar).toHaveAttribute('aria-modal', 'true')
    await expect.poll(() => page.evaluate(() => document.body.style.overflow)).toBe('hidden')
    await expect.poll(() => sidebar.evaluate(element => element.contains(document.activeElement))).toBe(true)
    await page.locator('.theme-trigger').evaluate((element: HTMLElement) => element.focus())
    expect(await sidebar.evaluate(element => element.contains(document.activeElement))).toBe(true)
    for (const key of ['Tab', 'Shift+Tab']) {
      for (let step = 0; step < 8; step++) {
        await page.keyboard.press(key)
        expect(await sidebar.evaluate(element => element.contains(document.activeElement))).toBe(true)
      }
    }
    const closeButton = sidebar.getByRole('button', { name: '关闭导航菜单', exact: true })
    const closeBox = await closeButton.boundingBox()
    expect(closeBox?.height).toBeGreaterThanOrEqual(40)
    const menuBox = await sidebar.getByRole('menuitem', { name: '工作台', exact: true }).boundingBox()
    expect(menuBox?.height).toBeGreaterThanOrEqual(40)
    await expectNoHorizontalOverflow(page)
    await page.keyboard.press('Escape')
    await expect(opener).toBeFocused()
    await expect(page.locator('.shell-main')).not.toHaveAttribute('inert')
    await expect(sidebar).toHaveAttribute('inert')
    await expect.poll(() => page.evaluate(() => document.body.style.overflow)).toBe('')
  })
}

test('导航到当前页、其他页、点击遮罩和关闭按钮均关闭抽屉并恢复焦点', async ({ page }) => {
  await page.setViewportSize({ width: 1024, height: 768 })
  await prepareNavigation(page)
  await page.goto('/dashboard')
  const opener = page.getByRole('button', { name: '打开导航菜单', exact: true })
  for (const destination of ['工作台', '审查记录']) {
    await opener.click()
    await page.getByRole('menuitem', { name: destination, exact: true }).click()
    await expect(opener).toBeFocused()
    await expect(page.locator('#app-sidebar')).toHaveAttribute('inert')
  }
  await expect(page).toHaveURL(/\/history$/)
  await opener.click()
  await page.getByRole('button', { name: '关闭导航菜单', exact: true }).click()
  await expect(opener).toBeFocused()
  await opener.click()
  await page.locator('.mobile-backdrop').click({ position: { x: 900, y: 200 } })
  await expect(opener).toBeFocused()
})

test('桌面折叠状态在中等抽屉模式独立保留，短屏导航可滚动', async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 720 })
  await prepareNavigation(page)
  await page.goto('/dashboard')
  await page.getByRole('button', { name: '收起侧栏', exact: true }).click()
  await expect(page.locator('#app-sidebar')).toHaveClass(/is-collapsed/)
  await page.setViewportSize({ width: 1024, height: 500 })
  await page.getByRole('button', { name: '打开导航菜单', exact: true }).click()
  await expect(page.locator('#app-sidebar')).not.toHaveClass(/is-collapsed/)
  const nav = page.locator('#app-sidebar .nav')
  expect(await nav.evaluate(element => element.scrollHeight > element.clientHeight)).toBe(true)
  await page.getByRole('menuitem', { name: '权限与审计', exact: true }).click()
  await expect(page).toHaveURL(/\/admin$/)
  await page.getByRole('button', { name: '打开导航菜单', exact: true }).click()
  await page.setViewportSize({ width: 1280, height: 720 })
  await expect(page.locator('.shell-main')).not.toHaveAttribute('inert')
  await expect.poll(() => page.evaluate(() => document.body.style.overflow)).toBe('')
  await expect(page.locator('#app-sidebar')).toHaveClass(/is-collapsed/)
  await expect(page.getByRole('button', { name: '展开侧栏', exact: true })).toBeVisible()
  await expectNoHorizontalOverflow(page)
})

test('空状态和加载失败时，中等宽度仍可进入导航与重试', async ({ page }) => {
  await page.setViewportSize({ width: 1024, height: 768 })
  await prepareNavigation(page, true)
  await page.goto('/dashboard')
  await expect(page.getByText('看板加载失败', { exact: true })).toBeVisible()
  await expect(page.getByRole('button', { name: '重新加载', exact: true })).toBeVisible()
  await page.getByRole('button', { name: '打开导航菜单', exact: true }).click()
  await page.getByRole('menuitem', { name: '审查记录', exact: true }).click()
  await expect(page).toHaveURL(/\/history$/)
  await expect(page.getByRole('button', { name: '打开导航菜单', exact: true })).toBeFocused()
  await expectNoHorizontalOverflow(page)
})

test('抽屉内用户菜单可操作，焦点仍留在导航内', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 768 })
  await prepareNavigation(page)
  await page.goto('/dashboard')
  await page.getByRole('button', { name: '打开导航菜单', exact: true }).click()
  const sidebar = page.locator('#app-sidebar')
  await sidebar.getByRole('button', { name: '切换演示视角或退出登录', exact: true }).click()
  const logout = sidebar.getByRole('menuitem', { name: '退出登录', exact: true })
  await expect(logout).toBeVisible()
  await logout.focus()
  await page.keyboard.press('Tab')
  expect(await sidebar.evaluate(element => element.contains(document.activeElement))).toBe(true)
  await page.keyboard.press('Escape')
  await expect(page.getByRole('button', { name: '打开导航菜单', exact: true })).toBeFocused()
})
