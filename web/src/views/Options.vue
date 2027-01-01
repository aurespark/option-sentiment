<script setup>
import { computed, ref } from 'vue'
import { fmt, mid } from '../format.js'

const props = defineProps({ snap: Object })
const leg = ref('wed')
const blocks = computed(() => props.snap?.legs?.[leg.value]?.options ?? props.snap?.options ?? {})
const legLabel = (l) => {
  const c = props.snap?.contracts?.[l]
  return c ? `${c.contract} TX${c.code}N${c.month}` : l
}
const center = (rows) => rows?.[Math.floor(rows.length / 2)]?.strike
// 判斷價平與自定價平合併成一張長表：履約價取聯集連續列，價平列標記（均 2026-12-28）
const merged = computed(() => {
  const byStrike = new Map()
  for (const rows of Object.values(blocks.value)) {
    for (const r of rows) if (!byStrike.has(r.strike)) byStrike.set(r.strike, r)
  }
  return [...byStrike.values()].sort((a, b) => b.strike - a.strike)
})
const judgeStrike = computed(() => center(blocks.value['判斷價平']))
const customStrike = computed(() => center(blocks.value['自定價平']))
</script>

<template>
  <div class="fit fit-options">
    <div class="opt-head">
      <h2>{{ legLabel(leg) }} T 字報價</h2>
      <div class="segmented segmented-sm opt-switch" role="radiogroup" aria-label="選擇契約">
        <label v-for="l in ['wed', 'fri']" :key="l" class="segmented-item">
          <input v-model="leg" class="segmented-input" type="radio" name="opt-leg" :value="l" />{{ legLabel(l) }}</label>
      </div>
    </div>
    <section v-if="merged.length" aria-label="T 字報價長表">
      <div class="fill-scroll">
      <table class="table table-compact tquote">
        <thead>
          <tr class="table-row"><th colspan="4" scope="colgroup" class="table-heading table-numeric call">Call</th><th class="table-heading table-numeric"></th><th colspan="4" scope="colgroup" class="table-heading table-numeric put">Put</th></tr>
          <tr class="table-row"><th class="table-heading table-numeric" scope="col">買賣中點</th><th class="table-heading table-numeric" scope="col">買價</th><th class="table-heading table-numeric" scope="col">成交</th><th class="table-heading table-numeric" scope="col">賣價</th>
            <th class="table-heading table-numeric" scope="col">履約價</th><th class="table-heading table-numeric" scope="col">買價</th><th class="table-heading table-numeric" scope="col">成交</th><th class="table-heading table-numeric" scope="col">賣價</th><th class="table-heading table-numeric" scope="col">買賣中點</th></tr>
        </thead>
        <tbody>
          <tr class="table-row" v-for="r in merged" :key="r.strike"
              :class="{ atm: r.strike === judgeStrike, 'custom-atm-row': r.strike === customStrike && r.strike !== judgeStrike }">
            <td class="table-cell table-numeric">{{ fmt(mid(r.c_bid, r.c_ask), 3) }}</td><td class="table-cell table-numeric">{{ fmt(r.c_bid) }}</td><td class="table-cell table-numeric">{{ fmt(r.c_price) }}</td><td class="table-cell table-numeric">{{ fmt(r.c_ask) }}</td>
            <th class="table-cell table-primary" scope="row">{{ fmt(r.strike, 0) }}
              <span v-if="r.strike === judgeStrike" class="tag atm-tag">判斷價平</span>
              <span v-if="r.strike === customStrike && r.strike !== judgeStrike" class="tag custom-tag">自定價平</span></th>
            <td class="table-cell table-numeric">{{ fmt(r.p_bid) }}</td><td class="table-cell table-numeric">{{ fmt(r.p_price) }}</td><td class="table-cell table-numeric">{{ fmt(r.p_ask) }}</td><td class="table-cell table-numeric">{{ fmt(mid(r.p_bid, r.p_ask), 3) }}</td>
          </tr>
        </tbody>
      </table>
      </div>
    </section>
    <p v-else>--（尚未掛載選擇權或後端斷線）</p>
  </div>
</template>
