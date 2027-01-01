<script setup>
import { onBeforeUnmount, ref, watch } from 'vue'

// 預設只看重要（DDE 連線/斷線/重連、警告、錯誤）；掛載報價類 DEBUG 不洗版，可切全部
const mode = ref('important')
const rows = ref([])
async function load() {
  const all = mode.value === 'all' ? 1 : 0
  const r = await fetch(`/api/log?limit=200&all=${all}`).catch(() => null)
  if (r?.ok) rows.value = await r.json()
}
watch(mode, load)
load()
const timer = setInterval(load, 5000)
onBeforeUnmount(() => clearInterval(timer))
</script>

<template>
  <div class="fit fit-log">
    <div class="log-head">
      <span class="segmented segmented-sm" role="radiogroup" aria-label="Log 範圍">
        <label class="segmented-item">
          <input v-model="mode" class="segmented-input" type="radio" name="log-mode" value="important" />重要（連線/錯誤）</label>
        <label class="segmented-item">
          <input v-model="mode" class="segmented-input" type="radio" name="log-mode" value="all" />全部</label>
      </span>
      <span class="log-note">最近 200 筆（每 5 秒更新）</span>
    </div>
    <div class="fill-scroll">
    <table class="table table-compact table-sticky log-table">
      <thead><tr class="table-row"><th class="table-heading" scope="col">時間</th><th class="table-heading" scope="col">模組</th><th class="table-heading" scope="col">等級</th><th class="table-heading" scope="col">訊息</th></tr></thead>
      <tbody>
        <tr class="table-row" v-for="(r, i) in rows" :key="i" :class="{ down: r[2] === 'ERROR' }">
          <td class="table-cell">{{ r[0] }}</td><td class="table-cell">{{ r[1] }}</td><td class="table-cell">{{ r[2] }}</td><td class="table-cell msg">{{ r[3] }}</td>
        </tr>
        <tr v-if="!rows.length" class="table-row"><td class="table-cell" colspan="4">沒有訊息</td></tr>
      </tbody>
    </table>
    </div>
  </div>
</template>

<style scoped>
.log-head { display: flex; align-items: center; gap: 1rem; padding: .25rem 0 .5rem; }
.log-note { font-size: .8rem; opacity: .65; }
</style>
