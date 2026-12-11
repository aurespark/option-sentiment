<script setup>
import { ref } from 'vue'

const DAYS = ['週一', '週二', '週三', '週四', '週五']
const cfg = ref(null)
const msg = ref({ ok: true, text: '' })

async function load() {
  cfg.value = await (await fetch('/api/config')).json()
}
load()

async function save() {
  const r = await fetch('/api/config', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(cfg.value) })
  const body = await r.json()
  if (r.ok) {
    cfg.value = body
    msg.value = { ok: true, text: '已儲存，下一秒套用' }
  } else {
    // FastAPI 422：detail = [{ loc, msg }]
    const detail = Array.isArray(body.detail) ? body.detail.map((d) => `${d.loc.slice(1).join('.')}：${d.msg}`) : [String(body.detail)]
    msg.value = { ok: false, text: detail.join('\n') }
  }
}

// 停止程式：Claude 終端機分頁的 Ctrl+C 送不到，從這裡停才會正常斷開 DDE（避免 XQ 殘留訂閱）
const stopMsg = ref('')
async function stopServer() {
  if (!confirm('確定要停止收資料和網頁服務？停止後要重新執行 api.py 才會恢復。')) return
  const r = await fetch('/api/shutdown', { method: 'PUT' })
  stopMsg.value = r.ok ? (await r.json()).message : `停止失敗（${r.status}）`
}
</script>

<template>
  <form v-if="cfg" class="settings" @submit.prevent="save">
    <fieldset class="fieldset">
      <legend class="fieldset-legend">期貨月份</legend>
      <label>近月 <input class="input input-sm" v-model="cfg.futures.near" required pattern="0[1-9]|1[0-2]" maxlength="2" size="3" /></label>
      <label>遠月 <input class="input input-sm" v-model="cfg.futures.far" required pattern="0[1-9]|1[0-2]" maxlength="2" size="3" /></label>
    </fieldset>
    <fieldset class="fieldset">
      <legend class="fieldset-legend">選擇權</legend>
      <label>契約 <select class="input input-sm" v-model="cfg.options.contract"><option>週三</option><option>週五</option></select></label>
      <label>週三月份 <input class="input input-sm" v-model="cfg.options.wed.month" required pattern="0[1-9]|1[0-2]" maxlength="2" size="3" /></label>
      <label>週三代號 <input class="input input-sm" v-model="cfg.options.wed.code" required pattern="[0-9A-Z]" maxlength="1" size="2" /></label>
      <label>週五月份 <input class="input input-sm" v-model="cfg.options.fri.month" required pattern="0[1-9]|1[0-2]" maxlength="2" size="3" /></label>
      <label>週五代號 <input class="input input-sm" v-model="cfg.options.fri.code" required pattern="[0-9A-Z]" maxlength="1" size="2" /></label>
      <label>檔數 <input class="input input-sm" v-model.number="cfg.options.levels" type="number" min="3" max="41" step="2" required /></label>
      <label>履約價間距 <input class="input input-sm" v-model.number="cfg.options.step" type="number" min="1" max="1000" required /></label>
      <label>自定價平（0 = 同判斷價平）<input class="input input-sm" v-model.number="cfg.options.custom_atm" type="number" min="0" :step="cfg.options.step" required /></label>
    </fieldset>
    <fieldset class="fieldset" v-for="leg in ['wed', 'fri']" :key="leg">
      <legend class="fieldset-legend">{{ leg === 'wed' ? '週三' : '週五' }}契約權重（現貨:期貨，或「現貨」「期貨」）</legend>
      <table class="table table-compact">
        <thead><tr class="table-row"><th class="table-heading" scope="col"></th><th class="table-heading" v-for="d in DAYS" :key="d" scope="col">{{ d }}</th></tr></thead>
        <tbody>
          <tr class="table-row" v-for="half in ['am', 'pm']" :key="half">
            <th class="table-cell table-primary" scope="row">{{ half === 'am' ? '上午' : '下午' }}</th>
            <td class="table-cell" v-for="(d, i) in DAYS" :key="d">
              <input class="input input-sm" v-model="cfg.weights[leg][half][i]" required size="6" :aria-label="`${leg === 'wed' ? '週三' : '週五'}契約 ${d}${half === 'am' ? '上午' : '下午'}權重`" />
            </td>
          </tr>
        </tbody>
      </table>
    </fieldset>
    <button type="submit" class="btn btn-primary">儲存</button>
    <button type="button" class="btn" @click="load">還原</button>
    <div v-if="msg.text" :class="['alert', msg.ok ? 'alert-success' : 'alert-danger']" role="status"><p class="alert-description" style="white-space: pre-line">{{ msg.text }}</p></div>
  </form>
  <p v-else>讀取設定中…</p>

  <section class="settings" aria-labelledby="h-stop">
    <h2 id="h-stop">停止程式</h2>
    <p>會先斷開 DDE 再關閉服務，XQ 不會留下訂閱。終端機的 Ctrl+C 沒反應時用這裡。</p>
    <button type="button" class="btn btn-danger" @click="stopServer">停止收資料</button>
    <div v-if="stopMsg" class="alert alert-warning" role="status"><p class="alert-description">{{ stopMsg }}</p></div>
  </section>
</template>
