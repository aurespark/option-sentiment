<script setup>
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import Chart from '../Chart.vue'
import { fmt } from '../format.js'
import Ladder from '../Ladder.vue'

const props = defineProps({ snap: Object })
const leg = ref('wed')  // 雙契約切換：週三/週五各看各的走勢與微笑
const judge = computed(() => props.snap?.legs?.[leg.value]?.volatility?.[0] ?? props.snap?.volatility?.[0])
const legLabel = (l) => {
  const c = props.snap?.contracts?.[l]
  return c ? `${c.contract} TX${c.code}N${c.month}` : l
}
const label = (o) => (o === 0 ? '價平' : o > 0 ? `+${o}` : `${o}`)

// 走勢：每 10 秒重抓近 2 小時的 10 秒平均（不在前端累積，4-3）
const hist = ref(null)
const bal = ref(null)
const skew = ref(null)
const spread = ref(null)
const pinning = ref(null)
const smile = ref(null)
const error = ref('')
async function load() {
  // allSettled：單一端點失敗只少那一塊，不拖垮整頁（IV 微笑曾因端點 500 整頁走勢消失）
  const q = `?contract=${encodeURIComponent(leg.value === 'fri' ? '週五' : '週三')}`
  const urls = ['/api/volatility/strikes', '/api/volatility/balance', '/api/volatility/skew',
    '/api/volatility/spread', '/api/research/pinning', '/api/volatility/smile'].map((u) => u + q)
  const refs = [hist, bal, skew, spread, pinning, smile]
  const results = await Promise.allSettled(urls.map(async (u) => {
    const r = await fetch(u)
    if (!r.ok) throw new Error(`${u} ${r.status}`)
    return r.json()
  }))
  const failed = []
  results.forEach((r, i) => {
    if (r.status === 'fulfilled') refs[i].value = r.value
    else failed.push(r.reason.message)
  })
  error.value = failed.length ? `部分走勢讀取失敗：${failed.join('、')}` : ''
}
load()
watch(leg, load)
const timer = setInterval(load, 10000)
onBeforeUnmount(() => clearInterval(timer))

const side = ref('call_vol')
// 右下切換的走勢/研究區塊
const VIEWS = { smile: 'IV 微笑', hist: '各檔波動', skew: 'Skew', spread: 'C−P spread', pinning: 'Pinning' }
const VIEW_NOTES = { hist: '10 秒平均，近 2 小時', skew: '10 秒平均，今天 08:00 起；下2檔 Put − 價平 Put（點）',
  spread: '10 秒平均，今天 08:00 起；價平 Call − Put（點）', smile: 'BS 反解 mid、到期星期 proxy；柱 = 量/OI，虛線 = 前一日 IV', pinning: '近 14 天、每分鐘一筆；到期 = 星期×契約 proxy' }
const view = ref('smile')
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
    legend: { type: 'scroll', top: 0 },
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
    legend: { top: 0, selected: { 最小差履約價: false } },  // 跳動太大會蓋住其他線，點圖例才顯示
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
    legend: { top: 0 },
    grid: { left: 64, right: 24, top: 48 },
    dataZoom: [{ type: 'inside' }, {}],
    xAxis: { type: 'category', data: col('time').map((t) => t.slice(11, 19)) },
    yAxis: [{ type: 'value', scale: true, name: '點' }, { type: 'value', scale: true, name: 'skew_norm' }],
    series: [
      { name: 'Skew（點）', type: 'line', showSymbol: false, data: col('skew'), color: '#0e7c4a', lineStyle: { width: 2 } },
      { name: 'ΔSkew 15分', type: 'line', showSymbol: false, data: col('dskew15'), color: '#c8102e', lineStyle: { width: 1.5, type: 'dashed' } },
      { name: 'Skew_norm（÷跨式）', type: 'line', showSymbol: false, yAxisIndex: 1, data: col('skew_norm'), color: '#2f5fb3', lineStyle: { width: 1.5 } },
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
const skewNormGroups = computed(() => {
  const g = skew.value?.stats_norm?.groups
  if (!g) return []
  const label = { demand: 'norm 疑需求壓力', info: 'norm 疑資訊', other: 'norm 其他' }
  const pct = (v) => (v == null ? '--' : `${Math.round(v * 100)}%`)
  return Object.entries(g).map(([k, v]) => ({ label: label[k], n: v.n,
    h30: `${pct(v.h30.reversal_rate)} / ${pct(v.h30.fut_hit_rate)}（n=${v.h30.n}）`,
    h60: `${pct(v.h60.reversal_rate)} / ${pct(v.h60.fut_hit_rate)}（n=${v.h60.n}）` }))
})

// C−P spread_atm：方向（符號）與波動（|spread| 大小）分開驗，門檻用歷史分位數
const spreadOption = computed(() => {
  if (!spread.value?.rows.length) return null
  const c = spread.value.columns
  const col = (n) => spread.value.rows.map((r) => r[c.indexOf(n)])
  return {
    tooltip: { trigger: 'axis', valueFormatter: (v) => fmt(v) },
    legend: { top: 0 },
    grid: { left: 64, right: 24, top: 48 },
    dataZoom: [{ type: 'inside' }, {}],
    xAxis: { type: 'category', data: col('time').map((t) => t.slice(11, 19)) },
    yAxis: { type: 'value', scale: true },
    series: [
      { name: 'C−P spread（點）', type: 'line', showSymbol: false, data: col('spread_atm'), color: '#7a4fa0', lineStyle: { width: 2 } },
      { name: '|spread|', type: 'line', showSymbol: false, data: col('spread_abs'), color: '#c8102e', lineStyle: { width: 1.5, type: 'dashed' } },
    ],
  }
})
const spreadGroups = computed(() => {
  const g = spread.value?.stats?.groups
  if (!g) return []
  const label = { pos: 'spread > 0（方向）', neg: 'spread < 0（方向）',
    extreme: '|spread| 前 20%（波動）', middle: '|spread| 中段（波動對照）' }
  const pct = (v) => (v == null ? '--' : `${Math.round(v * 100)}%`)
  return Object.entries(g).map(([k, v]) => ({ label: label[k], n: v.n,
    h30: `${pct(v.h30.fut_hit_rate)} / 區間 ${fmt(v.h30.avg_range, 0)}（n=${v.h30.n}）`,
    h60: `${pct(v.h60.fut_hit_rate)} / 區間 ${fmt(v.h60.avg_range, 0)}（n=${v.h60.n}）` }))
})

// Pinning：到期 proxy = 星期×契約（假日順延會錯位）；平衡價到達率加距離分箱對照
const pinningDist = computed(() => {
  const d = pinning.value?.stats?.dist
  if (!d) return []
  const pct = (v) => (v == null ? '--' : `${Math.round(v * 100)}%`)
  return [['到期日（proxy）', d.expiry], ['非到期日', d.non_expiry]].map(([label, v]) => ({
    label, n: v.n, mean: fmt(v.mean, 1), median: fmt(v.median, 1),
    le5: pct(v.share_le5), le10: pct(v.share_le10) }))
})
const pinningBalance = computed(() => {
  const b = pinning.value?.stats?.balance
  if (!b) return []
  const pct = (v) => (v == null ? '--' : `${Math.round(v * 100)}%`)
  return [['到期日', b.expiry], ['非到期日', b.non_expiry]].flatMap(([label, bins]) =>
    Object.entries(bins).map(([bin, v]) => ({ label: `${label} 距離 ${bin} 點`, n: v.n,
      h30: `${pct(v.h30.hit_rate)}（n=${v.h30.n}）`, h60: `${pct(v.h60.hit_rate)}（n=${v.h60.n}）` })))
})
const smileHasIv = computed(() => (smile.value?.rows ?? []).some((r) => r.call_iv != null || r.put_iv != null))
const smileOption = computed(() => {
  const rows = smile.value?.rows ?? []
  if (!rows.length) return null
  const pct = (v) => (v == null ? null : +(v * 100).toFixed(2))
  return {
    tooltip: { trigger: 'axis' },
    legend: { type: 'scroll', top: 0, itemWidth: 14, itemGap: 8, textStyle: { fontSize: 11 } },
    axisPointer: { link: [{ xAxisIndex: 'all' }] },
    // 上：IV 曲線；下：量與 OI。Call 紅、Put 綠，前日與 OI 用同色系淺色
    grid: [{ left: 48, right: 56, top: 52, bottom: '48%' }, { left: 48, right: 56, top: '66%', bottom: 24 }],
    xAxis: [{ type: 'category', data: rows.map((r) => r.strike), axisLabel: { show: false } },
      { type: 'category', gridIndex: 1, data: rows.map((r) => r.strike), name: '履約價' }],
    yAxis: [{ type: 'value', name: 'IV %', scale: true }, { type: 'value', gridIndex: 1, name: '量/OI', splitNumber: 2 }],
    series: [
      { name: 'Call IV', type: 'line', color: '#c8102e', data: rows.map((r) => pct(r.call_iv)), smooth: true },
      { name: 'Put IV', type: 'line', color: '#0e7c4a', data: rows.map((r) => pct(r.put_iv)), smooth: true },
      { name: 'Call IV 前日', type: 'line', color: '#e39aa6', lineStyle: { type: 'dashed' }, data: rows.map((r) => pct(r.call_iv_prev)) },
      { name: 'Put IV 前日', type: 'line', color: '#8fc4aa', lineStyle: { type: 'dashed' }, data: rows.map((r) => pct(r.put_iv_prev)) },
      ...[['Call 量', '#c8102e', 'call_volume'], ['Put 量', '#0e7c4a', 'put_volume'], ['Call OI', '#e39aa6', 'call_oi'], ['Put OI', '#8fc4aa', 'put_oi']]
        .map(([name, color, k]) => ({ name, color, type: 'bar', xAxisIndex: 1, yAxisIndex: 1, data: rows.map((r) => r[k]) })),
    ],
  }
})
</script>

<template>
  <div class="fit fit-strikes">
    <section class="area-ladder pane-card" aria-labelledby="h-live">
      <div class="panel-head">
        <h2 id="h-live">判斷價平上下 5 檔<small>即時</small></h2>
        <div class="segmented segmented-sm opt-switch" role="radiogroup" aria-label="選擇契約">
          <label v-for="l in ['wed', 'fri']" :key="l" class="segmented-item">
            <input v-model="leg" class="segmented-input" type="radio" name="leg" :value="l" />{{ legLabel(l) }}</label>
        </div>
      </div>
      <div class="fill-scroll"><Ladder :block="judge" :title="legLabel(leg)" /></div>
    </section>

    <section class="area-chart pane-card" aria-labelledby="h-bal">
      <h2 id="h-bal" class="panel-head">{{ legLabel(leg) }} 平衡價走勢<small>10 秒平均，近 2 小時</small></h2>
      <Chart v-if="balOption" :option="balOption" label="台指期、判斷價平、中位數平衡價、最小差履約價的走勢" />
      <p v-else class="empty">這段時間沒有紀錄。</p>
    </section>

    <!-- 右下一次只看一組，整頁才放得進一個畫面 -->
    <section class="area-chart pane-card" aria-labelledby="h-more">
      <h2 id="h-more" class="panel-head">{{ legLabel(leg) }} {{ VIEWS[view] }}<small>{{ VIEW_NOTES[view] }}</small></h2>
      <div class="segmented segmented-sm" role="radiogroup" aria-label="選擇要看的走勢">
        <label v-for="(t, k) in VIEWS" :key="k" class="segmented-item"><input v-model="view" class="segmented-input" type="radio" name="view" :value="k" />{{ t }}</label>
      </div>
      <div v-if="error" class="alert alert-danger" role="alert"><div class="alert-body"><p class="alert-title">{{ error }}</p><p class="alert-description">每 10 秒自動重試</p></div><button type="button" class="btn btn-xs" @click="load">立即重試</button></div>
      <template v-if="view === 'smile'">
        <Chart v-if="smileOption" :option="smileOption" label="各履約價 Call/Put IV 微笑曲線與成交量、未平倉柱" />
        <p v-else class="empty">還沒有 option_quote 資料（研究收集開啟後才有；量/OI 需 PCR 開啟）。</p>
        <p v-if="smileOption && !smileHasIv" class="empty">IV 算不出來（缺期貨價或買賣價），先顯示量/OI 柱；報價恢復後曲線會自動出現。</p>
        <p class="empty">聰明錢判讀未在臺指驗證，只作異常檔位監控；OI 盤中是否更新待確認。</p>
      </template>
      <template v-else-if="view === 'hist'">
        <div class="segmented segmented-sm" role="radiogroup" aria-label="選擇 Call 或 Put">
          <label class="segmented-item"><input v-model="side" class="segmented-input" type="radio" name="side" value="call_vol" />Call</label>
          <label class="segmented-item"><input v-model="side" class="segmented-input" type="radio" name="side" value="put_vol" />Put</label>
        </div>
        <Chart v-if="option" :option="option" :label="`判斷價平上下 5 檔的 ${side === 'call_vol' ? 'Call' : 'Put'} 波動走勢，價平為粗線`" />
        <p v-else>--（此區間沒有紀錄）</p>
      </template>
      <template v-else-if="view === 'skew'">
        <Chart v-if="skewOption" :option="skewOption" label="Skew 與 15 分鐘變化的走勢" />
        <p v-else class="empty">這段時間沒有紀錄。</p>
        <div v-if="skewGroups.length" class="scroll research-table">
          <table class="table table-compact">
            <thead><tr class="table-row"><th class="table-heading" scope="col">ΔSkew 事件分組</th><th class="table-heading table-numeric" scope="col">事件數</th>
              <th class="table-heading table-numeric" scope="col">30分後 反轉 / 期貨命中</th><th class="table-heading table-numeric" scope="col">60分後 反轉 / 期貨命中</th></tr></thead>
            <tbody>
              <tr v-for="g in [...skewGroups, ...skewNormGroups]" :key="g.label" class="table-row">
                <td class="table-cell">{{ g.label }}</td><td class="table-cell table-numeric">{{ g.n }}</td>
                <td class="table-cell table-numeric">{{ g.h30 }}</td><td class="table-cell table-numeric">{{ g.h60 }}</td>
              </tr>
            </tbody>
          </table>
        </div>
        <p class="empty">Skew_norm = Skew ÷ 價平跨式 mid，與點數版並排比較；norm 事件門檻 = 10 點 ÷ 跨式中位數，既有門檻不變。</p>
      </template>
      <template v-else-if="view === 'spread'">
        <Chart v-if="spreadOption" :option="spreadOption" label="C−P spread 與絕對值的走勢" />
        <p v-else class="empty">這段時間沒有紀錄。</p>
        <div v-if="spreadGroups.length" class="scroll research-table">
          <table class="table table-compact">
            <thead><tr class="table-row"><th class="table-heading" scope="col">分組（錨點每 15 分）</th><th class="table-heading table-numeric" scope="col">錨點數</th>
              <th class="table-heading table-numeric" scope="col">30分後 方向命中 / 期貨區間</th><th class="table-heading table-numeric" scope="col">60分後 方向命中 / 期貨區間</th></tr></thead>
            <tbody>
              <tr v-for="g in spreadGroups" :key="g.label" class="table-row">
                <td class="table-cell">{{ g.label }}</td><td class="table-cell table-numeric">{{ g.n }}</td>
                <td class="table-cell table-numeric">{{ g.h30 }}</td><td class="table-cell table-numeric">{{ g.h60 }}</td>
              </tr>
            </tbody>
          </table>
        </div>
        <p class="empty">方向與波動分開驗：符號看方向命中，|spread| 前 20%（歷史分位數門檻）vs 中段看後續區間。</p>
      </template>
      <div v-else class="fill-scroll">
        <div v-if="pinningDist.length" class="scroll">
          <table class="table table-compact">
            <thead><tr class="table-row"><th class="table-heading" scope="col">現貨到最近 50 點履約價距離</th><th class="table-heading table-numeric" scope="col">筆數</th>
              <th class="table-heading table-numeric" scope="col">平均（點）</th><th class="table-heading table-numeric" scope="col">中位（點）</th>
              <th class="table-heading table-numeric" scope="col">≤5 點占比</th><th class="table-heading table-numeric" scope="col">≤10 點占比</th></tr></thead>
            <tbody>
              <tr v-for="g in pinningDist" :key="g.label" class="table-row">
                <td class="table-cell">{{ g.label }}</td><td class="table-cell table-numeric">{{ g.n }}</td>
                <td class="table-cell table-numeric">{{ g.mean }}</td><td class="table-cell table-numeric">{{ g.median }}</td>
                <td class="table-cell table-numeric">{{ g.le5 }}</td><td class="table-cell table-numeric">{{ g.le10 }}</td>
              </tr>
            </tbody>
          </table>
        </div>
        <div v-if="pinningBalance.length" class="scroll">
          <table class="table table-compact">
            <thead><tr class="table-row"><th class="table-heading" scope="col">平衡價到達率（依 |平衡價−期貨| 分箱）</th><th class="table-heading table-numeric" scope="col">錨點數</th>
              <th class="table-heading table-numeric" scope="col">30分內到達</th><th class="table-heading table-numeric" scope="col">60分內到達</th></tr></thead>
            <tbody>
              <tr v-for="g in pinningBalance" :key="g.label" class="table-row">
                <td class="table-cell">{{ g.label }}</td><td class="table-cell table-numeric">{{ g.n }}</td>
                <td class="table-cell table-numeric">{{ g.h30 }}</td><td class="table-cell table-numeric">{{ g.h60 }}</td>
              </tr>
            </tbody>
          </table>
        </div>
        <p v-if="!pinningDist.length && !pinningBalance.length" class="empty">這段時間沒有研究紀錄，Pinning 統計還算不出來。</p>
        <p class="empty">假日順延/換約日時 proxy 會錯位，須人工核對；週契約結算區間規則未查證，未寫死時間。</p>
      </div>
    </section>
  </div>
</template>
