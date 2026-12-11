// 顯示規則（4-1、4-4）。Excel 沒有條件格式：無效值顯示 --，其餘原樣；正負另加 ▲▼，不只靠紅綠。

export function fmt(v, digits = 2) {
  if (v == null || Number.isNaN(v)) return '--'
  return Number(v).toLocaleString('en-US', { maximumFractionDigits: digits })
}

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
