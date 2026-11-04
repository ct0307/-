import { expect, test, type Page, type Route } from '@playwright/test'
import type { ImportItem } from '../src/api/imports'

const makeItem = (overrides: Partial<ImportItem> = {}): ImportItem => ({
  id: 1,
  contract_id: 11,
  filename: '采购合同.txt',
  status: 'ready',
  error_code: null,
  error_message: null,
  suggested_type: '采购合同',
  confidence: 0.91,
  confirmed_type: '采购合同',
  department: '法务部',
  requires_review: false,
  ...overrides,
})

async function respond(route: Route, body: unknown, status = 200) {
  await route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(body) })
}

async function prepare(page: Page, items: ImportItem[], failFirstConfirmation = false) {
  let importReads = 0
  const confirmations: { contract_type: string; department: string }[] = []
  const submittedIds: number[][] = []
  await page.addInitScript(() => {
    localStorage.setItem('token', 'inbox-draft-test')
    localStorage.setItem('role', 'legal')
    localStorage.setItem('username', 'legal')
    localStorage.setItem('department', '法务部')
    localStorage.setItem('authorized_departments', JSON.stringify(['法务部', '财务部']))
  })
  await page.route('**/api/v1/**', async (route) => {
    const path = new URL(route.request().url()).pathname
    const method = route.request().method()
    if (path.endsWith('/runtime/status')) return respond(route, { status: 'online' })
    if (path.includes('/admin/lookups/department')) {
      return respond(route, [{ value: '法务部' }, { value: '财务部' }])
    }
    if (path.includes('/admin/lookups/contract_type')) {
      return respond(route, [{ value: '采购合同' }, { value: '软件开发外包合同' }])
    }
    if (path.endsWith('/imports/42') && method === 'GET') {
      importReads += 1
      return respond(route, {
        id: 42,
        status: 'processing',
        total: items.length,
        ready: items.filter((item) => item.status === 'ready').length,
        failed: 0,
        created_at: '2026-11-03T10:00:00Z',
        updated_at: '2026-11-03T10:00:00Z',
        items,
      })
    }
    const itemMatch = path.match(/\/imports\/42\/items\/(\d+)$/)
    if (itemMatch && method === 'PATCH') {
      const body = route.request().postDataJSON() as { contract_type: string; department: string }
      confirmations.push(body)
      if (failFirstConfirmation && confirmations.length === 1) {
        return respond(route, { detail: '合同信息确认失败，请重试' }, 503)
      }
      const index = items.findIndex((item) => item.id === Number(itemMatch[1]))
      items[index] = {
        ...items[index]!,
        status: 'ready',
        confirmed_type: body.contract_type,
        department: body.department,
      }
      return respond(route, items[index])
    }
    if (path.endsWith('/batches/from-import') && method === 'POST') {
      submittedIds.push((route.request().postDataJSON() as { import_item_ids: number[] }).import_item_ids)
      // 保留收件箱，便于核对提交失败后仍保留的选择和草稿。
      return respond(route, { detail: '审查服务暂不可用' }, 503)
    }
    if (/\/contracts\/\d+\/sign-date$/.test(path)) {
      return respond(route, {
        contract_id: Number(path.match(/\/contracts\/(\d+)/)?.[1]),
        sign_date: '',
        confirmed: false,
      })
    }
    return respond(route, [])
  })
  const lookupsReady = Promise.all(['department', 'contract_type'].map((kind) => (
    page.waitForResponse((response) => response.url().includes(`/admin/lookups/${kind}`))
  )))
  await page.goto('/audit?import=42')
  await lookupsReady
  await expect(page.getByRole('table', { name: '待审合同队列' })).toBeVisible()
  await expect(page.getByText('正在读取签订日期…', { exact: true })).toHaveCount(0)
  await expect(page.getByRole('combobox', { name: '采购合同.txt 的合同类型' })).toBeEnabled()
  return { confirmations, submittedIds, importReads: () => importReads }
}

async function changeDraft(page: Page, filename = '采购合同.txt') {
  await page.getByRole('combobox', { name: `${filename} 的合同类型` }).click()
  await page.getByRole('option', { name: '软件开发外包合同', exact: true }).click()
  await page.getByRole('combobox', { name: `${filename} 的归属部门` }).click()
  await page.getByRole('option', { name: '财务部', exact: true }).click()
}

async function expectDraft(page: Page) {
  const row = page.getByRole('row').filter({ hasText: '采购合同.txt' })
  await expect(row.locator('[data-label="合同类型"]')).toContainText('软件开发外包合同')
  await expect(row.locator('[data-label="归属部门"]')).toContainText('财务部')
}

test('跨业务页面离开时保护未确认的类型与部门草稿，原文可审前查阅', async ({ page }) => {
  await prepare(page, [makeItem()])
  await changeDraft(page)
  await page.getByRole('menuitem', { name: '工作台', exact: true }).click()
  await expect(page.getByRole('dialog', { name: '离开待审合同', exact: true })).toBeVisible()
  await page.getByRole('button', { name: '继续编辑', exact: true }).click()
  await expectDraft(page)
  await page.route('**/api/v1/contracts/11/document', route => route.fulfill({ json: { contract_id: 11, text: '审查前可核对的合同全文' } }))
  await page.getByRole('button', { name: '查看原文 采购合同.txt', exact: true }).click()
  await expect(page.getByText('审查前可核对的合同全文', { exact: true })).toBeVisible()
})

test('确认另一行时保留当前行尚未确认的类型和部门', async ({ page }) => {
  await prepare(page, [
    makeItem(),
    makeItem({ id: 2, contract_id: 12, filename: '开发协议.txt', status: 'awaiting_confirmation' }),
  ])
  await changeDraft(page)

  await page.getByRole('button', { name: '确认 开发协议.txt', exact: true }).click()

  await expect(page.getByText('合同信息已确认', { exact: true })).toBeVisible()
  await expectDraft(page)
  await expect(page.getByRole('row').filter({ hasText: '采购合同.txt' })).toContainText('修改未确认')
})

test('解析轮询替换队列时保留未确认草稿', async ({ page }) => {
  const state = await prepare(page, [
    makeItem(),
    makeItem({ id: 3, contract_id: null, filename: '解析中.txt', status: 'parsing' }),
  ])
  await changeDraft(page)
  const readsAfterEdit = state.importReads()

  await expect.poll(state.importReads).toBeGreaterThan(readsAfterEdit)

  await expectDraft(page)
  await expect(page.getByRole('button', { name: '暂无就绪合同', exact: true })).toBeDisabled()
})

for (const explicitlySelected of [false, true]) {
  test(`${explicitlySelected ? '已全选' : '未勾选'}时仅提交没有未确认修改的就绪合同`, async ({ page }) => {
    const state = await prepare(page, [
      makeItem(),
      makeItem({ id: 2, contract_id: 12, filename: '第二份合同.txt' }),
    ])
    if (explicitlySelected) await page.getByRole('checkbox', { name: '全选就绪合同' }).check()
    await changeDraft(page)

    await expect(page.getByRole('row').filter({ hasText: '采购合同.txt' })).toContainText('修改未确认')
    await expect(page.getByRole('checkbox', { name: '选择采购合同.txt' })).toBeDisabled()
    await expect(page.locator('.summary-strip .ready strong')).toHaveText('1')
    await expect(page.locator('.summary-strip .attention strong')).toHaveText('1')
    if (!explicitlySelected) {
      await page.getByRole('checkbox', { name: '全选就绪合同' }).check()
      await expect(page.getByRole('checkbox', { name: '选择采购合同.txt' })).not.toBeChecked()
      await expect(page.getByRole('checkbox', { name: '选择第二份合同.txt' })).toBeChecked()
    }
    await expect(page.getByRole('checkbox', { name: '全选就绪合同' })).toBeChecked()
    if (!explicitlySelected) await page.getByRole('checkbox', { name: '全选就绪合同' }).uncheck()
    const auditLabel = explicitlySelected ? '审查选中的 1 份合同' : '审查全部 1 份就绪合同'
    await expect(page.getByRole('button', { name: auditLabel, exact: true })).toBeEnabled()

    await page.getByRole('button', { name: auditLabel, exact: true }).click()

    await expect.poll(() => state.submittedIds).toEqual([[2]])
  })
}

test('唯一选中合同修改后不会隐式审查其他未选合同', async ({ page }) => {
  const state = await prepare(page, [
    makeItem(),
    makeItem({ id: 2, contract_id: 12, filename: '第二份合同.txt' }),
  ])
  await page.getByRole('checkbox', { name: '选择采购合同.txt' }).check()
  await changeDraft(page)

  await expect(page.getByRole('button', { name: '请先确认所选合同', exact: true })).toBeDisabled()
  expect(state.submittedIds).toEqual([])
})

test('确认失败保留草稿并可重试，成功后恢复可审查状态', async ({ page }) => {
  const state = await prepare(page, [makeItem()], true)
  await changeDraft(page)
  await page.getByRole('button', { name: '确认 采购合同.txt', exact: true }).click()

  await expect(page.locator('.el-message').last()).toContainText('合同信息确认失败，请重试')
  await expectDraft(page)
  await expect(page.getByRole('button', { name: '暂无就绪合同', exact: true })).toBeDisabled()

  await page.getByRole('button', { name: '确认 采购合同.txt', exact: true }).click()
  await expect(page.getByText('合同信息已确认', { exact: true })).toBeVisible()
  await expect(page.getByRole('button', { name: '确认 采购合同.txt', exact: true })).toHaveCount(0)
  await page.getByRole('button', { name: '审查全部 1 份就绪合同', exact: true }).click()

  expect(state.confirmations).toEqual([
    { contract_type: '软件开发外包合同', department: '财务部' },
    { contract_type: '软件开发外包合同', department: '财务部' },
  ])
  await expect.poll(() => state.submittedIds).toEqual([[1]])
})
