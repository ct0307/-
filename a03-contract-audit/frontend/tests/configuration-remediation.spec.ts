import { expect, test, type Page } from '@playwright/test'

test.use({ timezoneId: 'Asia/Shanghai' })
test.setTimeout(20_000)

const card = { id: 'K01', title: '采购付款制度', cat: '风险规则', desc: '摘要：付款须核验凭证…', date: '2026-11-03', chips: [] }
const fullContent = '完整正文：付款须核验凭证，并确认验收记录、付款节点和审批责任。'

async function setup(page: Page, authenticated = true) {
  if (authenticated) {
    await page.addInitScript(() => {
      localStorage.setItem('token', 'configuration-fixture-token')
      localStorage.setItem('role', 'admin')
      localStorage.setItem('username', '配置回归测试员')
      localStorage.setItem('department', '管理部')
      localStorage.setItem('authorized_departments', '["管理部"]')
    })
  }
  await page.route('**/api/v1/**', async route => {
    const path = new URL(route.request().url()).pathname
    let json: unknown = []
    if (path.endsWith('/runtime/status')) json = { status: 'degraded', processing_mode: 'rules_fallback' }
    if (path.endsWith('/knowledge/cards')) json = { total: 1, page: 1, size: 24, items: [card] }
    if (path.endsWith('/knowledge/stats')) json = [{ cat: card.cat, count: 1 }]
    if (path.endsWith('/knowledge/1')) json = { id: 1, title: card.title, cat: card.cat, content: fullContent,
      date: card.date, trust_status: 'unverified', approval_version: 0, legal_article_id: null, embedding_status: 'ready' }
    if (path.endsWith('/admin/access-matrix')) json = { modules: [], roles: [] }
    await route.fulfill({ json })
  })
}

test('正文失败常显原因和重试，恢复完整正文后才允许复制', async ({ page }, testInfo) => {
  await setup(page)
  await page.setViewportSize({ width: 390, height: 844 })
  let failed = true
  await page.route('**/knowledge/1', async route => {
    if (failed) return route.fulfill({ status: 503, json: { detail: '正文服务暂不可用' } })
    await route.fallback()
  })
  await page.addInitScript(() => {
    Object.defineProperty(navigator, 'clipboard', { value: { writeText: async (text: string) => {
      document.documentElement.dataset.copiedText = text
    } } })
  })
  await page.goto('/knowledge')
  await page.getByRole('heading', { name: card.title, exact: true }).click()
  const dialog = page.getByRole('dialog', { name: card.title, exact: true })
  await expect(dialog.getByRole('alert')).toContainText('正文服务暂不可用')
  await expect(dialog.getByText('摘要预览', { exact: true })).toBeVisible()
  await expect(dialog.getByRole('button', { name: '复制条文', exact: true })).toBeDisabled()
  await page.screenshot({ path: testInfo.outputPath('knowledge-detail-error-390.png'), fullPage: true, animations: 'disabled' })
  failed = false
  await dialog.getByRole('button', { name: '重新加载正文', exact: true }).click()
  await expect(dialog.getByText(fullContent, { exact: true })).toBeVisible()
  await expect(dialog.getByRole('button', { name: '复制条文', exact: true })).toBeEnabled()
  await dialog.getByRole('button', { name: '复制条文', exact: true }).click()
  await expect(page.locator('html')).toHaveAttribute('data-copied-text', `${card.title}\n${fullContent}`)
})

test('空正文不能作为成功加载的条文复制', async ({ page }) => {
  await setup(page)
  await page.route('**/knowledge/1', route => route.fulfill({ json: {
    id: 1, title: card.title, cat: card.cat, content: '   ', trust_status: 'unverified', approval_version: 0,
  } }))
  await page.goto('/knowledge')
  await page.getByRole('button', { name: `查看${card.title}`, exact: true }).click()
  const dialog = page.getByRole('dialog', { name: card.title, exact: true })
  await expect(dialog.getByRole('alert')).toContainText('正文内容为空')
  await expect(dialog.getByRole('button', { name: '复制条文', exact: true })).toBeDisabled()
})

test('法律条次和已有主题突出显示，来源与入库日期保持清楚', async ({ page }, testInfo) => {
  await setup(page)
  await page.setViewportSize({ width: 390, height: 844 })
  await page.route('**/knowledge/cards**', route => route.fulfill({ json: { total: 1, page: 1, size: 24,
    items: [{ ...card, cat: '法律法规', title: '中华人民共和国民法典', desc: '第五百八十五条【违约金】当事人可以约定违约金。' }] } }))
  await page.goto('/knowledge')
  await expect(page.getByRole('heading', { name: '第五百八十五条 · 违约金', exact: true })).toBeVisible()
  await expect(page.getByText('中华人民共和国民法典', { exact: true })).toBeVisible()
  await expect(page.getByText('入库日期 2026-11-03', { exact: true })).toBeVisible()
  await page.screenshot({ path: testInfo.outputPath('knowledge-legal-card-390.png'), fullPage: true, animations: 'disabled' })
  const entry = page.getByRole('button', { name: '查看第五百八十五条 · 违约金', exact: true })
  await entry.focus()
  await entry.press('Space')
  await expect(page.getByRole('dialog', { name: '第五百八十五条 · 违约金', exact: true })).toBeVisible()
})

test('正文请求等待期间禁止复制，知识详情可用键盘进入', async ({ page }) => {
  await setup(page)
  let release: () => void = () => {}
  const pending = new Promise<void>(resolve => { release = resolve })
  await page.route('**/knowledge/1', async route => {
    await pending
    await route.fallback()
  })
  await page.goto('/knowledge')
  const entry = page.getByRole('button', { name: `查看${card.title}`, exact: true })
  await entry.focus()
  await entry.press('Enter')
  const dialog = page.getByRole('dialog', { name: card.title, exact: true })
  try {
    await expect(dialog.getByRole('button', { name: '复制条文', exact: true })).toBeDisabled()
  } finally { release() }
  await expect(dialog.getByRole('button', { name: '复制条文', exact: true })).toBeEnabled()
})

test('知识列表失败不能假装搜索为空，并保留搜索条件恢复', async ({ page }) => {
  await setup(page)
  let failed = true
  await page.route('**/knowledge/cards**', async route => {
    if (failed) return route.fulfill({ status: 503, json: { detail: '知识列表服务暂不可用' } })
    await route.fallback()
  })
  await page.goto('/knowledge')
  await expect(page.getByRole('heading', { name: '知识库加载失败', exact: true })).toBeVisible()
  await expect(page.getByText('未找到匹配的知识条目', { exact: true })).toHaveCount(0)
  await page.getByPlaceholder('搜索法规、条款、案例…').fill('付款')
  await expect(page.getByText('知识列表服务暂不可用', { exact: true })).toBeVisible()
  failed = false
  await page.getByRole('button', { name: '重新加载知识库', exact: true }).click()
  await expect(page.getByRole('heading', { name: card.title, exact: true })).toBeVisible()
  await expect(page.getByPlaceholder('搜索法规、条款、案例…')).toHaveValue('付款')
})

for (const scenario of [
  { title: '新增审查规则', field: '规则名称', path: '/rules', success: '已新增规则' },
  { title: '新增合同模板', field: '模板名称', path: '/templates', success: '已新增模板' },
]) {
  test(`${scenario.title}等待时阻止重复提交并保护弹窗`, async ({ page }, testInfo) => {
    await setup(page)
    await page.setViewportSize({ width: 390, height: 844 })
    let calls = 0
    let release: () => void = () => {}
    const pending = new Promise<void>(resolve => { release = resolve })
    await page.route(`**/api/v1${scenario.path}`, async route => {
      if (route.request().method() !== 'POST') return route.fallback()
      calls++
      await pending
      await route.fulfill({ json: { id: 'fixture-1', ...route.request().postDataJSON(), builtin: false } })
    })
    await page.goto('/rules')
    await page.getByRole('button', { name: scenario.title, exact: true }).click()
    const dialog = page.getByRole('dialog', { name: scenario.title, exact: true })
    expect(await dialog.evaluate(element => element.scrollWidth <= element.clientWidth && element.getBoundingClientRect().right <= window.innerWidth)).toBe(true)
    await dialog.getByLabel(scenario.field, { exact: true }).fill('合成回归条目')
    await page.screenshot({ path: testInfo.outputPath('configuration-form-390.png'), fullPage: true, animations: 'disabled' })
    const save = dialog.getByRole('button', { name: '保存', exact: true })
    // 同一事件循环触发两次，覆盖 Vue 尚未更新按钮禁用状态的窗口。
    await save.evaluate(element => {
      element.dispatchEvent(new MouseEvent('click', { bubbles: true }))
      element.dispatchEvent(new MouseEvent('click', { bubbles: true }))
    })
    try {
      await expect(save).toBeDisabled()
      await expect(dialog.getByRole('button', { name: '取消', exact: true })).toBeDisabled()
      await page.keyboard.press('Escape')
      await expect(dialog).toBeVisible()
      expect(calls).toBe(1)
    } finally { release() }
    await expect(dialog).not.toBeVisible()
    await expect(page.getByText(scenario.success, { exact: true })).toBeVisible()
  })
}

test('日志按本地日期包含首日和结束日整天，排除相邻日期', async ({ page }) => {
  await setup(page)
  await page.route('**/admin/audit-logs', route => route.fulfill({ json: [
    { id: 'L1', user: 'admin', role: 'admin', action: '前日操作', target: '', ip: '', time: '2026-11-02 23:59' },
    { id: 'L2', user: 'admin', role: 'admin', action: '首日操作', target: '', ip: '', time: '2026-11-03 00:00' },
    { id: 'L3', user: 'admin', role: 'admin', action: '结束日操作', target: '', ip: '', time: '2026-11-04 23:59' },
    { id: 'L4', user: 'admin', role: 'admin', action: '后日操作', target: '', ip: '', time: '2026-11-05 00:00' },
  ] }))
  await page.goto('/admin')
  await page.getByRole('tab', { name: '操作审计日志', exact: true }).click()
  const from = page.getByPlaceholder('开始日期', { exact: true })
  await from.fill('2026-11-03')
  await page.getByPlaceholder('结束日期', { exact: true }).fill('2026-11-04')
  await page.getByPlaceholder('结束日期', { exact: true }).press('Enter')
  await page.getByRole('heading', { level: 1 }).click()
  await expect(page.getByText('首日操作', { exact: true })).toBeVisible()
  await expect(page.getByText('结束日操作', { exact: true })).toBeVisible()
  await expect(page.getByText('前日操作', { exact: true })).toHaveCount(0)
  await expect(page.getByText('后日操作', { exact: true })).toHaveCount(0)
})

for (const scenario of [
  { status: 503, detail: '登录服务暂不可用，请稍后重试', expected: '登录服务暂不可用，请稍后重试' },
  { status: 401, detail: '凭据无效', expected: '用户名或密码错误，请检查后重试' },
]) {
  test(`登录${scenario.status}错误准确反馈并保留输入`, async ({ page }, testInfo) => {
    await setup(page, false)
    await page.route('**/auth/login', route => route.fulfill({ status: scenario.status, json: { detail: scenario.detail } }))
    await page.goto('/login')
    await page.getByPlaceholder('用户名', { exact: true }).fill('fixture-user')
    await page.getByPlaceholder('密码', { exact: true }).fill('fixture-password')
    await page.getByRole('button', { name: '登 录', exact: true }).click()
    await expect(page.getByRole('alert')).toContainText(scenario.expected)
    await expect(page.getByLabel('用户名', { exact: true })).toHaveValue('fixture-user')
    await expect(page.getByLabel('密码', { exact: true })).toHaveValue('fixture-password')
    if (scenario.status === 503) await page.screenshot({ path: testInfo.outputPath('login-service-error.png'), fullPage: true, animations: 'disabled' })
  })
}

test('登录网络断开提示连接问题，保留标签和输入供重试', async ({ page }) => {
  await setup(page, false)
  await page.route('**/auth/login', route => route.abort('connectionrefused'))
  await page.goto('/login')
  await page.getByLabel('用户名', { exact: true }).fill('fixture-user')
  await page.getByLabel('密码', { exact: true }).fill('fixture-password')
  await page.getByLabel('密码', { exact: true }).press('Enter')
  await expect(page.getByRole('alert')).toContainText('网络异常，无法连接到服务器')
  await expect(page.getByRole('button', { name: '登 录', exact: true })).toBeEnabled()
})
