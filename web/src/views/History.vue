<script setup>
import { computed, onBeforeUnmount, ref } from 'vue'
import Chart from '../Chart.vue'
import { fmt, signed } from '../format.js'

// 走勢圖每 10 秒重抓一次（範圍固定：波動近 2 小時、MACD 當天 08:00 起），不在前端累積資料（4-3）
const vol = ref(null)
const macd = ref(null)
const error = ref('')
async function load() {
  try {
    const [a, b] = await Promise.all(['/api/volatility/10s', '/api/weighted/macd'].map(async (u) => {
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
const timer = setInterval(load, 10000)
onBeforeUnmount(() => clearInterval(timer))

const hhmmss = (t) => t.slice(11, 19)
const col = (data, name) => data.rows.map((r) => r[data.columns.indexOf(name)])

const volOption = computed(() => vol.value && {
  tooltip: { trigger: 'axis' },
  legend: {},
  grid: { left: 60, right: 60 },
  dataZoom: [{ type: 'inside' }, {}],
  xAxis: { type: 'category', data: col(vol.value, 'time').map(hhmmss) },
  yAxis: [{ type: 'value', scale: true, name: 'Call / Put' }, { type: 'value', scale: true, name: 'C-P' }],
  series: [
    { name: 'Call 波動', type: 'line', showSymbol: false, data: col(vol.value, 'call'), color: '#c62828' },
    { name: 'Put 波動', type: 'line', showSymbol: false, data: col(vol.value, 'put'), color: '#2e7d32', lineStyle: { type: 'dashed' } },
    { name: 'C-P', type: 'line', showSymbol: false, yAxisIndex: 1, data: col(vol.value, 'cp'), color: '#1565c0' },
  ],
})

const macdOption = computed(() => macd.value && {
  tooltip: { trigger: 'axis' },
  legend: {},
  grid: { left: 60, right: 60 },
  dataZoom: [{ type: 'inside' }, {}],
  xAxis: { type: 'category', data: col(macd.value, 'minute').map((t) => t.slice(11, 16)) },
  yAxis: { type: 'value', scale: true },
  series: [
    { name: 'OSC', type: 'bar', data: col(macd.value, 'osc').map((v) => ({ value: v, itemStyle: { color: v >= 0 ? '#c62828' : '#2e7d32' } })) },
    { name: 'DIF', type: 'line', showSymbol: false, data: col(macd.value, 'dif'), color: '#1565c0' },
    { name: 'MACD', type: 'line', showSymbol: false, data: col(macd.value, 'macd'), color: '#ef6c00', lineStyle: { type: 'dashed' } },
  ],
})

// 買賣訊號列表（圖上的資訊也用文字提供）
const signals = computed(() => {
  if (!macd.value) return []
  const c = macd.value.columns
  return macd.value.rows.filter((r) => r[c.indexOf('signal')]).map((r) => ({
    minute: r[c.indexOf('minute')].slice(11, 16), signal: r[c.indexOf('signal')], osc: r[c.indexOf('osc')], net: r[c.indexOf('net')],
  })).reverse()
})
</script>

<template>
  <div class="fit fit-history">
    <div v-if="error" class="alert alert-danger" role="alert"><div class="alert-body"><p class="alert-title">{{ error }}</p><p class="alert-description">每 10 秒自動重試</p></div><button type="button" class="btn btn-xs" @click="load">立即重試</button></div>
    <section class="area-chart" aria-labelledby="h-v10">
      <h2 id="h-v10">判斷價平波動（10 秒平均，近 2 小時）</h2>
      <Chart v-if="vol?.rows.length" :option="volOption" label="Call、Put 波動與 C-P 的 10 秒走勢" />
      <p v-else>--（此區間沒有紀錄）</p>
    </section>
    <section class="area-chart" aria-labelledby="h-macd">
      <h2 id="h-macd">權值股淨買賣 1 分 MACD（當天 08:00 起）</h2>
      <Chart v-if="macd?.rows.length" :option="macdOption" label="權值股淨買賣比的 MACD：OSC 長條、DIF 與 MACD 線" />
      <p v-else>--（此區間沒有紀錄）</p>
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
