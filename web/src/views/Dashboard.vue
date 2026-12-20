<script setup>
import { computed, onMounted, onUnmounted, ref } from 'vue'
import CustomAtm from '../CustomAtm.vue'
import { diff, fmt, session, signed } from '../format.js'
import Ladder from '../Ladder.vue'

const props = defineProps({ snap: Object })
const q = computed(() => props.snap?.quotes ?? {})
const atm = computed(() => props.snap?.atm ?? {})
const w = computed(() => props.snap?.weighted ?? {})
const rows = computed(() => (props.snap?.buysell ?? []).filter((r) => r.session === session(props.snap?.time)))
const vol = computed(() => props.snap?.volatility ?? [])
const judge = computed(() => vol.value[0])
const pcr = computed(() => props.snap?.pcr ?? {})
const errors = computed(() => Object.entries(props.snap?.errors ?? {}))
const model = ref(null)
let modelTimer
async function loadModel() { try { model.value = await (await fetch('/api/model')).json() } catch { /* 下次再試 */ } }
onMounted(() => { loadModel(); modelTimer = setInterval(loadModel, 30000) })
onUnmounted(() => clearInterval(modelTimer))
const dirText = { up: '漲', down: '跌', flat: '盤' }
const ticker = computed(() => [
  ['加權指數', fmt(q.value.spot)], ['台指期', fmt(q.value.futures)], ['期現價差', signed(diff(q.value.futures, q.value.spot))],
  ['台積電', fmt(q.value.tsmc)], ['台積電期', fmt(q.value.tsmc_futures)], ['台積電價差', signed(diff(q.value.tsmc_futures, q.value.tsmc))],
  ['櫃買指數', fmt(q.value.otc)],
])
</script>

<template>
  <section class="ticker" aria-label="報價">
    <div v-for="[k, v] in ticker" :key="k" class="stat">
      <p class="stat-label">{{ k }}</p>
      <p class="stat-value" :class="v.cls">{{ v.text ?? v }}</p>
    </div>
  </section>

  <div v-if="errors.length" class="alert alert-danger" role="alert">
    <div class="alert-body">
      <p class="alert-title">計算出錯</p>
      <p v-for="[m, e] in errors" :key="m" class="alert-description"><b>{{ m }}</b>：{{ e }}</p>
    </div>
  </div>

  <section class="sheet" aria-label="市場狀態與預測" style="margin-bottom:1rem;padding:1rem">
    <h2>市場狀態（HMM）＋方向預測（LCS）</h2>
    <template v-if="model?.status === 'ok'">
      <p><b>{{ model.regime }}</b>　下跌 {{ model.probabilities[0] }}／盤整 {{ model.probabilities[1] }}／上漲 {{ model.probabilities[2] }}</p>
      <p>LCS：<span v-for="h in [1,3,5,10]" :key="h">{{ h }}分 {{ dirText[model.lcs[h].direction] }}（信心 {{ model.lcs[h].confidence }}）　</span></p>
      <p class="empty">模型 {{ model.model_version }}，訓練至 {{ model.trained_until }}，{{ model.oos_accuracy != null ? `OOS 命中率 ${model.oos_accuracy}；` : '命中率待無前視驗證；' }}Emo 為單契約 spread 代替版，影子模式僅供決策參考。</p>
    </template>
    <p v-else class="empty">{{ model?.note ?? '模型載入中…' }}</p>
  </section>

  <div class="stage">
    <aside class="readout sheet" aria-label="價平與情緒讀數">
      <section aria-labelledby="h-atm">
        <h2 id="h-atm">價平</h2>
        <p class="atm-strike"><span class="atm-chip">{{ fmt(atm.judge) }}</span></p>
        <dl class="kv">
          <div><dt>目標價</dt><dd>{{ fmt(atm.price) }}</dd></div>
          <div><dt>判斷方式</dt><dd>{{ atm.mode ?? '--' }}</dd></div>
          <div><dt>現貨：期貨</dt><dd>{{ atm.weight ?? '--' }}</dd></div>
        </dl>
        <CustomAtm :current="atm.custom" />
      </section>

      <section aria-labelledby="h-bal">
        <h2 id="h-bal">力道相等<small>可能的下一個到達位置</small></h2>
        <dl v-if="judge?.balance" class="kv">
          <div class="bal-mid"><dt>中位數平衡價</dt><dd>{{ fmt(judge.balance.price) }}
            <span :class="signed(judge.balance.price - judge.atm_strike).cls">（{{ signed(judge.balance.price - judge.atm_strike).text }}）</span></dd></div>
          <div class="bal-mid"><dt>→ 最近履約價</dt><dd>{{ fmt(judge.balance.strike) }}</dd></div>
          <div class="bal-min"><dt>C、P 差距最小</dt><dd>{{ fmt(judge.balance.closest_strike) }}（差 {{ signed(judge.balance.closest_diff).text }}）</dd></div>
          <div><dt>計入檔數</dt><dd>{{ judge.balance.n }}</dd></div>
        </dl>
        <p v-else class="empty">C、P 都有報價的檔位為 0，暫時算不出來。</p>
      </section>

      <section aria-labelledby="h-mood">
        <h2 id="h-mood">情緒讀數<small>判斷價平區塊</small></h2>
        <dl class="kv big">
          <div><dt>C-P 波動</dt><dd :class="signed(judge?.cp_vol).cls">{{ signed(judge?.cp_vol).text }}</dd></div>
          <div><dt>進退差</dt><dd :class="signed(judge?.adv_diff).cls">{{ signed(judge?.adv_diff).text }}</dd></div>
          <div><dt>Skew（下2檔Put−價平Put）</dt><dd :class="signed(judge?.skew).cls">{{ signed(judge?.skew).text }}</dd></div>
          <div><dt>Skew_norm（Skew÷價平跨式）</dt><dd :class="signed(judge?.skew_norm, 3).cls">{{ signed(judge?.skew_norm, 3).text }}</dd></div>
          <div><dt>C−P spread（價平Call−Put）</dt><dd :class="signed(judge?.spread_atm).cls">{{ signed(judge?.spread_atm).text }}</dd></div>
        </dl>
        <dl class="kv">
          <div><dt>PC ratio 成交量（上下5檔）</dt><dd>{{ pcr.enabled ? fmt(pcr.volume?.ratio, 3) : '未啟用' }}</dd></div>
          <div><dt>PC ratio 未平倉（上下5檔）</dt><dd>{{ pcr.enabled ? fmt(pcr.oi?.ratio, 3) : '未啟用' }}</dd></div>
        </dl>
        <p class="empty">PCR 無身分拆分、只涵蓋價平上下 5 檔，只當情緒對照、不當方向訊號{{ pcr.enabled ? '' : '；啟用前先驗證 XQ 量/OI 欄位（見 config.toml）' }}。</p>
        <dl class="kv">
          <div><dt>開盤 Call / Put</dt><dd>{{ fmt(judge?.open_call_vol) }} / {{ fmt(judge?.open_put_vol) }}</dd></div>
          <div><dt>價平 Call / Put</dt><dd>{{ fmt(judge?.atm_call_vol) }} / {{ fmt(judge?.atm_put_vol) }}</dd></div>
          <div><dt>有效檔數</dt><dd>{{ judge ? `${judge.valid_call} / ${judge.valid_put}` : '--' }}</dd></div>
        </dl>
      </section>
    </aside>

    <section class="hero sheet" aria-labelledby="h-ladder">
      <h2 id="h-ladder" class="sr-only">判斷價平上下 5 檔波動</h2>
      <Ladder :block="judge" />
    </section>
  </div>

  <section aria-labelledby="h-vol">
    <h2 id="h-vol">兩組區塊</h2>
    <div class="scroll">
      <table class="table table-compact">
        <thead><tr class="table-row"><th class="table-heading" scope="col">區塊</th><th class="table-heading table-numeric" scope="col">價平</th><th class="table-heading table-numeric" scope="col">Call 波動</th><th class="table-heading table-numeric" scope="col">Put 波動</th>
          <th class="table-heading table-numeric" scope="col">C-P 波動</th><th class="table-heading table-numeric" scope="col">價平 Call</th><th class="table-heading table-numeric" scope="col">價平 Put</th><th class="table-heading table-numeric" scope="col">開盤 Call</th>
          <th class="table-heading table-numeric" scope="col">開盤 Put</th><th class="table-heading table-numeric" scope="col">Call 進退</th><th class="table-heading table-numeric" scope="col">Put 進退</th><th class="table-heading table-numeric" scope="col">進退差</th>
          <th class="table-heading table-numeric" scope="col">有效檔數</th></tr></thead>
        <tbody>
          <tr class="table-row" v-for="v in vol" :key="v.block">
            <th class="table-cell table-primary" scope="row">{{ v.block }}</th><td class="table-cell table-numeric">{{ fmt(v.atm_strike) }}</td><td class="table-cell table-numeric">{{ fmt(v.call_vol) }}</td><td class="table-cell table-numeric">{{ fmt(v.put_vol) }}</td>
            <td class="table-cell table-numeric" :class="signed(v.cp_vol).cls">{{ signed(v.cp_vol).text }}</td><td class="table-cell table-numeric">{{ fmt(v.atm_call_vol) }}</td><td class="table-cell table-numeric">{{ fmt(v.atm_put_vol) }}</td>
            <td class="table-cell table-numeric">{{ fmt(v.open_call_vol) }}</td><td class="table-cell table-numeric">{{ fmt(v.open_put_vol) }}</td>
            <td class="table-cell table-numeric" :class="signed(v.call_adv).cls">{{ signed(v.call_adv).text }}</td>
            <td class="table-cell table-numeric" :class="signed(v.put_adv).cls">{{ signed(v.put_adv).text }}</td>
            <td class="table-cell table-numeric" :class="signed(v.adv_diff).cls">{{ signed(v.adv_diff).text }}</td>
            <td class="table-cell table-numeric">{{ v.valid_call }} / {{ v.valid_put }}</td>
          </tr>
          <tr class="table-row" v-if="!vol.length"><td colspan="13" class="table-cell empty">不在記錄時段，或還沒收到報價。</td></tr>
        </tbody>
      </table>
    </div>
  </section>

  <div class="lower">
    <section aria-labelledby="h-bs">
      <h2 id="h-bs">期貨委買賣<small>{{ session(snap?.time) === 'night' ? '夜盤' : '日盤' }}</small></h2>
      <div class="scroll">
        <table class="table table-compact">
          <thead><tr class="table-row"><th class="table-heading" scope="col">商品</th><th class="table-heading table-numeric" scope="col">成交</th><th class="table-heading table-numeric" scope="col">成交量</th>
            <th class="table-heading table-numeric" scope="col">委買口差</th><th class="table-heading table-numeric" scope="col">委買筆差</th></tr></thead>
          <tbody>
            <tr class="table-row" v-for="r in rows" :key="r.symbol">
              <th class="table-cell table-primary" scope="row">{{ r.symbol }}</th><td class="table-cell table-numeric">{{ fmt(r.price) }}</td><td class="table-cell table-numeric">{{ fmt(r.volume, 0) }}</td>
              <td class="table-cell table-numeric" :class="signed(r.diff_contract, 0).cls">{{ signed(r.diff_contract, 0).text }}</td>
              <td class="table-cell table-numeric" :class="signed(r.diff_size, 0).cls">{{ signed(r.diff_size, 0).text }}</td>
            </tr>
            <tr class="table-row" v-if="!rows.length"><td colspan="5" class="table-cell empty">還沒收到期貨報價。</td></tr>
          </tbody>
        </table>
      </div>
      <p class="empty">精簡訂閱：只有台指期近月（FITXN 近月）訂閱成交量與委買賣深度，其餘期貨只訂成交價，-- 為未訂閱。</p>
    </section>

    <section aria-labelledby="h-w">
      <h2 id="h-w">權值股<small>09:00–13:30 記錄</small></h2>
      <dl class="kv">
        <div><dt>總量</dt><dd>{{ fmt(w.total_vol, 0) }}</dd></div>
        <div><dt>瞬間量</dt><dd>{{ fmt(w.instant_vol, 0) }}</dd></div>
        <div><dt>金額</dt><dd>{{ fmt(w.amount, 0) }}</dd></div>
        <div><dt>買進</dt><dd>{{ fmt(w.buy, 0) }}</dd></div>
        <div><dt>賣出</dt><dd>{{ fmt(w.sell, 0) }}</dd></div>
        <div><dt>買賣差</dt><dd :class="signed(w.diff, 0).cls">{{ signed(w.diff, 0).text }}</dd></div>
      </dl>
    </section>
  </div>
</template>
