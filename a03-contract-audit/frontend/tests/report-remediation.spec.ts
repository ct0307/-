import { expect, test, type Page } from '@playwright/test'
import { mkdirSync, writeFileSync } from 'node:fs'

const output = '../outputs/report-remediation-20261103/frontend'

function contracts(count = 2) {
  return Array.from({ length: count }, (_, i) => ({
    id: i + 1, filename: '同名采购合同.docx', contract_type: '采购合同', department: `部门${String(i + 1).padStart(2, '0')}`,
    party_a: '测试甲方', subject: '设备采购', payment_terms: '验收后付款', amount: '待确认',
    risk_high: 1, risk_medium: 0, risk_low: 0, risk_total: 1,
    status: 'done', job_status: 'done', job_id: i + 10, created_at: '2026-11-03T23:30:00',
  }))
}

function snapshot(rows = contracts(), noRisk = false) {
  return {
    report_id: `scope-${rows.map(c => c.id).join('-')}`, generated_at: '2026-11-03T23:30:00',
    contract_ids: rows.map(c => c.id), contracts: rows,
    summary: { total: rows.length, completed: rows.filter(c => c.job_status === 'done').length, review_required: 0, failed: 0, running: 0,
      unreviewed: rows.filter(c => c.job_status === 'unreviewed').length, risks: noRisk ? 0 : rows.length, high: noRisk ? 0 : rows.length, medium: 0, low: 0, supported: 0 },
    risks: noRisk ? [] : rows.map(c => ({ id: c.id, contract_id: c.id, filename: c.filename, category: '付款风险', level: 'high', agent: 'legal',
      original_text: '付款期限待核对', risk_reason: '付款条件尚未确认', basis: '', suggestion: '人工核对付款条款',
      original_text_verified: false, contract_evidence: [], rag_sources: [], evidence_status: 'unclear', review_status: 'pending',
      decision_trace: { human_review: { operator_id: 3, reviewed_at: '2026-11-03T23:30:00', reason: '核对完成' } },
    })),
    matrix: { categories: noRisk ? [] : ['付款风险'], rows: noRisk ? [] : rows.map(c => ({ contract_id: c.id, filename: c.filename, counts: [1] })) },
    rectifications: rows.slice(0, 2).map((c, i) => ({ id: i + 12, contract_id: c.id, contract: c.filename, risk_id: 100 + c.id,
      risk: '补充付款期限', owner: '负责人', due: '2026-11-10', status: '待处理', source_scope: i ? 'historical' : 'current', audit_job_id: i + 30, audit_generation: i + 1 })),
    notes: [],
  }
}

// 仅供隔离验收服务回放，生产页面不增加演示入口。
mkdirSync(output, { recursive: true })
const zeroRows = contracts().map(c => ({ ...c, risk_high: 0, risk_total: 0 }))
const unreviewedRows = zeroRows.map(c => ({ ...c, job_status: 'unreviewed' }))
const datedRows = contracts(4)
datedRows[1]!.created_at = '2026-11-04T00:30:00+08:00'
datedRows[2]!.created_at = '2026-02-30T23:30:00'
datedRows[3]!.created_at = '2026-11-03'
writeFileSync(`${output}/browser-fixtures.json`, JSON.stringify({
  normal: { contracts: contracts(), snapshot: snapshot() },
  departments25: { contracts: contracts(25), snapshot: snapshot(contracts(25)) },
  zero: { contracts: zeroRows, snapshot: snapshot(zeroRows, true) },
  unreviewed: { contracts: unreviewedRows, snapshot: snapshot(unreviewedRows, true) },
  dates: { contracts: datedRows, snapshot: snapshot(datedRows) },
  empty: { contracts: [], snapshot: snapshot([], true) },
}, null, 2), 'utf8')

async function prepare(page: Page, rows = contracts(), noRisk = false) {
  const requests: Array<number[] | null> = []
  await page.addInitScript(() => {
    localStorage.setItem('token', 'test-token')
    localStorage.setItem('role', 'legal')
    localStorage.setItem('username', 'legal')
    localStorage.setItem('department', '部门01')
  })
  await page.route('**/api/v1/**', route => {
    const path = new URL(route.request().url()).pathname
    if (path.endsWith('/contracts-metadata')) return route.fulfill({ json: rows })
    if (path.endsWith('/preview')) {
      const ids = route.request().postDataJSON().contract_ids
      requests.push(ids)
      return route.fulfill({ json: snapshot(ids ? rows.filter(c => ids.includes(c.id)) : rows, noRisk) })
    }
    if (path.endsWith('/export')) return route.fulfill({ body: '测试导出', contentType: 'application/octet-stream' })
    if (path.endsWith('/rectifications')) return route.fulfill({ json: [] })
    return route.fulfill({ json: [] })
  })
  await page.goto('/reports')
  await expect(page.getByTestId('preview-total')).toHaveText(String(rows.length))
  return requests
}

test('未审查的零风险显示解释性空态，不绘制等分扇区', async ({ page }) => {
  await prepare(page, contracts().map(c => ({ ...c, job_status: 'unreviewed', risk_total: 0, risk_high: 0 })), true)
  const card = page.locator('.chart-grid .el-card').nth(1)
  await expect(card.getByText('当前范围尚未完成审查，暂无风险分布', { exact: true })).toBeVisible()
  await expect(card.locator('canvas')).toHaveCount(0)
  await expect(page.locator('.quality-note')).toContainText('零风险不等于合规确认')
  await card.locator('summary').focus()
  await page.keyboard.press('Enter')
  await expect(card.getByRole('table', { name: '风险等级数据' })).toBeVisible()
  await expect(card.getByRole('row', { name: '高风险 0' })).toBeVisible()
})

test('已完成审查的零风险与未审查空态区分，手机不溢出', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await prepare(page, contracts().map(c => ({ ...c, risk_total: 0, risk_high: 0 })), true)
  await expect(page.getByText('当前审查未发现风险条款', { exact: true })).toBeVisible()
  await expect(page.locator('.chart-grid .el-card').nth(1).locator('canvas')).toHaveCount(0)
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  await page.screenshot({ path: `${output}/zero-risk-mobile.png`, animations: 'disabled' })
})

for (const timezoneId of ['America/Chicago', 'Asia/Tokyo']) {
  test.describe(`北京时间不受浏览器 ${timezoneId} 影响`, () => {
    test.use({ timezoneId })
    test('无时区当UTC；列表、筛选、累计趋势和核验时间一致，非法日期不伪造', async ({ page }) => {
      const rows = contracts(4)
      rows[1]!.created_at = '2026-11-04T00:30:00+08:00'
      rows[2]!.created_at = '2026-02-30T23:30:00'
      rows[3]!.created_at = '2026-11-03'
      await prepare(page, rows)
      await expect(page.locator('.snapshot-heading')).toContainText('2026-11-04 07:30:00（北京时间）')
      await page.getByRole('button', { name: '选择合同', exact: true }).click()
      await expect(page.locator('.contract-picker tbody tr').first()).toContainText('2026-11-04')
      await expect(page.locator('.contract-picker tbody tr').nth(2)).toContainText('日期无效')
      await expect(page.locator('.contract-picker tbody tr').nth(3)).toContainText('2026-11-03')
      const trend = page.locator('.chart-grid .el-card').first()
      await trend.locator('summary').click()
      await expect(trend.getByRole('row', { name: '2026-11-03 1 1 1' })).toBeVisible()
      await expect(trend.getByRole('row', { name: '2026-11-04 3 3 3' })).toBeVisible()
      await expect(trend).toContainText('1 份合同导入日期缺失或无效，未计入日期分布')
      await page.getByLabel('导入起日', { exact: true }).fill('2026-11-04')
      await page.getByLabel('导入止日', { exact: true }).fill('2026-11-04')
      await page.getByRole('radio', { name: '当前筛选结果' }).check()
      await expect(page.getByTestId('preview-total')).toHaveText('2')
      await page.getByRole('button', { name: '查看证据', exact: true }).click()
      await expect(page.locator('.risk-evidence').first()).toContainText('2026-11-04 07:30:00（北京时间）')
    })
  })
}

test('四个图表有键盘可展开的实数与说明，25部门有完整可读数据', async ({ page }) => {
  await prepare(page, contracts(25))
  const cards = page.locator('.chart-grid .el-card')
  await expect(cards.locator('details summary')).toHaveCount(4)
  for (let i = 0; i < 4; i++) {
    await cards.nth(i).locator('summary').focus()
    await page.keyboard.press('Enter')
    await expect(cards.nth(i).getByRole('table')).toBeVisible()
    await expect(cards.nth(i).locator('.chart-explanation')).not.toBeEmpty()
  }
  const departments = cards.nth(2)
  await expect(departments.getByRole('table').locator('tbody tr')).toHaveCount(25)
  await expect(departments.getByRole('row', { name: '部门25 1' })).toBeVisible()
  const viewport = departments.locator('.chart-scroll')
  expect(await viewport.evaluate(el => el.scrollHeight > el.clientHeight)).toBe(true)
  await viewport.focus()
  await page.keyboard.press('End')
  await departments.scrollIntoViewIfNeeded()
  await page.screenshot({ path: `${output}/departments-25.png`, animations: 'disabled' })
  await page.setViewportSize({ width: 390, height: 844 })
  await expect(departments.getByRole('table').locator('tbody tr')).toHaveCount(25)
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  await departments.scrollIntoViewIfNeeded()
  await page.screenshot({ path: `${output}/departments-25-mobile.png`, animations: 'disabled' })
})

test('同名合同整改显示C/R/整改编号与当前历史来源，可直接进入具体任务', async ({ page }) => {
  await prepare(page)
  const section = page.locator('.rectification-panel')
  await expect(section).toContainText('C1 · 同名采购合同.docx')
  await expect(section).toContainText('C2 · 同名采购合同.docx')
  await expect(section).toContainText('R101 · RC012')
  await expect(section).toContainText('R102 · RC013')
  await expect(section).toContainText('当前审查')
  await expect(section).toContainText('历史审查')
  await section.getByRole('button', { name: '查看整改 RC013', exact: true }).click()
  await expect.poll(() => new URL(page.url()).searchParams.get('task')).toBe('RC013')
  await expect(page).toHaveURL(/\/rectify\?/)
})

test('导出默认完整证据，摘要沿用同一已选范围和快照，文件名可区分', async ({ page }) => {
  const previews = await prepare(page)
  await expect(page.getByLabel('导出内容', { exact: true })).toHaveValue('full')
  await page.getByRole('button', { name: '选择合同', exact: true }).click()
  await page.locator('input[data-contract-id="2"]').check()
  await expect(page.getByTestId('preview-total')).toHaveText('1')
  for (const { mode, format, label } of [
    { mode: 'full', format: 'xlsx', label: 'Excel' }, { mode: 'summary', format: 'xlsx', label: 'Excel' },
    { mode: 'summary', format: 'docx', label: 'Word' },
  ]) {
    await page.getByLabel('导出内容', { exact: true }).selectOption(mode)
    const requestPromise = page.waitForRequest('**/reports/export?**')
    const downloadPromise = page.waitForEvent('download')
    await page.getByRole('button', { name: `导出 ${label}`, exact: true }).click()
    const url = new URL((await requestPromise).url())
    expect(url.searchParams.get('mode')).toBe(mode === 'summary' ? 'summary' : null)
    expect(url.searchParams.get('format')).toBe(format)
    expect(url.searchParams.getAll('contract_ids')).toEqual(['2'])
    expect(url.searchParams.get('report_id')).toBe('scope-2')
    expect((await downloadPromise).suggestedFilename()).toContain(mode === 'summary' ? '管理摘要' : '完整证据')
  }
  expect(previews).toEqual([null, [2]])
})

test('摘要模式在范围切换请求期间不能导出旧快照，预览错误保持禁用', async ({ page }) => {
  await prepare(page)
  await page.getByLabel('导出内容', { exact: true }).selectOption('summary')
  await page.route('**/reports/preview', route => route.fulfill({ status: 503, json: { detail: '合成预览错误' } }))
  await page.getByRole('button', { name: '选择合同', exact: true }).click()
  await page.locator('input[data-contract-id="1"]').check()
  await expect(page.getByRole('button', { name: '导出 Excel', exact: true })).toBeDisabled()
  await expect(page.getByText('合成预览错误', { exact: true })).toBeVisible()
  await expect(page.getByRole('button', { name: '导出 Word', exact: true })).toBeDisabled()
  await expect(page.getByLabel('导出内容', { exact: true })).toHaveValue('summary')
})
