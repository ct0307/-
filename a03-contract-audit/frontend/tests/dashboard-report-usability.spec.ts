import { expect, test, type Page } from '@playwright/test'

const output = '../outputs/ui-improvement-20261103/dashboard-report-tests'
const contracts = [160, 161, 162].map((id, index) => ({
  id, filename: `范围合同${id}.docx`, contract_type: '采购合同', department: index === 0 ? '采购部' : '财务部',
  party_a: '合成测试甲方', subject: '测试设备', payment_terms: '验收后付款', amount: '待确认',
  risk_high: 1, risk_medium: 0, risk_low: 0, risk_total: 1,
  status: 'done', job_status: 'done', job_id: id, created_at: '2026-10-01T00:00:00',
}))
const tasks = contracts.map((contract, index) => ({
  id: `RC${contract.id}`, contract: contract.filename, contract_id: contract.id, risk_id: contract.id,
  risk: `付款期限待核对${contract.id}`, level: 'high', owner: 'business', status: '待处理',
  created: '2026-10-01', due: index === 0 ? '2099-01-01' : '2000-01-01',
  note: '明确付款期限', acceptance_criteria: '付款条件明确', contract_stage: 'unsigned', handling_method: 'revision',
  resolution: '', review_comment: '', version: 1,
}))

function snapshot(ids: number[]) {
  const rows = contracts.filter(contract => ids.includes(contract.id))
  const rectifications = tasks.filter(task => ids.includes(task.contract_id))
  return {
    report_id: `range-${ids.join('-')}`, generated_at: '2026-11-03T12:00:00Z', contract_ids: ids, contracts: rows,
    summary: { total: rows.length, completed: rows.length, review_required: 0, failed: 0, running: 0, unreviewed: 0, risks: rows.length, high: rows.length, medium: 0, low: 0, supported: 0 },
    risks: rows.map(contract => ({
      id: contract.id, contract_id: contract.id, filename: contract.filename, category: '付款风险', level: 'high', agent: 'legal',
      review_status: 'pending', original_text: '付款期限待核对', original_text_verified: false,
      risk_reason: '付款条件尚未确认', basis: '', suggestion: '人工核对付款条款', contract_evidence: [], rag_sources: [],
    })),
    matrix: { categories: ['付款风险'], rows: rows.map(contract => ({ contract_id: contract.id, filename: contract.filename, counts: [1] })) }, rectifications,
    operations: {
      metric_version: 'operations-test-v2', as_of_date: '2026-11-03', high_risk_contracts: rows.length,
      pending_risk_count: rows.length, overdue_count: rectifications.filter(task => task.due === '2000-01-01').length,
      unknown_due_count: 0, amount_note: '金额未统一核实，不汇总金额。',
      risk_count_basis: '跨专业问题尚未完成人工归并。', overdue_actions: [],
      departments: rows.map(contract => ({ department: contract.department, contract_count: 1, risk_count: 1, high_risk_contracts: 1, high_risk_rate: 1, contract_ids: [contract.id], high_risk_contract_ids: [contract.id] })),
    },
    notes: ['各合同最新审查任务；无高风险不等于合规确认。'],
  }
}

async function prepare(page: Page) {
  await page.addInitScript(() => {
    localStorage.setItem('token', 'dashboard-report-test')
    localStorage.setItem('username', 'legal')
    localStorage.setItem('role', 'legal')
  })
  await page.route('**/api/v1/**', route => {
    const pathname = new URL(route.request().url()).pathname
    if (pathname.endsWith('/contracts-metadata')) return route.fulfill({ json: contracts })
    if (pathname.endsWith('/reports/preview')) return route.fulfill({ json: snapshot(route.request().postDataJSON().contract_ids ?? contracts.map(contract => contract.id)) })
    if (pathname.endsWith('/rectifications')) return route.fulfill({ json: tasks })
    if (pathname.endsWith('/dashboard/summary')) return route.fulfill({ json: { total_contracts: 3, total_risks: 3, review_status: {}, contract_status: {} } })
    if (pathname.endsWith('/materials')) return route.fulfill({ json: [] })
    return route.fulfill({ json: [] })
  })
}

test('报表零逾期下钻保留当前合同，显示匹配的空态', async ({ page }) => {
  await prepare(page)
  await page.goto('/reports')
  await expect(page.getByTestId('preview-total')).toHaveText('3')
  await page.getByRole('button', { name: '选择合同', exact: true }).click()
  await page.getByRole('checkbox', { name: '选择 范围合同160.docx', exact: true }).check()
  await expect(page.getByTestId('preview-total')).toHaveText('1')
  await page.getByRole('button', { name: '逾期整改 0 项', exact: true }).click()
  await expect.poll(() => new URL(page.url()).searchParams.get('filter')).toBe('已逾期')
  expect(new URL(page.url()).searchParams.get('contract_ids')).toBe('160')
  expect(new URL(page.url()).searchParams.get('as_of')).toBe('2026-11-03')
  await expect(page.locator('.contract-scope')).toContainText('1 份合同')
  await expect(page.getByText('当前范围暂无逾期整改任务', { exact: true })).toBeVisible()
  await expect(page.locator('.task-row')).toHaveCount(0)
  await expect(page.locator('.attention-strip .metric').first()).toContainText('0')
})

for (const range of ['filtered', 'all'] as const) {
  test(`逾期下钻采用${range}快照范围，刷新保留且可明确清除`, async ({ page }) => {
    await prepare(page)
    await page.goto('/reports')
    await expect(page.getByTestId('preview-total')).toHaveText('3')
    await page.getByRole('button', { name: '选择合同', exact: true }).click()
    await page.getByLabel('负责部门').selectOption('财务部')
    await page.getByRole('radio', { name: '当前筛选结果' }).check()
    await expect(page.getByTestId('preview-total')).toHaveText('2')
    if (range === 'all') {
      await page.getByRole('radio', { name: '全部可见合同' }).check()
      await expect(page.getByTestId('preview-total')).toHaveText('3')
    }
    await page.getByRole('button', { name: '逾期整改 2 项', exact: true }).click()
    await expect.poll(() => new URL(page.url()).searchParams.get('filter')).toBe('已逾期')
    expect(new URL(page.url()).searchParams.get('contract_ids')).toBe(range === 'all' ? '160,161,162' : '161,162')
    await expect(page.locator('.task-row')).toHaveCount(2)
    await page.reload()
    await expect(page.locator('.task-row')).toHaveCount(2)
    await page.getByRole('button', { name: '未闭环', exact: true }).click()
    await expect(page.locator('.task-row')).toHaveCount(range === 'all' ? 3 : 2)
    await page.getByRole('button', { name: '清除合同范围', exact: true }).click()
    await expect(page).not.toHaveURL(/contract_ids=/)
    await expect(page.locator('.task-row')).toHaveCount(3)
  })
}

for (const ids of ['', 'invalid', '160,invalid']) {
  test(`合同范围参数${ids || '空值'}无效时不扩大到所有任务`, async ({ page }) => {
    await prepare(page)
    await page.goto(`/rectify?filter=已逾期&contract_ids=${encodeURIComponent(ids)}`)
    await expect(page.locator('.contract-scope')).toContainText('合同范围参数无效')
    await expect(page.locator('.task-row')).toHaveCount(0)
    await page.getByRole('button', { name: '清除合同范围', exact: true }).click()
    await expect(page.locator('.task-row')).toHaveCount(2)
  })
}

test('工作台我的待办与全部可见整改的名称、计数和空态一致', async ({ page }) => {
  await prepare(page)
  await page.goto('/dashboard')
  await expect(page.locator('.priority-row button').first()).toContainText('我的待办')
  await expect(page.locator('.priority-row button').first()).toContainText('0')
  await expect(page.locator('.todo-panel .panel-head')).toContainText('全部可见整改')
  await expect(page.locator('.todo-panel .count-badge')).toContainText('3 项')
  await expect(page.locator('.todo-item')).toHaveCount(3)
  await page.getByRole('group', { name: '工作台整改范围' }).getByRole('button', { name: '我的', exact: true }).click()
  await expect(page.locator('.todo-panel .panel-head')).toContainText('我的待办')
  await expect(page.locator('.todo-panel .count-badge')).toContainText('0 项')
  await expect(page.getByText('暂无需要我处理的整改项', { exact: true })).toBeVisible()
  await expect(page.locator('.todo-item')).toHaveCount(0)
  await page.getByRole('group', { name: '工作台整改范围' }).getByRole('button', { name: '全部可见', exact: true }).click()
  await page.locator('.todo-item').first().click()
  await expect(page).toHaveURL(/task=RC161/)
  await expect(page.getByText('RC161 · 待处理', { exact: true })).toBeVisible()
})

test('报表核心图表优先，口径折叠但核验边界常显', async ({ page }) => {
  await prepare(page)
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/reports')
  await expect(page.getByTestId('preview-total')).toHaveText('3')
  await expect(page.locator('.quality-note')).toContainText('零风险不等于合规确认')
  await expect(page.getByText('operations-test-v2', { exact: false })).not.toBeVisible()
  await expect(page.locator('.chart-grid')).toBeInViewport()
  const charts = await page.locator('.chart-grid').boundingBox()
  const departments = await page.locator('.department-summary').boundingBox()
  expect(charts!.y).toBeLessThan(departments!.y)
  await page.locator('.report-heading').scrollIntoViewIfNeeded()
  await page.screenshot({ path: `${output}/reports-desktop.png`, animations: 'disabled' })
  await page.setViewportSize({ width: 1024, height: 768 })
  const firstKpi = await page.locator('.kpi-row article').first().boundingBox()
  const lastKpi = await page.locator('.kpi-row article').last().boundingBox()
  expect(Math.abs(firstKpi!.y - lastKpi!.y)).toBeLessThan(2)
  await expect(page.locator('.chart-grid')).toBeInViewport()
  await page.screenshot({ path: `${output}/reports-tablet.png`, animations: 'disabled' })
  await page.getByText('查看报告范围与统计口径', { exact: true }).click()
  await expect(page.getByText('operations-test-v2', { exact: false })).toBeVisible()
  await page.getByText('查看报告范围与统计口径', { exact: true }).click()
  await page.setViewportSize({ width: 390, height: 844 })
  await expect(page.getByRole('button', { name: '导出 Excel', exact: true })).toBeVisible()
  expect((await page.getByRole('button', { name: '导出 Excel', exact: true }).boundingBox())!.height).toBeGreaterThanOrEqual(40)
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  await page.locator('.report-heading').scrollIntoViewIfNeeded()
  await page.screenshot({ path: `${output}/reports-mobile.png`, animations: 'disabled' })
  expect((await page.locator('.matrix-count').first().boundingBox())!.height).toBeGreaterThanOrEqual(40)
  await page.getByRole('button', { name: '选择合同', exact: true }).click()
  for (const control of [page.getByLabel('负责部门'), page.getByLabel('导入起日'), page.getByLabel('导入止日')]) {
    expect((await control.boundingBox())!.height).toBeGreaterThanOrEqual(40)
  }
  expect((await page.locator('.contract-check').first().boundingBox())!.height).toBeGreaterThanOrEqual(40)
  await page.getByLabel('负责部门').scrollIntoViewIfNeeded()
  await page.screenshot({ path: `${output}/reports-mobile-picker.png`, animations: 'disabled' })
})

test('手机预览失败保留合同范围，移除旧逾期入口并可重试恢复', async ({ page }) => {
  await prepare(page)
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto('/reports')
  await expect(page.getByTestId('preview-total')).toHaveText('3')
  await page.getByRole('button', { name: '选择合同', exact: true }).click()
  let failed = true
  await page.route('**/reports/preview', route => route.fulfill(failed
    ? { status: 503, json: { detail: '范围报表暂不可用，请重试' } }
    : { json: snapshot(route.request().postDataJSON().contract_ids) }))
  await page.getByRole('checkbox', { name: '选择 范围合同160.docx', exact: true }).check()
  await expect(page.getByText('范围报表暂不可用，请重试', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: '收起合同列表', exact: true }).click()
  await expect(page.locator('.scope-count')).toHaveText('已勾选合同 · 1 份')
  await expect(page.getByRole('button', { name: '导出 Excel', exact: true })).toBeDisabled()
  await expect(page.getByTestId('preview-total')).toHaveCount(0)
  await expect(page.getByRole('button', { name: /^逾期整改/ })).toHaveCount(0)
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  await page.getByText('范围报表暂不可用，请重试', { exact: true }).scrollIntoViewIfNeeded()
  await page.screenshot({ path: `${output}/reports-mobile-error.png`, animations: 'disabled' })
  failed = false
  await page.getByRole('button', { name: '刷新看板', exact: true }).click()
  await expect(page.getByTestId('preview-total')).toHaveText('1')
  await expect(page.getByText('范围报表暂不可用，请重试', { exact: true })).toHaveCount(0)
  await expect(page.getByRole('button', { name: '导出 Excel', exact: true })).toBeEnabled()
  await expect(page.getByRole('button', { name: '逾期整改 0 项', exact: true })).toBeVisible()
  await page.locator('.snapshot-heading').scrollIntoViewIfNeeded()
  await page.screenshot({ path: `${output}/reports-mobile-recovered.png`, animations: 'disabled' })
})

test.describe('报表统计日', () => {
  test.use({ timezoneId: 'America/Chicago' })

  test('跨日期下钻沿用服务端统计日，清除范围后恢复本地日期', async ({ page }) => {
    await prepare(page)
    await page.clock.setFixedTime(new Date('2026-11-03T12:00:00Z'))
    const datedTasks = tasks.map(task => task.contract_id === 160 ? { ...task, due: '2026-11-03' } : task)
    await page.route('**/rectifications', route => route.fulfill({ json: datedTasks }))
    await page.route('**/reports/preview', route => {
      const ids: number[] = route.request().postDataJSON().contract_ids ?? contracts.map(contract => contract.id)
      const report = snapshot(ids)
      report.operations.as_of_date = '2026-11-04'
      report.operations.overdue_count = datedTasks.filter(task => ids.includes(task.contract_id) && task.due < '2026-11-04').length
      return route.fulfill({ json: report })
    })
    await page.goto('/reports')
    await expect(page.getByTestId('preview-total')).toHaveText('3')
    await page.getByRole('button', { name: '选择合同', exact: true }).click()
    await page.getByRole('checkbox', { name: '选择 范围合同160.docx', exact: true }).check()
    await expect(page.getByTestId('preview-total')).toHaveText('1')
    await page.getByRole('button', { name: '逾期整改 1 项', exact: true }).click()
    await expect.poll(() => new URL(page.url()).searchParams.get('as_of')).toBe('2026-11-04')
    await expect(page.locator('.contract-scope')).toContainText('统计日 2026-11-04')
    await expect(page.locator('.task-row')).toHaveCount(1)
    await expect(page.locator('.task-row')).toContainText('RC160')
    await page.reload()
    await expect(page.locator('.task-row')).toHaveCount(1)
    await page.screenshot({ path: `${output}/rectify-statistics-date.png`, animations: 'disabled' })
    await page.getByRole('button', { name: '清除合同范围', exact: true }).click()
    await expect(page).not.toHaveURL(/as_of=|contract_ids=/)
    await expect(page.locator('.task-row')).toHaveCount(2)
    await page.goto('/rectify?filter=已逾期&contract_ids=160')
    await expect(page.locator('.task-row')).toHaveCount(0)
  })
})

for (const date of ['2026-02-30', '2026-13-01', '2026-2-03']) {
  test(`非法报表统计日${date}保持空态并可清除恢复`, async ({ page }) => {
    await prepare(page)
    await page.goto(`/rectify?filter=已逾期&contract_ids=161&as_of=${date}`)
    await expect(page.locator('.contract-scope')).toContainText('报表统计日无效')
    await expect(page.locator('.task-row')).toHaveCount(0)
    await page.getByRole('button', { name: '清除合同范围', exact: true }).click()
    await expect(page).not.toHaveURL(/as_of=|contract_ids=/)
    await expect(page.locator('.task-row')).toHaveCount(2)
  })
}
