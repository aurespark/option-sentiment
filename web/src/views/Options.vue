<script setup>
import { computed, ref } from 'vue'
import { fmt, mid } from '../format.js'

const props = defineProps({ snap: Object })
const leg = ref('wed')
const blocks = computed(() => Object.entries(props.snap?.legs?.[leg.value]?.options ?? props.snap?.options ?? {}))
const legLabel = (l) => {
  const c = props.snap?.contracts?.[l]
  return c ? `${c.contract} TX${c.code}N${c.month}` : l
}
const center = (rows) => rows[Math.floor(rows.length / 2)]?.strike
</script>

<template>
  <div class="fit fit-options">
    <div class="segmented segmented-sm" role="radiogroup" aria-label="選擇契約">
      <label v-for="l in ['wed', 'fri']" :key="l" class="segmented-item">
        <input v-model="leg" class="segmented-input" type="radio" name="opt-leg" :value="l" />{{ legLabel(l) }}</label>
    </div>
    <section v-for="[name, rows] in blocks" :key="name" :aria-labelledby="`h-${name}`">
      <h2 :id="`h-${name}`">{{ legLabel(leg) }} {{ name }}（{{ fmt(center(rows)) }}）</h2>
      <div class="fill-scroll">
      <table class="table table-compact tquote">
        <thead>
          <tr class="table-row"><th colspan="4" scope="colgroup" class="table-heading table-numeric call">Call</th><th class="table-heading table-numeric"></th><th colspan="4" scope="colgroup" class="table-heading table-numeric put">Put</th></tr>
          <tr class="table-row"><th class="table-heading table-numeric" scope="col">買賣中點</th><th class="table-heading table-numeric" scope="col">買價</th><th class="table-heading table-numeric" scope="col">成交</th><th class="table-heading table-numeric" scope="col">賣價</th>
            <th class="table-heading table-numeric" scope="col">履約價</th><th class="table-heading table-numeric" scope="col">買價</th><th class="table-heading table-numeric" scope="col">成交</th><th class="table-heading table-numeric" scope="col">賣價</th><th class="table-heading table-numeric" scope="col">買賣中點</th></tr>
        </thead>
        <tbody>
          <tr class="table-row" v-for="r in rows" :key="r.strike" :class="{ atm: r.strike === center(rows) }">
            <td class="table-cell table-numeric">{{ fmt(mid(r.c_bid, r.c_ask), 3) }}</td><td class="table-cell table-numeric">{{ fmt(r.c_bid) }}</td><td class="table-cell table-numeric">{{ fmt(r.c_price) }}</td><td class="table-cell table-numeric">{{ fmt(r.c_ask) }}</td>
            <th class="table-cell table-primary" scope="row">{{ r.strike }}<span v-if="r.strike === center(rows)" class="sr-only">（價平）</span></th>
            <td class="table-cell table-numeric">{{ fmt(r.p_bid) }}</td><td class="table-cell table-numeric">{{ fmt(r.p_price) }}</td><td class="table-cell table-numeric">{{ fmt(r.p_ask) }}</td><td class="table-cell table-numeric">{{ fmt(mid(r.p_bid, r.p_ask), 3) }}</td>
          </tr>
        </tbody>
      </table>
      </div>
    </section>
    <p v-if="!blocks.length">--（尚未掛載選擇權或後端斷線）</p>
  </div>
</template>
