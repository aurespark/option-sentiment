import { expect, test } from 'vitest'
import { fmt, hotCells, liveState, mid, priceBars, session, signed, strongest } from './format.js'

test('4-1 數值格式與 -- 顯示', () => {
  expect(fmt(null)).toBe('--')
  expect(fmt(NaN)).toBe('--')
  expect(fmt(0)).toBe('0')
  expect(fmt(38880.12)).toBe('38,880.12')
  expect(fmt(1.2)).toBe('1.2')
  expect(fmt(611.456, 1)).toBe('611.5')
})

test('4-1 / 4-4 漲跌：顏色之外一定有 ▲▼', () => {
  expect(signed(12)).toEqual({ text: '▲12', cls: 'up' })
  expect(signed(-3.5)).toEqual({ text: '▼3.5', cls: 'down' })
  expect(signed(0)).toEqual({ text: '0', cls: '' })
  expect(signed(null)).toEqual({ text: '--', cls: '' })
})

test('買賣中點同 Excel：無效值當 0、四捨五入到小數 3 位', () => {
  expect(mid(970, 1020)).toBe(995)
  expect(mid(1.2, null)).toBe(0.6)
  expect(mid(null, null)).toBe(0)
  expect(mid(0.0005, 0.001)).toBe(0.001)
})

test('日夜盤', () => {
  expect(session('2026-12-10T08:45:00')).toBe('day')
  expect(session('2026-12-10T14:59:59')).toBe('day')
  expect(session('2026-12-10T15:00:00')).toBe('night')
  expect(session('2026-12-11T04:59:00')).toBe('night')
  expect(session(null)).toBe('day')
})

test('4-2 斷線狀態', () => {
  const ok = { connected: true, data_age: 0.3 }
  expect(liveState(false, ok).level).toBe('down')
  expect(liveState(true, null).level).toBe('warn')
  expect(liveState(true, { ...ok, connected: false }).level).toBe('down')
  expect(liveState(true, { ...ok, data_age: 30 })).toEqual({ level: 'warn', text: '報價 30 秒未更新' })
  expect(liveState(true, { ...ok, data_age: null }).text).toContain('沒給報價')
  expect(liveState(true, { ...ok, data_age: 120 }).text).toContain('確認 XQ')
  expect(liveState(true, ok).level).toBe('ok')
})

test('缺口監控紅框：冷清不標、最多 3 格、量與 IV 分開標', () => {
  const row = (strike, cq, pq, ci = 0, pi = 0) => ({ strike, call_vol_delta: cq, put_vol_delta: pq, call_iv_resid: ci, put_iv_resid: pi })
  expect(hotCells([])).toEqual({})
  expect(hotCells([row(1, 2, 0), row(2, 0, 0)])).toEqual({})  // 只有 2 口，不算異常
  expect(hotCells([row(1, 12, 11), row(2, 12, 13)])).toEqual({})  // 大家都差不多
  expect(hotCells([row(1, 100, 5), row(2, 4, 6, null, -0.05)])).toEqual({ 1: { call_qty: true }, 2: { put_iv: true } })
  const many = hotCells([row(1, 0, 0, 0.03, 0.09), row(2, 0, 0, 0.08, 0.04), row(3, 0, 0, 0.07, 0.02)])
  expect(many).toEqual({ 1: { put_iv: true }, 2: { call_iv: true }, 3: { call_iv: true } })
})

test('壓力支撐只取同類最強兩檔', () => {
  const r = (strike, sr_type, sr_strength) => ({ strike, sr_type, sr_strength })
  const rows = [r(1, '支撐', 0.3), r(2, '支撐', 0.9), r(3, '支撐', 0.5), r(4, '壓力', 0.1), r(5, '壓力', 0.4)]
  expect(strongest(rows, '支撐').map((x) => x.strike)).toEqual([2, 3])
  expect(strongest(rows, '壓力').map((x) => x.strike)).toEqual([5])
})

test('分價量柱：現價格、壓力支撐分區與各區最大量', () => {
  const p = [[0, 5, 9], [5, 10, 3], [10, 15, 4], [15, 20, 0], [20, 25, 6], [25, 30, 2]]
  expect(priceBars(p, 12).map((b) => [b.low, b.type, b.main])).toEqual([
    [0, '支撐', true], [5, '支撐', false], [10, '現價', true], [20, '壓力', true], [25, '壓力', false]])
  expect(priceBars(undefined, 12)).toEqual([])
})
