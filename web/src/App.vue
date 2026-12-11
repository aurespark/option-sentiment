<script setup>
import { computed, onBeforeUnmount, ref } from 'vue'
import { liveState } from './format.js'
import Dashboard from './views/Dashboard.vue'
import History from './views/History.vue'
import LogView from './views/LogView.vue'
import Options from './views/Options.vue'
import Settings from './views/Settings.vue'
import Strikes from './views/Strikes.vue'

const TABS = { Dashboard: ['總覽', Dashboard], Options: ['T 字報價', Options], Strikes: ['上下 5 檔', Strikes], History: ['波動 / 權值股走勢', History],
  Settings: ['設定', Settings], Log: ['Log', LogView] }
const tab = ref('Dashboard')

// WebSocket：斷線就清掉快照（4-2：不把舊值當即時值），3 秒後重連
const snap = ref(null)
const wsOpen = ref(false)
let ws, retry, closed = false
function connect() {
  ws = new WebSocket(`${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}/ws`)
  ws.onopen = () => (wsOpen.value = true)
  ws.onmessage = (e) => (snap.value = JSON.parse(e.data))
  ws.onclose = () => {
    wsOpen.value = false
    snap.value = null
    if (!closed) retry = setTimeout(connect, 3000)
  }
}
connect()
onBeforeUnmount(() => { closed = true; clearTimeout(retry); ws.close() })

const BADGE = { ok: 'badge-success badge-live', warn: 'badge-warning', down: 'badge-danger' }
const state = computed(() => liveState(wsOpen.value, snap.value))
</script>

<template>
  <header class="navbar">
    <h1 class="navbar-brand">選擇權市場情緒</h1>
    <nav class="navbar-nav" aria-label="頁面">
      <button v-for="(t, k) in TABS" :key="k" type="button" class="navbar-link" :aria-current="tab === k ? 'page' : null" @click="tab = k">{{ t[0] }}</button>
    </nav>
    <p class="navbar-end badge badge-dot status" :class="BADGE[state.level]" role="status">
      {{ state.text }}<span v-if="snap?.time">｜{{ snap.time.replace('T', ' ') }}</span>
    </p>
  </header>
  <main>
    <component :is="TABS[tab][1]" :snap="snap" />
  </main>
</template>
