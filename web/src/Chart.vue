<script setup>
import { BarChart, CandlestickChart, CustomChart, LineChart, PieChart } from 'echarts/charts'
import { DataZoomComponent, GridComponent, LegendComponent, MarkLineComponent, TooltipComponent } from 'echarts/components'
import * as echarts from 'echarts/core'
import { CanvasRenderer } from 'echarts/renderers'
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'

echarts.use([LineChart, BarChart, PieChart, CandlestickChart, CustomChart, GridComponent, TooltipComponent, LegendComponent, DataZoomComponent, MarkLineComponent, CanvasRenderer])

// label：給螢幕閱讀器的圖表說明（圖本身是 canvas）
const props = defineProps({ option: Object, label: String })
const el = ref()
let chart, ro, selected
// 使用者點過的圖例開關要留著，不然下次更新資料又會跳回預設
const withLegend = (o) => (selected && o.legend ? { ...o, legend: { ...o.legend, selected } } : o)
// 縮放範圍同理；用百分比保留，拉到最右邊時會跟著最新資料走
const withZoom = (o) => {
  const z = o.dataZoom && chart.getOption().dataZoom?.[0]
  return z ? { ...o, dataZoom: o.dataZoom.map((d) => ({ ...d, start: z.start, end: z.end })) } : o
}

onMounted(() => {
  chart = echarts.init(el.value)
  chart.setOption(props.option)
  chart.on('legendselectchanged', (e) => { selected = e.selected })
  ro = new ResizeObserver(() => chart.resize())
  ro.observe(el.value)
})
// 每次整份替換（不合併），舊資料不會累積在圖表裡（4-3）
watch(() => props.option, (o) => chart?.setOption(withZoom(withLegend(o)), { notMerge: true }))
onBeforeUnmount(() => { ro.disconnect(); chart.dispose() })
</script>

<template>
  <div ref="el" class="chart" role="img" :aria-label="label"></div>
</template>
