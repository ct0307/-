<script setup lang="ts">
import { computed } from 'vue'
import { riskEvidenceDimensions } from '@/utils/risk-evidence'

const props = defineProps<{
  risk: Parameters<typeof riskEvidenceDimensions>[0]
  compact?: boolean
}>()
const dimensions = computed(() => riskEvidenceDimensions(props.risk))
</script>

<template>
  <dl class="evidence-status" :class="{ compact }" aria-label="风险核验与人工处理状态">
    <div v-for="item in dimensions" :key="item.key" :class="['evidence-dimension', item.type]">
      <dt>{{ item.name }}</dt>
      <dd><span class="state-dot" aria-hidden="true" />{{ item.label }}</dd>
    </div>
  </dl>
</template>

<style scoped>
.evidence-status { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px 16px; margin: 12px 0 18px; padding: 14px; border: 1px solid var(--line); border-radius: var(--r-md); background: var(--ink-3); font-family: var(--sans); }
.evidence-dimension { min-width: 0; }
dt { color: var(--ivory-dim); font-size: 13px; line-height: 1.5; }
dd { display: flex; align-items: center; gap: 6px; margin: 3px 0 0; color: var(--ivory); font-size: 13px; line-height: 1.5; overflow-wrap: anywhere; }
.state-dot { width: 5px; height: 5px; flex: none; border-radius: 50%; background: var(--amber); }
.success .state-dot { background: var(--sage); }.danger .state-dot { background: var(--seal); }
.compact { padding: 10px 0 0; margin: 10px 0 0; background: transparent; border: 0; border-top: 1px solid var(--line); gap: 8px 14px; }
.compact .evidence-dimension { display: flex; flex-wrap: wrap; align-items: baseline; gap: 4px 8px; }
.compact dd { margin: 0; font-size: 13px; }
@media (min-width: 960px) { .compact { grid-template-columns: repeat(4, minmax(0, 1fr)); }.compact .evidence-dimension { display: block; }.compact dd { margin-top: 3px; } }
@media (max-width: 480px) { .evidence-status { gap: 10px; }.compact { gap: 8px 10px; } }
</style>
