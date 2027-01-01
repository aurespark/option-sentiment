import { expect, test } from 'vitest'
import { payoffAt, payoffInfo, payoffPoints } from './payoff.js'

test('買進買權：履約 16000、權利金 25，兩平 16025、最大虧損 -25', () => {
  expect(payoffInfo('call', 'buy', 16000, 25)).toEqual({ premium: 25, breakeven: 16025, maxProfit: Infinity, maxLoss: -25 })
  expect(payoffAt('call', 'buy', 16000, 25, 15900)).toBe(-25)
  expect(payoffAt('call', 'buy', 16000, 25, 16100)).toBe(75)
})

test('賣出買權與買方同兩平、損益反向', () => {
  expect(payoffInfo('call', 'sell', 16000, 25)).toEqual({ premium: 25, breakeven: 16025, maxProfit: 25, maxLoss: -Infinity })
  expect(payoffAt('call', 'sell', 16000, 25, 16100)).toBe(-75)
})

test('賣權：兩平 = 履約價 - 權利金，買方最大獲利有上限', () => {
  expect(payoffInfo('put', 'buy', 16000, 25)).toEqual({ premium: 25, breakeven: 15975, maxProfit: 15975, maxLoss: -25 })
  expect(payoffInfo('put', 'sell', 16000, 25).maxLoss).toBe(-15975)
  expect(payoffAt('put', 'buy', 16000, 25, 15900)).toBe(75)
})

test('無報價回 null；曲線折點含履約價與兩平點', () => {
  expect(payoffInfo('call', 'buy', 16000, null)).toBeNull()
  const pts = payoffPoints('call', 'buy', 16000, 25)
  expect(pts).toContainEqual([16000, -25])
  expect(pts).toContainEqual([16025, 0])
})
