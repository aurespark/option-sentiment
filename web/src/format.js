// 顯示規則（4-1、4-4）。Excel 沒有條件格式：無效值顯示 --，其餘原樣；正負另加 ▲▼，不只靠紅綠。

export function fmt(v, digits = 2) {
  if (v == null || Number.isNaN(v)) return '--'
  return Number(v).toLocaleString('en-US', { maximumFractionDigits: digits })
}

/** 固定小數位，直欄才對得齊（選擇權報價最小跳動 0.1）。 */
export const fixed = (v, digits = 1) => (v == null || Number.isNaN(v) ? '--'
  : Number(v).toLocaleString('en-US', { minimumFractionDigits: digits, maximumFractionDigits: digits }))

/** 有方向的數值：{ text, cls }。台灣慣例紅漲綠跌。 */
export function signed(v, digits = 2) {
  if (v == null || Number.isNaN(v)) return { text: '--', cls: '' }
  if (v > 0) return { text: `▲${fmt(v, digits)}`, cls: 'up' }
  if (v < 0) return { text: `▼${fmt(-v, digits)}`, cls: 'down' }
  return { text: fmt(0, digits), cls: '' }
}

export const diff = (a, b) => (a == null || b == null ? null : a - b)

/** 買賣中點，同 Option_data：ROUND((IFERROR(VALUE(買),0)+IFERROR(VALUE(賣),0))/2,3) */
export const mid = (bid, ask) => Math.round((((bid ?? 0) + (ask ?? 0)) / 2) * 1000) / 1000

/** 依快照時間決定看日盤（不含 N）或夜盤（含 N）的期貨列：15:00–08:00 看夜盤。 */
export function session(iso) {
  if (!iso) return 'day'
  const h = Number(iso.slice(11, 13))
  return h >= 15 || h < 8 ? 'night' : 'day'
}

/** 缺口監控要框的格子：{ [履約價]: { call_qty, call_iv, put_qty, put_iv } }，全表最多 limit 格。
 *  量：1 分鐘增量 ≥ 10 口、≥ 中位數 3 倍、≥ 最高的 80%；IV：|殘差| ≥ 0.02。依超出門檻的倍數排名。
 *  shortcut: 門檻只抽樣 2026-12-28 一天的資料，累積更多交易日後要重新校正。 */
export function hotCells(rows, limit = 3) {
  const cells = rows.flatMap((r) => ['call', 'put'].map((side) => ({ strike: r.strike, side,
    qty: r[`${side}_vol_delta`], iv: r[`${side}_iv_resid`] })))
  const qtys = cells.map((c) => c.qty).filter((v) => v != null).sort((a, b) => a - b)
  const minQty = Math.max(10, 3 * (qtys[Math.floor(qtys.length / 2)] ?? 0), 0.8 * (qtys.at(-1) ?? 0))
  const out = {}
  cells.flatMap((c) => [{ ...c, key: `${c.side}_qty`, score: (c.qty ?? 0) / minQty },
    { ...c, key: `${c.side}_iv`, score: Math.abs(c.iv ?? 0) / 0.02 }])
    .filter((c) => c.score >= 1).sort((a, b) => b.score - a.score).slice(0, limit)
    .forEach((c) => { (out[c.strike] ??= {})[c.key] = true })
  return out
}

/** 某類（壓力／支撐）強度最高的 n 檔。 */
export const strongest = (rows, type, n = 2) => rows.filter((r) => r.sr_type === type && r.sr_strength > 0.15)
  .sort((a, b) => b.sr_strength - a.sr_strength).slice(0, n)

/** 分價量柱上色：[[下緣, 上緣, 量]] → [{ low, high, value, type, main }]。
 *  含現價的格子為現價，以上壓力、以下支撐；main = 現價格，以及壓力／支撐各自量最大的一格。 */
export function priceBars(profile, last) {
  const bars = (profile ?? []).filter((b) => b[2] > 0)
    .map(([low, high, value]) => ({ low, high, value, type: low > last ? '壓力' : high < last ? '支撐' : '現價' }))
  return markMain(bars)
}
export const markMain = (bars) => bars.map((b) => ({ ...b,
  main: b.value === Math.max(...bars.filter((x) => x.type === b.type).map((x) => x.value)) }))

export const STALE_SECONDS = 10

/** 4-2：連線狀態。後端斷線時畫面不保留舊值（App 會清掉快照）。 */
export function liveState(wsOpen, snap) {
  if (!wsOpen) return { level: 'down', text: '後端斷線，重新連線中' }
  if (!snap) return { level: 'warn', text: '等待資料' }
  if (!snap.connected) return { level: 'down', text: 'XQ DDE 斷線' }
  if (snap.data_age == null) return { level: 'warn', text: 'XQ 連上了但沒給報價，請確認登入，必要時重開 XQ' }
  if (snap.data_age > 60) return { level: 'warn', text: `報價 ${Math.round(snap.data_age)} 秒未更新，請確認 XQ 登入狀態` }
  if (snap.data_age > STALE_SECONDS)
    return { level: 'warn', text: `報價 ${Math.round(snap.data_age)} 秒未更新` }
  return { level: 'ok', text: '即時' }
}
