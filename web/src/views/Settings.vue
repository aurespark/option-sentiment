<script setup>
import { computed, ref } from 'vue'

const DAYS = ['週一', '週二', '週三', '週四', '週五']
const LEGS = { wed: '週三', fri: '週五' }
const WEIGHT_RE = '(現貨|現|期貨|期|[0-9]+(\\.[0-9]+)?\\s*[:：]\\s*[0-9]+(\\.[0-9]+)?)'
const cfg = ref(null)
const saved = ref('')  // 上次載入/儲存的內容，用來判斷有沒有未儲存的變更
const msg = ref({ ok: true, text: '' })

const dirty = computed(() => cfg.value && JSON.stringify(cfg.value) !== saved.value)

function take(body) {
  cfg.value = body
  saved.value = JSON.stringify(body)
}

async function load() {
  take(await (await fetch('/api/config')).json())
  msg.value = { ok: true, text: '' }
}
load()

async function save() {
  const r = await fetch('/api/config', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(cfg.value) })
  const body = await r.json()
  if (r.ok) {
    take(body)
    msg.value = { ok: true, text: '已儲存，下一秒套用。' }
  } else {
    // FastAPI 422：detail = [{ loc, msg }]
    const detail = Array.isArray(body.detail) ? body.detail.map((d) => `${d.loc.slice(1).join('.')}：${d.msg}`) : [String(body.detail)]
    msg.value = { ok: false, text: detail.join('\n') }
  }
}

// 停止程式：Claude 終端機分頁的 Ctrl+C 送不到，從這裡停才會正常斷開 DDE（避免 XQ 殘留訂閱）
const stopMsg = ref('')
async function stopServer() {
  if (!confirm('確定要停止收資料和網頁服務？停止後要重新執行 start.bat 才會恢復。')) return
  const r = await fetch('/api/shutdown', { method: 'PUT' })
  stopMsg.value = r.ok ? (await r.json()).message : `停止失敗（${r.status}）`
}
</script>

<template>
  <div class="fit fit-settings">
  <form v-if="cfg" class="settings" @submit.prevent="save">
    <div class="settings-grid">
      <section class="pane-card set-contract" aria-labelledby="h-set-contract">
        <h2 id="h-set-contract">契約</h2>
        <fieldset class="fieldset">
          <legend class="fieldset-legend">期貨月份</legend>
          <div class="set-row">
            <label class="field">近月<input class="input" v-model="cfg.futures.near" required pattern="0[1-9]|1[0-2]" maxlength="2" inputmode="numeric" />
              <span class="field-error">兩位數月份，例：01、12</span></label>
            <label class="field">遠月<input class="input" v-model="cfg.futures.far" required pattern="0[1-9]|1[0-2]" maxlength="2" inputmode="numeric" />
              <span class="field-error">兩位數月份，例：01、12</span></label>
          </div>
        </fieldset>
        <fieldset class="fieldset">
          <legend class="fieldset-legend">選擇權自動換約</legend>
          <div class="segmented" role="radiogroup" aria-label="自動換約">
            <label class="segmented-item"><input v-model="cfg.options.auto" class="segmented-input" type="radio" name="auto" :value="true" />自動</label>
            <label class="segmented-item"><input v-model="cfg.options.auto" class="segmented-input" type="radio" name="auto" :value="false" />手動</label>
          </div>
          <p class="field-hint">自動：週三、週五同時收集，結算日 13:45 後各自換到下一個契約，遇休市順延。手動：用下面的月份與代號。</p>
        </fieldset>
        <fieldset class="fieldset set-manual" :disabled="cfg.options.auto">
          <legend class="fieldset-legend">手動契約<small v-if="cfg.options.auto">切到「手動」才會使用</small></legend>
          <div class="segmented" role="radiogroup" aria-label="主要契約">
            <label v-for="(t, k) in LEGS" :key="k" class="segmented-item">
              <input v-model="cfg.options.contract" class="segmented-input" type="radio" name="contract" :value="t" />{{ t }}為主
            </label>
          </div>
          <div class="set-row">
            <label class="field">週三月份<input class="input" v-model="cfg.options.wed.month" required pattern="0[1-9]|1[0-2]" maxlength="2" inputmode="numeric" />
              <span class="field-error">兩位數月份</span></label>
            <label class="field">週三代號<input class="input" v-model="cfg.options.wed.code" required pattern="[1245O]" maxlength="1" />
              <span class="field-hint">第幾週填幾，第 3 週填 O</span><span class="field-error">只能填 1、2、4、5 或 O</span></label>
            <label class="field">週五月份<input class="input" v-model="cfg.options.fri.month" required pattern="0[1-9]|1[0-2]" maxlength="2" inputmode="numeric" />
              <span class="field-error">兩位數月份</span></label>
            <label class="field">週五代號<input class="input" v-model="cfg.options.fri.code" required pattern="[UVXYZ]" maxlength="1" />
              <span class="field-hint">第 1–5 週：U、V、X、Y、Z</span><span class="field-error">只能填 U、V、X、Y、Z</span></label>
          </div>
        </fieldset>
      </section>

      <section class="pane-card" aria-labelledby="h-set-levels">
        <h2 id="h-set-levels">價平與檔數</h2>
        <div class="set-row set-row-3">
          <label class="field">每組檔數<input class="input" v-model.number="cfg.options.levels" type="number" min="3" max="41" step="2" required />
            <span class="field-hint">奇數；11 = 上下各 5 檔</span><span class="field-error">3–41 的奇數</span></label>
          <label class="field">履約價間距<input class="input" v-model.number="cfg.options.step" type="number" min="1" max="1000" required />
            <span class="field-hint">點</span><span class="field-error">1–1000</span></label>
          <label class="field">自定價平<input class="input" v-model.number="cfg.options.custom_atm" type="number" min="0" :step="cfg.options.step" required />
            <span class="field-hint">0 = 跟判斷價平相同</span><span class="field-error">要是間距 {{ cfg.options.step }} 的倍數</span></label>
        </div>
      </section>

      <section class="pane-card" aria-labelledby="h-set-weights">
        <h2 id="h-set-weights">價平權重<small>現貨:期貨，例 60:40；只看一邊就填「現貨」或「期貨」</small></h2>
        <div class="scroll">
          <table class="table table-compact weights">
            <thead><tr class="table-row"><th class="table-heading" scope="col">契約</th><th class="table-heading" v-for="d in DAYS" :key="d" scope="col">{{ d }}</th></tr></thead>
            <tbody v-for="(t, leg) in LEGS" :key="leg">
              <tr class="table-row" v-for="half in ['am', 'pm']" :key="half">
                <th class="table-cell table-primary" scope="row">{{ t }} {{ half === 'am' ? '上午' : '下午' }}</th>
                <td class="table-cell" v-for="(d, i) in DAYS" :key="d">
                  <input class="input input-sm" v-model="cfg.weights[leg][half][i]" required :pattern="WEIGHT_RE" title="例：60:40、現貨、期貨"
                         :aria-label="`${t}契約 ${d}${half === 'am' ? '上午' : '下午'}權重`" />
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>
    </div>
    <div class="save-bar">
      <span v-if="dirty" class="badge badge-warning">有未儲存的變更</span>
      <button type="button" class="btn" :disabled="!dirty" @click="load">還原</button>
      <button type="submit" class="btn btn-primary" :disabled="!dirty">儲存</button>
    </div>
    <div v-if="msg.text" :class="['alert', msg.ok ? 'alert-success' : 'alert-danger']" role="status"><p class="alert-description" style="white-space: pre-line">{{ msg.text }}</p></div>
  </form>
  <p v-else>讀取設定中…</p>
  <section class="danger-zone pane-card" aria-labelledby="h-stop">
    <h2 id="h-stop">停止程式</h2>
    <p>先斷開 DDE 再關閉服務，XQ 不會留下訂閱。終端機的 Ctrl+C 沒反應時用這裡。</p>
    <button type="button" class="btn btn-danger" @click="stopServer">停止收資料</button>
    <div v-if="stopMsg" class="alert alert-warning" role="status"><p class="alert-description">{{ stopMsg }}</p></div>
  </section>
  </div>

</template>
