import { expect, test, type Page } from '@playwright/test'

const risks = [
  { id: 901, agent: 'legal', level: 'high', category: '违约责任分析',
    original_text: '乙方逾期交付无需承担违约责任。',
    risk_reason: '乙方逾期交付被约定免责，可能导致甲方难以追偿。请结合原文核对。',
    basis: '无可靠检索依据，请人工复核', suggestion: '明确交付责任',
    tier: 'red', confidence: 80, review_status: 'to_modify',
    evidence_status: 'partially_supported', original_text_verified: true,
    support_relation_status: 'unclear', rag_sources: [], evidence_ids: [],
  },
  { id: 902, agent: 'finance', level: 'high', category: '违约责任分析',
    original_text: '逾期付款按合同总价每日5%计收违约金。',
    risk_reason: '逾期付款按合同总价每日5%计收违约金，可能形成较高负担。',
    basis: '', suggestion: '核对违约金口径', tier: 'red', confidence: 70,
    review_status: 'pending', evidence_status: 'unclear', original_text_verified: null,
    support_relation_status: 'unclear', rag_sources: [],
  },
]

async function prepare(page: Page, options: { empty?: boolean; suffix?: string; statusError?: boolean } = {}) {
  await page.addInitScript(({ empty }) => {
    localStorage.setItem('token', 'test-token')
    localStorage.setItem('role', 'legal')
    localStorage.setItem('username', 'legal')
    localStorage.setItem('department', '法务部')
    localStorage.setItem('authorized_departments', JSON.stringify(['法务部']))
    if (!empty) localStorage.setItem('qijian-completed-audit', JSON.stringify({
      owner: 'legal', contractId: 901, filename: '第一批审查示例.pdf', jobId: 9901,
    }))
  }, { empty: !!options.empty })
  await page.route('**/api/v1/**', async route => {
    const path = new URL(route.request().url()).pathname
    let body: unknown = []
    if (path.endsWith('/runtime/status')) body = { status: 'online' }
    else if (path.endsWith('/contracts/901/audit-status')) {
      if (options.statusError) return route.fulfill({ status: 503, json: { detail: '审查状态暂不可用' } })
      body = { contract_id: 901, job_id: 9901, status: 'review_required',
        risk_count: risks.length, requires_review: true, review_reason: '请核验依据', cross_checks: [] }
    } else if (path.endsWith('/contracts/901/risks')) body = risks
    else if (path.endsWith('/contracts/901/sign-date')) body = {
      contract_id: 901, contract_type: '技术服务合同', sign_date: '2026-11-03',
      confirmed: true, confirmed_by_name: '测试人员', audit_invalidated: false,
    }
    else if (path.endsWith('/handoffs')) body = { state: 'NO_DATA', items: [] }
    await route.fulfill({ status: 200, json: body })
  })
  await page.goto(`/audit${options.suffix || ''}`)
}

for (const width of [390, 1280, 1440]) {
  test(`恢复结果优先展示具体风险，空收件箱不占首屏 ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: width === 390 ? 844 : width === 1280 ? 720 : 900 })
    const errors: string[] = []
    page.on('pageerror', error => errors.push(error.message))
    await prepare(page)
    await expect(page.getByRole('tab', { name: '审查结果' })).toHaveAttribute('aria-selected', 'true')
    await expect(page.getByText('收件箱为空', { exact: true })).not.toBeVisible()
    const firstRisk = page.locator('.risk-card').filter({ hasText: risks[0].risk_reason })
    await expect(firstRisk.getByRole('heading', { name: risks[0].category, exact: true })).toBeInViewport()
    await expect(firstRisk.getByText(risks[0].risk_reason, { exact: true })).toBeInViewport()
    await expect(page.getByText(risks[1].risk_reason, { exact: true })).toBeVisible()
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
    expect(errors).toEqual([])
    await page.screenshot({ animations: 'disabled', path: test.info().outputPath('audit-results.png') })
  })
}

test('页签切换和刷新保留选择及同一份审查结果', async ({ page }) => {
  await prepare(page)
  await page.locator('summary').filter({ hasText: '合同信息与签订日期' }).click()
  await page.getByLabel('签订日期', { exact: true }).fill('2026-11-02')
  await page.getByRole('tab', { name: '待审合同' }).click()
  await expect(page).toHaveURL(/view=inbox/)
  await expect(page.getByText('收件箱为空', { exact: true })).toBeVisible()
  await page.getByRole('tab', { name: '审查结果' }).click()
  await expect(page.getByLabel('签订日期', { exact: true })).toHaveValue('2026-11-02')
  await page.getByRole('tab', { name: '待审合同' }).click()
  await page.reload()
  await expect(page.getByRole('tab', { name: '待审合同' })).toHaveAttribute('aria-selected', 'true')
  await page.getByRole('tab', { name: '审查结果' }).click()
  await expect(page.getByRole('heading', { name: '第一批审查示例.pdf', exact: true })).toBeVisible()
  await page.getByRole('tab', { name: '交接记录' }).click()
  await expect(page.getByText('收件箱为空', { exact: true })).not.toBeVisible()
})

for (const width of [390, 1280, 1440]) {
test(`没有历史结果时进入收件箱，结果空状态提供返回入口 ${width}px`, async ({ page }) => {
  await page.setViewportSize({ width, height: width === 390 ? 844 : width === 1280 ? 720 : 900 })
  await prepare(page, { empty: true })
  await expect(page.getByRole('tab', { name: '待审合同' })).toHaveAttribute('aria-selected', 'true')
  await page.getByRole('tab', { name: '审查结果' }).click()
  await expect(page.getByText('暂无审查结果', { exact: true })).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  await page.screenshot({ animations: 'disabled', path: test.info().outputPath('audit-empty.png') })
  await page.getByRole('button', { name: '添加合同开始审查', exact: true }).click()
  await expect(page.getByText('收件箱为空', { exact: true })).toBeVisible()
})
}

test('列表与详情均不将缺失来源描述为可信，人工处理独立于证据核验', async ({ page }) => {
  await prepare(page)
  const card = page.locator('.risk-card').filter({ hasText: '乙方逾期交付被约定免责' })
  await expect(card.getByText('无可回读资料', { exact: true })).toBeVisible()
  await expect(card.getByText('待核验', { exact: true })).toBeVisible()
  await expect(card.locator('.evidence-status').getByText('需修改', { exact: true })).toBeVisible()
  await card.click()
  const drawer = page.getByRole('dialog', { name: '风险复核' })
  await expect(drawer.getByText('无可回读资料', { exact: true })).toBeVisible()
  await expect(drawer.getByText('已检索可信来源', { exact: false })).toHaveCount(0)
  await expect(drawer.getByText('依据与原文已核验', { exact: true })).toHaveCount(0)
})

for (const width of [390, 1280, 1440]) {
test(`指定合同读取失败时仍在结果页展示错误与恢复方向 ${width}px`, async ({ page }) => {
  await page.setViewportSize({ width, height: width === 390 ? 844 : width === 1280 ? 720 : 900 })
  await prepare(page, { empty: true, suffix: '?contractId=901&filename=状态测试.pdf', statusError: true })
  await expect(page.getByRole('tab', { name: '审查结果' })).toHaveAttribute('aria-selected', 'true')
  await expect(page.getByText(/状态读取失败/)).toBeVisible()
  await expect(page.getByRole('link', { name: '前往审查记录重试' })).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  await page.screenshot({ animations: 'disabled', path: test.info().outputPath('audit-error.png') })
})
}

test('工作区页签支持方向键和首尾键切换及焦点跟随', async ({ page }) => {
  await prepare(page)
  const resultsTab = page.getByRole('tab', { name: '审查结果' })
  await resultsTab.focus()
  await resultsTab.press('ArrowRight')
  const handoffTab = page.getByRole('tab', { name: '交接记录' })
  await expect(handoffTab).toBeFocused()
  await expect(handoffTab).toHaveAttribute('aria-selected', 'true')
  await handoffTab.press('Home')
  await expect(page.getByRole('tab', { name: '待审合同' })).toBeFocused()
  await page.getByRole('tab', { name: '待审合同' }).press('End')
  await expect(handoffTab).toBeFocused()
})
