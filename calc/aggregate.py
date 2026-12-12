"""圖表用彙整（對應 modDraw）。輸入依時間排序；時間相同區間的連續紀錄合成一筆。"""
from bisect import bisect_left
from datetime import timedelta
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


# ---- Skew 驗證（段昌文 2013；Bollen & Whaley 2004；Gârleanu 等 2009）----
# rows 一律 [(時間, skew, 期貨)] 依時間排序，skew/期貨可為 None（該 10 秒沒資料）。


def _nearest(times, rows, target, tol=90):
    """找最接近 target 且誤差 <= tol 秒的一列；沒有回 None。"""
    i = bisect_left(times, target)
    cand = [rows[j] for j in (i - 1, i) if 0 <= j < len(rows)]
    cand = [r for r in cand if abs((r[0] - target).total_seconds()) <= tol]
    return min(cand, key=lambda r: abs((r[0] - target).total_seconds())) if cand else None


def skew_series(rows):
    """每列補上 15 分鐘變化：回傳 [(時間, skew, Δskew15, 期貨, Δ期貨15)]，缺值為 None。"""
    times = [r[0] for r in rows]
    out = []
    for t, s, f in rows:
        prev = _nearest(times, rows, t - timedelta(minutes=15))
        ds = s - prev[1] if prev and s is not None and prev[1] is not None else None
        df = f - prev[2] if prev and f is not None and prev[2] is not None else None
        out.append((t, s, ds, f, df))
    return out


def skew_events(rows, thresh=10.0, flat=20.0):
    """Δskew15 絕對值 >= thresh（點）算一個事件，事件間至少隔 15 分鐘避免同一波重複計。
    依同期期貨變化分組：|Δ期貨| <= flat = demand（疑需求壓力，預期 skew 反轉）；
    期貨與 skew 反向同動（skew 上、期貨下，或反之）= info（疑資訊，預期期貨續走）；其餘 = other。
    每組給 30/60 分鐘後：skew 反轉比例、期貨依預期方向（skew 上→期貨下）命中比例與平均點數。
    # shortcut: thresh/flat 是先驗門檻、非資料校準；樣本累積後看分布再調整，調整前不要拿來下單。"""
    times = [r[0] for r in rows]
    groups = {g: {"n": 0, 30: [], 60: []} for g in ("demand", "info", "other")}
    next_ok = None
    for t, s, ds, f, df in skew_series(rows):
        if ds is None or df is None or abs(ds) < thresh or (next_ok and t < next_ok):
            continue
        next_ok = t + timedelta(minutes=15)
        sign = 1 if ds > 0 else -1
        g = "demand" if abs(df) <= flat else "info" if df * sign < 0 else "other"
        groups[g]["n"] += 1
        for h in (30, 60):
            later = _nearest(times, rows, t + timedelta(minutes=h))
            if later and later[1] is not None and later[2] is not None and f is not None:
                groups[g][h].append(((later[1] - s) * sign < 0, (later[2] - f) * -sign))
    out = {"thresh": thresh, "flat": flat, "groups": {}}
    for g, v in groups.items():
        out["groups"][g] = {"n": v["n"]}
        for h in (30, 60):
            ev = v[h]
            out["groups"][g][f"h{h}"] = {
                "n": len(ev),
                "reversal_rate": sum(r for r, _ in ev) / len(ev) if ev else None,
                "fut_hit_rate": sum(x > 0 for _, x in ev) / len(ev) if ev else None,
                "fut_avg_pts": sum(x for _, x in ev) / len(ev) if ev else None,
            }
    return out
