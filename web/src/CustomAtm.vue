<script setup>
import { ref } from 'vue'
import { fmt } from './format.js'

// 同 Excel Dashboard!K7：直接填自定價平，0 或空白 = 跟判斷價平相同。下一秒套用並重掛選擇權。
const props = defineProps({ current: Number })
const value = ref('')
const msg = ref({ ok: true, text: '' })

async function apply(v) {
  const cfg = await (await fetch('/api/config')).json()
  cfg.options.custom_atm = Number(v) || 0
  const r = await fetch('/api/config', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(cfg) })
  if (r.ok) {
    msg.value = { ok: true, text: cfg.options.custom_atm ? '已套用' : '已改回跟判斷價平' }
    value.value = ''
  } else {
    const d = (await r.json()).detail
    msg.value = { ok: false, text: Array.isArray(d) ? d.map((x) => x.msg.replace(/^Value error, /, '')).join('；') : String(d) }
  }
}
</script>

<template>
  <form class="custom-atm" @submit.prevent="apply(value)">
    <label for="custom-atm">自定價平</label>
    <output>{{ fmt(current) }}</output>
    <input id="custom-atm" class="input input-sm" v-model="value" type="number" min="0" step="50" inputmode="numeric" placeholder="輸入履約價"
           aria-describedby="custom-atm-msg" />
    <span class="actions">
      <button type="submit" class="btn btn-sm btn-primary" :disabled="!value">套用</button>
      <button type="button" class="btn btn-sm" @click="apply(0)">同判斷</button>
    </span>
    <small id="custom-atm-msg" :class="msg.ok ? '' : 'err'" role="status">{{ msg.text }}</small>
  </form>
</template>
