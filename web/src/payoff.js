// 到期損益（點）：買方付 Ask、賣方收 Bid，未計手續費與稅。type: call/put，side: buy/sell。
export function payoffAt(type, side, strike, premium, settle) {
  const intrinsic = type === 'call' ? Math.max(settle - strike, 0) : Math.max(strike - settle, 0)
  return side === 'buy' ? intrinsic - premium : premium - intrinsic
}

/** 兩平點與最大損益；premium 無報價回 null。無上限以 Infinity 表示。 */
export function payoffInfo(type, side, strike, premium) {
  if (premium == null || Number.isNaN(premium) || strike == null) return null
  const breakeven = type === 'call' ? strike + premium : strike - premium
  const capped = strike - premium // 買 Put 最大獲利／賣 Put 最大虧損（結算歸零時）
  const maxProfit = side === 'sell' ? premium : type === 'call' ? Infinity : capped
  const maxLoss = side === 'buy' ? -premium : type === 'call' ? -Infinity : -capped
  return { premium, breakeven, maxProfit, maxLoss }
}

/** 曲線折點：損益是分段線性，只需區間兩端、履約價、兩平點四個 x。 */
export function payoffPoints(type, side, strike, premium) {
  const span = Math.max(800, premium * 2.5)
  const xs = [strike - span, strike, payoffInfo(type, side, strike, premium).breakeven, strike + span]
  return [...new Set(xs)].sort((a, b) => a - b).map((x) => [x, payoffAt(type, side, strike, premium, x)])
}
