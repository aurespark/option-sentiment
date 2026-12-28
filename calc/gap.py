"""履約價缺口監控（繪圖用，2026-12-28 均定案先做繪圖）。

缺口 1A 蝶式二階差分、1B IV 鄰檔殘差、壓力支撐強度、5 分鐘 K 線聚合。
shortcut: 壓力支撐強度 = OI 占比 + 量占比等權合成，未驗證（OI 無號，
方向解讀可能反）；淨主動買待 InSize/OutSize 存表（週六），目前只有總量增量。
"""
from datetime import datetime


def mid(bid, ask):
    return (bid + ask) / 2 if bid is not None and ask is not None else None


def butterfly(mids):
    """1A：bfly(k) = mid(k-1) - 2*mid(k) + mid(k+1)，兩端與缺值回 None。"""
    out = []
    for i in range(len(mids)):
        if 0 < i < len(mids) - 1 and None not in (mids[i - 1], mids[i], mids[i + 1]):
            out.append(mids[i - 1] - 2 * mids[i] + mids[i + 1])
        else:
            out.append(None)
    return out


def iv_residual(ivs):
    """1B：iv(k) - 鄰檔線性插值 (iv(k-1)+iv(k+1))/2，兩端與缺值回 None。"""
    out = []
    for i in range(len(ivs)):
        if 0 < i < len(ivs) - 1 and None not in (ivs[i - 1], ivs[i], ivs[i + 1]):
            out.append(ivs[i] - (ivs[i - 1] + ivs[i + 1]) / 2)
        else:
            out.append(None)
    return out


def candles(rows, minutes=5):
    """rows: [(ts 'YYYY-MM-DD HH:MM:SS', value)] 已排序；聚合成 [[time, o, h, l, c]]。"""
    out, cur, bucket = [], None, None
    for ts, v in rows:
        if v is None:
            continue
        b = ts[:14] + f"{int(ts[14:16]) // minutes * minutes:02d}"
        if b != bucket:
            if cur:
                out.append(cur)
            bucket, cur = b, [b, v, v, v, v]
        else:
            cur[2], cur[3], cur[4] = max(cur[2], v), min(cur[3], v), v
    if cur:
        out.append(cur)
    return out


def price_volume(rows, bins=12, max_gap=60):
    """分價量：rows [(ts, 價, 當日累計量)] 已排序 → 由低到高 [[下緣, 上緣, 量]]。
    累計量歸零（換盤）或中斷超過 max_gap 秒時，那筆增量不知道在哪個價位成交，不計。"""
    trades, prev = [], None  # 價位區間只看有成交的價，離譜的寬報價不會把格子撐大
    for ts, p, v in rows:
        if p is None or v is None:
            continue
        if prev and v > prev[1] and (datetime.fromisoformat(ts) - datetime.fromisoformat(prev[0])).total_seconds() <= max_gap:
            trades.append((p, v - prev[1]))
        prev = (ts, v)
    if not trades:
        return []
    low, high = min(t[0] for t in trades), max(t[0] for t in trades)
    if high == low:
        return []  # 只在單一價位成交，分不出壓力支撐
    size, vols = (high - low) / bins, [0] * bins
    for p, v in trades:
        vols[min(int((p - low) / size), bins - 1)] += v
    return [[low + i * size, low + (i + 1) * size, v] for i, v in enumerate(vols)]


def sr_strength(rows):
    """rows: ladder dicts（含 strike/offset/call_oi/put_oi/call_volume/put_volume）。
    回每檔 (type, strength)：價平上方 Call 強檔=壓力、下方 Put 強檔=支撐，
    強度 0-1（OI 占比+量占比等權，未驗證）。"""
    tot_oi = sum((r.get("call_oi") or 0) + (r.get("put_oi") or 0) for r in rows) or 1
    tot_vol = sum((r.get("call_volume") or 0) + (r.get("put_volume") or 0) for r in rows) or 1
    out = []
    for r in rows:
        oi = ((r.get("call_oi") or 0) if r["offset"] >= 0 else (r.get("put_oi") or 0)) / tot_oi
        vol = ((r.get("call_volume") or 0) if r["offset"] >= 0 else (r.get("put_volume") or 0)) / tot_vol
        out.append(("壓力" if r["offset"] > 0 else "支撐" if r["offset"] < 0 else "價平",
                    round(min(1.0, (oi + vol) * 5), 3)))  # ×5：單檔占比上限約 0.2，拉到 0-1 顯示
    return out
