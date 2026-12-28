<script setup>
import { computed, ref } from 'vue'
import WeightedPie from '../WeightedPie.vue'
import { fmt, session, signed } from '../format.js'

// 期貨 / 權值股獨立頁（2026-12-28 均定案）：期貨表 28 列完整 + 權值股完整數字
const props = defineProps({ snap: Object })
const w = computed(() => props.snap?.weighted ?? {})
const picked = ref(null)
const sess = computed(() => picked.value ?? session(props.snap?.time))
const rows = computed(() => (props.snap?.buysell ?? []).filter((r) => r.session === sess.value))
</script>

<template>
  <div>
    <section class="card card-flat" aria-label="期貨表" style="margin-top:1rem">
      <h2 class="card-title">期貨
        <span class="segmented segmented-sm" role="radiogroup" aria-label="選擇時段" style="margin-left:1rem">
          <label v-for="[k, t] in [['day', '日盤'], ['night', '夜盤']]" :key="k" class="segmented-item">
            <input class="segmented-input" type="radio" name="fut-session" :value="k"
              :checked="sess === k" @change="picked = k" />{{ t }}</label>
        </span>
      </h2>
      <table class="table table-compact">
        <caption class="more-note">口差/筆差 = 委買 − 委賣・-- 為該時段無報價</caption>
        <thead><tr class="table-row"><th class="table-heading" scope="col">商品</th><th class="table-heading table-numeric" scope="col">成交</th><th class="table-heading table-numeric" scope="col">成交量</th>
          <th class="table-heading table-numeric" scope="col">口差</th><th class="table-heading table-numeric" scope="col">筆差</th></tr></thead>
        <tbody>
          <tr class="table-row" v-for="r in rows" :key="r.symbol">
            <th class="table-cell table-primary" scope="row">{{ r.name }}<small> {{ r.symbol }}</small></th><td class="table-cell table-numeric">{{ fmt(r.price) }}</td><td class="table-cell table-numeric">{{ fmt(r.volume, 0) }}</td>
            <td class="table-cell table-numeric" :class="signed(r.diff_contract, 0).cls">{{ signed(r.diff_contract, 0).text }}</td>
            <td class="table-cell table-numeric" :class="signed(r.diff_size, 0).cls">{{ signed(r.diff_size, 0).text }}</td>
          </tr>
          <tr class="table-row" v-if="!rows.length"><td colspan="5" class="table-cell empty">還沒收到期貨報價。</td></tr>
        </tbody>
      </table>
    </section>

    <section class="card card-flat" aria-label="權值股力道" style="margin-top:1rem">
      <h2 class="card-title">權值股買賣力道<small>09:00–13:30 記錄</small></h2>
      <WeightedPie :w="w" />
      <dl class="data-list">
        <div v-for="[k, v, c] in [['總量', fmt(w.total_vol, 0)], ['瞬間量', fmt(w.instant_vol, 0)], ['金額', fmt(w.amount, 0)], ['買進', fmt(w.buy, 0)], ['賣出', fmt(w.sell, 0)], ['買賣差', signed(w.diff, 0).text, signed(w.diff, 0).cls]]" :key="k" class="data-list-item">
          <dt class="data-list-term">{{ k }}</dt><dd class="data-list-value"><span :class="c">{{ v }}</span></dd>
        </div>
      </dl>
    </section>
  </div>
</template>
