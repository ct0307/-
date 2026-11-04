import { expect, test, type Page } from '@playwright/test'

const task = (id: string, status = '待处理', extra = {}) => ({
  id, status, contract: '测试采购合同.docx', contract_id: 160, risk_id: 1,
  risk: '付款期限尚未明确', level: 'high', owner: 'business', created: '2026-10-01',
  due: '2026-11-01', note: '明确付款期限', resolution: '', review_comment: '', version: 1,
  acceptance_criteria: '期限明确', contract_stage: 'unsigned', handling_method: 'revision', ...extra,
})

async function prepare(page: Page, items = [task('RC1')]) {
  await page.addInitScript(() => {
    localStorage.setItem('token', 'ui-test')
    localStorage.setItem('username', 'legal')
    localStorage.setItem('role', 'legal')
    localStorage.setItem('qijian-completed-audit', JSON.stringify({ owner: 'legal', contractId: 160, jobId: 55, filename: '测试采购合同.docx' }))
  })
  await page.route('**/api/v1/**', route => {
    const path = new URL(route.request().url()).pathname
    const json = path.endsWith('/rectifications') ? items
      : path.endsWith('/audit-status') ? { contract_id: 160, job_id: 55, status: 'done', cross_checks: [] }
      : path.endsWith('/risks') ? [{ id: 1, contract_id: 160, agent: 'legal', category: '付款', level: 'high', review_status: 'pending', original_text: '收到发票后付款。', original_text_verified: true, risk_reason: '付款期限尚未明确。', basis: '待核验', suggestion: '明确期限', confidence: 80, tier: 'red' }]
      : path.endsWith('/document') ? { contract_id: 160, text: '采购合同\n收到发票后付款。\n双方签署后生效。' }
      : path.endsWith('/dashboard/summary') ? { total_contracts: 1, total_risks: 1, review_status: {}, contract_status: {} }
      : []
    return route.fulfill({ json })
  })
}

test('工作台待办键盘直达对应详情并刷新恢复', async ({ page }) => {
  await prepare(page)
  await page.goto('/dashboard')
  await page.getByRole('button', { name: /测试采购合同.docx.*付款期限尚未明确/ }).focus()
  await page.keyboard.press('Enter')
  await expect(page).toHaveURL(/task=RC1/)
  await expect(page.getByText('RC1 · 待处理')).toBeVisible()
  await page.reload()
  await expect(page.getByText('RC1 · 待处理')).toBeVisible()
})

test('待我处理排除本人提交的验收和无权限记录，风险接受不算闭环', async ({ page }) => {
  await prepare(page, [task('RC1', '待复核', { submitted_by: 'legal' }), task('RC2', '待复核', { submitted_by: 'business' }), task('RC3', '待复核', { can_review: false }), task('RC4', '已接受风险'), task('RC5', '已闭环')])
  await page.goto('/rectify')
  await page.getByRole('button', { name: '待我处理', exact: true }).click()
  await expect(page.locator('.task-row')).toHaveCount(1)
  await expect(page.locator('.task-row')).toContainText('RC2')
  await page.getByRole('button', { name: /^已闭环/ }).first().click()
  await expect(page.locator('.task-row')).toHaveCount(1)
  await expect(page.locator('.task-row')).toContainText('RC5')
})

test('筛选关键词随 URL 恢复，失效详情可返回列表', async ({ page }) => {
  await prepare(page)
  await page.goto('/rectify?filter=全部&q=不存在&task=missing')
  await expect(page.getByText('该整改项不存在或当前账号无权查看')).toBeVisible()
  await page.getByRole('button', { name: '返回整改列表' }).click()
  await expect(page).not.toHaveURL(/task=/)
  await expect(page.getByPlaceholder('搜索合同、风险、责任人')).toHaveValue('不存在')
  await page.reload()
  await expect(page.getByPlaceholder('搜索合同、风险、责任人')).toHaveValue('不存在')
})

test('复核可展开并排核对，AI 默认收起且保留未发送输入', async ({ page }) => {
  await prepare(page)
  await page.goto('/audit')
  await page.getByRole('button', { name: '复核风险：付款' }).click()
  await expect(page.getByPlaceholder('输入问题，Enter 发送，Shift+Enter 换行')).not.toBeVisible()
  await page.getByRole('button', { name: '展开复核工作区' }).click()
  await expect(page.getByRole('heading', { name: '合同全文' })).toBeVisible()
  await expect(page.locator('.document-text')).toContainText('双方签署后生效')
  await page.getByText('向 AI 追问', { exact: true }).click()
  await page.getByPlaceholder('输入问题，Enter 发送，Shift+Enter 换行').fill('这条付款约定应如何调整？')
  await page.getByRole('button', { name: 'Close this dialog', exact: true }).click()
  await expect(page.getByText('尚有未发送的问题，是否放弃并关闭？')).toBeVisible()
  await page.getByRole('button', { name: '继续编辑', exact: true }).click()
  await expect(page.getByPlaceholder('输入问题，Enter 发送，Shift+Enter 换行')).toHaveValue('这条付款约定应如何调整？')
})

test('整改未保存输入在关闭和浏览器返回时提示，取消后仍可继续编辑', async ({ page }) => {
  await prepare(page, [task('RC1', '待复核', { submitted_by: 'business' })])
  await page.goto('/rectify')
  await page.getByRole('button', { name: /RC1/ }).click()
  await page.getByLabel('复核意见', { exact: true }).fill('尚未保存的验收意见')
  await page.getByRole('button', { name: '关闭', exact: true }).click()
  await expect(page.getByText('当前整改详情有未保存内容，是否放弃？')).toBeVisible()
  await page.getByRole('button', { name: '继续编辑', exact: true }).click()
  await expect(page.getByLabel('复核意见', { exact: true })).toHaveValue('尚未保存的验收意见')
  await expect(page.getByRole('dialog', { name: '离开整改详情' })).toHaveCount(0)
  await page.goBack()
  await page.getByRole('button', { name: '继续编辑', exact: true }).click()
  await expect(page).toHaveURL(/task=RC1/)
  await expect(page.getByRole('dialog', { name: '离开整改详情' })).toHaveCount(0)
  await expect(page.getByLabel('复核意见', { exact: true })).toHaveValue('尚未保存的验收意见')
  await page.getByRole('button', { name: '关闭', exact: true }).click()
  await page.getByRole('button', { name: '放弃修改', exact: true }).click()
  await expect(page).not.toHaveURL(/task=/)
})

for (const mode of ['error', 'empty', 'mismatch'] as const) {
  test(`全文${mode}保持核验边界并可恢复`, async ({ page }) => {
    await prepare(page, [])
    await page.route('**/contracts/160/document', route => route.fulfill(mode === 'error'
      ? { status: 503, json: { detail: '正文读取失败' } }
      : { json: { contract_id: mode === 'mismatch' ? 999 : 160, text: mode === 'empty' ? '' : '其他合同原文' } }))
    await page.goto('/audit')
    await page.getByRole('button', { name: '复核风险：付款' }).click()
    await page.getByRole('button', { name: '展开复核工作区' }).click()
    if (mode === 'empty') await expect(page.getByText('暂无可读正文，请检查合同解析结果。')).toBeVisible()
    else await expect(page.getByRole('button', { name: '重新加载全文' })).toBeVisible()
    await expect(page.locator('.document-text')).toHaveCount(0)
    await page.route('**/contracts/160/document', route => route.fulfill({ json: { contract_id: 160, text: '收到发票后付款。' } }))
    if (mode !== 'empty') {
      await page.getByRole('button', { name: '重新加载全文' }).click()
      await expect(page.locator('.document-text')).toContainText('收到发票后付款。')
    }
  })
}

test('已有关联整改优先直达，保留任务身份', async ({ page }) => {
  await prepare(page)
  await page.goto('/audit')
  await page.getByRole('button', { name: '复核风险：付款' }).click()
  await expect(page.getByRole('button', { name: '确认并生成整改项' })).toHaveCount(0)
  await page.getByRole('button', { name: '查看整改项', exact: true }).click()
  await expect(page).toHaveURL(/task=RC1/)
  await expect(page.getByText('RC1 · 待处理')).toBeVisible()
})

test('手机从风险复核进入长整改列表时抽屉不超出遮罩边界', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await prepare(page, Array.from({ length: 12 }, (_, index) => task(`RC${index + 1}`, '待处理', {
    risk_id: index + 1, risk: '需要逐项核对的较长风险说明'.repeat(8),
  })))
  await page.goto('/audit')
  await page.getByRole('button', { name: '复核风险：付款' }).click()
  await page.getByRole('button', { name: '展开复核工作区' }).click()
  await expect(page.locator('.document-text')).toBeVisible()
  await page.getByRole('button', { name: '查看整改项', exact: true }).click()
  await expect(page.getByText('RC1 · 待处理')).toBeVisible()
  await expect(page.locator('.el-overlay.is-drawer')).not.toHaveClass(/enter-active|leave-active/)
  await expect.poll(async () => {
    const box = await page.locator('.rectify-drawer').boundingBox()
    return box ? box.x >= 0 && box.x + box.width <= 390 : false
  }).toBe(true)
})

test('整改关联读取失败先重试，避免把未知状态当作尚未建项', async ({ page }) => {
  await prepare(page)
  await page.route('**/rectifications', route => route.fulfill({ status: 503, json: { detail: '关联读取失败' } }))
  await page.goto('/audit')
  await page.getByRole('button', { name: '复核风险：付款' }).click()
  await expect(page.getByText('整改关联读取失败，请重试后处理，避免重复建项。')).toBeVisible()
  await expect(page.getByRole('button', { name: '确认并生成整改项' })).toHaveCount(0)
  await page.route('**/rectifications', route => route.fulfill({ json: [task('RC1')] }))
  await page.getByRole('button', { name: '重试读取整改关联' }).click()
  await expect(page.getByRole('button', { name: '查看整改项', exact: true })).toBeVisible()
})

test('全文有同样文字仍不把未核验候选高亮成已定位原文', async ({ page }) => {
  await prepare(page, [])
  await page.route('**/contracts/160/risks*', route => route.fulfill({ json: [{
    id: 1, contract_id: 160, agent: 'legal', category: '付款', level: 'high', review_status: 'pending',
    original_text: '收到发票后付款。', original_text_verified: false, risk_reason: '期限待核对',
  }] }))
  await page.goto('/audit')
  await page.getByRole('button', { name: '复核风险：付款' }).click()
  await page.getByRole('button', { name: '展开复核工作区' }).click()
  await expect(page.locator('.document-text')).toContainText('收到发票后付款。')
  await expect(page.locator('.document-text mark')).toHaveCount(0)
  await expect(page.getByText('原文定位尚未通过，模型候选不能作为已核验合同原文。')).toBeVisible()
})

test('工作台汇总失败仍能查看真实待办，待办失败不冒充空状态', async ({ page }) => {
  await prepare(page)
  await page.route('**/dashboard/summary', route => route.fulfill({ status: 503, json: { detail: '汇总暂不可用' } }))
  await page.goto('/dashboard')
  await expect(page.getByText('看板加载失败')).toBeVisible()
  await expect(page.locator('.todo-item')).toHaveCount(1)
  await page.route('**/rectifications', route => route.fulfill({ status: 503, json: { detail: '待办暂不可用' } }))
  await page.reload()
  await expect(page.getByText('整改待办加载失败')).toBeVisible()
  await expect(page.getByText('暂无待处理整改项')).toHaveCount(0)
})

test('协同保留业务原因并移除重复技术记录，互跳保留当前合同', async ({ page }) => {
  await prepare(page)
  await page.route('**/workflows/160', route => route.fulfill({ json: {
    state: 'awaiting_review', generation: 3, pending_count: 1,
    conflicts: [{ id: 'C1', trigger: '定向复查未得出一致结论', note: 'MISSING_REVIEW_INPUT' }],
    budget: { calls: 2, max_calls: 6 }, directed_reviews: [], groups: [],
  } }))
  await page.goto('/collaboration?contractId=160&filename=测试采购合同.docx')
  await expect(page.getByText(/缺少可核对的原文或关联风险/)).toBeVisible()
  await expect(page.getByText(/调用预算/)).toHaveCount(0)
  await expect(page.getByText('技术详情与复查记录', { exact: true })).toHaveCount(0)
  await expect(page.getByText('MISSING_REVIEW_INPUT', { exact: false })).toHaveCount(0)
  await page.getByRole('menuitem', { name: '合同审查', exact: true }).click()
  await expect(page.getByRole('heading', { name: '测试采购合同.docx', exact: true })).toBeVisible()
  await page.getByRole('button', { name: '查看协同与终审', exact: true }).click()
  await expect(page).toHaveURL(/contractId=160/)
})

for (const width of [1280, 1440, 390]) {
  test(`工作区响应式、长文与空状态 ${width}`, async ({ page }) => {
    await page.setViewportSize({ width, height: width === 390 ? 844 : width === 1280 ? 720 : 900 })
    await prepare(page, [task('RC1', '待处理', { contract: '长合同名称'.repeat(30), risk: '待核对风险说明'.repeat(30) })])
    await page.goto('/dashboard')
    await expect(page.locator('.todo-item')).toBeVisible()
    expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(0)
    await page.goto('/audit')
    await page.getByRole('button', { name: '复核风险：付款' }).click()
    if (width !== 390) {
      await page.getByRole('button', { name: '展开复核工作区' }).click()
      await expect(page.locator('.document-text')).toBeVisible()
      await expect.poll(async () => {
        const left = await page.locator('.document-pane').boundingBox()
        const right = await page.locator('.review-pane').boundingBox()
        return left && right ? left.x + left.width < right.x && Math.abs(left.y - right.y) < 2 : false
      }).toBe(true)
    }
    await expect(page.locator('.el-overlay.is-drawer')).not.toHaveClass(/enter-active|leave-active/)
    await expect.poll(async () => {
      const box = await page.locator('.risk-review-drawer').boundingBox()
      return box ? box.x >= 0 && box.x + box.width <= width : false
    }).toBe(true)
    expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(0)
    await page.screenshot({ path: `../outputs/ui-p2/review-${width}.png`, animations: 'disabled' })
    await page.getByRole('button', { name: 'Close this dialog' }).click()
    await page.goto('/rectify?q=不匹配')
    await expect(page.getByText('未找到匹配的整改任务')).toBeVisible()
    expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(0)
    await page.goto('/rectify?task=RC1')
    await expect(page.getByText('RC1 · 待处理')).toBeVisible()
    await expect(page.locator('.el-overlay.is-drawer')).not.toHaveClass(/enter-active|leave-active/)
    await expect.poll(async () => {
      const box = await page.locator('.rectify-drawer').boundingBox()
      return box ? box.x >= 0 && box.x + box.width <= width : false
    }).toBe(true)
  })
}
