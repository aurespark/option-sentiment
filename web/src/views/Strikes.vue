<script setup>
import { computed, onBeforeUnmount, ref } from 'vue'
import Chart from '../Chart.vue'
import { fmt } from '../format.js'
import Ladder from '../Ladder.vue'

const props = defineProps({ snap: Object })
const judge = computed(() => props.snap?.volatility?.[0])
const label = (o) => (o === 0 ? '價平' : o > 0 ? `+${o}` : `${o}`)

// 走勢：每 10 秒重抓近 2 小時的 10 秒平均（不在前端累積，4-3）
const hist = ref(null)
const bal = ref(null)
const skew = ref(null)
const error = ref('')
async function load() {
  try {
    const [a, b, s] = await Promise.all(['/api/volatility/strikes', '/api/volatility/balance', '/api/volatility/skew'].map(async (u) => {
      const r = await fetch(u)
      if (!r.ok) throw new Error(`${u} ${r.status}`)
      return r.json()
    }))
    hist.value = a
    bal.value = b
    skew.value = s
    error.value = ''
  } catch (e) {
    error.value = `走勢讀取失敗：${e.message}`
  }
}
load()
const timer = setInterval(load, 10000)
onBeforeUnmount(() => clearInterval(timer))

const side = ref('call_vol')
const option = computed(() => {
  if (!hist.value?.rows.length) return null
  const c = hist.value.columns
  const [iT, iO, iV] = [c.indexOf('time'), c.indexOf('offset'), c.indexOf(side.value)]
  const times = [...new Set(hist.value.rows.map((r) => r[iT]))]
  const idx = new Map(times.map((t, i) => [t, i]))
  const offsets = [...new Set(hist.value.rows.map((r) => r[iO]))].sort((a, b) => a - b)
  // 價平琥珀粗線；價內（Call 為負檔、Put 為正檔）深色、價外淺色
  const base = side.value === 'call_vol' ? [200, 16, 46] : [14, 124, 74]
  const shade = (o) => {
    const itm = side.value === 'call_vol' ? o < 0 : o > 0
    const a = 0.35 + 0.13 * (5 - Math.abs(o)) / 1.3 * (itm ? 1 : 0.6)
    return `rgba(${base.join(',')},${Math.min(1, a).toFixed(2)})`
  }
  const series = offsets.map((o) => ({ name: label(o), type: 'line', showSymbol: false, data: Array(times.length).fill(null),
    color: o === 0 ? '#e0a100' : shade(o), lineStyle: { width: o === 0 ? 3 : 1.4, type: o > 0 === (side.value === 'call_vol') && o !== 0 ? 'dashed' : 'solid' },
    z: o === 0 ? 3 : 2 }))
  for (const r of hist.value.rows) series[offsets.indexOf(r[iO])].data[idx.get(r[iT])] = r[iV]
  return {
    tooltip: { trigger: 'axis', valueFormatter: (v) => fmt(v) },
    legend: { type: 'scroll' },
    grid: { left: 64, right: 24, top: 48 },
    dataZoom: [{ type: 'inside' }, {}],
    xAxis: { type: 'category', data: times.map((t) => t.slice(11, 19)) },
    yAxis: { type: 'value', scale: true },
    series,
  }
})

// 平衡價走勢：拿來驗證「平衡價會不會成為下一個到達位置」——看期貨線是否往平衡線靠
const balOption = computed(() => {
  if (!bal.value?.rows.length) return null
  const c = bal.value.columns
  const col = (n) => bal.value.rows.map((r) => r[c.indexOf(n)])
  return {
    tooltip: { trigger: 'axis', valueFormatter: (v) => fmt(v) },
    legend: {},
    grid: { left: 64, right: 24, top: 48 },
    dataZoom: [{ type: 'inside' }, {}],
    xAxis: { type: 'category', data: col('time').map((t) => t.slice(11, 19)) },
    yAxis: { type: 'value', scale: true },
    series: [
      { name: '台指期', type: 'line', showSymbol: false, data: col('futures'), color: '#1d2433', lineStyle: { width: 1.5 } },
      { name: '判斷價平', type: 'line', step: 'middle', showSymbol: false, data: col('atm'), color: '#e0a100', lineStyle: { width: 3 } },
      { name: '中位數平衡價', type: 'line', showSymbol: false, data: col('balance_price'), color: '#2f5fb3', lineStyle: { width: 2 } },
      { name: '最小差履約價', type: 'line', step: 'middle', showSymbol: false, data: col('closest_strike'), color: '#7a4fa0',
        lineStyle: { width: 1.5, type: 'dashed' } },
    ],
  }
})
// Skew 走勢與事件分組：skew 往上 = 下檔 Put 被買貴；同期貨未動疑需求壓力（預期反轉），
// 期貨同向疑資訊（預期續走）。統計是今天 08:00 起的事件（門檻見 API stats.thresh/flat）。
const skewOption = computed(() => {
  if (!skew.value?.rows.length) return null
  const c = skew.value.columns
  const col = (n) => skew.value.rows.map((r) => r[c.indexOf(n)])
  return {
    tooltip: { trigger: 'axis', valueFormatter: (v) => fmt(v) },
    legend: {},
    grid: { left: 64, right: 24, top: 48 },
    dataZoom: [{ type: 'inside' }, {}],
    xAxis: { type: 'category', data: col('time').map((t) => t.slice(11, 19)) },
    yAxis: { type: 'value', scale: true },
    series: [
      { name: 'Skew（點）', type: 'line', showSymbol: false, data: col('skew'), color: '#0e7c4a', lineStyle: { width: 2 } },
      { name: 'ΔSkew 15分', type: 'line', showSymbol: false, data: col('dskew15'), color: '#c8102e', lineStyle: { width: 1.5, type: 'dashed' } },
    ],
  }
})
const skewGroups = computed(() => {
  const g = skew.value?.stats?.groups
  if (!g) return []
  const label = { demand: '疑需求壓力（期貨未動）', info: '疑資訊（期貨同向）', other: '其他' }
  const pct = (v) => (v == null ? '--' : `${Math.round(v * 100)}%`)
  return Object.entries(g).map(([k, v]) => ({ label: label[k], n: v.n,
    h30: `${pct(v.h30.reversal_rate)} / ${pct(v.h30.fut_hit_rate)}（n=${v.h30.n}）`,
    h60: `${pct(v.h60.reversal_rate)} / ${pct(v.h60.fut_hit_rate)}（n=${v.h60.n}）` }))
})
</script>

<template>
  <section aria-labelledby="h-live">
    <h2 id="h-live">判斷價平上下 5 檔<small>即時</small></h2>
    <Ladder :block="judge" />
  </section>

  <section aria-labelledby="h-bal">
    <h2 id="h-bal">平衡價走勢<small>10 秒平均，近 2 小時</small></h2>
    <Chart v-if="balOption" :option="balOption" label="台指期、判斷價平、中位數平衡價、最小差履約價的走勢" />
    <p v-else class="empty">這段時間沒有紀錄。</p>
  </section>

  <section aria-labelledby="h-skew">
    <h2 id="h-skew">Skew 下檔偏斜<small>10 秒平均，今天 08:00 起；下2檔 Put − 價平 Put（點）</small></h2>
    <Chart v-if="skewOption" :option="skewOption" label="Skew 與 15 分鐘變化的走勢" />
    <p v-else class="empty">這段時間沒有紀錄。</p>
    <div v-if="skewGroups.length" class="scroll">
      <table class="table table-compact">
        <thead><tr class="table-row"><th class="table-heading" scope="col">ΔSkew 事件分組</th><th class="table-heading table-numeric" scope="col">事件數</th>
          <th class="table-heading table-numeric" scope="col">30分後 反轉 / 期貨命中</th><th class="table-heading table-numeric" scope="col">60分後 反轉 / 期貨命中</th></tr></thead>
        <tbody>
          <tr v-for="g in skewGroups" :key="g.label" class="table-row">
            <td class="table-cell">{{ g.label }}</td><td class="table-cell table-numeric">{{ g.n }}</td>
            <td class="table-cell table-numeric">{{ g.h30 }}</td><td class="table-cell table-numeric">{{ g.h60 }}</td>
          </tr>
        </tbody>
      </table>
    </div>
  </section>

  <section aria-labelledby="h-hist">
    <h2 id="h-hist">各檔波動走勢（10 秒平均，近 2 小時）</h2>
    <div class="segmented segmented-sm" role="radiogroup" aria-label="選擇 Call 或 Put">
      <label class="segmented-item"><input v-model="side" class="segmented-input" type="radio" name="side" value="call_vol" />Call</label>
      <label class="segmented-item"><input v-model="side" class="segmented-input" type="radio" name="side" value="put_vol" />Put</label>
    </div>
    <div v-if="error" class="alert alert-danger" role="alert"><div class="alert-body"><p class="alert-title">{{ error }}</p><p class="alert-description">每 10 秒自動重試</p></div><button type="button" class="btn btn-xs" @click="load">立即重試</button></div>
    <Chart v-if="option" :option="option" :label="`判斷價平上下 5 檔的 ${side === 'call_vol' ? 'Call' : 'Put'} 波動走勢，價平為粗線`" />
    <p v-else>--（此區間沒有紀錄）</p>
  </section>
</template>
