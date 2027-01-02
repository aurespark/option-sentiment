<script setup>
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import Chart from '../Chart.vue'
import Ladder from '../Ladder.vue'
import { fmt, hotCells, markMain, priceBars, strongest } from '../format.js'

// 履約價缺口監控（2026-12-28 均定案先做繪圖）：梯表 + 指數/各檔 K 線 + 壓力支撐。
// 淨主動買待 InSize/OutSize 存表（週六），量條先用 1 分鐘總量增量、方向未分，標 --。
const props = defineProps({ snap: Object })
const leg = ref('fri')
const legLabel = (l) => {
  const c = props.snap?.contracts?.[l]
  return c ? `${c.contract} TX${c.code}N${c.month}` : l
}
const gap = ref(null)
const error = ref('')
const picked = ref(null)  // {strike, side: 'C'|'P'}
async function load() {
  const q = `?contract=${encodeURIComponent(leg.value === 'fri' ? '週五' : '週三')}`
  const [r] = await Promise.allSettled([fetch('/api/volatility/gap' + q).then((x) => {
    if (!x.ok) throw new Error(`/api/volatility/gap ${x.status}`)
    return x.json()
  })])
  if (r.status === 'fulfilled') { gap.value = r.value; error.value = '' }
  else error.value = `缺口監控讀取失敗：${r.reason.message}`
}
load()
watch(leg, load)
const timer = setInterval(load, 10000)
onBeforeUnmount(() => clearInterval(timer))

const hot = computed(() => hotCells(gap.value?.rows ?? []))
const rows = computed(() => [...(gap.value?.rows ?? [])].sort((a, b) => b.strike - a.strike)
  .map((r) => ({ ...r, hot: hot.value[r.strike] })))
const srLines = computed(() => ['壓力', '支撐'].flatMap((t) => strongest(rows.value, t))
  .map((r) => ({ yAxis: r.strike, name: `${r.sr_type} ${fmt(r.strike, 0)}`,
    lineStyle: { color: r.sr_type === '壓力' ? '#0e7c4a' : '#c8102e', width: 1 + r.sr_strength * 4 },
    label: { formatter: `${r.sr_type} ${fmt(r.strike, 0)}`, color: r.sr_type === '壓力' ? '#0e7c4a' : '#c8102e' } })))
const SR_COLOR = { 壓力: '#0e7c4a', 支撐: '#c8102e', 現價: '#2f5fb3' }
// 水平柱畫在 K 線右側的留白，共用同一條價格軸（縮放也會跟著動）；main 的柱子深色，其餘淡色
const srBars = (bars) => {
  const max = Math.max(...bars.map((b) => b.value))
  return {
    name: '水平柱', type: 'custom', xAxisIndex: 1, silent: true, tooltip: { show: false },
    encode: { x: 2, y: -1 }, data: bars.map((b) => [b.low, b.high, 0]),
    renderItem: (p, api) => {
      const b = bars[p.dataIndex], area = p.coordSys, x = area.x + area.width + 10
      const top = Math.max(api.coord([0, b.high])[1], area.y), bottom = Math.min(api.coord([0, b.low])[1], area.y + area.height)
      if (bottom - top < 2) return null
      const width = Math.max(1, (api.getWidth() - x - 48) * b.value / max)
      return { type: 'group', children: [
        { type: 'rect', shape: { x, y: top + 1, width, height: Math.max(1, bottom - top - 2) }, style: { fill: SR_COLOR[b.type], opacity: b.main ? 0.85 : 0.3 } },
        { type: 'text', style: { x: x + width + 4, y: (top + bottom) / 2, text: b.label ?? fmt(b.value, 0), fill: SR_COLOR[b.type], fontSize: 11, fontWeight: b.main ? 700 : 400, verticalAlign: 'middle' } },
      ] }
    },
  }
}
const candleOption = (data, markLines, name, bars) => {
  if (!data?.length) return null
  return {
    tooltip: { trigger: 'axis' },
    grid: { left: 64, right: '34%', top: 30 },
    dataZoom: [{ type: 'inside', xAxisIndex: 0 }, { xAxisIndex: 0 }],
    xAxis: [{ type: 'category', data: data.map((c) => c[0].slice(11, 16)) },
      { type: 'value', min: 0, max: 1, show: false, axisPointer: { show: false } }],
    yAxis: { type: 'value', scale: true },
    series: [{ name, type: 'candlestick', data: data.map((c) => [c[1], c[4], c[3], c[2]].map((v) => Math.round(v * 100) / 100)),
      itemStyle: { color: '#c8102e', color0: '#0e7c4a', borderColor: '#c8102e', borderColor0: '#0e7c4a' },
      markLine: { symbol: 'none', silent: true, label: { position: 'insideStartTop', backgroundColor: 'rgba(255,255,255,.75)' }, data: markLines } }, srBars(bars)],
  }
}
const indexOption = computed(() => {
  const lines = [...srLines.value]
  if (gap.value?.balance_price != null)
    lines.push({ yAxis: gap.value.balance_price, lineStyle: { color: '#7a4fa0', type: 'dashed', width: 2 },
      label: { position: 'insideEndTop', formatter: `平衡價 ${fmt(gap.value.balance_price, 0)}`, color: '#7a4fa0' } })
  // 只留日盤 09:00-13:30，夜盤不畫 K 線（後端已濾，前端再擋一次舊版）
  const dayCandles = (gap.value?.index_candles ?? []).filter((c) => c[0].slice(11, 16) >= '09:00' && c[0].slice(11, 16) <= '13:30')
  const half = 0.3 * Math.abs((rows.value[0]?.strike ?? 0) - (rows.value[1]?.strike ?? 0))
  const bars = markMain(rows.value.filter((r) => r.sr_type !== '價平' && r.sr_strength > 0)
    .map((r) => ({ low: r.strike - half, high: r.strike + half, value: r.sr_strength * 100, type: r.sr_type })))
  return candleOption(dayCandles, lines, '加權指數', bars)
})
const pickedOption = computed(() => {
  if (!picked.value) return null
  const { strike, side } = picked.value
  const row = rows.value.find((r) => r.strike === strike)
  const lines = row && row.sr_type !== '價平'
    ? [{ yAxis: strike, lineStyle: { color: '#e0a100', width: 2 }, label: { formatter: `履約價 ${fmt(strike, 0)}` } }] : []
  // 線 = 當日 K 線高低點；右側水平柱 = 分價量，深色為壓力／支撐區量最大的價位
  const data = gap.value?.strike_candles?.[`${strike}${side}`]
  if (data?.length) {
    lines.push({ yAxis: Math.max(...data.map((c) => c[2])), lineStyle: { color: '#0e7c4a', width: 2 },
      label: { formatter: '壓力（當日高）', color: '#0e7c4a' } })
    lines.push({ yAxis: Math.min(...data.map((c) => c[3])), lineStyle: { color: '#c8102e', width: 2 },
      label: { formatter: '支撐（當日低）', color: '#c8102e' } })
  }
  return candleOption(data, lines, `${fmt(strike, 0)} ${side === 'C' ? 'Call' : 'Put'} 權利金`, priceBars(gap.value?.strike_profile?.[`${strike}${side}`], data?.at(-1)?.[4]))
})
</script>

<template>
  <div class="fit fit-gap">
    <section class="area-ladder pane-card" aria-labelledby="h-gap">
      <div class="panel-head">
        <h2 id="h-gap">履約價梯表<small>點 Call/Put 格看 K 線</small></h2>
        <div class="segmented segmented-sm opt-switch" role="radiogroup" aria-label="選擇契約">
          <label v-for="l in ['wed', 'fri']" :key="l" class="segmented-item">
            <input v-model="leg" class="segmented-input" type="radio" name="gap-leg" :value="l" />{{ legLabel(l) }}</label>
        </div>
      </div>
      <div v-if="error" class="alert alert-danger" role="alert"><div class="alert-body"><p class="alert-title">{{ error }}</p><p class="alert-description">每 10 秒自動重試</p></div><button type="button" class="btn btn-xs" @click="load">立即重試</button></div>
      <p v-if="snap?.legs?.[leg]?.settlement_tail" class="more-note" role="note">結算日尾盤 13:00–13:45：Call 內外盤可能含 ETF 轉倉雜訊，Call 訊號降權、Put 優先判讀。</p>
      <div v-if="rows.length" class="fill-scroll">
        <Ladder :rows="rows" :balance="gap?.balance" :title="legLabel(leg)" clickable
                @pick="picked = $event" />
        <p class="ladder-foot">履約價下方小字 = Call / Put 的 IV 殘差。紅框 = 最突出的異常，最多 3 格：框買量是 1 分鐘爆量，框波動是 IV 殘差過大（暫定門檻，未驗證）。</p>
      </div>
      <p v-else class="empty">還沒有 option_quote 資料，梯表算不出來。</p>
    </section>

    <section class="area-chart pane-card" aria-labelledby="h-gap-index">
      <h2 id="h-gap-index" class="panel-head">加權指數 K 線<small>日盤 5 分鐘・線＝最強 2 條・柱＝強度 0–100（未驗證）</small></h2>
      <Chart v-if="indexOption" :option="indexOption" label="加權指數 5 分鐘 K 線與壓力、支撐、平衡價水平線，右側水平柱為各履約價壓力支撐強度" />
      <p v-else class="empty">非日盤時段（09:00–13:30），加權指數不畫 K 線；夜盤看梯表與平衡價。</p>
    </section>

    <section class="area-chart pane-card" aria-labelledby="h-gap-picked">
      <h2 id="h-gap-picked" class="panel-head">{{ picked ? `${fmt(picked.strike, 0)} ${picked.side === 'C' ? 'Call' : 'Put'} 權利金 K 線` : '各檔權利金 K 線' }}<small>5 分鐘・柱＝今日分價量（口）・藍＝現價</small></h2>
      <Chart v-if="pickedOption" :option="pickedOption" label="所選履約價權利金 5 分鐘 K 線與壓力支撐水平線，右側水平柱為今日各價位成交量" />
      <p v-else class="empty">點左邊梯表任一格 Call/Put，這裡顯示該檔 K 線。</p>
    </section>
  </div>
</template>
