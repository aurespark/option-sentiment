<script setup>
import { BarChart, CandlestickChart, LineChart, PieChart } from 'echarts/charts'
import { DataZoomComponent, GridComponent, LegendComponent, MarkLineComponent, TooltipComponent } from 'echarts/components'
import * as echarts from 'echarts/core'
import { CanvasRenderer } from 'echarts/renderers'
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'

echarts.use([LineChart, BarChart, PieChart, CandlestickChart, GridComponent, TooltipComponent, LegendComponent, DataZoomComponent, MarkLineComponent, CanvasRenderer])

// label：給螢幕閱讀器的圖表說明（圖本身是 canvas）
const props = defineProps({ option: Object, label: String })
const el = ref()
let chart, ro

onMounted(() => {
  chart = echarts.init(el.value)
  chart.setOption(props.option)
  ro = new ResizeObserver(() => chart.resize())
  ro.observe(el.value)
})
// 每次整份替換（不合併），舊資料不會累積在圖表裡（4-3）
watch(() => props.option, (o) => chart?.setOption(o, { notMerge: true }))
onBeforeUnmount(() => { ro.disconnect(); chart.dispose() })
</script>

<template>
  <div ref="el" class="chart" role="img" :aria-label="label"></div>
</template>
