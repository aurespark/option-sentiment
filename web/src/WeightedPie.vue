<script setup>
import { computed } from 'vue'
import Chart from './Chart.vue'

// 權值股買賣力道圓餅圖：買進 vs 賣出占比；紅漲綠跌，色值同 style.css --call/--put
const props = defineProps({ w: Object, height: { type: String, default: '16rem' } })
const has = computed(() => (props.w?.buy ?? 0) + (props.w?.sell ?? 0) > 0)
const option = computed(() => ({
  tooltip: { trigger: 'item' },
  legend: { bottom: 0 },
  series: [{ type: 'pie', radius: ['45%', '70%'], center: ['50%', '45%'],
    label: { formatter: '{b} {d}%', color: '#1d2433' },
    data: [{ name: '買進', value: props.w?.buy ?? 0, itemStyle: { color: '#c8102e' } },
           { name: '賣出', value: props.w?.sell ?? 0, itemStyle: { color: '#0e7c4a' } }] }],
}))
</script>

<template>
  <Chart v-if="has" :option="option" label="權值股買進與賣出占比圓餅圖" :style="{ height }" />
  <p v-else class="empty">夜盤無權值股力道（09:00–13:30 才有）。</p>
</template>
