<script setup lang="ts">
// 工作台首页：KPI + 真实整改待办 + 近期审查动态（全部接真实数据，去掉演示假数据）
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { useRectifyStore } from '@/stores/rectify'
import { getDashboardSummary } from '@/api/dashboard'
import { getHistory } from '@/api/history'
import type { DashboardSummary } from '@/mock/dashboard'
import type { HistoryRow } from '@/mock/history'
import DemoBadge from '@/components/common/DemoBadge.vue'
import { useAuthStore } from '@/stores/auth'
import { isRectificationOpen, isRectificationOverdue, isRectificationDueSoon, needsMyAction } from '@/utils/rectification-workspace'

const router = useRouter()
const rectify = useRectifyStore()
const auth = useAuthStore()
const dueCount = computed(() => rectify.items.filter(isRectificationDueSoon).length)
const overdueCount = computed(() => rectify.items.filter(isRectificationOverdue).length)
const myCount = computed(() => rectify.items.filter(item => needsMyAction(item, auth)).length)
const recentError = ref('')
const recentLoading = ref(true)

// —— 看板聚合 ——
const summary = ref<DashboardSummary | null>(null)
const loading = ref(true)
const error = ref('')

async function loadSummary() {
  loading.value = true
  error.value = ''
  try {
    summary.value = await getDashboardSummary()
  } catch (e) {
    error.value = e instanceof Error ? e.message : '看板数据加载失败'
  } finally {
    loading.value = false
  }
}

// —— 近期审查记录（动态来源）——
const recentContracts = ref<HistoryRow[]>([])

async function loadRecentContracts() {
  recentLoading.value = true
  recentError.value = ''
  try {
    const data = await getHistory()
    recentContracts.value = data.slice(0, 5)
  } catch { recentError.value = '近期合同加载失败，请重试' }
  finally { recentLoading.value = false }
}

onMounted(() => {
  loadSummary()
  rectify.load()
  loadRecentContracts()
})

// —— KPI ——
const passRate = computed(() => {
  const rs = summary.value?.review_status
  if (!rs) return '—'
  const total = Object.values(rs).reduce((a, b) => a + b, 0)
  if (!total) return '0'
  const passed = (rs['已确认'] ?? 0) + (rs['已忽略'] ?? 0) + (rs['需修改'] ?? 0)
  return String(Math.round((passed / total) * 1000) / 10)
})

const kpis = computed(() => [
  { label: '累计导入合同', value: String(summary.value?.total_contracts ?? '—'), unit: '份', hint: '当前可见的合同总份数，包含未审查和失败合同', up: true },
  { label: '待整改项', value: rectify.error ? '—' : String(rectify.openCount), unit: '项', hint: '尚未闭环或完成风险接受的整改项', up: false },
  { label: '累计检出风险', value: String(summary.value?.total_risks ?? '—'), unit: '条', hint: '所有合同审查中 AI 检出的风险条款总数', up: false },
  { label: '风险复核完成率', value: passRate.value, unit: '%', hint: '已确认、已忽略和需修改的风险数 ÷ 总风险数，不代表合同合规率', up: true },
])

// —— 待办：当前范围内未闭环项，最多展示 5 条 ——
const todoScope = ref<'mine' | 'all'>('all')
const todoItems = computed(() => rectify.items.filter(item =>
  isRectificationOpen(item) && (todoScope.value === 'all' || needsMyAction(item, auth)),
))
const todoLabel = computed(() => todoScope.value === 'mine' ? '我的待办' : '全部可见整改')
const pendingTodos = computed(() =>
  [...todoItems.value].sort((a, b) => Number(needsMyAction(b, auth)) - Number(needsMyAction(a, auth)) || Number(isRectificationOverdue(b)) - Number(isRectificationOverdue(a)) || (a.due || '9999').localeCompare(b.due || '9999')).slice(0, 5),
)

const levelColor: Record<string, string> = {
  high: 'var(--seal)',
  medium: 'var(--amber)',
  low: 'var(--sage)',
}

// —— 近期动态：从真实审查记录推导 ——
function formatRelativeTime(isoStr: string): string {
  const diff = Date.now() - new Date(isoStr).getTime()
  if (!Number.isFinite(diff)) return '时间未知'
  const m = Math.floor(diff / 60000)
  if (m < 1) return '刚刚'
  if (m < 60) return `${m} 分钟前`
  const h = Math.floor(m / 60)
  if (h < 24) return `${h} 小时前`
  const d = Math.floor(h / 24)
  if (d < 7) return `${d} 天前`
  return new Date(isoStr).toLocaleDateString('zh-CN', { month: 'short', day: 'numeric' })
}

const activity = computed(() =>
  recentContracts.value.map((c) => ({
    id: String(Number(c.id.replace(/\D/g, ''))), name: c.name,
    text: c.status === '未审查' ? `「${c.name}」已导入，待审查`
      : c.status === '审查中' ? `「${c.name}」审查中`
      : c.status === '解析失败' || c.status === '审查失败' ? `「${c.name}」${c.status}`
      : c.status === '待人工复核' ? `「${c.name}」待人工复核，${c.riskCount} 条候选风险`
      : `「${c.name}」${c.status}，${c.riskCount} 条风险记录`,
    time: formatRelativeTime(c.time),
    high: c.level === '高风险',
  })),
)
</script>

<template>
  <div class="dash">
    <div class="dash-note"><DemoBadge module="dashboard" /></div>
    <header class="workbench-heading"><div><h2>今天，从待办开始</h2><p>继续核对合同，跟进整改与验收。</p></div><div class="workbench-actions"><el-button @click="router.push({ path: '/audit', query: { view: 'results' } })">继续复核</el-button><el-button type="primary" @click="router.push({ path: '/audit', query: { view: 'inbox' } })">新建审查</el-button></div></header>
    <section class="priority-row" aria-label="当前待办概况">
      <button @click="router.push('/rectify?filter=待我处理')"><span>我的待办</span><strong>{{ rectify.error ? '—' : myCount }}</strong><small>按当前角色与权限</small></button>
      <button @click="router.push('/rectify?filter=待验收')"><span>待验收</span><strong>{{ rectify.error ? '—' : rectify.countByStatus.待复核 }}</strong><small>等待独立复核</small></button>
      <button @click="router.push('/rectify?filter=已逾期')"><span>已逾期</span><strong class="overdue-value">{{ rectify.error ? '—' : overdueCount }}</strong><small>优先跟进</small></button>
      <button @click="router.push('/rectify?filter=即将到期')"><span>3 天内到期</span><strong>{{ rectify.error ? '—' : dueCount }}</strong><small>提前安排整改</small></button>
    </section>

    <!-- 加载失败内联错误块（统一 el-result 风格） -->
    <el-result
      v-if="error"
      icon="error"
      title="看板加载失败"
      :sub-title="error"
    >
      <template #extra>
        <el-button type="primary" @click="loadSummary">重新加载</el-button>
      </template>
    </el-result>

    <section class="dash-grid">
      <!-- 左：整改待办（真实数据） -->
      <el-card shadow="never" class="todo-panel">
        <template #header>
          <div class="panel-head">
            <span>{{ todoLabel }}</span>
            <span v-if="!rectify.error && !rectify.loading" class="count-badge">
              {{ todoItems.length }} 项<template v-if="todoItems.length > 5"> · 仅显示前 5</template>
            </span>
          </div>
        </template>
        <div class="todo-scope" role="group" aria-label="工作台整改范围">
          <button :aria-pressed="todoScope === 'mine'" @click="todoScope = 'mine'">我的</button>
          <button :aria-pressed="todoScope === 'all'" @click="todoScope = 'all'">全部可见</button>
        </div>
        <p class="todo-scope-hint">{{ todoScope === 'mine' ? '按当前角色与权限，需要我执行、补齐计划或复核的任务。' : '当前账号可见的未闭环任务，优先展示与我有关的事项。' }}</p>

        <!-- 空状态 -->
        <div v-if="rectify.loading" class="todo-loading">
          <el-skeleton :rows="3" animated />
        </div>
        <el-alert v-else-if="rectify.error" title="整改待办加载失败" :description="rectify.error" type="error" :closable="false"><el-button @click="rectify.load(true)">重新加载待办</el-button></el-alert>
        <div v-else-if="pendingTodos.length === 0" class="todo-empty">
          <el-icon :size="28"><CircleCheck /></el-icon>
          <span>{{ todoScope === 'mine' ? '暂无需要我处理的整改项' : '暂无待处理整改项' }}</span>
        </div>
        <div v-else>
          <button
            v-for="t in pendingTodos"
            :key="t.id"
            class="todo-item"
            @click="router.push({ path: '/rectify', query: { task: t.id } })"
          >
            <span class="todo-bar" :style="{ background: levelColor[t.level] }" />
            <span class="todo-body">
              <span class="todo-contract">{{ t.contract }}</span>
              <span class="todo-risk">{{ t.risk }}</span>
            </span>
            <span class="todo-due mono">{{ t.status }}<br>{{ t.due || '待设截止日期' }}</span>
            <el-icon class="todo-go"><ArrowRight /></el-icon>
          </button>
        </div>
      </el-card>

      <!-- 右：近期审查动态（真实数据） -->
      <el-card shadow="never" class="activity-panel">
        <template #header>近期合同</template>
        <el-skeleton v-if="recentLoading" :rows="3" animated />
        <el-alert v-else-if="recentError" :title="recentError" type="error" :closable="false"><el-button @click="loadRecentContracts">重新加载近期合同</el-button></el-alert>
        <div v-else-if="recentContracts.length === 0" class="activity-empty">
          暂无审查记录
        </div>
        <ul v-else class="activity-list">
          <li v-for="(a, i) in activity" :key="i">
            <span class="dot" :class="{ alert: a.high }" />
            <div>
              <router-link :to="{ path: '/audit', query: { contractId: a.id, filename: a.name, view: 'results' } }">{{ a.text }}</router-link>
              <small class="mono">{{ a.time }}</small>
            </div>
          </li>
        </ul>
        <el-button
          link
          type="primary"
          class="history-link"
          @click="router.push('/history')"
        >
          查看全部审查记录 →
        </el-button>
      </el-card>
    </section>
    <section v-if="!error" class="kpi-row secondary-kpis" aria-label="累计审查指标">
      <article v-for="k in kpis" :key="k.label" class="kpi-card"><span class="kpi-label">{{ k.label }}</span><strong class="kpi-value mono">{{ loading ? '—' : k.value }}<i>{{ k.unit }}</i></strong><p class="metric-hint">{{ k.hint }}</p></article>
    </section>
  </div>
</template>

<style scoped>
.workbench-heading { display:flex; justify-content:space-between; align-items:center; gap:16px; margin-bottom:22px; }
.workbench-heading h2 { margin:0; font:600 26px/1.5 var(--serif); color:var(--ivory); }
.workbench-heading p { margin:6px 0 0; color:var(--ivory-dim); font-size:14px; }
.workbench-actions { display:flex; gap:8px; flex-shrink:0; }
.priority-row { display:grid; grid-template-columns:repeat(4,minmax(0,1fr)); margin-bottom:24px; border:1px solid var(--line-strong); background:var(--ink-2); border-radius:var(--r-sm); }
.priority-row button { background:none; border:0; border-right:1px solid var(--line); text-align:left; padding:18px 22px; cursor:pointer; font-family:var(--sans); color:var(--ivory); }
.priority-row button:last-child { border-right:0; }
.priority-row span,.priority-row small { display:block; font-size:14px; }
.priority-row small,.metric-hint { color:var(--muted); font-size:13px; line-height:1.7; }
.priority-row strong { display:block; font:600 32px/1.6 var(--font-data); }
.priority-row .overdue-value { color:var(--seal); }
.priority-row button:hover { background:var(--ink-3); }
.todo-item:focus-visible,.priority-row button:focus-visible { outline:2px solid var(--brass); outline-offset:-3px; }
.todo-item { width:100%; text-align:left; border:0; background:transparent; font-family:var(--sans); }
.secondary-kpis { margin-top:24px; }
.secondary-kpis .kpi-card { background:transparent; padding:14px 18px; }
.secondary-kpis .kpi-value { font-size:24px; }
.activity-list li > div { min-width:0; flex:1; }
.activity-list a { display:block; color:var(--ivory); font-size:14px; line-height:1.7; text-decoration:none; overflow-wrap:anywhere; }
.activity-list a:hover { text-decoration:underline; }
@media(max-width:768px) {
 .workbench-heading { align-items:flex-start; flex-direction:column; }
 .workbench-heading h2 { font-size:23px; }
 .priority-row { grid-template-columns:repeat(2,minmax(0,1fr)); }
 .priority-row button { padding:14px; border-bottom:1px solid var(--line); }
}
.dash-note {
  margin-bottom: 14px;
}
.dash-error {
  margin-bottom: 16px;
}

/* KPI */
.kpi-row {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 16px;
  margin-bottom: 20px;
}
.kpi-card {
  background: var(--ink-2);
  border: 1px solid var(--line);
  border-radius: var(--r-sm);
  padding: 18px 20px;
}
.kpi-label-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 2px;
}
.kpi-label {
  font-size: 13px;
  color: var(--ivory-dim);
}
.kpi-hint {
  font-size: 13px;
  color: var(--muted);
  cursor: help;
  flex: none;
}
.kpi-hint:hover {
  color: var(--brass);
}
.kpi-value {
  display: block;
  font-size: 30px;
  color: var(--ivory);
  margin: 6px 0 4px;
}
.kpi-value i {
  font-size: 14px;
  color: var(--muted);
  font-style: normal;
  margin-left: 3px;
}

/* 两栏网格 */
.dash-grid {
  display: grid;
  grid-template-columns: 1.5fr 1fr;
  gap: 20px;
  align-items: start;
}
.panel-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
}
.todo-scope { display:flex; gap:6px; }
.todo-scope button { min-height:40px; padding:6px 14px; border:1px solid var(--line); border-radius:var(--r-sm); background:transparent; color:var(--ivory-dim); font:inherit; font-size:13px; cursor:pointer; }
.todo-scope button[aria-pressed=true] { border-color:var(--brass); color:var(--brass); background:var(--brass-soft); }
.todo-scope button:focus-visible { outline:2px solid var(--brass); outline-offset:2px; }
.todo-scope-hint { font-size:13px; line-height:1.7; color:var(--muted); margin:8px 0 12px; }
.count-badge {
  font-size: 13px;
  color: var(--seal);
  background: var(--seal-soft);
  padding: 2px 10px;
  border-radius: var(--r-pill);
}

/* 待办列表 */
.todo-loading {
  padding: 8px 0;
}
.todo-empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 8px;
  padding: 28px 0;
  color: var(--sage);
  font-size: 13px;
}
.todo-item {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 11px 6px;
  border-bottom: 1px solid var(--line);
  cursor: pointer;
  border-radius: var(--r-sm);
  transition: background-color 0.15s ease;
}
.todo-item:last-child {
  border-bottom: none;
}
.todo-item:hover {
  background: var(--ink-3);
}
.todo-bar {
  width: 3px;
  height: 32px;
  border-radius: 2px;
  flex: none;
}
.todo-body {
  flex: 1;
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}
.todo-contract {
  font-size: 14px;
  color: var(--ivory);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.todo-risk {
  font-size: 13px;
  color: var(--muted);
}
.todo-due {
  font-size: 13px;
  color: var(--ivory-dim);
  white-space: nowrap;
}
.todo-go {
  color: var(--muted);
  font-size: 14px;
}

/* 近期动态 */
.activity-empty {
  padding: 20px 0;
  text-align: center;
  font-size: 13px;
  color: var(--muted);
}
.activity-list {
  list-style: none;
  margin: 0;
  padding: 0;
}
.activity-list li {
  display: flex;
  gap: 10px;
  padding: 8px 0;
  border-bottom: 1px solid var(--line);
}
.activity-list li:last-child {
  border-bottom: none;
}
.activity-list .dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--brass);
  margin-top: 6px;
  flex: none;
}
.activity-list .dot.alert {
  background: var(--seal);
}
.activity-list p {
  margin: 0;
  font-size: 13px;
  color: var(--ivory);
  line-height: 1.5;
}
.activity-list small {
  color: var(--muted);
  font-size: 13px;
}
.history-link {
  margin-top: 10px;
  font-size: 13px;
}

@media (max-width: 1180px) {
  .kpi-row {
    grid-template-columns: 1fr 1fr;
  }
  .dash-grid {
    grid-template-columns: 1fr;
  }
}
</style>
