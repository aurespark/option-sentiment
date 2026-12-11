"""十大權值股買賣力道（對應 Weighted_stock 的 J:L 欄公式與第 12 列合計）。"""
from datetime import time

from .common import parse_number

SUM_START, SUM_END = time(9), time(13, 30)  # 金額、買進、賣出只在現股盤中加總


def stock_flow(bid, ask, price, volume, share):
    """單一股票：回傳 (金額, 買進, 賣出)。
    金額 = 瞬間量 × 成交價 × 1000；成交價等於委賣價算買進、等於委買價算賣出，再乘市值占比。"""
    # 待討論 D-3（PLAN.md）：報價無效時這檔以 0 計；Excel 則整列合計變錯誤、該秒紀錄空白
    b, a, p, v = (parse_number(x) for x in (bid, ask, price, volume))
    amount = v * p * 1000 if v is not None and p is not None else 0.0
    buy = amount * share if p is not None and p == a else 0.0
    sell = amount * share if p is not None and p == b else 0.0
    return amount, buy, sell


def totals(stocks, now):
    """stocks：[(Bid, Ask, Price, TotalVolume, Volume, 市值占比)]。
    回傳 (總量, 瞬間量, 金額, 買進, 賣出, 買賣差)，即每秒紀錄的一列。"""
    total_vol = sum(parse_number(s[3]) or 0.0 for s in stocks)
    instant_vol = sum(parse_number(s[4]) or 0.0 for s in stocks)
    amount = buy = sell = 0.0
    if SUM_START <= now.time() <= SUM_END:
        for bid, ask, price, _, vol, share in stocks:
            a, b, s = stock_flow(bid, ask, price, vol, share)
            amount, buy, sell = amount + a, buy + b, sell + s
    return total_vol, instant_vol, amount, buy, sell, buy - sell
