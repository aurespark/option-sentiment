<script setup>
import { computed } from 'vue'
import { diff, fmt, signed } from './format.js'

// T 字蝴蝶圖：履約價在中軸，Call 波動往左、Put 波動往右。長條從 0 起算（不放大差異），數字一定顯示。
// 平衡（力道相等）兩種並排：「中位」= 中位數平衡價最近的履約價，另在兩檔之間畫出平衡價位置；「最小差」= C、P 波動最接近的一檔。
const props = defineProps({ block: Object, title: String })
const strikes = computed(() => props.block?.strikes ?? [])
const bal = computed(() => props.block?.balance)
const max = computed(() => Math.max(1, ...strikes.value.flatMap((d) => [d.call_vol ?? 0, d.put_vol ?? 0])))
const pct = (v) => (v == null ? 0 : (v / max.value) * 100)
const label = (o) => (o === 0 ? '價平' : o > 0 ? `+${o}` : `${o}`)
// 平衡價標記列插在第一個「履約價 > 平衡價」的檔位之前
const rows = computed(() => {
  const out = strikes.value.map((d) => ({ ...d, kind: 'strike' }))
  if (bal.value && out.length) {
    const i = out.findIndex((d) => d.strike > bal.value.price)
    if (i !== 0) out.splice(i < 0 ? out.length : i, 0, { kind: 'marker', offset: 'm' })
  }
  return out
})
</script>

<template>
  <table v-if="strikes.length" class="ladder">
    <caption>{{ title ? `${title}｜` : '' }}判斷價平上下 {{ (strikes.length - 1) / 2 }} 檔｜Call 往左、Put 往右，長條為各檔波動</caption>
    <thead>
      <tr>
        <th scope="col">Call 進退</th><th scope="col" class="c">Call 波動</th><th scope="col">履約價</th>
        <th scope="col" class="p">Put 波動</th><th scope="col">Put 進退</th><th scope="col">C−P 差</th>
      </tr>
    </thead>
    <tbody>
      <template v-for="d in rows" :key="d.offset">
        <tr v-if="d.kind === 'marker'" class="balance-line">
          <td colspan="6"><span><em>中位數平衡價 {{ fmt(bal.price) }}</em></span></td>
        </tr>
        <tr v-else :class="{ atm: d.offset === 0, mid: bal && d.strike === bal.strike, min: bal && d.strike === bal.closest_strike }">
          <td :class="['adv', signed(d.call_adv).cls]">{{ signed(d.call_adv).text }}</td>
          <td class="bar c">
            <span class="fill" :style="{ width: pct(d.call_vol) + '%' }" aria-hidden="true"></span>
            <span class="val">{{ fmt(d.call_vol) }}</span>
          </td>
          <th scope="row" class="strike">
            {{ fmt(d.strike) }}
            <small>{{ label(d.offset) }}</small>
            <span v-if="bal && d.strike === bal.strike" class="tag mid">中位</span>
            <span v-if="bal && d.strike === bal.closest_strike" class="tag min">最小差</span>
          </th>
          <td class="bar p">
            <span class="fill" :style="{ width: pct(d.put_vol) + '%' }" aria-hidden="true"></span>
            <span class="val">{{ fmt(d.put_vol) }}</span>
          </td>
          <td :class="['adv', signed(d.put_adv).cls]">{{ signed(d.put_adv).text }}</td>
          <td class="gap">{{ signed(diff(d.call_vol, d.put_vol)).text }}</td>
        </tr>
      </template>
    </tbody>
    <tfoot>
      <tr>
        <td :class="['adv', signed(block.call_adv).cls]">{{ signed(block.call_adv).text }}</td>
        <td class="sum c">{{ fmt(block.call_vol) }}</td>
        <th scope="row" class="strike">合計</th>
        <td class="sum p">{{ fmt(block.put_vol) }}</td>
        <td :class="['adv', signed(block.put_adv).cls]">{{ signed(block.put_adv).text }}</td>
        <td class="gap">{{ signed(block.cp_vol).text }}</td>
      </tr>
    </tfoot>
  </table>
  <p v-else class="empty">目前沒有選擇權波動。記錄時段是日盤 08:45–13:45、夜盤 15:00–05:00；時段內仍是空的，請看右上角的連線狀態。</p>
</template>
