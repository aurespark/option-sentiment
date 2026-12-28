<script setup>
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import Chart from '../Chart.vue'
import { fmt } from '../format.js'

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

const rows = computed(() => [...(gap.value?.rows ?? [])].sort((a, b) => b.strike - a.strike))
const maxDelta = computed(() => Math.max(1, ...rows.value.flatMap((r) => [r.call_vol_delta ?? 0, r.put_vol_delta ?? 0])))
const barW = (v) => (v == null ? 0 : Math.min(100, (v / maxDelta.value) * 100))
// 異常框：量增量占全表最高 >= 80% 或 |IV 殘差| >= 0.02（暫定門檻，驗證後定）
const hot = (r, side) => {
  const d = side === 'C' ? r.call_vol_delta : r.put_vol_delta
  const resid = side === 'C' ? r.call_iv_resid : r.put_iv_resid
  return (d != null && d >= maxDelta.value * 0.8 && d > 0) || (resid != null && Math.abs(resid) >= 0.02)
}
const srLines = computed(() => rows.value.filter((r) => r.sr_type !== '價平' && r.sr_strength > 0.15)
  .map((r) => ({ yAxis: r.strike, name: `${r.sr_type} ${fmt(r.strike, 0)}`,
    lineStyle: { color: r.sr_type === '壓力' ? '#0e7c4a' : '#c8102e', width: 1 + r.sr_strength * 4 },
    label: { formatter: `${r.sr_type} ${fmt(r.strike, 0)}`, color: r.sr_type === '壓力' ? '#0e7c4a' : '#c8102e' } })))
const candleOption = (data, markLines, name) => {
  if (!data?.length) return null
  return {
    tooltip: { trigger: 'axis' },
    grid: { left: 64, right: 90, top: 30 },
    dataZoom: [{ type: 'inside' }, {}],
    xAxis: { type: 'category', data: data.map((c) => c[0].slice(11, 16)) },
    yAxis: { type: 'value', scale: true },
    series: [{ name, type: 'candlestick', data: data.map((c) => [c[1], c[4], c[3], c[2]]),
      itemStyle: { color: '#c8102e', color0: '#0e7c4a', borderColor: '#c8102e', borderColor0: '#0e7c4a' },
      markLine: { symbol: 'none', silent: true, data: markLines } }],
  }
}
const indexOption = computed(() => {
  const lines = [...srLines.value]
  if (gap.value?.balance_price != null)
    lines.push({ yAxis: gap.value.balance_price, lineStyle: { color: '#7a4fa0', type: 'dashed', width: 2 },
      label: { formatter: `平衡價 ${fmt(gap.value.balance_price, 0)}`, color: '#7a4fa0' } })
  return candleOption(gap.value?.index_candles, lines, '加權指數')
})
const pickedOption = computed(() => {
  if (!picked.value) return null
  const { strike, side } = picked.value
  const row = rows.value.find((r) => r.strike === strike)
  const lines = row && row.sr_type !== '價平'
    ? [{ yAxis: strike, lineStyle: { color: '#e0a100', width: 2 }, label: { formatter: `履約價 ${fmt(strike, 0)}` } }] : []
  // 該檔權利金壓力支撐：當日 K 線高低點（量集中價位待內外盤存表後改）
  const data = gap.value?.strike_candles?.[`${strike}${side}`]
  if (data?.length) {
    lines.push({ yAxis: Math.max(...data.map((c) => c[2])), lineStyle: { color: '#0e7c4a', width: 2 },
      label: { formatter: '壓力（當日高）', color: '#0e7c4a' } })
    lines.push({ yAxis: Math.min(...data.map((c) => c[3])), lineStyle: { color: '#c8102e', width: 2 },
      label: { formatter: '支撐（當日低）', color: '#c8102e' } })
  }
  return candleOption(data, lines, `${fmt(strike, 0)} ${side === 'C' ? 'Call' : 'Put'} 權利金`)
})
</script>

<template>
  <div class="fit fit-gap">
    <section class="area-ladder" aria-labelledby="h-gap">
      <h2 id="h-gap">{{ legLabel(leg) }} 履約價梯表<small>買/賣價・1 分鐘量增量・點格看 K 線</small></h2>
      <div class="segmented segmented-sm" role="radiogroup" aria-label="選擇契約">
        <label v-for="l in ['wed', 'fri']" :key="l" class="segmented-item">
          <input v-model="leg" class="segmented-input" type="radio" name="gap-leg" :value="l" />{{ legLabel(l) }}</label>
      </div>
      <div v-if="error" class="alert alert-danger" role="alert"><div class="alert-body"><p class="alert-title">{{ error }}</p><p class="alert-description">每 10 秒自動重試</p></div><button type="button" class="btn btn-xs" @click="load">立即重試</button></div>
      <div v-if="rows.length" class="fill-scroll">
        <table class="table table-compact gap-table">
          <thead><tr class="table-row">
            <th class="table-heading" scope="col">Call 買/賣・量增量</th>
            <th class="table-heading table-numeric" scope="col">履約價</th>
            <th class="table-heading" scope="col">Put 買/賣・量增量</th></tr></thead>
          <tbody>
            <tr v-for="r in rows" :key="r.strike" class="table-row" :class="{ 'gap-atm': r.offset === 0 }">
              <td class="table-cell gap-cell" :class="{ 'gap-hot': hot(r, 'C') }" @click="picked = { strike: r.strike, side: 'C' }">
                {{ fmt(r.call_bid) }} / {{ fmt(r.call_ask) }}
                <span class="gap-net">淨買 --</span>
                <span class="gap-bar"><i :style="{ width: barW(r.call_vol_delta) + '%', background: '#c8102e' }"></i>
                  <b>{{ r.call_vol_delta == null ? '--' : fmt(r.call_vol_delta, 0) + ' 口' }}</b></span>
              </td>
              <td class="table-cell table-numeric">{{ fmt(r.strike, 0) }}<span v-if="r.offset === 0"> ◀價平</span>
                <small v-if="r.call_iv_resid != null || r.put_iv_resid != null" class="gap-resid">
                  IV殘差 C {{ fmt(r.call_iv_resid, 3) }} / P {{ fmt(r.put_iv_resid, 3) }}</small></td>
              <td class="table-cell gap-cell" :class="{ 'gap-hot': hot(r, 'P') }" @click="picked = { strike: r.strike, side: 'P' }">
                {{ fmt(r.put_bid) }} / {{ fmt(r.put_ask) }}
                <span class="gap-net">淨買 --</span>
                <span class="gap-bar"><i :style="{ width: barW(r.put_vol_delta) + '%', background: '#0e7c4a' }"></i>
                  <b>{{ r.put_vol_delta == null ? '--' : fmt(r.put_vol_delta, 0) + ' 口' }}</b></span>
              </td>
            </tr>
          </tbody>
        </table>
        <p class="empty">量條 = 最近 1 分鐘總量增量（方向未分）；淨主動買待內外盤存表。紅框 = 異常量/IV 殘差（暫定門檻，未驗證）。</p>
      </div>
      <p v-else class="empty">還沒有 option_quote 資料，梯表算不出來。</p>
    </section>

    <section class="area-chart" aria-labelledby="h-gap-index">
      <h2 id="h-gap-index">加權指數 K 線<small>5 分鐘・壓力支撐未驗證</small></h2>
      <Chart v-if="indexOption" :option="indexOption" label="加權指數 5 分鐘 K 線與壓力、支撐、平衡價水平線" />
      <p v-else class="empty">今天還沒有現貨紀錄。</p>
    </section>

    <section class="area-chart" aria-labelledby="h-gap-picked">
      <h2 id="h-gap-picked">{{ picked ? `${fmt(picked.strike, 0)} ${picked.side === 'C' ? 'Call' : 'Put'} 權利金 K 線` : '各檔權利金 K 線' }}<small>5 分鐘・點梯表任一格</small></h2>
      <Chart v-if="pickedOption" :option="pickedOption" label="所選履約價權利金 5 分鐘 K 線與壓力支撐水平線" />
      <p v-else class="empty">點左邊梯表任一格 Call/Put，這裡顯示該檔 K 線。</p>
    </section>
  </div>
</template>
