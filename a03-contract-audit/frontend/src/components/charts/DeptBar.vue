<script setup lang="ts">
// 部门风险排行（横向条形）
import { computed } from 'vue'
import type { EChartsCoreOption } from 'echarts/core'
import BaseChart from './BaseChart.vue'
import ChartDataDetails from './ChartDataDetails.vue'
import type { ReportData } from '@/mock/reports'
import { readThemePalette, useTheme } from '@/theme/theme'

const props = defineProps<{ data: ReportData['depts'] }>()
const { effectiveTheme } = useTheme()
const chartHeight = computed(() => `${Math.max(260, props.data.length * 32 + 40)}px`)
const tableRows = computed(() => [...props.data].sort((a, b) => b.risk - a.risk).map(row => [row.name, row.risk]))

const option = computed<EChartsCoreOption>(() => {
  effectiveTheme.value
  const palette = readThemePalette()
  const sorted = [...props.data].sort((a, b) => a.risk - b.risk)
  return {
    textStyle: { color: palette.textSecondary, fontFamily: 'JetBrains Mono, PingFang SC, sans-serif' },
    tooltip: {
      trigger: 'axis',
      axisPointer: { type: 'shadow' },
      backgroundColor: palette.surface,
      borderColor: palette.lineStrong,
      textStyle: { color: palette.text },
    },
    grid: { left: 90, right: 30, top: 10, bottom: 20 },
    xAxis: {
      type: 'value',
      splitLine: { lineStyle: { color: palette.line } },
      axisLabel: { color: palette.muted },
    },
    yAxis: {
      type: 'category',
      data: sorted.map((d) => d.name),
      axisLine: { lineStyle: { color: palette.lineStrong } },
      axisLabel: { color: palette.textSecondary, width: 80, overflow: 'truncate' },
    },
    series: [
      {
        type: 'bar',
        data: sorted.map((d) => d.risk),
        barWidth: 14,
        itemStyle: { color: palette.brass, borderRadius: [0, 4, 4, 0] },
        label: { show: true, position: 'right', color: palette.muted },
      },
    ],
  }
})
</script>

<template>
  <div>
    <div class="chart-scroll" tabindex="0" role="region" aria-label="部门风险图，可滚动查看全部部门">
      <BaseChart :option="option" :height="chartHeight" aria-hidden="true" />
    </div>
    <ChartDataDetails title="部门风险数据" :headers="['部门', '风险条数']" :rows="tableRows" :description="`共 ${data.length} 个部门、${data.reduce((sum, row) => sum + row.risk, 0)} 条风险。图中每个部门单独展示；部门较多时可滚动，下表列出全部部门及完整名称。`" />
  </div>
</template>

<style scoped>
.chart-scroll { max-height: 380px; overflow-y: auto; overflow-x: hidden; }
.chart-scroll:focus-visible { outline: 2px solid var(--brass); outline-offset: 2px; }
</style>
