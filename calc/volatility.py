"""選擇權波動（對應 modVolatility）。"""
from dataclasses import dataclass, field
from statistics import median

from .common import parse_number, round_to_strike


@dataclass
class VolResult:
    block: str
    atm_strike: float = 0.0
    call_vol: float = 0.0
    put_vol: float = 0.0
    cp_vol: float = 0.0
    atm_call_vol: float = 0.0
    atm_put_vol: float = 0.0
    open_call_vol: float = 0.0
    open_put_vol: float = 0.0
    call_adv: float = 0.0  # 買賣價進退
    put_adv: float = 0.0
    adv_diff: float = 0.0
    valid_call: int = 0
    valid_put: int = 0
    # 每一檔明細：{offset（相對價平第幾檔）, strike, call_vol, put_vol（無效為 None）, call_adv, put_adv}
    strikes: list = field(default_factory=list)
    balance: dict | None = None  # 見 balance()，由 engine 填
    skew: float | None = None  # 見 skew()，由 engine 填（只算判斷價平）


def call_vol(center, strike, mid):
    return strike + mid - center if center >= strike else mid


def put_vol(center, strike, mid):
    return abs(strike - mid - center) if center <= strike else mid


def calc_block(block, rows, snap=None):
    """rows：[(履約價, CallBid, CallAsk, PutBid, PutAsk)] 由低到高、價平在正中間，值可以是 XQ 原始文字。
    snap：上一秒的 [[CallBid, CallAsk, PutBid, PutAsk]]，第一次給 None。
    回傳 (VolResult, 新 snap)。中心履約價無效時不計算、snap 不變（同 VBA）。"""
    r = VolResult(block)
    atm_i = (len(rows) + 1) // 2 - 1
    center = parse_number(rows[atm_i][0]) if rows else None
    if center is None:
        return r, snap
    r.atm_strike = center
    snap = [list(s) for s in snap] if snap and len(snap) == len(rows) else [[None] * 4 for _ in rows]

    for i, row in enumerate(rows):
        k, cb, ca, pb, pa = (parse_number(x) for x in row)
        old = snap[i]
        d = {"offset": i - atm_i, "strike": k, "call_vol": None, "put_vol": None, "call_adv": 0.0, "put_adv": 0.0}
        if cb is not None and ca is not None:
            if k is not None:
                v = d["call_vol"] = call_vol(center, k, (cb + ca) * 0.5)
                r.call_vol += v
                r.valid_call += 1
                if i == atm_i:
                    r.atm_call_vol = v
            # 沒有上一秒值時以本秒值代替，進退為 0
            d["call_adv"] = (cb - (cb if old[0] is None else old[0])) + (ca - (ca if old[1] is None else old[1]))
            r.call_adv += d["call_adv"]
        if pb is not None and pa is not None:
            if k is not None:
                v = d["put_vol"] = put_vol(center, k, (pb + pa) * 0.5)
                r.put_vol += v
                r.valid_put += 1
                if i == atm_i:
                    r.atm_put_vol = v
            d["put_adv"] = (pb - (pb if old[2] is None else old[2])) + (pa - (pa if old[3] is None else old[3]))
            r.put_adv += d["put_adv"]
        r.strikes.append(d)
        for j, x in enumerate((cb, ca, pb, pa)):
            if x is not None:
                old[j] = x

    r.cp_vol = r.call_vol - r.put_vol
    r.adv_diff = r.call_adv - r.put_adv
    return r, snap


def apply_opening(baseline, now, judge, custom):
    """開盤波動基準：每個日曆日只鎖一次（兩組 Call/Put 都有有效檔時），並寫入兩組結果的 open_* 欄位。
    baseline：None 或 (日期, 判斷Call, 判斷Put, 自定Call, 自定Put)，由呼叫端保存。回傳新 baseline。

    待討論（2026-12-10 使用者決定先維持 VBA 行為）：以日曆日判斷會造成
      1. 夜盤 15:00 開盤時沿用當天日盤的基準，不另外鎖夜盤基準；
      2. 夜盤過午夜（00:00）會用當下的值重鎖，不是真正的開盤值；
      3. 新的一天還沒鎖定前，沿用前一天的舊基準。
    替代方案：改以盤別（日盤 / 夜盤 15:00–05:00 算同一盤）判斷。見 PLAN.md「待討論」。"""
    key = now.date()
    if not (baseline and baseline[0] == key) and all((judge.valid_call, judge.valid_put, custom.valid_call, custom.valid_put)):
        baseline = (key, judge.call_vol, judge.put_vol, custom.call_vol, custom.put_vol)
    if baseline:
        _, judge.open_call_vol, judge.open_put_vol, custom.open_call_vol, custom.open_put_vol = baseline
    return baseline


def balance(r, step):
    """力道相等的位置，兩種定義並排（使用者 2026-12-10 決定）：
    中位數：價平 + 各檔 (C 波動 − P 波動) 的中位數，再四捨五入到履約價。依買賣權平價，各檔差距理論上約為同一個數
           （選擇權隱含期貨價 − 價平），所以用中位數抗單檔報價雜訊。
    最小差：|C 波動 − P 波動| 最小的一檔；一樣小時取離價平近的，再一樣取履約價低的。
    C、P 都有效的檔數為 0 時回 None。"""
    d = [(abs(x["offset"]), x["strike"], x["call_vol"] - x["put_vol"]) for x in r.strikes
         if x["call_vol"] is not None and x["put_vol"] is not None and x["strike"] is not None]
    if not d:
        return None
    price = r.atm_strike + median(v for _, _, v in d)
    _, k, diff = min(d, key=lambda t: (abs(t[2]), t[0]))
    return {"price": price, "strike": round_to_strike(price, step), "closest_strike": k, "closest_diff": diff, "n": len(d)}


def skew(r):
    """下檔偏斜（點數版）：價平下 2 檔 Put 波動 − 價平 Put 波動，任一檔無效回 None。
    波動本身是時間價值（點），所以這是「下檔 Put 相對價平貴多少」，通常為負；
    往上（變不負）代表下檔 Put 被買貴——避險/需求壓力或看空資訊，要配合期貨同向與否分辨
    （Bollen & Whaley 2004；Gârleanu 等 2009；段昌文 2013）。分辨統計見 calc.aggregate.skew_events。
    # shortcut: 點數版不是 IV skew（文獻定義 IV(下2檔Put) − IV(價平)）；IV 版要到期時間與
    # Black-Scholes 反解、近到期不穩定，先用現有資料驗證方向，證實有用再升級。"""
    p = {x["offset"]: x["put_vol"] for x in r.strikes}
    if p.get(-2) is None or p.get(0) is None:
        return None
    return p[-2] - p[0]
