<script setup>
import { computed, ref } from 'vue'
import WeightedPie from '../WeightedPie.vue'
import CustomAtm from '../CustomAtm.vue'
import { diff, fmt, signed } from '../format.js'
import Ladder from '../Ladder.vue'

const props = defineProps({ snap: Object })
const emit = defineEmits(['go'])
const q = computed(() => props.snap?.quotes ?? {})
// 總覽契約切換：預設最近到期 leg（snap.primary），切了四卡/梯形圖/價平設定一起換
const picked = ref(null)
const leg = computed(() => picked.value ?? props.snap?.primary ?? 'wed')
const cur = computed(() => props.snap?.legs?.[leg.value] ?? {})
const atm = computed(() => cur.value.atm ?? props.snap?.atm ?? {})
const w = computed(() => props.snap?.weighted ?? {})
const rows = computed(() => (props.snap?.buysell ?? []).filter((r) => r.session === session(props.snap?.time)))
const vol = computed(() => cur.value.volatility ?? props.snap?.volatility ?? [])
const judge = computed(() => vol.value[0])
const pcr = computed(() => cur.value.pcr ?? props.snap?.pcr ?? {})
const errors = computed(() => Object.entries(props.snap?.errors ?? {}))
const adr = computed(() => props.snap?.adr ?? {})
const pp = (v) => (v == null ? '--' : `${v >= 0 ? '+' : ''}${(v * 100).toFixed(2)} 個百分點`)
// 報價列：價格旁小字漲跌（紅漲綠跌）；基準 prev 由後端給（昨收/日盤收盤），無值顯示 --
const prev = computed(() => props.snap?.prev ?? {})
const chg = (cur, base) => signed(diff(cur, base))
const ticker = computed(() => [
  ['加權指數', fmt(q.value.spot), chg(q.value.spot, prev.value.spot)],
  ['台指期', fmt(q.value.futures), chg(q.value.futures, prev.value.futures)],
  ['期現價差', signed(diff(q.value.futures, q.value.spot)).text, null],
  ['台積電', fmt(q.value.tsmc), chg(q.value.tsmc, prev.value.tsmc)],
  ['台積電期', fmt(q.value.tsmc_futures), chg(q.value.tsmc_futures, prev.value.tsmc_futures)],
  ['台積電價差', signed(diff(q.value.tsmc_futures, q.value.tsmc)).text, null],
  ['櫃買指數', fmt(q.value.otc), null],
])
// 雙契約同時收集：兩 leg 並列關鍵數字
const legName = (leg) => {
  const c = props.snap?.contracts?.[leg]
  return c ? `${c.contract} TX${c.code}N${c.month}` : '--'
}
const legRows = computed(() => ['wed', 'fri'].map((leg) => {
  const l = props.snap?.legs?.[leg] ?? {}
  const j = l.volatility?.[0] ?? {}
  return { leg, name: legName(leg), expiry: l.info?.expiry ?? '--', judge: l.atm?.judge,
    cp: j.cp_vol, skew: j.skew, spread: j.spread_atm, bal: j.balance?.price,
    pcr: l.pcr?.enabled ? l.pcr.volume?.ratio : null }
}))
const bal = computed(() => judge.value?.balance)
// 雙契約圖表：同指標週三/週五中央零軸分歧長條（C-P/Skew/價平C-P 同為點數各自縮放，PCR 比值另列）
const dualMetrics = computed(() => [
  ['C-P 波動', legRows.value.map((r) => r.cp)],
  ['Skew', legRows.value.map((r) => r.skew)],
  ['價平 C-P', legRows.value.map((r) => r.spread)],
  ['PCR 量', legRows.value.map((r) => (r.pcr == null ? null : r.pcr - 1))],
].map(([name, vals]) => {
  const max = Math.max(1e-9, ...vals.map((v) => Math.abs(v ?? 0)))
  return { name, bars: vals.map((v, i) => ({ leg: legRows.value[i].leg, v,
    style: v == null ? { display: 'none' } : v >= 0
      ? { left: '50%', width: `${(v / max) * 48}%` } : { right: '50%', width: `${(-v / max) * 48}%` },
    labelStyle: v == null || v >= 0 ? { right: '51%' } : { left: '51%' } })) }
}))
// 右下只留兩分頁（2026-12-28 定案）：雙契約+明細合併、權值股小圓餅；期貨/權值股完整版在獨立頁
const PANELS = { contracts: '雙契約明細', weighted: '權值股' }
const panel = ref('contracts')
</script>

<template>
  <div class="fit fit-dash">
    <section class="ticker" aria-label="報價">
      <div v-for="[k, v, c] in ticker" :key="k" class="stat">
        <p class="stat-label">{{ k }}</p>
        <p class="stat-value">{{ v }}<small v-if="c" class="chg" :class="c.cls">{{ c.text }}</small></p>
      </div>
      <div v-if="snap?.contracts" class="stat contract">
        <p class="stat-label">選擇權契約<span v-if="snap.contracts.auto" class="badge badge-sm">自動換約</span></p>
        <div class="segmented segmented-sm" role="radiogroup" aria-label="選擇要看的契約">
          <label v-for="l in ['wed', 'fri']" :key="l" class="segmented-item">
            <input type="radio" name="dash-leg" class="segmented-input" :value="l"
              :checked="leg === l" @change="picked = l" />{{ legName(l) }}</label>
        </div>
      </div>
    </section>

    <!-- ADR 已分出獨立頁，總覽只留一行小字 -->
    <p class="adr-line">台積電 ADR 溢價變化 {{ pp(adr.adr_premium_change) }}・約影響台指 {{ signed(adr.adr_delta_points, 0).text }} 點{{ adr.adr_ref_source ? `（基準：台積電${adr.adr_ref_source}）` : '' }}
      <button type="button" class="btn btn-quiet btn-sm" @click="emit('go', 'Adr')">看 ADR 頁</button></p>

    <div v-if="errors.length" class="alert alert-danger" role="alert">
      <div class="alert-body">
        <p class="alert-title">計算出錯</p>
        <p v-for="[m, e] in errors" :key="m" class="alert-description"><b>{{ m }}</b>：{{ e }}</p>
      </div>
    </div>

    <!-- 一眼要看的四個數字 -->
    <section class="kpis" aria-label="關鍵讀數">
      <div class="card card-flat kpi">
        <div class="stat">
          <p class="stat-label">判斷價平<small>{{ legName(leg) }}</small></p>
          <p class="stat-value"><span class="atm-chip">{{ fmt(atm.judge) }}</span></p>
          <p class="stat-description">目標價 {{ fmt(atm.price) }}・{{ atm.mode ?? '--' }}</p>
        </div>
      </div>
      <div class="card card-flat kpi">
        <div class="stat">
          <p class="stat-label">C-P 波動</p>
          <p class="stat-value" :class="signed(judge?.cp_vol).cls">{{ signed(judge?.cp_vol).text }}</p>
          <p class="stat-description">Call {{ fmt(judge?.call_vol) }} / Put {{ fmt(judge?.put_vol) }}</p>
        </div>
      </div>
      <div class="card card-flat kpi">
        <div class="stat">
          <p class="stat-label">進退差</p>
          <p class="stat-value" :class="signed(judge?.adv_diff).cls">{{ signed(judge?.adv_diff).text }}</p>
          <p class="stat-description">Call {{ signed(judge?.call_adv).text }} / Put {{ signed(judge?.put_adv).text }}</p>
        </div>
      </div>
      <div class="card card-flat kpi">
        <div class="stat">
          <p class="stat-label">中位數平衡價<small>力道相等的位置</small></p>
          <p class="stat-value"><span class="bal-text">{{ fmt(bal?.price) }}</span></p>
          <p class="stat-description" v-if="bal">→ 最近履約價 {{ fmt(bal.strike) }}（離價平 <span :class="signed(bal.price - judge.atm_strike).cls">{{ signed(bal.price - judge.atm_strike).text }}</span>）</p>
          <p class="stat-description" v-else>C、P 都有報價的檔位為 0，暫時算不出來</p>
        </div>
      </div>
    </section>

    <div class="stage">
      <section class="hero sheet" aria-labelledby="h-ladder">
        <h2 id="h-ladder" class="sr-only">{{ legName(leg) }} 判斷價平上下 5 檔波動</h2>
        <Ladder :block="judge" :title="legName(leg)" />
      </section>

      <aside class="readout" aria-label="價平與明細">
        <section class="card card-flat side-card" aria-labelledby="h-atm">
          <h2 id="h-atm" class="card-title">價平設定</h2>
          <p class="more-note">{{ legName(leg) }}・{{ atm.mode ?? '--' }}・現貨：期貨 {{ atm.weight ?? '--' }}</p>
          <CustomAtm :current="atm.custom" />
        </section>

        <section class="card card-flat side-card side-more" aria-label="其他資料">
          <div class="segmented segmented-sm" role="radiogroup" aria-label="選擇要看的資料">
            <label v-for="(t, k) in PANELS" :key="k" class="segmented-item">
              <input v-model="panel" class="segmented-input" type="radio" name="panel" :value="k" />{{ t }}
            </label>
          </div>

          <div class="side-scroll">
            <template v-if="panel === 'contracts'">
            <div class="dual-chart" role="img" aria-label="雙契約 C-P 波動、Skew、價平 C-P、PCR 對比圖">
              <p class="dual-legend"><span><i class="wed"></i>{{ legRows[0].name }} 到期 {{ legRows[0].expiry }}・價平 {{ fmt(legRows[0].judge) }}・平衡 {{ fmt(legRows[0].bal) }}</span>
                <span><i class="fri"></i>{{ legRows[1].name }} 到期 {{ legRows[1].expiry }}・價平 {{ fmt(legRows[1].judge) }}・平衡 {{ fmt(legRows[1].bal) }}</span></p>
              <div class="dual-row" v-for="m in dualMetrics" :key="m.name">
                <span class="dual-name">{{ m.name }}</span>
                <div class="dual-bars">
                  <div class="dual-bar" v-for="b in m.bars" :key="b.leg">
                    <i :class="b.leg" :style="b.style"></i>
                    <b :style="b.labelStyle">{{ m.name === 'PCR 量' ? (b.v == null ? '--' : fmt(b.v + 1, 3)) : signed(b.v).text }}</b>
                  </div>
                </div>
              </div>
            </div>
            <dl class="data-list">
              <div class="data-list-item"><dt class="data-list-term">C、P 差距最小</dt><dd class="data-list-value">{{ bal ? `${fmt(bal.closest_strike)}（差 ${signed(bal.closest_diff).text}）` : '--' }}</dd></div>
              <div class="data-list-item"><dt class="data-list-term">價平 Call / Put</dt><dd class="data-list-value">{{ fmt(judge?.atm_call_vol) }} / {{ fmt(judge?.atm_put_vol) }}</dd></div>
              <div class="data-list-item"><dt class="data-list-term">PC ratio 未平倉（上下5檔）</dt><dd class="data-list-value">{{ pcr.enabled ? fmt(pcr.oi?.ratio, 3) : '未啟用' }}</dd></div>
            </dl>
            <details>
              <summary>更多明細</summary>
              <dl class="data-list">
              <div class="data-list-item"><dt class="data-list-term">平衡價計入檔數</dt><dd class="data-list-value">{{ bal?.n ?? '--' }}</dd></div>
              <div class="data-list-item"><dt class="data-list-term">開盤 Call / Put</dt><dd class="data-list-value">{{ fmt(judge?.open_call_vol) }} / {{ fmt(judge?.open_put_vol) }}</dd></div>
              <div class="data-list-item"><dt class="data-list-term">有效檔數</dt><dd class="data-list-value">{{ judge ? `${judge.valid_call} / ${judge.valid_put}` : '--' }}</dd></div>
              <div class="data-list-item"><dt class="data-list-term">Skew（下2檔Put−價平Put）</dt><dd class="data-list-value" :class="signed(judge?.skew).cls">{{ signed(judge?.skew).text }}</dd></div>
              <div class="data-list-item"><dt class="data-list-term">Skew_norm（÷價平跨式）</dt><dd class="data-list-value" :class="signed(judge?.skew_norm, 3).cls">{{ signed(judge?.skew_norm, 3).text }}</dd></div>
              <div class="data-list-item"><dt class="data-list-term">C−P spread（價平Call−Put）</dt><dd class="data-list-value" :class="signed(judge?.spread_atm).cls">{{ signed(judge?.spread_atm).text }}</dd></div>
              <div class="data-list-item"><dt class="data-list-term">PC ratio 成交量（上下5檔）</dt><dd class="data-list-value">{{ pcr.enabled ? fmt(pcr.volume?.ratio, 3) : '未啟用' }}</dd></div>
              </dl>
              <p class="more-note">PCR 無身分拆分、只涵蓋價平上下 5 檔，只當情緒對照、不當方向訊號{{ pcr.enabled ? '' : '；啟用前先驗證 XQ 量/OI 欄位（見 config.toml）' }}。</p>
              <p class="more-note">長條以中央零軸分歧，負值往左；PCR 以 1 為零軸（大於 1 往右）。</p>
            </details>
            </template>

            <template v-else>
            <WeightedPie :w="w" height="11rem" />
            <p class="more-note">買賣差 <span :class="signed(w.diff, 0).cls">{{ signed(w.diff, 0).text }}</span>・完整數字見「期貨 / 權值股」頁</p>
            </template>
          </div>
        </section>
      </aside>
    </div>
  </div>
</template>
