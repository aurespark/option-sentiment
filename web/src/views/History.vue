<script setup>
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import Chart from '../Chart.vue'
import { fmt, signed } from '../format.js'

// 走勢圖每 10 秒重抓一次，時段可選（均 2026-12-28），不在前端累積資料（4-3）
const range = ref('2h')
const customStart = ref('')
const customEnd = ref('')
const iso = (d) => d.toLocaleString('sv-SE').replace(' ', 'T')
function rangeParams() {
  const now = new Date()
  const at = (h, m = 0, addDays = 0) => { const d = new Date(now); d.setDate(d.getDate() + addDays); d.setHours(h, m, 0, 0); return d }
  const spans = {
    '1h': [new Date(now - 3600e3), now],
    '2h': [new Date(now - 7200e3), now],
    day: [at(9), at(13, 30)],
    night: now.getHours() < 5 ? [at(15, 0, -1), at(5)] : [at(15), at(5, 0, 1)],
    custom: [customStart.value && new Date(customStart.value), customEnd.value && new Date(customEnd.value)],
  }
  const [s, e] = spans[range.value]
  return s && e && s < e ? `?start=${iso(s)}&end=${iso(e)}` : ''
}
const vol = ref(null)
const macd = ref(null)
const error = ref('')
async function load() {
  try {
    const q = rangeParams()
    const [a, b] = await Promise.all(['/api/volatility/10s' + q, '/api/weighted/macd' + q].map(async (u) => {
      const r = await fetch(u)
      if (!r.ok) throw new Error(`${u} ${r.status}`)
      return r.json()
    }))
    vol.value = a
    macd.value = b
    error.value = ''
  } catch (e) {
    error.value = `讀取失敗：${e.message}`
  }
}
load()
watch([range, customStart, customEnd], load)
const timer = setInterval(load, 10000)
onBeforeUnmount(() => clearInterval(timer))

const hhmmss = (t) => t.slice(11, 19)
const col = (data, name) => data.rows.map((r) => r[data.columns.indexOf(name)])

const volOption = computed(() => vol.value && {
  tooltip: { trigger: 'axis', valueFormatter: (v) => fmt(v) },
  legend: { top: 0 },
  grid: { left: 60, right: 60 },
  dataZoom: [{ type: 'inside' }, {}],
  xAxis: { type: 'category', data: col(vol.value, 'time').map(hhmmss) },
  yAxis: [{ type: 'value', scale: true, name: 'Call / Put' }, { type: 'value', name: 'C-P', splitLine: { show: false } }],
  series: [
    { name: 'Call 波動', type: 'line', showSymbol: false, data: col(vol.value, 'call'), color: '#c62828' },
    { name: 'Put 波動', type: 'line', showSymbol: false, data: col(vol.value, 'put'), color: '#2e7d32', lineStyle: { type: 'dashed' } },
    { name: 'C-P', type: 'bar', yAxisIndex: 1, color: '#78909c', itemStyle: { opacity: 0.5 },  // 從 0 軸往上紅、往下綠
      data: col(vol.value, 'cp').map((v) => ({ value: v, itemStyle: { color: v >= 0 ? '#c62828' : '#2e7d32' } })) },
  ],
})

const macdDay = computed(() => macd.value && { ...macd.value,
  rows: macd.value.rows.filter((r) => { const t = r[macd.value.columns.indexOf('minute')].slice(11, 16); return t >= '09:00' && t <= '13:30' }) })
const macdOption = computed(() => macdDay.value && {
  tooltip: { trigger: 'axis' },
  legend: { top: 0 },
  grid: { left: 60, right: 60 },
  dataZoom: [{ type: 'inside' }, {}],
  xAxis: { type: 'category', data: col(macdDay.value, 'minute').map((t) => t.slice(11, 16)) },
  yAxis: { type: 'value', scale: true },
  series: [
    { name: 'OSC', type: 'bar', data: col(macdDay.value, 'osc').map((v) => ({ value: v, itemStyle: { color: v >= 0 ? '#c62828' : '#2e7d32' } })) },
    { name: 'DIF', type: 'line', showSymbol: false, data: col(macdDay.value, 'dif'), color: '#1565c0' },
    { name: 'MACD', type: 'line', showSymbol: false, data: col(macdDay.value, 'macd'), color: '#ef6c00', lineStyle: { type: 'dashed' } },
  ],
})

// 買賣訊號列表（圖上的資訊也用文字提供）
const signals = computed(() => {
  if (!macdDay.value) return []
  const c = macdDay.value.columns
  return macdDay.value.rows.filter((r) => r[c.indexOf('signal')]).map((r) => ({
    minute: r[c.indexOf('minute')].slice(11, 16), signal: r[c.indexOf('signal')], osc: r[c.indexOf('osc')], net: r[c.indexOf('net')],
  })).reverse()
})
</script>

<template>
  <div class="fit fit-history">
    <div v-if="error" class="alert alert-danger" role="alert"><div class="alert-body"><p class="alert-title">{{ error }}</p><p class="alert-description">每 10 秒自動重試</p></div><button type="button" class="btn btn-xs" @click="load">立即重試</button></div>
    <div class="hist-range">
      <div class="segmented segmented-sm" role="radiogroup" aria-label="選擇時段">
        <label v-for="[k, t] in [['1h', '1 小時'], ['2h', '2 小時'], ['day', '今日日盤'], ['night', '今日夜盤'], ['custom', '自訂']]" :key="k" class="segmented-item">
          <input v-model="range" class="segmented-input" type="radio" name="hist-range" :value="k" />{{ t }}</label>
      </div>
      <template v-if="range === 'custom'">
        <input v-model="customStart" class="input input-sm hist-dt" type="datetime-local" aria-label="起" />
        <span>至</span>
        <input v-model="customEnd" class="input input-sm hist-dt" type="datetime-local" aria-label="訖" />
      </template>
    </div>
    <section class="area-chart" aria-labelledby="h-v10">
      <h2 id="h-v10">判斷價平波動（10 秒平均）</h2>
      <Chart v-if="vol?.rows.length" :key="range" :option="volOption" label="Call、Put 波動折線與 C-P 長條（0 以上紅、以下綠）的 10 秒走勢" />
      <p v-else>--（此區間沒有紀錄）</p>
    </section>
    <section class="area-chart" aria-labelledby="h-macd">
      <h2 id="h-macd">權值股淨買賣 1 分 MACD<small>只畫日盤 09:00–13:30</small></h2>
      <Chart v-if="macdDay?.rows.length" :key="range" :option="macdOption" label="權值股淨買賣比的 MACD：OSC 長條、DIF 與 MACD 線" />
      <p v-else>--（此區間沒有日盤紀錄）</p>
    </section>
    <section class="area-signals" aria-labelledby="h-sig">
      <h2 id="h-sig">買賣訊號<small>OSC 穿越 0</small></h2>
      <div v-if="signals.length" class="fill-scroll">
        <table class="table table-compact">
                <thead><tr class="table-row"><th class="table-heading" scope="col">時間</th><th class="table-heading" scope="col">訊號</th><th class="table-heading table-numeric" scope="col">OSC</th><th class="table-heading table-numeric" scope="col">淨買賣比</th></tr></thead>
          <tbody>
            <tr class="table-row" v-for="s in signals" :key="s.minute">
              <th class="table-cell table-primary" scope="row">{{ s.minute }}</th>
              <td class="table-cell table-numeric" :class="s.signal === '買進' ? 'up' : 'down'">{{ s.signal === '買進' ? '▲' : '▼' }}{{ s.signal }}</td>
              <td class="table-cell table-numeric" :class="signed(s.osc, 4).cls">{{ signed(s.osc, 4).text }}</td><td class="table-cell table-numeric">{{ fmt(s.net * 100) }}%</td>
            </tr>
          </tbody>
        </table>
      </div>
      <p v-else class="empty">今天還沒有訊號。</p>
    </section>
  </div>
</template>
