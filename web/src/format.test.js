import { expect, test } from 'vitest'
import { fmt, liveState, mid, session, signed } from './format.js'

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
