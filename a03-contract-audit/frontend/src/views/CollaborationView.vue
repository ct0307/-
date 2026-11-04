<script setup lang="ts">
// 双 Agent 协作全景：展示法务/财务两个 Agent 的职责、协作流程与结果分析。
// 只展示持久化的真实审查会话；未选择结果时展示空状态。
import { computed, ref, watch, onScopeDispose } from 'vue'
import { ElMessage } from 'element-plus'
import { useRouter, useRoute } from 'vue-router'
import { getAuditStatus } from '@/api/contract'
import { workflowExplanation, directedReviewLabel, agentLabel } from '@/utils/workflow-presentation'
import { useAuditSessionStore } from '@/stores/audit-session'
import client from '@/api/client'
import {
  AGENTS,
  RISK_TIERS,
  type AgentKey,
  type CrossCheck,
  type TierKey,
} from '@/mock/collaboration'
import type { RiskOut } from '@/api/types'
import { riskEvidenceMeta, isEvidenceVerified } from '@/utils/risk-evidence'
import RiskEvidenceStatus from '@/components/audit/RiskEvidenceStatus.vue'
import { riskTitle } from '@/utils/risk-presentation'
import { decisionMeta } from '@/utils/audit-trace'
import { finalizeWorkflow, getWorkflow, type WorkflowView } from '@/api/workflow'

const router = useRouter()
const route = useRoute()
const session = useAuditSessionStore()

// 零风险也是有效的真实审查结果。
const restoring = ref(false)
let restoreEpoch = 0
let restoreRequest: AbortController | null = null
let ownsSessionLoad = false
const selectedContract = ref<{ id: number; filename: string } | null>(null)
const isLive = computed(() => !restoring.value && !restoreError.value && session.step >= 2
  && session.contractId !== null && selectedContract.value?.id === session.contractId && workflow.value?.state !== 'not_available')
const unavailableWorkflow = computed(() => !restoring.value && !restoreError.value && !!selectedContract.value && workflow.value?.state === 'not_available')
const restoreError = ref('')
async function restore() {
  const epoch = ++restoreEpoch
  restoreRequest?.abort()
  if (ownsSessionLoad) session.cancelCompletedAuditLoad()
  ownsSessionLoad = false
  const request = new AbortController()
  restoreRequest = request
  restoring.value = true
  restoreError.value = ''
  selectedContract.value = null
  workflow.value = null
  try {
    const id = Number(route.query.contractId)
    if (Number.isInteger(id) && id > 0 && (session.contractId !== id || session.step < 2)) {
      if (session.busy || session.hasActiveAudit) throw new Error('请先完成当前审查任务，再切换合同')
      const status = await getAuditStatus(id, undefined, request.signal)
      if (epoch !== restoreEpoch) return
      if (!status.job_id) {
        selectedContract.value = { id, filename: String(route.query.filename || `合同 ${id}`) }
        await restoreWorkflow()
        return
      }
      if (!['done', 'review_required'].includes(status.status)) throw new Error('所选合同尚无完整审查结果，请进入合同审查继续处理')
      ownsSessionLoad = true
      await session.loadCompletedAudit(id, String(route.query.filename || `合同 ${id}`), status.job_id)
    } else {
      ownsSessionLoad = session.step < 2 && !session.busy && !session.hasActiveAudit
      await session.restoreCompletedAudit()
    }
    if (epoch !== restoreEpoch) return
    ownsSessionLoad = false
    if (session.contractId) selectedContract.value = { id: session.contractId, filename: session.filename }
    await restoreWorkflow()
  }
  catch (error) { if (epoch === restoreEpoch) restoreError.value = error instanceof Error ? error.message : '审查结果恢复失败' }
  finally { if (epoch === restoreEpoch) { restoring.value = false; ownsSessionLoad = false } }
}
onScopeDispose(() => { restoreEpoch++; restoreRequest?.abort(); if (ownsSessionLoad) session.cancelCompletedAuditLoad() })

const workflow = ref<WorkflowView | null>(null)
const workflowLoading = ref(false)
const workflowError = ref('')
const finalReviewOpen = ref(false)
const finalReviewError = ref('')
const finalComment = ref('')
const qualityComment = ref('')
const conflictComments = ref<Record<string, string>>({})
const finalReviewSnapshot = ref<WorkflowView | null>(null)
const finalReviewContractId = ref<number | null>(null)
const missingRectifications = computed(() => workflow.value?.missing_rectifications ?? [])
const finalizationBlocked = computed(() => !!workflow.value?.pending_count || missingRectifications.value.length > 0)
const workflowStateLabel = computed(() => {
  if (workflowError.value) return '加载失败'
  if (workflowLoading.value) return '加载中'
  return ({ not_available: '暂无快照', stale: '结果已失效', awaiting_review: '待终审',
    review_changed: '意见已变化', published: '已发布' })[workflow.value?.state || 'not_available']
})
async function restoreWorkflow() {
  const id = selectedContract.value?.id
  if (!id) return
  const epoch = restoreEpoch
  workflowLoading.value = true; workflowError.value = ''
  try { const result = await getWorkflow(id); if (epoch === restoreEpoch && id === selectedContract.value?.id) workflow.value = result }
  catch (error) { if (epoch === restoreEpoch) workflowError.value = error instanceof Error ? error.message : '工作流状态加载失败' }
  finally { if (epoch === restoreEpoch) workflowLoading.value = false }
}
function openFinalReview() {
  if (workflowLoading.value || !workflow.value?.can_finalize || finalizationBlocked.value) return
  // 表单绑定打开时的快照，不能把已变化的审查静默当作已确认。
  finalReviewSnapshot.value = workflow.value
  finalReviewContractId.value = session.contractId
  finalComment.value = ''; qualityComment.value = ''; conflictComments.value = {}; finalReviewError.value = ''
  finalReviewOpen.value = true
}
async function finalizeCurrentWorkflow() {
  const snapshot = finalReviewSnapshot.value
  if (workflowLoading.value || !snapshot?.can_finalize || !finalReviewContractId.value || !snapshot.review_fingerprint) return
  if (snapshot.pending_count || snapshot.missing_rectifications?.length || snapshot.state === 'stale' || snapshot.state === 'published') {
    finalReviewError.value = '当前审查尚不可终审，请先补齐复核与整改任务'; return
  }
  const comment = finalComment.value.trim()
  if (comment.length < 2) { finalReviewError.value = '请填写终审意见（至少2字）'; return }
  if (snapshot.requires_quality_ack && !qualityComment.value.trim()) { finalReviewError.value = '请填写质量核验意见'; return }
  const resolutions: Record<string, string> = {}
  for (const conflict of snapshot.conflicts || []) {
    const value = conflictComments.value[conflict.id]?.trim()
    if (!value) { finalReviewError.value = `请填写 ${conflict.id} 裁决意见`; return }
    resolutions[conflict.id] = value
  }
  finalReviewError.value = ''
  workflowLoading.value = true
  try {
    workflow.value = await finalizeWorkflow(finalReviewContractId.value, { expected_generation: snapshot.generation, expected_version: snapshot.version, review_fingerprint: snapshot.review_fingerprint, comment, quality_comment: qualityComment.value.trim(), conflict_resolutions: resolutions })
    finalReviewOpen.value = false
    ElMessage.success('人工终审已发布')
  } catch (error) { finalReviewError.value = error instanceof Error ? error.message : '终审发布失败，请刷新后重试' }
  finally { workflowLoading.value = false }
}

async function refreshFinalReview() {
  if (workflowLoading.value || !finalReviewContractId.value) return
  workflowLoading.value = true
  try {
    const updated = await getWorkflow(finalReviewContractId.value)
    workflow.value = updated
    finalReviewSnapshot.value = updated
    finalReviewError.value = '已刷新，请重新核对当前审查、质量说明和冲突裁决后确认发布。'
  } catch (error) { finalReviewError.value = error instanceof Error ? error.message : '终审状态刷新失败' }
  finally { workflowLoading.value = false }
}

// 未选择合同不注入演示风险。
const risks = computed<RiskOut[]>(() => isLive.value ? session.risks : [])
const contractName = computed(() => selectedContract.value?.filename || '')

// 按 Agent 分组
function risksOf(agent: AgentKey) {
  return risks.value.filter((r) => r.agent === agent)
}

// 单个 Agent 的统计：检出数 / 高风险数 / 依据已核验数
function statsOf(agent: AgentKey) {
  const list = risksOf(agent)
  const high = list.filter((r) => r.level === 'high').length
  const supported = list.filter(isEvidenceVerified).length
  return { count: list.length, high, supported }
}

// 协同总览统计
const overview = computed(() => {
  const total = risks.value.length
  const high = risks.value.filter((r) => r.level === 'high').length
  const confirmed = risks.value.filter((r) => r.review_status === 'confirmed').length
  const supported = risks.value.filter(isEvidenceVerified).length
  return { total, high, confirmed, supported }
})

const agentList = [AGENTS.legal, AGENTS.finance]
const sourceMeta = {
  ...AGENTS,
  system: { name: '规则校验', icon: 'Operation', accent: 'var(--muted)' },
}

const levelMeta: Record<string, { label: string; type: 'danger' | 'warning' | 'info' }> = {
  high: { label: '高', type: 'danger' },
  medium: { label: '中', type: 'warning' },
  low: { label: '低', type: 'info' },
}
const statusLabel: Record<string, string> = {
  pending: '待复核',
  confirmed: '已确认',
  ignored: '已忽略',
  to_modify: '需修改',
}

// 冲突消解裁定的视觉映射
const verdictMeta: Record<CrossCheck['verdict'], { label: string; type: 'danger' | 'warning' | 'success' }> = {
  conflict: { label: '候选冲突·待核对', type: 'danger' },
  watch: { label: '待观察', type: 'warning' },
  confirmed: { label: '已确认', type: 'success' },
}

// 后端记录是唯一来源，明确区分模型与规则校验。
const crossChecks = computed(() =>
  isLive.value && session.crossChecks.length
    ? session.crossChecks.map((c) => ({
        id: c.id,
        from: c.from_agent,
        to: c.to_agent,
        trigger: c.trigger,
        action: c.action,
        verdict: c.verdict,
        note: c.note,
      }))
    : [],
)
const conflictCount = computed(() => crossChecks.value.filter((c) => c.verdict === 'conflict').length)

// —— 分级风险人工干预：把每条风险归入绿/黄/红档 ——
// 优先用后端分档，旧记录按相同口径推导。
const RED_KEYWORDS = ['关联交易', '关联方', '重大赔偿', '税法争议', '舞弊', '主体缺失']
function tierOf(r: RiskOut): TierKey {
  if ('tier' in r && r.tier) return r.tier
  const sensitive = RED_KEYWORDS.some((k) => r.category.includes(k) || r.basis.includes(k))
  if (r.level === 'high' || sensitive) return 'red'
  if (
    r.level === 'low'
    && isEvidenceVerified(r)
  ) return 'green'
  return 'yellow'
}

// 各档统计：命中数 + 归入该档的风险清单。红档再叠加跨 Agent 冲突项数量。
const tierList = computed(() =>
  (Object.keys(RISK_TIERS) as TierKey[]).map((key) => {
    const items = risks.value.filter((r) => tierOf(r) === key)
    const extraConflicts = key === 'red' ? conflictCount.value : 0
    const meta = key === 'red' ? { ...RISK_TIERS[key], actionLabel: '登记会审需求',
      intervention: '建议法务、财务与合规共同复核；本系统仅登记会审需求',
      approvers: '由经办人另行协调法务、财务与合规人员' } : RISK_TIERS[key]
    return { meta, items, count: items.length + extraConflicts }
  }),
)

const escalating = ref(false)

async function onTierAction(key: TierKey) {
  if (key === 'yellow') {
    // 逐条核实 → 跳转合同审查页，真实复核抽屉已在那里
    goAudit()
    return
  }
  if (key === 'green') {
    goAudit()
    return
  }
  if (key === 'red') {
    // 仅登记需求；人员协调和审批仍沿用现有流程。
    if (!isLive.value || !session.contractId) {
      ElMessage.warning('请先完成合同审查，再登记会审需求')
      return
    }
    if (escalating.value) return
    escalating.value = true
    try {
      await client.patch(`/contracts/${session.contractId}/escalate`)
      ElMessage.success('已登记会审需求，请另行协调参会人员。')
      await restoreWorkflow()
    } catch (error) {
      ElMessage.error(error instanceof Error ? error.message : '登记失败，请检查网络或权限')
    } finally {
      escalating.value = false
    }
  }
}

function goAudit() {
  const requestedId = Number(route.query.contractId)
  const id = Number.isInteger(requestedId) && requestedId > 0 ? requestedId : session.contractId
  router.push({ path: '/audit', query: id ? { contractId: String(id), filename: id === session.contractId ? session.filename : String(route.query.filename || `合同 ${id}`), view: 'results' } : {} })
}
function recoverWorkflow() {
  if (workflow.value?.recovery_action === 'wait' && workflow.value.recovery_batch_id) {
    void router.push({ path: '/audit', query: { batch: String(workflow.value.recovery_batch_id) } })
    return
  }
  const current = selectedContract.value
  if (!current) return
  void router.push({ path: '/audit', query: { contractId: String(current.id),
    filename: current.filename, view: 'results', ...(workflow.value?.recovery_action === 'wait' ? {} : { reaudit: '1' }) } })
}
watch(() => route.query.contractId, restore, { immediate: true })
</script>

<template>
  <div v-loading="session.busy || restoring" class="collab-page">
    <el-alert v-if="restoreError" :title="restoreError" type="error" :closable="false">
      <el-button @click="restore">重新加载</el-button>
    </el-alert>
    <!-- 顶部：数据源状态 + 当前合同 -->
    <div class="page-head">
      <div class="src-badge" :class="{ live: isLive }">
        <span class="dot" />
        {{ isLive ? '真实审查会话' : unavailableWorkflow ? '待重新审查' : '尚未选择审查结果' }}
      </div>
      <div class="head-right">
        <span class="mono contract-name">{{ contractName }}</span>
        <el-button v-if="!isLive && !unavailableWorkflow" size="small" :icon="'MagicStick'" @click="goAudit">
          去上传合同并审查
        </el-button>
      </div>
    </div>

    <!-- 无真实会话：引导用户先完成合同审查 -->
    <div v-if="!isLive && !unavailableWorkflow" class="no-data-guide">
      <el-icon :size="36"><DocumentChecked /></el-icon>
      <p>在合同审查中打开已完成的结果，即可查看真实协作分析；刷新后自动恢复。</p>
      <el-button size="small" @click="router.push('/reports')">从报表选择合同</el-button>
      <el-button type="primary" size="small" @click="goAudit">去上传合同并审查</el-button>
    </div>

    <el-card v-if="isLive || unavailableWorkflow" shadow="never" class="workflow-card" v-loading="workflowLoading">
      <template #header><div class="card-head"><span>审查工作流 · 主风险与终审</span><el-tag size="small" :type="workflow?.state === 'published' ? 'success' : workflow?.state === 'stale' ? 'danger' : 'warning'">{{ workflowStateLabel }}</el-tag></div></template>
      <el-alert v-if="workflowError" :title="workflowError" type="error" :closable="false" />
      <el-alert v-else-if="workflow?.state === 'not_available'" title="当前合同需重新审查后继续终审" type="warning" :closable="false">
        <p>{{ workflow.message || '当前代次尚无工作流快照，请先完成审查。' }}</p>
        <p>请重新审查当前合同，再进行人工复核与终审。</p>
        <el-button type="primary" @click="recoverWorkflow">重新审查当前合同</el-button>
      </el-alert>
      <template v-else-if="workflow">
        <p class="status-note">主风险 {{ workflow.groups?.length || 0 }} 项 · 待复核风险 {{ workflow.pending_count || 0 }} 项 · 定向复查 {{ workflow.directed_reviews?.length || 0 }} 项</p>
        <div class="workflow-next-actions">
          <el-alert v-if="workflow.state === 'stale'" title="当前结果已失效，请先恢复有效审查" type="warning" :closable="false">
            <ul v-if="workflow.stale_reasons?.length" class="stale-reasons"><li v-for="reason in workflow.stale_reasons" :key="reason.code">{{ reason.message }}</li></ul>
            <p v-else class="status-note">当前结果与合同、资料或任务状态不一致，请重新审查后继续终审。</p>
            <el-button type="primary" @click="recoverWorkflow">{{ workflow.recovery_action === 'wait' ? '查看当前审查进度' : '重新审查当前合同' }}</el-button>
          </el-alert>
          <template v-else>
            <p v-if="workflow.pending_count" class="status-note">请先逐项完成人工复核，再进行终审发布。</p>
            <el-button v-if="workflow.pending_count" type="primary" @click="goAudit">逐项复核风险</el-button>
            <el-alert v-if="missingRectifications.length" title="需修改风险尚未关联整改任务，请先补齐" type="warning" :closable="false">
              <ul><li v-for="risk in missingRectifications" :key="risk.risk_id">{{ risk.category }} · 风险 #{{ risk.risk_id }}</li></ul>
              <el-button @click="goAudit">补齐整改计划</el-button>
            </el-alert>
            <el-button v-if="workflow.can_finalize && workflow.state !== 'published'" type="primary" :disabled="workflowLoading || finalizationBlocked" @click="openFinalReview">填写终审并发布</el-button>
            <el-button v-else-if="workflow.state === 'published'" disabled>已完成终审发布</el-button>
          </template>
        </div>
        <p v-if="workflow.state === 'published'" class="status-note">当前合同第 {{ workflow.generation ?? '未知' }} 代人工终审已发布。发布记录保留本次复核范围，不代表所有依据均已核验通过。</p>
        <div v-if="workflow.groups?.length" class="workflow-groups"><span v-for="group in workflow.groups" :key="group.issue_id" class="workflow-group">{{ group.category }} · {{ group.agents.map(agentLabel).join(' / ') }}</span></div>
        <p v-if="workflow.conflicts?.length" class="status-note"><template v-if="workflow.state === 'published'">已记录 {{ workflow.conflicts.length }} 项待核事项的人工处理意见；复查记录仍保留供追溯。</template><template v-else>仍有 {{ workflow.conflicts.length }} 项待核事项需记录人工处理意见；自动复查不能替代终审。</template></p>
        <p v-for="conflict in workflow.conflicts" :key="conflict.id" class="status-note">{{ conflict.id }} · {{ workflowExplanation(conflict.trigger) }}：{{ workflowExplanation(conflict.note) }}</p>
        <div v-for="review in workflow.directed_reviews" :key="review.check_id" class="workflow-review-item">
          <p class="status-note">{{ review.check_id }} · {{ review.target_agent === 'legal' ? '法务' : review.target_agent === 'finance' ? '财务' : '人工' }}复查：{{ directedReviewLabel(review) }}</p>
          <p v-if="review.reason_code" class="status-note">{{ workflowExplanation(review.reason_code) }}</p>
        </div>
        <section v-if="workflow.review?.comment" class="human-review-record" aria-label="人工终审记录">
          <h3>人工终审记录</h3>
          <p v-if="workflow.reviewed_at" class="status-note">{{ new Date(workflow.reviewed_at).toLocaleString('zh-CN') }}</p>
          <p class="status-note">终审意见：{{ workflow.review.comment }}</p>
          <p v-if="workflow.review.quality_comment" class="status-note">质量核验：{{ workflow.review.quality_comment }}</p>
          <p v-for="(comment, checkId) in workflow.review.conflict_resolutions" :key="checkId" class="status-note">{{ checkId }} 人工意见：{{ comment }}</p>
        </section>
      </template>
      <el-empty v-else description="当前代次尚无工作流快照，请先完成审查" />
      <el-button :disabled="workflowLoading" @click="restoreWorkflow">刷新工作流</el-button>
    </el-card>

    <!-- 以下仅在有真实审查会话时展示 -->
    <template v-if="isLive">

    <!-- 交叉验证 / 冲突消解：协同核心，展示跨 Agent 触发 -->
    <el-card shadow="never" class="cross-card">
      <template #header>
        <div class="card-head">
          <span>交叉验证 · 冲突消解</span>
          <el-tag v-if="conflictCount" type="danger" size="small">{{ conflictCount }} 项冲突需会审</el-tag>
        </div>
      </template>
      <div class="cross-list">
        <el-empty v-if="!crossChecks.length" description="暂无跨智能体冲突记录" />
        <article
          v-for="c in crossChecks"
          :key="c.id"
          class="cross-item"
          :class="`v-${c.verdict}`"
        >
          <div class="cross-flow">
            <span class="cross-agent" :style="{ '--accent': (sourceMeta[c.from] || sourceMeta.system).accent }">
              <el-icon><component :is="(sourceMeta[c.from] || sourceMeta.system).icon" /></el-icon>{{ (sourceMeta[c.from] || sourceMeta.system).name }}
            </span>
            <span class="cross-dir mono">触发 →</span>
            <span class="cross-agent" :style="{ '--accent': (sourceMeta[c.to] || sourceMeta.system).accent }">
              <el-icon><component :is="(sourceMeta[c.to] || sourceMeta.system).icon" /></el-icon>{{ (sourceMeta[c.to] || sourceMeta.system).name }}
            </span>
            <el-tag :type="verdictMeta[c.verdict].type" size="small" class="cross-verdict">
              {{ verdictMeta[c.verdict].label }}
            </el-tag>
          </div>
          <div class="cross-body">
            <p><b>触发条件</b>{{ workflowExplanation(c.trigger) }}</p>
            <p><b>核对建议</b>{{ workflowExplanation(c.action) }}</p>
            <p class="cross-note"><b>检查说明</b><span>{{ workflowExplanation(c.note) }}</span></p>
          </div>
        </article>
      </div>
    </el-card>

    <!-- 分级风险人工干预：绿/黄/红三档看板，动态决定人工介入深度 -->
    <el-card shadow="never" class="tier-card">
      <template #header>
        <div class="card-head">
          <span>分级风险 · 人工干预策略</span>
          <span class="mono status-note tier-note">按证据状态 + 风险等级 + 冲突动态分档</span>
        </div>
      </template>
      <div class="tier-board">
        <section
          v-for="t in tierList"
          :key="t.meta.key"
          class="tier-col"
          :class="`tier-${t.meta.key}`"
          :style="{ '--accent': t.meta.accent }"
        >
          <div class="tier-head">
            <span class="tier-dot" />
            <b>{{ t.meta.label }}</b>
            <span class="tier-count mono">{{ t.count }}</span>
          </div>
          <dl class="tier-meta">
            <dt>判定标准</dt>
            <dd>{{ t.meta.criteria }}</dd>
            <dt>介入策略</dt>
            <dd>{{ t.meta.intervention }}</dd>
            <dt>参与建议</dt>
            <dd>{{ t.meta.approvers }}</dd>
          </dl>
          <ul v-if="t.items.length" class="tier-items">
            <li v-for="r in t.items" :key="r.id">
              <span class="ti-cat">{{ r.category }}</span>
              <span class="ti-conf mono">{{ riskEvidenceMeta(r).label }}</span>
            </li>
            <li v-if="t.meta.key === 'red' && conflictCount" class="ti-extra">
              + {{ conflictCount }} 项跨 Agent 冲突
            </li>
          </ul>
          <p v-else class="tier-empty">本档暂无风险项</p>
          <!-- C2：红档 disabled 时加 tooltip 说明原因 -->
          <el-tooltip
            :disabled="!(t.meta.key === 'red' && t.count === 0)"
            content="当前无红档风险，无需登记会审需求"
            placement="top"
          >
            <span style="display: inline-block">
              <el-button
                class="tier-btn"
                :disabled="t.count === 0"
                :loading="t.meta.key === 'red' && escalating"
                :type="t.meta.key === 'red' ? 'danger' : 'default'"
                size="small"
                @click="onTierAction(t.meta.key)"
              >
                {{ t.meta.actionLabel }}
              </el-button>
            </span>
          </el-tooltip>
        </section>
      </div>
      <p class="disclaimer">
        系统按证据状态和风险等级安排人工介入：原文与依据已核验的低风险进入绿档，黄档逐条核实，红档建议三方共同复核。
        分档结果仅供辅助，最终以人工复核为准。
      </p>
      <p class="disclaimer">登记仅保存需求和操作记录；请另行协调法务、财务与合规人员，审批沿用现有线下或 OA 流程。</p>
    </el-card>

    <!-- 协同总览 KPI -->
    <div class="overview-kpis">
      <div class="kpi"><span>协同检出</span><strong class="mono">{{ overview.total }}</strong></div>
      <div class="kpi"><span>高风险</span><strong class="mono seal-num">{{ overview.high }}</strong></div>
      <div class="kpi"><span>已确认</span><strong class="mono">{{ overview.confirmed }}</strong></div>
      <div class="kpi"><span>依据已核验</span><strong class="mono">{{ overview.supported }}</strong></div>
    </div>

    <!-- 结果分析：按 Agent 分栏的风险清单对比 -->
    <div class="result-lanes">
      <section
        v-for="a in agentList"
        :key="a.key"
        class="result-lane"
        :style="{ '--accent': a.accent }"
      >
        <div class="result-lane-head">
          <el-icon><component :is="a.icon" /></el-icon>
          <b>{{ a.name }}</b>
          <el-tag size="small" effect="plain">{{ statsOf(a.key).count }} 条</el-tag>
        </div>

        <el-empty
          v-if="risksOf(a.key).length === 0"
          :image-size="60"
          description="该 Agent 未检出风险"
        />
        <div v-else class="risk-list">
          <article
            v-for="r in risksOf(a.key)"
            :key="r.id"
            class="risk-card"
            :class="`lvl-${r.level}`"
          >
            <div class="risk-head">
              <el-tag :type="levelMeta[r.level].type" size="small">
                {{ levelMeta[r.level].label }}风险
              </el-tag>
              <span class="risk-cat">{{ r.category }}</span>
              <el-tag size="small" effect="plain" class="status-tag">
                {{ statusLabel[r.review_status] }}
              </el-tag>
            </div>
            <h3 class="risk-problem-title">{{ riskTitle(r) }}</h3>
            <p class="risk-line">{{ r.suggestion }}</p>
            <RiskEvidenceStatus :risk="r" compact />
            <div class="risk-foot">
              <span class="basis mono">{{ r.basis }}</span>
              <span class="conf mono">{{ riskEvidenceMeta(r).label }}</span>
              <span class="trace mono">决策：{{ decisionMeta(r.decision_trace?.status).label }}</span>
            </div>
          </article>
        </div>
      </section>
    </div>

    <details class="agent-introduction">
      <summary>查看审查分工与关注范围</summary>
      <div class="agent-cards">
        <el-card v-for="a in agentList" :key="a.key" shadow="never" class="agent-card" :style="{ '--accent': a.accent }">
          <div class="agent-card-head">
            <div class="agent-title"><el-icon :size="22"><component :is="a.icon" /></el-icon><div><b>{{ a.name }}</b><small>{{ a.role }}</small></div></div>
            <div class="agent-stat mono"><span>{{ statsOf(a.key).count }}</span><em>检出</em></div>
          </div>
          <div class="agent-section"><h4>关注维度</h4><div class="chip-row"><span v-for="f in a.focus" :key="f" class="chip">{{ f }}</span></div></div>
          <div class="agent-mini-kpis"><div><span>高风险</span><strong class="seal-num">{{ statsOf(a.key).high }}</strong></div><div><span>依据已核验</span><strong>{{ statsOf(a.key).supported }}</strong></div></div>
        </el-card>
      </div>
    </details>

    </template><!-- end v-if="isLive" -->
    <el-dialog v-model="finalReviewOpen" title="人工终审" width="min(640px, calc(100vw - 24px))" :close-on-click-modal="false" :close-on-press-escape="!workflowLoading" :show-close="!workflowLoading">
      <el-form label-position="top" @submit.prevent="finalizeCurrentWorkflow">
        <el-form-item label="终审意见" label-for="final-review-comment" required>
          <el-input id="final-review-comment" v-model="finalComment" type="textarea" :rows="3" :maxlength="2000" :disabled="workflowLoading" />
        </el-form-item>
        <el-form-item v-if="finalReviewSnapshot?.requires_quality_ack" label="质量核验意见" label-for="final-quality-comment" required>
          <p class="status-note">请记录对解析缺页、事实校验或依据待核验等问题的人工核对情况。</p>
          <el-input id="final-quality-comment" v-model="qualityComment" type="textarea" :rows="3" :maxlength="2000" :disabled="workflowLoading" />
        </el-form-item>
        <el-form-item v-for="conflict in finalReviewSnapshot?.conflicts" :key="conflict.id" :label="`${conflict.id} 裁决意见`" :label-for="`conflict-${conflict.id}`" required>
          <p class="status-note">{{ workflowExplanation(conflict.trigger) }}：{{ workflowExplanation(conflict.note) }}</p>
          <el-input :id="`conflict-${conflict.id}`" v-model="conflictComments[conflict.id]" type="textarea" :rows="2" :maxlength="2000" :disabled="workflowLoading" />
        </el-form-item>
        <el-alert v-if="finalReviewError" :title="finalReviewError" type="error" :closable="false" />
      </el-form>
      <template #footer>
        <el-button :disabled="workflowLoading" @click="refreshFinalReview">刷新终审状态</el-button>
        <el-button :disabled="workflowLoading" @click="finalReviewOpen = false">取消</el-button>
        <el-button type="primary" :loading="workflowLoading" @click="finalizeCurrentWorkflow">确认发布</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.agent-introduction { padding:16px; border:1px solid var(--line); border-radius:var(--r-md); }
.agent-introduction summary { cursor:pointer; font-size:14px; color:var(--brass); }
.agent-introduction summary:focus-visible { outline:2px solid var(--brass); outline-offset:3px; }
.agent-introduction .agent-cards { margin-top:16px; }
.workflow-next-actions { display:flex; align-items:flex-start; flex-wrap:wrap; gap:10px; margin:12px 0; }
.workflow-next-actions > .status-note { flex-basis:100%; margin:0; }
.workflow-next-actions :deep(.el-button + .el-button) { margin-left:0; }
.stale-reasons { margin:8px 0 12px; padding-left:18px; line-height:1.7; }
.workflow-review-item { padding:8px 0; border-top:1px solid var(--line); }
.human-review-record { margin-top:16px; padding-top:12px; border-top:1px solid var(--line); }
.human-review-record h3 { margin:0; font-size:14px; color:var(--ivory); }
.risk-problem-title { color: var(--ivory); margin: 8px 0; font: 600 15px/1.6 var(--sans); overflow-wrap: anywhere; }
.collab-page {
  display: flex;
  flex-direction: column;
  gap: 20px;
}
.workflow-card { border-top: 3px solid var(--amber); }
.workflow-groups { display:flex; flex-wrap:wrap; gap:8px; margin:10px 0 14px; }
.workflow-group { border:1px solid var(--line); border-radius:999px; padding:5px 9px; font-size:12px; color:var(--ivory-dim); }
.page-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.src-badge {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  padding: 5px 12px;
  border-radius: var(--r-pill);
  font-size: 12px;
  font-family: var(--mono);
  color: var(--amber);
  background: var(--amber-soft);
}
.src-badge.live {
  color: var(--sage);
  background: var(--sage-soft);
}
.src-badge .dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: currentColor;
}
.head-right {
  display: flex;
  align-items: center;
  gap: 12px;
}
.contract-name {
  font-size: 12px;
  color: var(--ivory-dim);
}

/* —— Agent 名片 —— */
.agent-cards {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 20px;
}
.agent-card {
  border-top: 3px solid var(--accent);
}
.agent-card-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 16px;
}
.agent-title {
  display: flex;
  align-items: center;
  gap: 10px;
  color: var(--accent);
}
.agent-title b {
  display: block;
  font-size: 15px;
  color: var(--ivory);
}
.agent-title small {
  font-size: 12px;
  color: var(--muted);
}
.agent-stat {
  text-align: center;
  color: var(--accent);
}
.agent-stat span {
  font-size: 26px;
  font-weight: 700;
  line-height: 1;
}
.agent-stat em {
  display: block;
  font-size: 12px;
  font-style: normal;
  color: var(--muted);
}
.agent-section {
  margin-bottom: 14px;
}
.agent-section h4 {
  margin: 0 0 8px;
  font-size: 13px;
  color: var(--ivory);
  font-weight: 600;
}
.chip-row {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.chip {
  font-size: 12px;
  padding: 3px 9px;
  border-radius: var(--r-xs);
  background: var(--ink-3);
  color: var(--ivory-dim);
}
.agent-mini-kpis {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 12px;
  margin-top: 16px;
  padding-top: 14px;
  border-top: 1px solid var(--line);
}
.agent-mini-kpis div {
  display: flex;
  flex-direction: column;
  gap: 3px;
}
.agent-mini-kpis span {
  font-size: 12px;
  color: var(--muted);
}
.agent-mini-kpis strong {
  font-size: 18px;
  color: var(--ivory);
}
.seal-num {
  color: var(--seal);
}

/* —— 无数据引导 —— */
.no-data-guide {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 12px;
  padding: 40px 20px;
  border: 1px dashed var(--line);
  border-radius: var(--r-md);
  background: var(--ink-2);
  color: var(--ivory-dim);
}
.no-data-guide p {
  margin: 0;
  font-size: 13px;
  text-align: center;
}

/* —— 交叉验证 / 冲突消解 —— */
.cross-list {
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.cross-item {
  border: 1px solid var(--line);
  border-left: 3px solid var(--muted);
  border-radius: var(--r-md);
  padding: 12px 14px;
  background: var(--ink-3);
}
.cross-item.v-conflict {
  border-left-color: var(--seal);
  background: var(--seal-soft);
}
.cross-item.v-watch {
  border-left-color: var(--amber);
}
.cross-item.v-confirmed {
  border-left-color: var(--sage);
}
.cross-flow {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  margin-bottom: 10px;
}
.cross-agent {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-size: 13px;
  font-weight: 600;
  color: var(--accent);
}
.cross-dir {
  font-size: 12px;
  color: var(--muted);
}
.cross-verdict {
  margin-left: auto;
}
.cross-body p {
  margin: 4px 0;
  font-size: 12px;
  line-height: 1.7;
  color: var(--ivory-dim);
}
.cross-body b {
  display: inline-block;
  min-width: 60px;
  color: var(--muted);
  font-weight: 600;
  margin-right: 6px;
}
.cross-note {
  padding-top: 6px;
  margin-top: 6px !important;
  border-top: 1px dashed var(--line);
}
.cross-note b {
  color: var(--seal);
}

/* —— 分级风险三档看板 —— */
.tier-note {
  color: var(--muted);
}
.tier-board {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 16px;
}
.tier-col {
  border: 1px solid var(--line);
  border-top: 3px solid var(--accent);
  border-radius: var(--r-md);
  padding: 14px;
  background: var(--ink-3);
  display: flex;
  flex-direction: column;
}
.tier-head {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 12px;
}
.tier-dot {
  width: 9px;
  height: 9px;
  border-radius: 50%;
  background: var(--accent);
  flex: none;
}
.tier-head b {
  color: var(--ivory);
  font-size: 14px;
}
.tier-count {
  margin-left: auto;
  font-size: 20px;
  font-weight: 700;
  color: var(--accent);
}
.tier-meta {
  margin: 0 0 12px;
  display: grid;
  grid-template-columns: auto 1fr;
  gap: 6px 10px;
  font-size: 12px;
}
.tier-meta dt {
  color: var(--muted);
  white-space: nowrap;
}
.tier-meta dd {
  margin: 0;
  color: var(--ivory-dim);
  line-height: 1.5;
}
.tier-items {
  margin: 0 0 12px;
  padding: 10px;
  list-style: none;
  background: var(--bg-soft);
  border-radius: var(--r-sm);
  border: 1px dashed var(--line);
  flex: 1;
}
.tier-items li {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 12px;
  color: var(--ivory-dim);
  padding: 3px 0;
}
.ti-cat {
  flex: 1;
}
.ti-conf {
  color: var(--accent);
  font-size: 12px;
}
.ti-extra {
  color: var(--seal);
  font-weight: 600;
  padding-top: 6px !important;
  margin-top: 4px;
  border-top: 1px dashed var(--line);
}
.tier-empty {
  margin: 0 0 12px;
  padding: 14px;
  text-align: center;
  font-size: 12px;
  color: var(--muted);
  background: var(--bg-soft);
  border-radius: var(--r-sm);
  flex: 1;
}
.tier-btn {
  width: 100%;
}
.disclaimer {
  margin: 14px 0 0;
  font-size: 12px;
  line-height: 1.7;
  color: var(--muted);
  padding-top: 12px;
  border-top: 1px dashed var(--line);
}

/* —— 协同总览 KPI —— */
.overview-kpis {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 16px;
}
.kpi {
  background: var(--ink-3);
  border: 1px solid var(--line);
  border-radius: var(--r-sm);
  padding: 14px 16px;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.kpi span {
  font-size: 12px;
  color: var(--muted);
}
.kpi strong {
  font-size: 24px;
  color: var(--ivory);
}

/* —— 结果分栏对比 —— */
.result-lanes {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 20px;
  align-items: start;
}
.result-lane {
  border: 1px solid var(--line);
  border-top: 3px solid var(--accent);
  border-radius: var(--r-md);
  padding: 16px;
  background: var(--bg, transparent);
}
.result-lane-head {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 14px;
  color: var(--accent);
}
.result-lane-head b {
  color: var(--ivory);
  font-size: 14px;
}
.risk-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.risk-card {
  border: 1px solid var(--line);
  border-radius: var(--r-md);
  padding: 12px 14px;
  position: relative;
}
.risk-card::before {
  content: '';
  position: absolute;
  left: 0;
  top: 0;
  bottom: 0;
  width: 3px;
  border-radius: var(--r-sm) 0 0 var(--r-sm);
}
.risk-card.lvl-high::before {
  background: var(--seal);
}
.risk-card.lvl-medium::before {
  background: var(--amber);
}
.risk-card.lvl-low::before {
  background: var(--sage);
}
.risk-head {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 6px;
}
.risk-cat {
  font-weight: 600;
  color: var(--ivory);
  font-size: 13px;
}
.status-tag {
  margin-left: auto;
}
.risk-line {
  margin: 0 0 8px;
  font-size: 12px;
  color: var(--ivory-dim);
  line-height: 1.6;
}
.risk-foot {
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding-top: 8px;
  border-top: 1px dashed var(--line);
}
.basis {
  font-size: 12px;
  color: var(--muted);
  line-height: 1.5;
}
.conf {
  font-size: 12px;
  color: var(--accent);
  align-self: flex-end;
}
@media (max-width: 1180px) {
  .agent-cards,
  .result-lanes,
  .tier-board {
    grid-template-columns: 1fr;
  }
  .overview-kpis {
    grid-template-columns: 1fr 1fr;
  }
}
</style>
