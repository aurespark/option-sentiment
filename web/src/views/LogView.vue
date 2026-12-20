<script setup>
import { onBeforeUnmount, ref } from 'vue'

const rows = ref([])
async function load() {
  const r = await fetch('/api/log?limit=200').catch(() => null)
  if (r?.ok) rows.value = await r.json()
}
load()
const timer = setInterval(load, 5000)
onBeforeUnmount(() => clearInterval(timer))
</script>

<template>
  <div class="fit fit-log">
    <div class="fill-scroll">
    <table class="table table-compact table-sticky log-table">
      <caption>最近 200 筆（每 5 秒更新）</caption>
      <thead><tr class="table-row"><th class="table-heading" scope="col">時間</th><th class="table-heading" scope="col">模組</th><th class="table-heading" scope="col">等級</th><th class="table-heading" scope="col">訊息</th></tr></thead>
      <tbody>
        <tr class="table-row" v-for="(r, i) in rows" :key="i" :class="{ down: r[2] === 'ERROR' }">
          <td class="table-cell">{{ r[0] }}</td><td class="table-cell">{{ r[1] }}</td><td class="table-cell">{{ r[2] }}</td><td class="table-cell msg">{{ r[3] }}</td>
        </tr>
      </tbody>
    </table>
    </div>
  </div>
</template>
