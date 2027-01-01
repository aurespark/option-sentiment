<script setup>
import ChartBarIcon from '@master/icons-vue/native/16/soft/chart-bar'
import ChartLineIcon from '@master/icons-vue/native/16/soft/chart-line'
import DashboardIcon from '@master/icons-vue/native/16/soft/dashboard'
import FileTextIcon from '@master/icons-vue/native/16/soft/file-text'
import MenuIcon from '@master/icons-vue/native/16/soft/menu'
import PanelLeftCloseIcon from '@master/icons-vue/native/16/soft/panel-left-close'
import PanelLeftOpenIcon from '@master/icons-vue/native/16/soft/panel-left-open'
import SettingsIcon from '@master/icons-vue/native/16/soft/settings'
import TableIcon from '@master/icons-vue/native/16/soft/table'
import { computed, onBeforeUnmount, ref } from 'vue'
import { liveState } from './format.js'
import Adr from './views/Adr.vue'
import Dashboard from './views/Dashboard.vue'
import Futures from './views/Futures.vue'
import Gap from './views/Gap.vue'
import History from './views/History.vue'
import LogView from './views/LogView.vue'
import Options from './views/Options.vue'
import Payoff from './views/Payoff.vue'
import Settings from './views/Settings.vue'
import Strikes from './views/Strikes.vue'

// [名稱, 圖示, 頁面]；收合時只顯示圖示
const TABS = { Dashboard: ['總覽', DashboardIcon, Dashboard], Options: ['T 字報價', TableIcon, Options], Payoff: ['損益', ChartLineIcon, Payoff], Strikes: ['上下 5 檔', ChartBarIcon, Strikes], Gap: ['缺口監控', ChartBarIcon, Gap], Adr: ['ADR', ChartLineIcon, Adr], Futures: ['期貨 / 權值股', TableIcon, Futures],
  History: ['波動 / 權值股走勢', ChartLineIcon, History], Settings: ['設定', SettingsIcon, Settings], Log: ['Log', FileTextIcon, LogView] }
const tab = ref('Dashboard')
const collapsed = ref(localStorage.getItem('sidebar-collapsed') === '1')
function toggleSide() {
  collapsed.value = !collapsed.value
  localStorage.setItem('sidebar-collapsed', collapsed.value ? '1' : '0')
}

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
  <!-- Master UI shell：寬螢幕是左側欄（可收合成窄欄），窄於 48rem 改成抽屜 -->
  <div class="shell shell-fixed" :class="{ 'side-collapsed': collapsed }" :style="{ '--shell-sidebar': collapsed ? '3rem' : '12.5rem' }">
    <a class="skip" href="#main">跳到內容</a>
    <div id="side" class="shell-sidebar side">
      <div class="side-head">
        <h1 v-if="!collapsed" class="side-brand">選擇權市場情緒</h1>
        <button type="button" class="btn btn-quiet btn-square btn-sm" aria-controls="side" :aria-expanded="!collapsed"
          :aria-label="collapsed ? '展開側欄' : '收合側欄'" :title="collapsed ? '展開側欄' : '收合側欄'" @click="toggleSide">
          <component :is="collapsed ? PanelLeftOpenIcon : PanelLeftCloseIcon" class="icon" aria-hidden="true" />
        </button>
      </div>
      <nav class="nav" aria-label="頁面">
        <button v-for="(t, k) in TABS" :key="k" type="button" class="nav-item" :aria-current="tab === k ? 'page' : null"
          :title="collapsed ? t[0] : null" @click="tab = k">
          <component :is="t[1]" class="icon" aria-hidden="true" /><span :class="{ 'sr-only': collapsed }">{{ t[0] }}</span>
        </button>
      </nav>
      <p class="side-foot badge badge-dot status" :class="BADGE[state.level]" role="status" :title="collapsed ? state.text : null">
        <span :class="{ 'sr-only': collapsed }">{{ state.text }}<span v-if="snap?.time"><br>{{ snap.time.replace('T', ' ') }}</span></span>
      </p>
    </div>

    <main id="main" class="shell-main" tabindex="-1">
      <div class="topline">
        <button type="button" class="btn btn-sm shell-toggle" commandfor="nav-drawer" command="show-modal"><MenuIcon class="icon" aria-hidden="true" />選單</button>
        <span class="topline-title">選擇權市場情緒</span>
        <p class="badge badge-dot status" :class="BADGE[state.level]">{{ state.text }}</p>
      </div>
      <component :is="TABS[tab][2]" :snap="snap" @go="tab = $event" />
    </main>

    <dialog id="nav-drawer" class="dialog dialog-drawer dialog-drawer-start" closedby="any" aria-label="頁面選單">
      <div class="dialog-body">
        <nav class="nav" aria-label="頁面（選單）">
          <button v-for="(t, k) in TABS" :key="k" type="button" class="nav-item" :aria-current="tab === k ? 'page' : null"
            commandfor="nav-drawer" command="close" @click="tab = k"><component :is="t[1]" class="icon" aria-hidden="true" />{{ t[0] }}</button>
        </nav>
      </div>
      <button type="button" class="btn btn-quiet btn-square btn-sm dialog-close" commandfor="nav-drawer" command="close" aria-label="關閉選單">×</button>
    </dialog>
  </div>
</template>
