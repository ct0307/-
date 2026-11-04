<script setup lang="ts">
// 合同审查趋势折线图（3 系列：审查总数 / 通过数 / 高风险数）
import { computed } from 'vue'
import type { EChartsCoreOption } from 'echarts/core'
import BaseChart from './BaseChart.vue'
import ChartDataDetails from './ChartDataDetails.vue'
import type { ReportData } from '@/mock/reports'
import { readThemePalette, useTheme } from '@/theme/theme'

const props = withDefaults(defineProps<{ data: ReportData['trend']; labels?: [string, string, string]; note?: string }>(), { labels: () => ['审查总数', '通过数', '高风险数'], note: '' })
const { effectiveTheme } = useTheme()
const tableRows = computed(() => props.data.labels.map((day, i) => [day, props.data.total[i] ?? 0, props.data.pass[i] ?? 0, props.data.risk[i] ?? 0]))
const explanation = computed(() => {
  const last = tableRows.value.at(-1)
  return (last ? `截至 ${last[0]}，${props.labels[0]} ${last[1]} 份，${props.labels[1]} ${last[2]} 份，${props.labels[2]} ${last[3]} 份。` : '暂无有效日期可展示累计分布。') + `按北京时间导入日期累计展示当前状态，不表示历史审查效果。${props.note}`
})

const option = computed<EChartsCoreOption>(() => {
  effectiveTheme.value
  const palette = readThemePalette()
  return {
    color: [palette.brass, palette.sage, palette.seal],
    textStyle: { color: palette.textSecondary, fontFamily: 'JetBrains Mono, PingFang SC, sans-serif' },
    tooltip: {
      trigger: 'axis',
      backgroundColor: palette.surface,
      borderColor: palette.lineStrong,
      textStyle: { color: palette.text },
    },
    legend: { data: props.labels, top: 0, textStyle: { color: palette.textSecondary } },
    grid: { left: 40, right: 20, top: 40, bottom: 30 },
    xAxis: {
      type: 'category',
      data: props.data.labels,
      axisLine: { lineStyle: { color: palette.lineStrong } },
      axisLabel: { color: palette.muted },
    },
    yAxis: {
      type: 'value',
      splitLine: { lineStyle: { color: palette.line } },
      axisLabel: { color: palette.muted },
    },
    series: [
      {
        name: props.labels[0],
        type: 'line',
        smooth: true,
        data: props.data.total,
        areaStyle: { opacity: 0.12 },
        lineStyle: { width: 2.5 },
      },
      { name: props.labels[1], type: 'line', smooth: true, data: props.data.pass, lineStyle: { width: 2 } },
      { name: props.labels[2], type: 'line', smooth: true, data: props.data.risk, lineStyle: { width: 2 } },
    ],
  }
})
</script>

<template>
  <div>
    <BaseChart :option="option" height="260px" aria-hidden="true" />
    <ChartDataDetails title="导入日期数据" :headers="['导入日期（北京时间）', ...labels]" :rows="tableRows" :description="explanation" />
  </div>
</template>
