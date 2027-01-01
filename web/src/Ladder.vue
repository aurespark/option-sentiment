<script setup>
import { computed } from 'vue'
import { diff, fixed, fmt, signed } from './format.js'

// 上下 5 檔梯表：Call 左 Put 右，買量淡粉條、賣量淡綠條、買價紅字與賣價綠字以直線分隔、
// 波動淡紫柱靠履約價（負波動灰），標記價平/中位/最小差。
// 買量=外盤（OutSize）1 分鐘增量、賣量=內盤（InSize）增量；內外盤無值時
// 買量欄退回總量增量代理（caption 明標方向未分）、賣量欄 --。
const props = defineProps({ block: Object, title: String, rows: Array, balance: Object, clickable: Boolean })
const emit = defineEmits(['pick'])
const strikes = computed(() => [...(props.rows ?? props.block?.strikes ?? [])].sort((a, b) => b.strike - a.strike))
const bal = computed(() => props.balance ?? props.block?.balance)
const maxVol = computed(() => Math.max(1, ...strikes.value.flatMap((d) => [Math.abs(d.call_vol ?? 0), Math.abs(d.put_vol ?? 0)])))
const maxQty = computed(() => Math.max(1, ...strikes.value.flatMap((d) =>
  [d.call_buy_vol, d.call_sell_vol, d.put_buy_vol, d.put_sell_vol, d.call_vol_delta, d.put_vol_delta].map((v) => v ?? 0))))
const pct = (v, max) => (v == null ? 0 : Math.min(100, (Math.abs(v) / max) * 100))
// 買量欄顯示值：拆分優先，否則總量增量代理
const split = computed(() => strikes.value.some((d) => d.call_buy_vol != null || d.call_sell_vol != null
  || d.put_buy_vol != null || d.put_sell_vol != null))
const buyQty = (d, side) => (split.value ? d[`${side}_buy_vol`] : d[`${side}_vol_delta`])
const cpDiff = (d) => d.cp_diff ?? diff(d.call_vol, d.put_vol)
</script>

<template>
  <div v-if="strikes.length" class="ladder-wrap">
  <table class="ladder">
    <colgroup><col class="c-qty"><col class="c-px"><col class="c-px"><col class="c-qty"><col class="c-vol"><col class="c-strike"><col class="c-vol"><col class="c-qty"><col class="c-px"><col class="c-px"><col class="c-qty"><col class="c-gap"></colgroup>
    <caption>{{ title ? `${title}｜` : '' }}價平上下 {{ (strikes.length - 1) / 2 }} 檔｜{{ split ? '買量=外盤增量、賣量=內盤增量（1 分鐘）' : '內外盤無值，買量欄為總量增量（方向未分）、賣量 --' }}</caption>
    <thead>
      <tr><th colspan="5" scope="colgroup">CALL</th><th scope="col">履約價</th><th colspan="5" scope="colgroup">PUT</th><th scope="col">C−P</th></tr>
      <tr>
        <th scope="col">買量</th><th scope="col" class="bid">買價</th><th scope="col" class="ask">賣價</th><th scope="col">賣量</th><th scope="col">波動</th>
        <th scope="col"></th>
        <th scope="col">波動</th><th scope="col">買量</th><th scope="col" class="bid">買價</th><th scope="col" class="ask">賣價</th><th scope="col">賣量</th>
        <th scope="col" title="波動差">差</th>
      </tr>
    </thead>
    <tbody>
      <tr v-for="d in strikes" :key="d.strike"
          :class="{ atm: d.offset === 0, marked: bal && (d.strike === bal.strike || d.strike === bal.closest_strike) }">
        <td class="qty" :class="{ hot: d.hot?.call_qty, click: clickable }" @click="clickable && emit('pick', { strike: d.strike, side: 'C' })">
          <span v-if="buyQty(d, 'call') != null" class="qbar buy"><i :style="{ width: pct(buyQty(d, 'call'), maxQty) + '%' }"></i><b>{{ fmt(buyQty(d, 'call'), 0) }}</b></span>
          <span v-else class="none">--</span></td>
        <td class="lpx bid">{{ fixed(d.call_bid) }}</td>
        <td class="lpx ask">{{ fixed(d.call_ask) }}</td>
        <td class="qty">
          <span v-if="d.call_sell_vol != null" class="qbar sell"><i :style="{ width: pct(d.call_sell_vol, maxQty) + '%' }"></i><b>{{ fmt(d.call_sell_vol, 0) }}</b></span>
          <span v-else class="none">--</span></td>
        <td class="vol c" :class="{ hot: d.hot?.call_iv, click: clickable }" @click="clickable && emit('pick', { strike: d.strike, side: 'C' })">
          <span class="vbar"><i :class="{ neg: (d.call_vol ?? 0) < 0 }" :style="{ width: pct(d.call_vol, maxVol) + '%' }"></i><b>{{ fixed(d.call_vol) }}</b></span></td>
        <th scope="row" class="strike">{{ fmt(d.strike, 0) }}
          <span v-if="d.offset === 0" class="tag atm-tag">價平</span>
          <span v-if="bal && d.strike === bal.strike" class="tag mid">中位</span>
          <span v-if="bal && d.strike === bal.closest_strike" class="tag min">最小差</span>
          <small v-if="d.call_iv_resid != null || d.put_iv_resid != null" title="IV 殘差">C {{ fmt(d.call_iv_resid, 3) }} / P {{ fmt(d.put_iv_resid, 3) }}</small>
        </th>
        <td class="vol p" :class="{ hot: d.hot?.put_iv, click: clickable }" @click="clickable && emit('pick', { strike: d.strike, side: 'P' })">
          <span class="vbar"><i :class="{ neg: (d.put_vol ?? 0) < 0 }" :style="{ width: pct(d.put_vol, maxVol) + '%' }"></i><b>{{ fixed(d.put_vol) }}</b></span></td>
        <td class="qty" :class="{ hot: d.hot?.put_qty, click: clickable }" @click="clickable && emit('pick', { strike: d.strike, side: 'P' })">
          <span v-if="buyQty(d, 'put') != null" class="qbar buy"><i :style="{ width: pct(buyQty(d, 'put'), maxQty) + '%' }"></i><b>{{ fmt(buyQty(d, 'put'), 0) }}</b></span>
          <span v-else class="none">--</span></td>
        <td class="lpx bid">{{ fixed(d.put_bid) }}</td>
        <td class="lpx ask">{{ fixed(d.put_ask) }}</td>
        <td class="qty">
          <span v-if="d.put_sell_vol != null" class="qbar sell"><i :style="{ width: pct(d.put_sell_vol, maxQty) + '%' }"></i><b>{{ fmt(d.put_sell_vol, 0) }}</b></span>
          <span v-else class="none">--</span></td>
        <td class="gap">{{ signed(cpDiff(d), 0).text }}</td>
      </tr>
    </tbody>
    <tfoot v-if="block">
      <tr><td colspan="4"></td><td class="sum c">{{ fixed(block.call_vol) }}</td>
        <th scope="row" class="strike">合計</th>
        <td class="sum p">{{ fixed(block.put_vol) }}</td><td colspan="4"></td>
        <td class="gap">{{ signed(block.cp_vol, 0).text }}</td></tr>
    </tfoot>
  </table>
  <p v-if="bal" class="ladder-foot">平衡價 {{ fmt(bal.price) }}・中位 {{ fmt(bal.strike, 0) }}・最小差檔 {{ fmt(bal.closest_strike, 0) }}</p>
  </div>
  <p v-else class="empty">目前沒有選擇權波動。記錄時段是日盤 08:45–13:45、夜盤 15:00–05:00；時段內仍是空的，請看右上角的連線狀態。</p>
</template>
