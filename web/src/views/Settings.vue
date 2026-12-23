<script setup>
import { computed, ref } from 'vue'

const DAYS = ['週一', '週二', '週三', '週四', '週五']
const LEGS = { wed: '週三', fri: '週五' }
const WEIGHT_RE = '(現貨|現|期貨|期|[0-9]+(\\.[0-9]+)?\\s*[:：]\\s*[0-9]+(\\.[0-9]+)?)'
const cfg = ref(null)
const saved = ref('')  // 上次載入/儲存的內容，用來判斷有沒有未儲存的變更
const msg = ref({ ok: true, text: '' })
const weightLeg = ref('wed')

const dirty = computed(() => cfg.value && JSON.stringify(cfg.value) !== saved.value)

function take(body) {
  cfg.value = body
  saved.value = JSON.stringify(body)
  weightLeg.value = body.options.contract === '週五' ? 'fri' : 'wed'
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
    <div class="form settings-col">
    <div class="form-section">
      <div class="form-heading">
        <h2 class="form-title">契約</h2>
        <p class="form-description">要看哪一個選擇權契約，以及期貨、選擇權的月份與週代號。</p>
      </div>
      <div class="form-fields">
        <fieldset class="fieldset">
          <legend class="fieldset-legend">自動換約</legend>
          <div class="segmented" role="radiogroup" aria-label="自動換約">
            <label class="segmented-item"><input v-model="cfg.options.auto" class="segmented-input" type="radio" name="auto" :value="true" />開（雙契約自動推導）</label>
            <label class="segmented-item"><input v-model="cfg.options.auto" class="segmented-input" type="radio" name="auto" :value="false" />關（手動月份/代碼）</label>
          </div>
          <p class="field-hint">開：週三、週五同時收集，結算日 13:45 後各自滾下一個；假日順延未處理。關：用下面手動值。</p>
        </fieldset>
        <fieldset class="fieldset">
          <legend class="fieldset-legend">主要契約（手動覆寫用）</legend>
          <div class="segmented" role="radiogroup" aria-label="選擇權契約">
            <label v-for="(t, k) in LEGS" :key="k" class="segmented-item">
              <input v-model="cfg.options.contract" class="segmented-input" type="radio" name="contract" :value="t" />{{ t }}到期
            </label>
          </div>
        </fieldset>

        <div class="form-row">
          <label class="field">期貨近月<input class="input" v-model="cfg.futures.near" required pattern="0[1-9]|1[0-2]" maxlength="2" inputmode="numeric" />
            <span class="field-error">兩位數月份，例：01、12</span></label>
          <label class="field">期貨遠月<input class="input" v-model="cfg.futures.far" required pattern="0[1-9]|1[0-2]" maxlength="2" inputmode="numeric" />
            <span class="field-error">兩位數月份，例：01、12</span></label>
        </div>
        <div class="form-row">
          <label class="field">週三月份<input class="input" v-model="cfg.options.wed.month" required pattern="0[1-9]|1[0-2]" maxlength="2" inputmode="numeric" />
            <span class="field-error">兩位數月份</span></label>
          <label class="field">週三代號<input class="input" v-model="cfg.options.wed.code" required pattern="[1245O]" maxlength="1" />
            <span class="field-hint">第 1、2、4、5 週填 1、2、4、5，第 3 週月選填 O</span><span class="field-error">只能填 1、2、4、5 或 O</span></label>
        </div>
        <div class="form-row">
          <label class="field">週五月份<input class="input" v-model="cfg.options.fri.month" required pattern="0[1-9]|1[0-2]" maxlength="2" inputmode="numeric" />
            <span class="field-error">兩位數月份</span></label>
          <label class="field">週五代號<input class="input" v-model="cfg.options.fri.code" required pattern="[UVXYZ]" maxlength="1" />
            <span class="field-hint">第 1–5 週依序 U、V、X、Y、Z</span><span class="field-error">只能填 U、V、X、Y、Z</span></label>
        </div>
      </div>
    </div>

    </div>
    <div class="form settings-col">
    <div class="form-section">
      <div class="form-heading">
        <h2 class="form-title">價平與檔數</h2>
        <p class="form-description">T 字報價每組顯示幾檔、履約價間距，以及要不要另外盯一個自定價平。</p>
      </div>
      <div class="form-fields">
        <div class="form-row">
          <label class="field">每組檔數<input class="input" v-model.number="cfg.options.levels" type="number" min="3" max="41" step="2" required />
            <span class="field-hint">奇數，價平在正中間；11 = 上下各 5 檔</span><span class="field-error">3–41 的奇數</span></label>
          <label class="field">履約價間距<input class="input" v-model.number="cfg.options.step" type="number" min="1" max="1000" required />
            <span class="field-error">1–1000</span></label>
        </div>
        <label class="field">自定價平<input class="input" v-model.number="cfg.options.custom_atm" type="number" min="0" :step="cfg.options.step" required />
          <span class="field-hint">0 = 跟判斷價平相同；總覽頁也可以直接改</span><span class="field-error">要是間距 {{ cfg.options.step }} 的倍數</span></label>
      </div>
    </div>

    </div>
    <div class="form settings-col">
    <div class="form-section">
      <div class="form-heading">
        <h2 class="form-title">價平權重</h2>
        <p class="form-description">非現貨時段用「現貨:期貨」加權算價平，例：60:40；整段只看一邊就填「現貨」或「期貨」。</p>
      </div>
      <div class="form-fields">
        <div class="segmented segmented-sm" role="radiogroup" aria-label="要編輯哪個契約的權重">
          <label v-for="(t, k) in LEGS" :key="k" class="segmented-item">
            <input v-model="weightLeg" class="segmented-input" type="radio" name="weight-leg" :value="k" />{{ t }}契約
          </label>
        </div>
        <div class="scroll">
          <table class="table table-compact weights">
            <thead><tr class="table-row"><th class="table-heading" scope="col"><span class="sr-only">時段</span></th><th class="table-heading" v-for="d in DAYS" :key="d" scope="col">{{ d }}</th></tr></thead>
            <tbody>
              <tr class="table-row" v-for="half in ['am', 'pm']" :key="half">
                <th class="table-cell table-primary" scope="row">{{ half === 'am' ? '上午' : '下午' }}</th>
                <td class="table-cell" v-for="(d, i) in DAYS" :key="d">
                  <input class="input input-sm" v-model="cfg.weights[weightLeg][half][i]" required :pattern="WEIGHT_RE" title="例：60:40、現貨、期貨"
                         :aria-label="`${LEGS[weightLeg]}契約 ${d}${half === 'am' ? '上午' : '下午'}權重`" />
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </div>

    </div>
    </div>
    <div class="form settings-foot">
    <div class="form-actions save-bar">
      <span v-if="dirty" class="badge badge-warning">有未儲存的變更</span>
      <button type="button" class="btn" :disabled="!dirty" @click="load">還原</button>
      <button type="submit" class="btn btn-primary" :disabled="!dirty">儲存</button>
    </div>
    </div>
    <div v-if="msg.text" :class="['alert', msg.ok ? 'alert-success' : 'alert-danger']" role="status"><p class="alert-description" style="white-space: pre-line">{{ msg.text }}</p></div>
  </form>
  <p v-else>讀取設定中…</p>
  <section class="danger-zone" aria-labelledby="h-stop">
    <h2 id="h-stop">停止程式</h2>
    <p>先斷開 DDE 再關閉服務，XQ 不會留下訂閱。終端機的 Ctrl+C 沒反應時用這裡。</p>
    <button type="button" class="btn btn-danger" @click="stopServer">停止收資料</button>
    <div v-if="stopMsg" class="alert alert-warning" role="status"><p class="alert-description">{{ stopMsg }}</p></div>
  </section>
  </div>

</template>
