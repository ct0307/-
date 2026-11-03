import { expect, test, type Page } from '@playwright/test'

async function setup(page: Page, role = 'admin') {
  await page.addInitScript(role => {
    localStorage.setItem('token', 'fixture-token')
    localStorage.setItem('role', role)
    localStorage.setItem('username', '知识库合成测试员')
    localStorage.setItem('department', '采购中心')
    localStorage.setItem('authorized_departments', '["采购中心"]')
  }, role)
  const state = { ready: false, fail: false, repairCalls: 0 }
  await page.route('**/api/v1/**', async route => {
    const path = new URL(route.request().url()).pathname
    let body: unknown = []
    if (path.endsWith('/runtime/status')) body = { status: 'degraded', processing_mode: 'rules_fallback' }
    if (path.endsWith('/knowledge/cards')) body = { total: 1, page: 1, size: 24,
      items: [{ id: 'K01', title: '采购付款制度', cat: '风险规则', desc: '付款应当核对验收记录和合法发票。', date: '2026-11-03', chips: ['风险规则'] }] }
    if (path.endsWith('/knowledge/stats')) body = [{ cat: '风险规则', count: 1 }]
    if (path.endsWith('/knowledge/1')) body = { id: 1, title: '采购付款制度', cat: '风险规则', content: '付款应当核对验收记录和合法发票。',
      date: '2026-11-03', trust_status: 'unverified', approval_version: 0, legal_article_id: null, embedding_status: state.ready ? 'ready' : 'missing' }
    if (path.endsWith('/knowledge/legal-import/preview')) body = { candidate: false, allowed: false, errors: [] }
    if (path.endsWith('/knowledge/import-file')) body = { source: '采购制度.txt', category: 'rule', imported_chunks: 1, skipped_duplicates: 0,
      filtered_placeholders: 0, split_mode: 'paragraph', article_count: 0, overlap_warning: null, scope_mode: 'global', retrievable: true,
      scope_warning: null, embedding_status: 'bm25_only', index_warning: '当前仅支持关键词检索，可由管理员恢复语义检索。' }
    if (path.endsWith('/knowledge/embeddings/repair')) {
      state.repairCalls++
      expect(route.request().postDataJSON()).toEqual({ ids: [1] })
      if (state.fail) return route.fulfill({ status: 503, json: { detail: { code: 'MODEL_UNAVAILABLE', message: '语义检索服务暂不可用，请稍后重试' } } })
      state.ready = true
      body = { inspected: 1, repaired: 1, skipped_valid: 0, skipped_changed: 0, revision: 2, has_more: false, next_after_id: 1 }
    }
    return route.fulfill({ json: body })
  })
  return state
}

test('管理员从知识详情恢复语义检索，审批状态保持未核验', async ({ page }) => {
  const state = await setup(page)
  await page.goto('/knowledge')
  await page.getByRole('heading', { name: '采购付款制度' }).click()
  const dialog = page.getByRole('dialog', { name: '采购付款制度' })
  await expect(dialog.getByText('仅关键词检索', { exact: true })).toBeVisible()
  await dialog.getByRole('button', { name: '恢复语义检索', exact: true }).click()
  await expect(dialog.getByText('语义检索可用', { exact: true })).toBeVisible()
  await expect(dialog.getByText('未核验', { exact: true })).toBeVisible()
  await expect(dialog.getByRole('button', { name: '恢复语义检索', exact: true })).toHaveCount(0)
  expect(state.repairCalls).toBe(1)
})

test('恢复失败显示服务原因，保留重试入口', async ({ page }) => {
  const state = await setup(page)
  state.fail = true
  await page.goto('/knowledge')
  await page.getByRole('heading', { name: '采购付款制度' }).click()
  const dialog = page.getByRole('dialog', { name: '采购付款制度' })
  await dialog.getByRole('button', { name: '恢复语义检索', exact: true }).click()
  await expect(page.getByText('语义检索服务暂不可用，请稍后重试', { exact: true })).toBeVisible()
  await expect(dialog.getByRole('button', { name: '恢复语义检索', exact: true })).toBeEnabled()
  state.fail = false
  await dialog.getByRole('button', { name: '恢复语义检索', exact: true }).click()
  await expect(dialog.getByText('语义检索可用', { exact: true })).toBeVisible()
})

test('法务可查看检索状态但没有管理员修复入口', async ({ page }) => {
  await setup(page, 'legal')
  await page.goto('/knowledge')
  await page.getByRole('heading', { name: '采购付款制度' }).click()
  const dialog = page.getByRole('dialog', { name: '采购付款制度' })
  await expect(dialog.getByText('仅关键词检索', { exact: true })).toBeVisible()
  await expect(dialog.getByRole('button', { name: '恢复语义检索', exact: true })).toHaveCount(0)
})

test('普通文件导入的关键词降级提示保留在结果中', async ({ page }) => {
  await setup(page)
  await page.goto('/knowledge')
  await page.getByRole('button', { name: '导入文件', exact: true }).click()
  await page.locator('input[type=file]').setInputFiles({ name: '采购制度.txt', mimeType: 'text/plain', buffer: Buffer.from('付款应当核对验收记录和合法发票。') })
  await page.getByRole('button', { name: '开始导入', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: '批量导入文件' })
  await expect(dialog.getByRole('status').filter({ hasText: '当前仅支持关键词检索' })).toBeVisible()
})

test('手机详情中的检索状态和恢复入口没有横向溢出', async ({ page }) => {
  await setup(page)
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto('/knowledge')
  await page.getByRole('heading', { name: '采购付款制度' }).click()
  const dialog = page.getByRole('dialog', { name: '采购付款制度' })
  await expect(dialog.getByRole('button', { name: '恢复语义检索', exact: true })).toBeVisible()
  expect(await dialog.evaluate(element => element.scrollWidth <= element.clientWidth)).toBe(true)
})

test('关闭再打开详情时，迟到的恢复错误不会污染新详情', async ({ page }) => {
  await setup(page)
  let finishRepair: (() => void) | undefined
  const pendingRepair = new Promise<void>(resolve => { finishRepair = resolve })
  await page.route('**/knowledge/embeddings/repair', async route => {
    await pendingRepair
    await route.fulfill({ status: 503, json: { detail: { message: '旧请求错误' } } })
  })
  await page.goto('/knowledge')
  const card = page.getByRole('heading', { name: '采购付款制度' })
  await card.click()
  const dialog = page.getByRole('dialog', { name: '采购付款制度' })
  const started = page.waitForRequest('**/knowledge/embeddings/repair')
  await dialog.getByRole('button', { name: '恢复语义检索', exact: true }).click()
  await started
  await dialog.getByRole('button', { name: '关闭', exact: true }).click()
  await expect(dialog).not.toBeVisible()
  await card.click()
  await expect(dialog.getByText('仅关键词检索', { exact: true })).toBeVisible()
  const finished = page.waitForResponse('**/knowledge/embeddings/repair')
  finishRepair?.()
  await finished
  await expect(dialog.getByRole('alert')).toHaveCount(0)
  await expect(dialog.getByRole('button', { name: '恢复语义检索', exact: true })).toBeEnabled()
})

test('知识库为空时显示明确的空状态', async ({ page }) => {
  await setup(page)
  await page.route('**/knowledge/cards**', route => route.fulfill({ json: { total: 0, page: 1, size: 24, items: [] } }))
  await page.goto('/knowledge')
  await expect(page.getByText('未找到匹配的知识条目', { exact: true })).toBeVisible()
})

for (const imported of [0, 3]) {
  test(`单条添加显示本次新增 ${imported} 个切片和重复未更新数量`, async ({ page }) => {
    await setup(page)
    await page.route('**/knowledge/import', route => route.fulfill({ json: {
      imported_chunks: imported, skipped_duplicates: 2, scope_mode: 'global', retrievable: true,
      scope_warning: null, embedding_status: imported ? 'bm25_only' : 'ready',
      index_warning: imported ? '当前仅支持关键词检索，可由管理员恢复语义检索。' : null,
    } }))
    await page.goto('/knowledge')
    await page.getByRole('button', { name: '添加知识', exact: true }).click()
    const dialog = page.getByRole('dialog', { name: '添加知识' })
    await dialog.getByRole('textbox').nth(0).fill('采购付款制度')
    await dialog.getByRole('textbox').nth(1).fill('付款应当核对验收记录和合法发票。')
    await dialog.getByRole('button', { name: '入库', exact: true }).click()
    await expect(dialog.getByRole('status').filter({ hasText: `本次新增 ${imported} 个切片，重复 2 个未更新` })).toBeVisible()
    if (imported) {
      await expect(dialog.getByRole('status').filter({ hasText: '当前仅支持关键词检索' })).toBeVisible()
    } else {
      await expect(page.locator('.el-message--success')).toHaveCount(0)
      await expect(page.getByText('已入库', { exact: true })).toHaveCount(0)
    }
  })

  test(`文件导入显示本次新增 ${imported} 个切片和重复未更新数量`, async ({ page }) => {
    await setup(page)
    await page.route('**/knowledge/import-file', route => route.fulfill({ json: {
      source: '采购制度.txt', category: 'rule', imported_chunks: imported, skipped_duplicates: 2,
      filtered_placeholders: 0, split_mode: 'paragraph', article_count: 0, overlap_warning: null,
      scope_mode: 'global', retrievable: true, scope_warning: null,
      embedding_status: imported ? 'bm25_only' : 'ready',
      index_warning: imported ? '当前仅支持关键词检索，可由管理员恢复语义检索。' : null,
    } }))
    await page.goto('/knowledge')
    await page.getByRole('button', { name: '导入文件', exact: true }).click()
    await page.locator('input[type=file]').setInputFiles({ name: '采购制度.txt', mimeType: 'text/plain',
      buffer: Buffer.from('付款应当核对验收记录和合法发票。') })
    await page.getByRole('button', { name: '开始导入', exact: true }).click()
    const dialog = page.getByRole('dialog', { name: '批量导入文件' })
    await expect(dialog.locator('.file-result.done')).toContainText(`本次新增 ${imported} 个切片，重复 2 个未更新`)
    await expect(dialog.locator('.batch-summary')).toContainText(`本次新增 ${imported} 个切片，重复 2 个未更新`)
    if (imported) {
      await expect(dialog.getByRole('status').filter({ hasText: '当前仅支持关键词检索' })).toBeVisible()
    } else {
      await expect(page.locator('.el-message--success')).toHaveCount(0)
    }
  })
}

test('模拟返回空结果时添加流程保持可用且不声称写入知识库', async ({ page }) => {
  await setup(page)
  await page.route('**/knowledge/import', route => route.fulfill({ status: 204 }))
  await page.goto('/knowledge')
  await page.getByRole('button', { name: '添加知识', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: '添加知识' })
  await dialog.getByRole('textbox').nth(0).fill('模拟知识')
  await dialog.getByRole('textbox').nth(1).fill('模拟正文')
  await dialog.getByRole('button', { name: '入库', exact: true }).click()
  await expect(page.getByText('模拟添加完成，未写入知识库', { exact: true })).toBeVisible()
  await expect(dialog).not.toBeVisible()
})
