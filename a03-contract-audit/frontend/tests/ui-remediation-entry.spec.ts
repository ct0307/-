import { expect, test, type Page } from '@playwright/test'

const risk = { id: 901, category: '付款期限核对', agent: 'legal', level: 'high', tier: 'red',
  original_text: '验收后付款', original_text_verified: true, risk_reason: '没有明确付款期限',
  basis: '待核对依据', suggestion: '明确付款期限', review_status: 'pending', rag_sources: [], evidence_status: 'unclear' }
const item = { id: 1, contract_id: 41, filename: '同步测试合同.txt', status: 'parsing',
  suggested_type: '采购合同', confirmed_type: '', confidence: null, department: '法务部', requires_review: false }

async function prepare(page: Page) {
  await page.addInitScript(() => {
    localStorage.setItem('token', 'fixture-token')
    localStorage.setItem('role', 'legal')
    localStorage.setItem('username', 'legal')
    localStorage.setItem('department', '法务部')
    localStorage.setItem('authorized_departments', '["法务部"]')
  })
  await page.route('**/api/v1/**', async route => {
    const path = new URL(route.request().url()).pathname
    let body: unknown = []
    if (path.endsWith('/runtime/status')) body = { status: 'online' }
    if (path.endsWith('/handoffs')) body = { state: 'NO_DATA', items: [] }
    if (path.endsWith('/contracts/41/audit-status')) body = { contract_id: 41, job_id: 71, status: 'done', risk_count: 1, cross_checks: [] }
    if (path.endsWith('/contracts/41/risks')) body = [risk]
    if (path.endsWith('/contracts/41/sign-date')) body = { contract_id: 41, contract_type: '采购合同', confirmed: false, sign_date: '' }
    if (path.endsWith('/contracts/41/document')) body = { contract_id: 41, text: '合同全文：验收后付款', filename: '同步测试合同.txt' }
    await route.fulfill({ json: body })
  })
}

test('收件箱轮询中断保留最后状态和持久提示，重连只查询原批次', async ({ page }) => {
  await prepare(page)
  let reads = 0
  let recover = false
  await page.route('**/api/v1/imports/42', route => {
    reads++
    if (reads > 1 && !recover) return route.fulfill({ status: 503, json: { detail: '同步服务暂不可用' } })
    return route.fulfill({ json: { id: 42, status: 'processing', total: 1, ready: 0, failed: 0,
      items: [{ ...item, status: recover ? 'awaiting_confirmation' : 'parsing' }] } })
  })
  await page.goto('/audit?import=42')
  await expect(page.getByRole('alert').filter({ hasText: '收件箱同步中断' })).toBeVisible()
  await expect(page.getByText('最后成功同步', { exact: false })).toBeVisible()
  await expect(page.getByRole('row').filter({ hasText: item.filename })).toContainText('解析中')
  recover = true
  await page.getByRole('button', { name: '重新连接收件箱', exact: true }).click()
  await expect(page.getByRole('alert').filter({ hasText: '收件箱同步中断' })).toHaveCount(0)
  await expect(page.getByRole('row').filter({ hasText: item.filename })).toContainText('待确认')
})

test('审查批次同步中断时不继续声称自动更新，能够重连恢复', async ({ page }) => {
  await prepare(page)
  let reads = 0
  let recover = false
  await page.route('**/api/v1/batches/88', route => {
    reads++
    if (reads > 1 && !recover) return route.fulfill({ status: 503, json: { detail: '进度查询暂不可用' } })
    return route.fulfill({ json: { id: 88, status: recover ? 'done' : 'running', total: 1, completed: recover ? 1 : 0,
      failed: 0, progress: recover ? 100 : 20, items: [] } })
  })
  await page.goto('/audit?batch=88')
  const alert = page.getByRole('alert').filter({ hasText: '审查进度同步中断' })
  await expect(alert).toBeVisible()
  await expect(page.getByText('任务已提交，进度将自动更新。可以离开页面，稍后返回查看。')).not.toBeVisible()
  recover = true
  await page.getByRole('button', { name: '重新连接审查进度', exact: true }).click()
  await expect(alert).toHaveCount(0)
  await expect(page.getByRole('region', { name: '审查批次 88' })).toContainText('已完成')
})

test('交接无匹配有清空入口，再进入交接会读取最新合同', async ({ page }) => {
  await prepare(page)
  let reads = 0
  await page.route('**/api/v1/handoffs', route => {
    reads++
    return route.fulfill({ json: { state: 'READY', items: [{ contract_id: 41, filename: reads > 1 ? '新交接合同.txt' : '原交接合同.txt',
      contract_type: '采购合同', department: '法务部', state: 'accepted', version: 1, can_review: true }] } })
  })
  await page.goto('/audit?view=handoff')
  await page.getByRole('textbox', { name: '搜索交接合同', exact: true }).fill('不存在的合同')
  await expect(page.getByRole('status').filter({ hasText: '未找到匹配合同' })).toBeVisible()
  await page.getByRole('button', { name: '清空交接搜索', exact: true }).click()
  await page.getByRole('tab', { name: '待审合同', exact: true }).click()
  await page.getByRole('tab', { name: '交接记录', exact: true }).click()
  await expect(page.getByText('新交接合同.txt', { exact: true })).toBeVisible()
})

test('证据链接精确打开对应风险，未知风险显示可恢复提示', async ({ page }) => {
  await prepare(page)
  await page.goto('/audit?contractId=41&jobId=71&riskId=901&view=results')
  await expect(page.getByRole('dialog', { name: '风险复核', exact: true })).toBeVisible()
  await expect(page.getByRole('dialog', { name: '风险复核', exact: true })).toContainText(risk.risk_reason)
  await page.getByRole('button', { name: 'Close this dialog', exact: true }).click()
  await page.goto('/audit?contractId=41&jobId=71&riskId=999&view=results')
  await expect(page.getByRole('alert').filter({ hasText: '未找到指定风险' })).toBeVisible()
})

test('中文输入法确认候选词不会发送AI问题，正常Enter才发送', async ({ page }) => {
  await prepare(page)
  let sent = 0
  await page.route('**/api/v1/chat', route => { sent++; return route.fulfill({ json: { reply: '合成回答', references: [], state: 'ANSWERED' } }) })
  await page.goto('/audit?contractId=41&jobId=71&view=results')
  await page.getByRole('button', { name: '复核风险：付款期限核对', exact: true }).click()
  await page.getByText('向 AI 追问', { exact: true }).click()
  const input = page.getByPlaceholder('输入问题，Enter 发送，Shift+Enter 换行')
  await input.fill('核对付款期限')
  await input.dispatchEvent('keydown', { key: 'Enter', code: 'Enter', isComposing: true, bubbles: true })
  await expect(input).toHaveValue('核对付款期限')
  expect(sent).toBe(0)
  await input.press('Enter')
  await expect.poll(() => sent).toBe(1)
})

test('协同恢复入口显示当前合同重审操作，并且不自动启动模型', async ({ page }) => {
  await prepare(page)
  let writes = 0
  page.on('request', request => { if (request.method() === 'POST') writes++ })
  await page.goto('/audit?contractId=41&view=results&reaudit=1')
  await expect(page.getByRole('button', { name: '重新审查当前合同', exact: true })).toBeVisible()
  expect(writes).toBe(0)
})
