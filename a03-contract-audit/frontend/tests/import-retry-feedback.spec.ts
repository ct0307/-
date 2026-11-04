import { expect, test, type Page, type Route } from '@playwright/test'
import type { ImportBatch, ImportItem } from '../src/api/imports'

const baseUrl = process.env.E2E_BASE_URL
test.skip(!baseUrl, '需要显式启动 frontend 后设置 E2E_BASE_URL')

const dispatchMessage = '文件已保存，解析任务未能启动，请点击重试'

function importItem(overrides: Partial<ImportItem> = {}): ImportItem {
  return {
    id: 1,
    contract_id: 11,
    filename: '合成采购合同.txt',
    status: 'failed',
    error_code: 'PARSE_INTERNAL_ERROR',
    error_message: '合同解析失败，请稍后重试',
    error_action: '稍后重新解析',
    retryable: true,
    suggested_type: '采购合同',
    confidence: 0.91,
    confirmed_type: '采购合同',
    department: '法务部',
    requires_review: false,
    ...overrides,
  }
}

async function fulfillJson(route: Route, body: unknown) {
  await route.fulfill({ contentType: 'application/json', body: JSON.stringify(body) })
}

async function prepare(page: Page, retryResult: ImportItem) {
  let current = importItem()
  let retryCalls = 0
  await page.addInitScript(() => {
    localStorage.setItem('token', 'test-token')
    localStorage.setItem('role', 'legal')
    localStorage.setItem('username', 'legal')
    localStorage.setItem('department', '法务部')
    localStorage.setItem('authorized_departments', JSON.stringify(['法务部']))
  })
  await page.route('**/api/v1/**', async (route) => {
    const path = new URL(route.request().url()).pathname
    if (path.endsWith('/runtime/status')) {
      return fulfillJson(route, { status: 'online', checked_at: '2026-11-04T10:00:00Z' })
    }
    if (path.includes('/admin/lookups/department')) return fulfillJson(route, [{ value: '法务部' }])
    if (path.includes('/admin/lookups/contract_type')) return fulfillJson(route, [{ value: '采购合同' }])
    if (path.endsWith('/imports/42/items/1/retry') && route.request().method() === 'POST') {
      retryCalls++
      current = retryResult
      return fulfillJson(route, retryResult)
    }
    if (path.endsWith('/imports/42')) {
      const batch: ImportBatch = {
        id: 42,
        status: current.status === 'queued' ? 'processing' : 'needs_attention',
        total: 1,
        ready: 0,
        failed: current.status === 'failed' ? 1 : 0,
        created_at: '2026-11-04T10:00:00Z',
        updated_at: '2026-11-04T10:00:00Z',
        items: [current],
      }
      return fulfillJson(route, batch)
    }
    return fulfillJson(route, [])
  })
  await page.goto(`${baseUrl}/audit?import=42`)
  await page.waitForLoadState('networkidle')
  await expect(page.getByRole('heading', { name: '待审合同' })).toBeVisible()
  return () => retryCalls
}

for (const viewport of [{ width: 1440, height: 900 }, { width: 390, height: 844 }]) {
  test(`派发再次失败显示服务端消息且不提示成功 ${viewport.width}px`, async ({ page }) => {
    await page.setViewportSize(viewport)
    const calls = await prepare(page, importItem({
      error_code: 'DISPATCH_PENDING',
      error_message: dispatchMessage,
      error_action: '重试解析',
    }))

    await page.getByRole('button', { name: '重新解析 合成采购合同.txt' }).click()

    await expect(page.locator('.el-message--error')).toContainText(dispatchMessage)
    await expect(page.locator('.el-message--success')).toHaveCount(0)
    await expect(page.getByRole('button', { name: '重新解析 合成采购合同.txt' })).toBeVisible()
    expect(calls()).toBe(1)
  })
}

for (const status of ['queued', 'awaiting_confirmation'] as const) {
  test(`重试返回 ${status} 时提示提交成功`, async ({ page }) => {
    const calls = await prepare(page, importItem({
      status, error_code: null, error_message: null, error_action: null,
    }))

    await page.getByRole('button', { name: '重新解析 合成采购合同.txt' }).click()

    await expect(page.locator('.el-message--success')).toContainText('已重新提交解析')
    await expect(page.locator('.el-message--error')).toHaveCount(0)
    expect(calls()).toBe(1)
  })
}
