<script setup>
import { computed, ref, watch } from 'vue'
import Chart from '../Chart.vue'
import { fmt } from '../format.js'
import { payoffInfo, payoffPoints } from '../payoff.js'

const props = defineProps({ snap: Object })
const leg = ref('wed')
const type = ref('call')
const side = ref('buy')
const strike = ref(null)

const blocks = computed(() => props.snap?.legs?.[leg.value]?.options ?? props.snap?.options ?? {})
const legLabel = (l) => {
  const c = props.snap?.contracts?.[l]
  return c ? `${c.contract} TX${c.code}N${c.month}` : l
}
// 同 T 字報價：判斷價平與自定價平取聯集
const rows = computed(() => {
  const byStrike = new Map()
  for (const rs of Object.values(blocks.value)) for (const r of rs) if (!byStrike.has(r.strike)) byStrike.set(r.strike, r)
  return [...byStrike.values()].sort((a, b) => b.strike - a.strike)
})
const atmStrike = computed(() => {
  const rs = blocks.value['判斷價平']
  return rs?.[Math.floor(rs.length / 2)]?.strike ?? rows.value[Math.floor(rows.value.length / 2)]?.strike
})
// 預設價平；換契約或價平移動且原履約價不在表內時跟著換
watch([leg, rows], () => {
  if (!rows.value.some((r) => r.strike === strike.value)) strike.value = atmStrike.value ?? null
}, { immediate: true })

const row = computed(() => rows.value.find((r) => r.strike === strike.value))
const premium = computed(() => {
  const r = row.value
  if (!r) return null
  return type.value === 'call' ? (side.value === 'buy' ? r.c_ask : r.c_bid) : (side.value === 'buy' ? r.p_ask : r.p_bid)
})
const info = computed(() => payoffInfo(type.value, side.value, strike.value, premium.value))
const title = computed(() => `${side.value === 'buy' ? '買進' : '賣出'}${type.value === 'call' ? '買權' : '賣權'} ${side.value === 'buy' ? 'Buy' : 'Sell'} ${type.value === 'call' ? 'Call' : 'Put'}`)
const bound = (v) => (v == null ? '--' : !Number.isFinite(v) ? (v > 0 ? '無上限' : '無下限') : `${fmt(v, 1)} 點`)

// 獲利紅、虧損綠（台股慣例，同參考圖）；兩條 series 各畫正/負段
const chart = computed(() => {
  if (!info.value) return {}
  const pts = payoffPoints(type.value, side.value, strike.value, premium.value)
  const seg = (keep) => pts.map(([x, y]) => [x, keep(y) ? y : 0])
  return {
    tooltip: { trigger: 'axis', formatter: (p) => `結算 ${fmt(p[0].value[0], 0)}<br>損益 ${fmt(p[0].value[1], 1)} 點` },
    xAxis: { type: 'value', name: '結算價', scale: true, axisLabel: { formatter: (v) => fmt(v, 0) } },
    yAxis: { type: 'value', name: '損益（點）' },
    series: [
      { name: '獲利', type: 'line', showSymbol: false, data: seg((y) => y > 0),
        lineStyle: { color: '#2f5fb3', width: 2 }, areaStyle: { color: 'rgba(200,16,46,.75)' },
        markLine: { silent: true, symbol: 'none', label: { formatter: '{b}' }, data: [
          { yAxis: 0, lineStyle: { color: '#5b6474' } },
          { xAxis: strike.value, name: `履約價 ${fmt(strike.value, 0)}`, lineStyle: { type: 'dotted', color: '#5b6474' } },
          { xAxis: info.value.breakeven, name: `損益兩平 ${fmt(info.value.breakeven, 1)}`, lineStyle: { type: 'dotted', color: '#e0a100' } },
        ] } },
      { name: '虧損', type: 'line', showSymbol: false, data: seg((y) => y < 0),
        lineStyle: { color: '#2f5fb3', width: 2 }, areaStyle: { color: 'rgba(14,124,74,.65)' } },
    ],
  }
})

const be = (r, t, s) => {
  const p = t === 'call' ? (s === 'buy' ? r.c_ask : r.c_bid) : (s === 'buy' ? r.p_ask : r.p_bid)
  return fmt(payoffInfo(t, s, r.strike, p)?.breakeven, 1)
}
</script>

<template>
  <div>
    <div class="opt-head">
      <h2>{{ legLabel(leg) }} 到期損益</h2>
      <div class="segmented segmented-sm opt-switch" role="radiogroup" aria-label="選擇契約">
        <label v-for="l in ['wed', 'fri']" :key="l" class="segmented-item">
          <input v-model="leg" class="segmented-input" type="radio" name="payoff-leg" :value="l" />{{ legLabel(l) }}</label>
      </div>
      <div class="segmented segmented-sm opt-switch" role="radiogroup" aria-label="買權或賣權">
        <label class="segmented-item"><input v-model="type" class="segmented-input" type="radio" name="payoff-type" value="call" />買權 Call</label>
        <label class="segmented-item"><input v-model="type" class="segmented-input" type="radio" name="payoff-type" value="put" />賣權 Put</label>
      </div>
      <div class="segmented segmented-sm opt-switch" role="radiogroup" aria-label="買方或賣方">
        <label class="segmented-item"><input v-model="side" class="segmented-input" type="radio" name="payoff-side" value="buy" />買方（Ask）</label>
        <label class="segmented-item"><input v-model="side" class="segmented-input" type="radio" name="payoff-side" value="sell" />賣方（Bid）</label>
      </div>
    </div>

    <template v-if="rows.length">
      <section class="card card-flat" style="margin-top:.5rem" :aria-label="title">
        <h2 class="card-title">{{ title }}・履約價 {{ fmt(strike, 0) }}<small>權利金 {{ fmt(premium, 1) }} 點（{{ side === 'buy' ? 'Ask' : 'Bid' }}）</small></h2>
        <Chart v-if="info" :option="chart" :label="`${title}到期損益圖，兩平 ${fmt(info.breakeven, 1)}`" style="height:20rem" />
        <p v-else class="empty">此履約價目前無{{ side === 'buy' ? ' Ask' : ' Bid' }} 報價，算不出損益。</p>
        <p v-if="info" class="more-note">損益兩平 <b>{{ fmt(info.breakeven, 1) }}</b>・最大獲利 <b>{{ bound(info.maxProfit) }}</b>・最大損失 <b>{{ bound(info.maxLoss) }}</b>
          （1 點 50 元，未計手續費與稅；{{ type === 'call' ? '獲利 = 結算價 − 履約價 − 權利金' : '獲利 = 履約價 − 結算價 − 權利金' }}，賣方反向）</p>
      </section>

      <section aria-label="各履約價損益兩平">
        <h2>各履約價損益兩平<small>點列切換上方圖表</small></h2>
        <div class="fill-scroll">
        <table class="table table-compact tquote">
          <thead>
            <tr class="table-row"><th colspan="2" scope="colgroup" class="table-heading table-numeric call">Call 兩平</th><th class="table-heading table-numeric"></th><th colspan="2" scope="colgroup" class="table-heading table-numeric put">Put 兩平</th></tr>
            <tr class="table-row"><th class="table-heading table-numeric" scope="col">買方（Ask）</th><th class="table-heading table-numeric" scope="col">賣方（Bid）</th>
              <th class="table-heading table-numeric" scope="col">履約價</th><th class="table-heading table-numeric" scope="col">買方（Ask）</th><th class="table-heading table-numeric" scope="col">賣方（Bid）</th></tr>
          </thead>
          <tbody>
            <tr class="table-row" v-for="r in rows" :key="r.strike" :class="{ atm: r.strike === atmStrike }"
                style="cursor:pointer" @click="strike = r.strike">
              <td class="table-cell table-numeric">{{ be(r, 'call', 'buy') }}</td><td class="table-cell table-numeric">{{ be(r, 'call', 'sell') }}</td>
              <th class="table-cell table-primary" scope="row">{{ fmt(r.strike, 0) }}<span v-if="r.strike === strike" class="tag atm-tag">圖表</span></th>
              <td class="table-cell table-numeric">{{ be(r, 'put', 'buy') }}</td><td class="table-cell table-numeric">{{ be(r, 'put', 'sell') }}</td>
            </tr>
          </tbody>
        </table>
        </div>
      </section>
      <p class="more-note">夜盤尾盤買賣價差可能極寬，Ask/Bid 未必具成交參考性；兩平點為到期算法，中途平倉損益看當時權利金。</p>
    </template>
    <p v-else>--（尚未掛載選擇權或後端斷線）</p>
  </div>
</template>
