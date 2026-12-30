<script setup>
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import Chart from '../Chart.vue'
import { fmt, signed } from '../format.js'

const props = defineProps({ snap: Object })
const adr = computed(() => props.snap?.adr ?? {})
const pct = (v) => (v == null ? '--' : `${v >= 0 ? '+' : ''}${(v * 100).toFixed(2)}%`)
const pp = (v) => (v == null ? '--' : `${v >= 0 ? '+' : ''}${(v * 100).toFixed(2)} 個百分點`)
// 大字看溢價變化與增量點數（方向訊號）；絕對溢價含結構溢價，縮小當輔助
const dir = computed(() => {
  const c = adr.value.adr_premium_change
  if (c == null) return { cls: '', word: '尚無基準（等台股收盤記錄）' }
  return c >= 0 ? { cls: 'up', word: '▲ 溢價擴大' } : { cls: 'down', word: '▼ 溢價收窄' }
})

const rows = ref([])
let timer
async function load() {
  try {
    const r = await fetch('/api/adr/history')
    if (r.ok) rows.value = (await r.json()).rows ?? []
  } catch { /* 後端未起：圖表留空，不假裝 */ }
}
onMounted(() => { load(); timer = setInterval(load, 60000) })
onBeforeUnmount(() => clearInterval(timer))

const chart = computed(() => ({
  tooltip: { trigger: 'axis' },
  xAxis: { type: 'category', data: rows.value.map((r) => r.time.slice(5)) },
  yAxis: { type: 'value', axisLabel: { formatter: '{value}%' } },
  series: [{ name: '折溢價 %', type: 'line', showSymbol: false,
    data: rows.value.map((r) => +(r.premium * 100).toFixed(2)) }],
}))
</script>

<template>
  <div class="adr-page">
    <section class="adr-focus" :class="dir.cls" aria-label="台積電 ADR 溢價變化">
      <span class="adr-focus-title">台積電 ADR</span>
      <span class="adr-focus-main"><small>溢價變化（vs 台股收盤基準）</small><b>{{ pp(adr.adr_premium_change) }}</b><em>{{ dir.word }}</em></span>
      <span class="adr-focus-main"><small>約影響台指</small><b>{{ signed(adr.adr_delta_points, 0).text }} 點</b></span>
      <span class="adr-focus-aux">絕對折溢價 {{ pct(adr.adr_premium) }}（含結構溢價）・基準溢價 {{ pct(adr.adr_base_premium) }}{{ adr.adr_ref_source ? `・換算基準：台積電${adr.adr_ref_source} ${fmt(adr.adr_ref)}` : '' }}</span>
    </section>

    <section class="adr-aux-grid" aria-label="ADR 輔助數字">
      <div class="card card-flat"><div class="stat"><p class="stat-label">ADR（TSM）</p>
        <p class="stat-value">{{ fmt(adr.adr_usd) }} <small>USD</small></p></div></div>
      <div class="card card-flat"><div class="stat"><p class="stat-label">USD/TWD</p>
        <p class="stat-value">{{ fmt(adr.usd_twd, 3) }}</p></div></div>
      <div class="card card-flat"><div class="stat"><p class="stat-label">換算台股價</p>
        <p class="stat-value">{{ fmt(adr.adr_twd) }}</p></div></div>
      <div class="card card-flat"><div class="stat"><p class="stat-label">匯率 1% 影響</p>
        <p class="stat-value">{{ signed(adr.fx_sensitivity_points, 0).text }} <small>點</small></p></div></div>
      <div class="card card-flat"><div class="stat"><p class="stat-label">絕對溢價推估點數</p>
        <p class="stat-value">{{ signed(adr.adr_index_points, 0).text }} <small>點（含結構溢價）</small></p></div></div>
    </section>

    <section class="card card-flat" style="margin-top:1rem" aria-label="折溢價歷史">
      <h2 class="card-title">折溢價歷史（近 3 天，每分鐘）</h2>
      <Chart v-if="rows.length" :option="chart" label="ADR 折溢價歷史走勢圖" style="height:18rem" />
      <p v-else class="empty">尚無存表資料（research 有 ADR 欄位後累積）。</p>
    </section>

    <p class="more-note">公式：換算價 = ADR(USD) × USD/TWD ÷ 5；折溢價 =（換算價 − 2330）/ 2330；
      基準溢價 = 台股收盤（13:45）當下對應溢價；溢價變化 = 目前溢價 − 基準溢價；
      增量點數 = 溢價變化 × 台積電權重 × 加權指數。絕對溢價含長期結構溢價，不可直接當隔日漲點。
      資料來源 Yahoo（含盤前盤後），60 秒抓一次，抓不到沿用前值{{ adr.ts ? `（最近抓取 ${adr.ts}）` : '' }}。</p>
  </div>
</template>
