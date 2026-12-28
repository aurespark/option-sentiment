<script setup>
import { computed, ref } from 'vue'
import Chart from '../Chart.vue'
import CustomAtm from '../CustomAtm.vue'
import { diff, fmt, session, signed } from '../format.js'
import Ladder from '../Ladder.vue'

const props = defineProps({ snap: Object })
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
const pct = (v) => (v == null ? '--' : `${v >= 0 ? '+' : ''}${(v * 100).toFixed(2)}%`)
// ADR 重點只看兩個：折溢價% 與換算台股約影響點數（正溢價紅、折價綠）；其餘降為小字輔助
const adrDir = computed(() => {
  const p = adr.value.adr_premium
  if (p == null) return { cls: '', word: '尚無資料' }
  return p >= 0 ? { cls: 'up', word: '▲ 溢價' } : { cls: 'down', word: '▼ 折價' }
})
const ticker = computed(() => [
  ['加權指數', fmt(q.value.spot)], ['台指期', fmt(q.value.futures)], ['期現價差', signed(diff(q.value.futures, q.value.spot))],
  ['台積電', fmt(q.value.tsmc)], ['台積電期', fmt(q.value.tsmc_futures)], ['台積電價差', signed(diff(q.value.tsmc_futures, q.value.tsmc))],
  ['櫃買指數', fmt(q.value.otc)],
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
// 權值股買賣力道圓餅圖：買進 vs 賣出占比；紅漲綠跌，色值同 style.css --call/--put
const hasWeighted = computed(() => (w.value.buy ?? 0) + (w.value.sell ?? 0) > 0)
const weightedPie = computed(() => ({
  tooltip: { trigger: 'item' },
  legend: { bottom: 0 },
  series: [{ type: 'pie', radius: ['45%', '70%'], center: ['50%', '45%'],
    label: { formatter: '{b} {d}%', color: '#1d2433' },
    data: [{ name: '買進', value: w.value.buy ?? 0, itemStyle: { color: '#c8102e' } },
           { name: '賣出', value: w.value.sell ?? 0, itemStyle: { color: '#0e7c4a' } }] }],
}))
// 右下卡片一次只開一組，整頁才放得進一個畫面
const PANELS = { contracts: '雙契約', detail: '明細', blocks: '兩組區塊', futures: '期貨', weighted: '權值股' }
const panel = ref('contracts')
// 兩組區塊轉成直的（列 = 指標、欄 = 區塊），塞得進側欄
const BLOCK_ROWS = [['價平', 'atm_strike'], ['Call 波動', 'call_vol'], ['Put 波動', 'put_vol'], ['C-P 波動', 'cp_vol', 1],
  ['價平 Call', 'atm_call_vol'], ['價平 Put', 'atm_put_vol'], ['開盤 Call', 'open_call_vol'], ['開盤 Put', 'open_put_vol'],
  ['Call 進退', 'call_adv', 1], ['Put 進退', 'put_adv', 1], ['進退差', 'adv_diff', 1]]
</script>

<template>
  <div class="fit fit-dash">
    <section class="ticker" aria-label="報價">
      <div v-for="[k, v] in ticker" :key="k" class="stat">
        <p class="stat-label">{{ k }}</p>
        <p class="stat-value" :class="v.cls">{{ v.text ?? v }}</p>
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

    <!-- ADR 重點條：折溢價% 與約影響點數放大，輔助數字小字 -->
    <section class="adr-focus" :class="adrDir.cls" aria-label="台積電 ADR 折溢價">
      <span class="adr-focus-title">台積電 ADR</span>
      <span class="adr-focus-main"><small>折溢價</small><b>{{ pct(adr.adr_premium) }}</b><em>{{ adrDir.word }}</em></span>
      <span class="adr-focus-main"><small>換算台股約影響台指</small><b>{{ signed(adr.adr_index_points, 0).text }} 點</b></span>
      <span class="adr-focus-aux">ADR {{ fmt(adr.adr_usd) }} USD・USD/TWD {{ fmt(adr.usd_twd, 3) }}・換算 {{ fmt(adr.adr_twd) }}・匯率1%影響 {{ signed(adr.fx_sensitivity_points, 0).text }} 點（含結構溢價）</span>
    </section>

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
          <h2 id="h-atm" class="card-title">價平設定<small>{{ legName(leg) }}・{{ atm.mode ?? '--' }}・現貨：期貨 {{ atm.weight ?? '--' }}</small></h2>
          <CustomAtm :current="atm.custom" />
        </section>

        <section class="card card-flat side-card side-more" aria-label="其他資料">
          <div class="segmented segmented-sm" role="radiogroup" aria-label="選擇要看的資料">
            <label v-for="(t, k) in PANELS" :key="k" class="segmented-item">
              <input v-model="panel" class="segmented-input" type="radio" name="panel" :value="k" />{{ t }}
            </label>
          </div>

          <div class="side-scroll">
            <table v-if="panel === 'contracts'" class="table table-compact">
              <thead><tr class="table-row"><th class="table-heading" scope="col">契約</th>
                <th class="table-heading table-numeric" scope="col">判斷價平</th>
                <th class="table-heading table-numeric" scope="col">C-P</th>
                <th class="table-heading table-numeric" scope="col">Skew</th>
                <th class="table-heading table-numeric" scope="col">平衡價</th>
                <th class="table-heading table-numeric" scope="col">PCR量</th></tr></thead>
              <tbody>
                <tr class="table-row" v-for="r in legRows" :key="r.leg">
                  <th class="table-cell table-primary" scope="row">{{ r.name }}<small> 到期 {{ r.expiry }}</small></th>
                  <td class="table-cell table-numeric">{{ fmt(r.judge) }}</td>
                  <td class="table-cell table-numeric" :class="signed(r.cp).cls">{{ signed(r.cp).text }}</td>
                  <td class="table-cell table-numeric" :class="signed(r.skew).cls">{{ signed(r.skew).text }}</td>
                  <td class="table-cell table-numeric">{{ fmt(r.bal) }}</td>
                  <td class="table-cell table-numeric">{{ r.pcr == null ? '--' : fmt(r.pcr, 3) }}</td>
                </tr>
              </tbody>
            </table>
            <dl v-else-if="panel === 'detail'" class="data-list">
              <div class="data-list-item"><dt class="data-list-term">C、P 差距最小</dt><dd class="data-list-value">{{ bal ? `${fmt(bal.closest_strike)}（差 ${signed(bal.closest_diff).text}）` : '--' }}</dd></div>
              <div class="data-list-item"><dt class="data-list-term">平衡價計入檔數</dt><dd class="data-list-value">{{ bal?.n ?? '--' }}</dd></div>
              <div class="data-list-item"><dt class="data-list-term">開盤 Call / Put</dt><dd class="data-list-value">{{ fmt(judge?.open_call_vol) }} / {{ fmt(judge?.open_put_vol) }}</dd></div>
              <div class="data-list-item"><dt class="data-list-term">價平 Call / Put</dt><dd class="data-list-value">{{ fmt(judge?.atm_call_vol) }} / {{ fmt(judge?.atm_put_vol) }}</dd></div>
              <div class="data-list-item"><dt class="data-list-term">有效檔數</dt><dd class="data-list-value">{{ judge ? `${judge.valid_call} / ${judge.valid_put}` : '--' }}</dd></div>
              <div class="data-list-item"><dt class="data-list-term">Skew（下2檔Put−價平Put）</dt><dd class="data-list-value" :class="signed(judge?.skew).cls">{{ signed(judge?.skew).text }}</dd></div>
              <div class="data-list-item"><dt class="data-list-term">Skew_norm（÷價平跨式）</dt><dd class="data-list-value" :class="signed(judge?.skew_norm, 3).cls">{{ signed(judge?.skew_norm, 3).text }}</dd></div>
              <div class="data-list-item"><dt class="data-list-term">C−P spread（價平Call−Put）</dt><dd class="data-list-value" :class="signed(judge?.spread_atm).cls">{{ signed(judge?.spread_atm).text }}</dd></div>
              <div class="data-list-item"><dt class="data-list-term">PC ratio 成交量（上下5檔）</dt><dd class="data-list-value">{{ pcr.enabled ? fmt(pcr.volume?.ratio, 3) : '未啟用' }}</dd></div>
              <div class="data-list-item"><dt class="data-list-term">PC ratio 未平倉（上下5檔）</dt><dd class="data-list-value">{{ pcr.enabled ? fmt(pcr.oi?.ratio, 3) : '未啟用' }}</dd></div>
            </dl>
            <p v-if="panel === 'detail'" class="more-note">PCR 無身分拆分、只涵蓋價平上下 5 檔，只當情緒對照、不當方向訊號{{ pcr.enabled ? '' : '；啟用前先驗證 XQ 量/OI 欄位（見 config.toml）' }}。</p>

            <table v-else-if="panel === 'blocks'" class="table table-compact">
              <thead><tr class="table-row"><th class="table-heading" scope="col"><span class="sr-only">指標</span></th>
                <th v-for="v in vol" :key="v.block" class="table-heading table-numeric" scope="col">{{ v.block }}</th></tr></thead>
              <tbody>
                <tr v-for="[name, key, sign] in BLOCK_ROWS" :key="key" class="table-row">
                  <th class="table-cell table-primary" scope="row">{{ name }}</th>
                  <td v-for="v in vol" :key="v.block" class="table-cell table-numeric" :class="sign ? signed(v[key]).cls : ''">{{ sign ? signed(v[key]).text : fmt(v[key]) }}</td>
                </tr>
                <tr class="table-row"><th class="table-cell table-primary" scope="row">有效檔數</th>
                  <td v-for="v in vol" :key="v.block" class="table-cell table-numeric">{{ v.valid_call }} / {{ v.valid_put }}</td></tr>
                <tr class="table-row" v-if="!vol.length"><td colspan="3" class="table-cell empty">不在記錄時段，或還沒收到報價。</td></tr>
              </tbody>
            </table>

            <table v-else-if="panel === 'futures'" class="table table-compact">
              <caption class="more-note">{{ session(snap?.time) === 'night' ? '夜盤' : '日盤' }}・口差/筆差 = 委買 − 委賣・-- 為該時段無報價</caption>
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

            <template v-else>
            <Chart v-if="hasWeighted" :option="weightedPie" label="權值股買進與賣出占比圓餅圖" style="height:16rem" />
            <p v-else class="empty">夜盤無權值股力道（09:00–13:30 才有）。</p>
            <dl class="data-list">
              <div v-for="[k, v, c] in [['總量', fmt(w.total_vol, 0)], ['瞬間量', fmt(w.instant_vol, 0)], ['金額', fmt(w.amount, 0)], ['買進', fmt(w.buy, 0)], ['賣出', fmt(w.sell, 0)], ['買賣差', signed(w.diff, 0).text, signed(w.diff, 0).cls]]" :key="k" class="data-list-item">
                <dt class="data-list-term">{{ k }}</dt><dd class="data-list-value"><span :class="c">{{ v }}</span></dd>
              </div>
            </dl>
            <p class="more-note">09:00–13:30 記錄</p>
            </template>
          </div>
        </section>
      </aside>
    </div>
  </div>
</template>
