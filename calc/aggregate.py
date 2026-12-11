"""圖表用彙整（對應 modDraw）。輸入依時間排序；時間相同區間的連續紀錄合成一筆。"""
from itertools import groupby

from .common import parse_number


def _mean(xs):
    v = [x for x in map(parse_number, xs) if x is not None]
    return sum(v) / len(v) if v else None


def agg_10s(records, interval=10):
    """records：[(時間, Call波動, Put波動, C-P波動)]，只放「判斷價平」。
    回傳 [(區間起點, 平均Call, 平均Put, 平均C-P)]，區間內沒有有效值的欄為 None。"""
    out = []
    for start, grp in groupby(records, key=lambda r: r[0].replace(second=r[0].second // interval * interval, microsecond=0)):
        cols = list(zip(*(r[1:] for r in grp)))
        out.append((start, *(_mean(c) for c in cols)))
    return out


def macd_1m(records, fast=12, slow=26, signal=9):
    """records：權值股每秒紀錄 [(時間, 總量, 瞬間量, 金額, 買進, 賣出, 買賣差)]。
    每分鐘取最後一筆，以買賣淨力道 (買-賣)/(買+賣) 算 EMA、DIF、MACD、OSC，OSC 穿越 0 軸給訊號。
    回傳每分鐘一列：(分鐘, 總量, 瞬間量, 金額, 買進, 賣出, 買賣差,
                     買進比重, 賣出比重, 淨力道, EMA快, EMA慢, DIF, MACD, OSC, 訊號)"""
    minutes = []
    for minute, grp in groupby(records, key=lambda r: r[0].replace(second=0, microsecond=0)):
        *_, last = grp
        vals = [parse_number(x) for x in last[1:]]
        if vals[5] is None:
            vals[5] = (vals[3] or 0.0) - (vals[4] or 0.0)
        minutes.append((minute, *vals))

    af, as_, ag = 2 / (fast + 1), 2 / (slow + 1), 2 / (signal + 1)
    out, prev_osc = [], 0.0
    for i, m in enumerate(minutes):
        buy, sell = m[4] or 0.0, m[5] or 0.0
        tot = buy + sell
        br, sr, net = (buy / tot, sell / tot, (buy - sell) / tot) if tot > 0 else (0.0, 0.0, 0.0)
        if i == 0:
            ema_f = ema_s = net
            dif = macd = osc = 0.0
        else:
            ema_f += af * (net - ema_f)
            ema_s += as_ * (net - ema_s)
            dif = ema_f - ema_s
            macd += ag * (dif - macd)
            osc = dif - macd
        sig = "買進" if i and prev_osc < 0 < osc else "賣出" if i and prev_osc > 0 > osc else ""
        prev_osc = osc
        out.append((*m, br, sr, net, ema_f, ema_s, dif, macd, osc, sig))
    return out
