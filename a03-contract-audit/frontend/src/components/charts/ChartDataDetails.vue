<script setup lang="ts">
defineProps<{ title: string; headers: string[]; rows: (string | number)[][]; description: string }>()
</script>

<template>
  <details class="chart-data">
    <summary>查看{{ title }}与说明</summary>
    <p class="chart-explanation">{{ description }}</p>
    <div class="chart-table-scroll" tabindex="0" role="region" :aria-label="title + '表格'">
      <table :aria-label="title">
        <thead><tr><th v-for="header in headers" :key="header" scope="col">{{ header }}</th></tr></thead>
        <tbody><tr v-for="(row, index) in rows" :key="index"><td v-for="(value, column) in row" :key="column">{{ value }}</td></tr></tbody>
      </table>
      <p v-if="!rows.length">当前范围暂无可列示数据。</p>
    </div>
  </details>
</template>

<style scoped>
.chart-data { margin-top: 10px; font-size: 13px; color: var(--ivory-dim); }
summary { cursor: pointer; min-height: 40px; line-height: 40px; overflow-wrap: anywhere; }
summary:focus-visible,.chart-table-scroll:focus-visible { outline: 2px solid var(--brass); outline-offset: 2px; }
.chart-explanation { line-height: 1.7; margin: 4px 0 12px; overflow-wrap: anywhere; }
.chart-table-scroll { max-height: 360px; overflow: auto; }
table { width: 100%; border-collapse: collapse; font-size: 13px; font-variant-numeric: tabular-nums; }
th,td { padding: 10px 8px; border-bottom: 1px solid var(--line); text-align: left; overflow-wrap: anywhere; }
thead th { position: sticky; top: 0; background: var(--ink-2); color: var(--muted); }
</style>
