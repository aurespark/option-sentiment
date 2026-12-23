"""圖表用彙整（對應 modDraw）。輸入依時間排序；時間相同區間的連續紀錄合成一筆。"""
from bisect import bisect_left
from datetime import time, timedelta
from itertools import groupby
from statistics import median

from .common import parse_number
from .contract import is_expiry_day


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


# ---- C−P spread / pinning 驗證（Bali & Hovakimian 2009；Chen 等 2014；Ni 等 2005）----


def _pct(values, q):
    """歷史分位數（最近名次法）；values 非空。門檻用分位數、不寫死點數。"""
    v = sorted(values)
    return v[min(len(v) - 1, max(0, int(q * len(v))))]


def _anchors(rows, minutes=15):
    """每隔至少 minutes 分鐘取一個錨點，避免重疊窗把同一波行情重複計很多次。"""
    out, next_ok = [], None
    for r in rows:
        if next_ok is None or r[0] >= next_ok:
            out.append(r)
            next_ok = r[0] + timedelta(minutes=minutes)
    return out


def _forward(times, rows, t, minutes, fut_i):
    """(t, t+minutes] 內的期貨列；rows 依時間排序、fut_i 是期貨欄位位置。"""
    lo, hi = bisect_left(times, t + timedelta(seconds=1)), bisect_left(times, t + timedelta(minutes=minutes, seconds=1))
    return [r[fut_i] for r in rows[lo:hi] if r[fut_i] is not None]


def spread_stats(rows):
    """C−P spread_atm 分開驗方向與波動。rows：[(時間, spread_atm, 期貨)] 依時間排序。

    方向（Bali & Hovakimian 2009）：spread>0 / <0 兩組，30/60 分後期貨依
    spread 符號方向的命中率與平均點數。波動（Chen 等 2014 臺指）：|spread|
    前 20%（門檻 = 本區間 |spread| 的 80 分位數，不寫死）vs 中段（40–60
    分位），比後續 30/60 分期貨實現區間（高−低）與 |移動|。
    錨點每 15 分鐘一個；門檻是同區間內算的（in-sample），樣本累積後再校準，
    不要拿來下單。"""
    times = [r[0] for r in rows]
    vals = [abs(r[1]) for r in rows if r[1] is not None]
    if not vals:
        return {"threshold": None, "groups": {}}
    hi, lo40, hi60 = _pct(vals, 0.8), _pct(vals, 0.4), _pct(vals, 0.6)
    groups = {"pos": [], "neg": [], "extreme": [], "middle": []}
    for t, s, f in _anchors(rows):
        if s is None or f is None or s == 0:
            continue
        groups["pos" if s > 0 else "neg"].append((t, s, f))
        if abs(s) >= hi:
            groups["extreme"].append((t, s, f))
        elif lo40 <= abs(s) <= hi60:
            groups["middle"].append((t, s, f))
    out = {"threshold": hi, "groups": {}}
    for name, evs in groups.items():
        g = {"n": len(evs)}
        for h in (30, 60):
            signed, ranges = [], []
            for t, s, f in evs:
                later = _nearest(times, rows, t + timedelta(minutes=h))
                if later and later[2] is not None:
                    signed.append((later[2] - f) * (1 if s > 0 else -1))
                futs = _forward(times, rows, t, h, 2)
                if futs:
                    ranges.append(max(futs) - min(futs))
            g[f"h{h}"] = {
                "n": len(signed),
                "fut_hit_rate": sum(x > 0 for x in signed) / len(signed) if signed else None,
                "fut_avg_pts": sum(signed) / len(signed) if signed else None,
                "avg_range": sum(ranges) / len(ranges) if ranges else None,
            }
        out["groups"][name] = g
    return out


def is_expiry_proxy(contract, t):
    """到期日 proxy：週三契約×星期三、週五契約×星期五。

    # shortcut: research 只存契約文字、沒存到期日，假日順延這個 proxy 會錯位，
    # 須人工核對；自動換約後結算日 13:45 起 contract 已是下一個契約，
    # 下午列自然算非到期。週契約結算價決定區間規則未查證前不寫死時間，
    # 所以只分到期日 vs 非到期日、不分結算區間前後。"""
    return is_expiry_day(contract, t.date())


def pinning_stats(rows, step=50):
    """到期日 pinning 分層驗證。rows：[(時間, 契約, 現貨, 期貨, 平衡價)] 依時間排序。

    (a) pinning proxy：dist = 現貨到最近 step 點履約價距離（0–step/2），
    只看現貨交易時段 09:00–13:45（夜盤現貨是舊值），比到期 vs 非到期日的
    平均/中位距離與 dist<=5、<=10 的占比（群聚在履約價 → 距離偏小）。
    (b) 平衡價到達率：錨點每 15 分鐘一個，30/60 分內期貨區間有碰到平衡價
    算到達；分到期/非到期，並以 |平衡價−期貨| 距離分箱對照（平衡價由
    買賣權平價機械地貼近期貨，距離近本來就容易到達，不分箱會高估）。
    未在臺指週契約驗證前不當方向訊號。"""
    dist = {"expiry": [], "non_expiry": []}
    for t, contract, spot, _fut, _bal in rows:
        if spot is None or spot <= 0 or not (time(9) <= t.time() <= time(13, 45)):
            continue
        d = abs(spot - round(spot / step) * step)
        dist["expiry" if is_expiry_proxy(contract, t) else "non_expiry"].append(d)
    out = {"step": step, "dist": {}, "balance": {}}
    for name, ds in dist.items():
        out["dist"][name] = {
            "n": len(ds),
            "mean": sum(ds) / len(ds) if ds else None,
            "median": median(ds) if ds else None,
            "share_le5": sum(d <= 5 for d in ds) / len(ds) if ds else None,
            "share_le10": sum(d <= 10 for d in ds) / len(ds) if ds else None,
        }
    times = [r[0] for r in rows]
    bins = ((0, 25), (25, 50), (50, 100), (100, None))
    for name in ("expiry", "non_expiry"):
        out["balance"][name] = {}
        for lo, hi in bins:
            label = f"{lo}-{hi}" if hi else f"{lo}+"
            cell = {"n": 0}
            hits = {30: [], 60: []}
            for t, contract, _spot, fut, bal in _anchors(rows):
                if (name == "expiry") != is_expiry_proxy(contract, t) or fut is None or bal is None:
                    continue
                if not (lo <= abs(bal - fut) and (hi is None or abs(bal - fut) < hi)):
                    continue
                cell["n"] += 1
                for h in (30, 60):
                    futs = _forward(times, rows, t, h, 3)
                    if futs:
                        hits[h].append(min(futs) <= bal <= max(futs))
            for h in (30, 60):
                cell[f"h{h}"] = {"n": len(hits[h]),
                                  "hit_rate": sum(hits[h]) / len(hits[h]) if hits[h] else None}
            out["balance"][name][label] = cell
    return out
