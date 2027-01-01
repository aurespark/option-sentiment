"""python -m tests.test_calc（在專案根目錄執行）。編號對應 PLAN.md 階段 1。"""
import json
from datetime import datetime, timedelta
from pathlib import Path

from calc.aggregate import agg_10s, is_expiry_proxy, macd_1m, pinning_stats, skew_events, skew_series, spread_stats
from calc.atm import is_friday_contract, option_symbol, parse_weight, should_use_spot, strike_ladder, target_price
from calc.common import parse_number, round_to_strike
from calc.volatility import (VolResult, apply_opening, balance, calc_block, call_vol, pc_ratio, put_vol,
                             skew, skew_norm, spread_atm)
from calc.weighted import stock_flow, totals

FIX = Path(__file__).parent / "fixtures"
MON, TUE, WED, THU, FRI, SAT = (datetime(2026, 12, d) for d in (7, 8, 9, 10, 11, 12))


def at(day, hh, mm=0, ss=0):
    return day.replace(hour=hh, minute=mm, second=ss)


def close(a, b, tol=1e-6):
    if a is None or b is None or isinstance(a, str) or isinstance(b, str):
        return (a or None) == (b or None)  # Excel 空格 = None = ""
    return abs(a - b) <= tol * max(1.0, abs(a), abs(b))


# 1-1 parse_number
for raw, want in [("1,234.5", 1234.5), ("0", 0.0), (0, 0.0), (" 12 ", 12.0), ("--", None), ("-", None),
                  ("", None), (None, None), ("#N/A", None), ("nan", None), (True, None)]:
    assert parse_number(raw) == want, (raw, parse_number(raw))

# 1-2 代號、1-3 捨入
assert option_symbol("4", "12", "C", 38900) == "TX4N12C38900.TF"
assert option_symbol("X", 1, "P", 39000) == "TXXN01P39000.TF"
assert strike_ladder(38900, 50, 11)[0] == 38650 and strike_ladder(38900, 50, 11)[5] == 38900
assert round_to_strike(38925, 50) == 38950 and round_to_strike(38924.9, 50) == 38900
assert round_to_strike(45125, 50) == 45150  # Python round() 會得到 45100

# 1-4 現貨時段
assert is_friday_contract("週五") and is_friday_contract("Fri") and not is_friday_contract("週三")
for day, want in [(MON, True), (TUE, True), (WED, True), (THU, False), (FRI, False), (SAT, False)]:
    assert should_use_spot(False, at(day, 10)) == want, day
for day, want in [(WED, False), (THU, True), (FRI, True)]:
    assert should_use_spot(True, at(day, 10)) == want, day
assert should_use_spot(True, at(FRI, 9)) and should_use_spot(True, at(FRI, 13, 45))
assert not should_use_spot(True, at(FRI, 8, 59, 59)) and not should_use_spot(True, at(FRI, 13, 45, 1))

# 1-6 權重文字
assert parse_weight("60:40") == (0.6, 0.4) and parse_weight("30：70") == (0.3, 0.7)
assert parse_weight("現貨") == (1, 0) and parse_weight("期") == (0, 1) and parse_weight("100:0") == (1, 0)
assert parse_weight("") == (0, 0) and parse_weight("abc") == (0, 0) and parse_weight("0:0") == (0, 0)

# 1-5、1-7 價平判斷用價格
W = {
    "wed": {"am": ["10:90", "20:80", "現貨", "40:60", "50:50"], "pm": ["60:40", "70:30", "80:20", "90:10", "期貨"]},
    "fri": {"am": ["10:90", "20:80", "30:70", "現貨", "40:60"], "pm": ["50:50", "60:40", "70:30", "80:20", "90:10"]},
}
S, F = 38880.0, 39000.0
cases = [
    ("週三", at(MON, 10), (S, "自動現貨", "現貨")),
    ("週三", at(THU, 10), (0.4 * S + 0.6 * F, "目前權重", "40:60")),
    ("週三", at(THU, 13), (0.9 * S + 0.1 * F, "目前權重", "90:10")),
    ("週三", at(WED, 8, 50), (0.7 * S + 0.3 * F, "前一日下午權重", "70:30")),  # 週三上午格是現貨 → 用週二下午
    ("週三", at(MON, 8, 50), (F, "前一日下午權重", "期貨")),  # 星期一往前是星期五
    ("週三", at(SAT, 10), (0.5 * S + 0.5 * F, "目前權重", "50:50")),  # 週末用星期五
    ("週五", at(FRI, 13, 45), (S, "自動現貨", "現貨")),
    ("週五", at(FRI, 13, 46), (0.9 * S + 0.1 * F, "目前權重", "90:10")),
    ("週五", at(THU, 8, 50), (0.7 * S + 0.3 * F, "前一日下午權重", "70:30")),
    ("週五", at(TUE, 8, 50), (0.2 * S + 0.8 * F, "目前權重", "20:80")),  # 非現貨日不往前找
]
for contract, now, want in cases:
    got = target_price(contract, S, F, W, now)
    assert close(got[0], want[0]) and got[1:] == want[1:], (contract, now, got, want)
assert target_price("週三", "--", F, W, at(MON, 10))[1] == "目前權重"  # 現貨失效 → 回權重表
assert target_price("週三", 0, F, W, at(TUE, 8, 50))[0] == F  # 08:45 現貨未開：全用期貨，不可只算權重比例
blank = {"wed": {"am": [""] * 5, "pm": [""] * 5}}
assert target_price("週三", S, F, blank, at(THU, 10))[0] == S  # 權重無效：日盤備援用現貨
assert target_price("週三", S, F, blank, at(THU, 21))[0] == F  # 夜盤備援用期貨
assert target_price("週三", 0, "39,000", blank, at(THU, 10))[0] == F
try:
    target_price("週三", "--", None, W, at(THU, 10))
    raise AssertionError("現貨期貨都無效應該報錯")
except ValueError:
    pass

# 1-8 波動公式
assert call_vol(150, 100, 61) == 11 and call_vol(150, 150, 21) == 21 and call_vol(150, 200, 6) == 6
assert put_vol(150, 100, 4) == 4 and put_vol(150, 150, 19) == 19 and put_vol(150, 200, 56) == 6

# 1-9 區塊計算
rows = [(100, 60, 62, 3, 5), (150, 20, 22, 18, 20), (200, 5, 7, 55, 57)]
r, snap = calc_block("判斷價平", rows)
assert (r.atm_strike, r.call_vol, r.put_vol, r.cp_vol) == (150, 38, 29, 9), r
assert (r.atm_call_vol, r.atm_put_vol, r.valid_call, r.valid_put) == (21, 19, 3, 3), r
assert (r.call_adv, r.put_adv) == (0, 0) and snap[1] == [20, 22, 18, 20]
r2, _ = calc_block("判斷價平", [(100, 60, 62, 3, 5), (150, 20, 22, 18, 20), ("200", "--", "7", "55", "57")])
assert (r2.call_vol, r2.valid_call) == (32, 2), r2
r3, _ = calc_block("判斷價平", [(100, 60, 62, 3, 5), ("--", 20, 22, 18, 20), (200, 5, 7, 55, 57)], snap)
assert r3.call_vol == 0 and r3.valid_call == 0  # 中心履約價無效：不計算

# 1-10 進退強弱（用上一秒快照）
r4, snap4 = calc_block("判斷價平", [(100, 60, 62, 2, 5), (150, 21, 23, 18, 20), (200, "--", 7, 55, 57)], snap)
assert (r4.call_adv, r4.put_adv, r4.adv_diff) == (2, -1, 3), r4
assert snap4[2] == [5, 7, 55, 57]  # 無效值保留上一秒
# 每檔明細：offset 以價平為 0，加總等於區塊值，無效檔為 None
assert [d["offset"] for d in r4.strikes] == [-1, 0, 1]
assert r4.strikes[2] == {"offset": 1, "strike": 200, "call_vol": None, "put_vol": 6, "call_adv": 0.0, "put_adv": 0,
                         "call_bid": None, "call_ask": 7, "put_bid": 55, "put_ask": 57}
assert sum(d["call_adv"] for d in r4.strikes) == r4.call_adv and sum(d["call_vol"] or 0 for d in r4.strikes) == r4.call_vol

# 平衡價：22:16 實測數字（價平 38800），中位數 +10 → 38810 → 38800；最小差有 6 檔同為 10，取離價平近、再取低的 38750
def vr(center, rows):
    return VolResult("判斷價平", atm_strike=center, strikes=[
        {"offset": (k - center) // 50, "strike": k, "call_vol": c, "put_vol": p} for k, c, p in rows])

live = vr(38800, [(38550, None, 1080), (38600, 1120, 1100), (38650, 1140, 1120), (38700, 1160, 1150), (38750, 1180, 1170),
                  (38800, 1210, 1180), (38850, 1180, 1170), (38900, 1140, 1150), (38950, 1120, 1110), (39000, 1100, 1090), (39050, 1070, 1050)])
assert balance(live, 50) == {"price": 38810.0, "strike": 38800, "closest_strike": 38750, "closest_diff": 10, "n": 10}
# 一樣小取離價平近的；中位數剛好半檔時四捨五入往上（同 Excel ROUND）
b = balance(vr(100, [(50, 30, 5), (100, 30, 5), (150, 20, 25)]), 50)
assert (b["closest_strike"], b["price"], b["strike"]) == (150, 125, 150), b
assert balance(vr(100, [(100, 30, 30)]), 50)["closest_strike"] == 100
assert balance(vr(100, [(100, None, 5)]), 50) is None and balance(VolResult("x"), 50) is None

# Skew（點數版）：價平下 2 檔 Put − 價平 Put；用上面 live 實測數字 1150 − 1180 = -30
assert skew(live) == -30
assert skew(vr(100, [(100, 30, 30)])) is None  # 缺 -2 檔
assert skew(vr(100, [(0, 30, None), (50, 30, 5), (100, 30, 30)])) is None  # -2 檔無效

# Δskew 事件分組：每分鐘一列。需求組：09:30 skew 跳 +15、期貨不動，10:00 跳回（反轉）
t0 = at(MON, 9)
rows = [(t0 + timedelta(minutes=i), -15.0 if 30 <= i < 60 else -30.0, 39000.0) for i in range(181)]
assert skew_series(rows)[30][2] == 15.0 and skew_series(rows)[10][2] is None  # 還沒有 15 分鐘前
st = skew_events(rows)
assert st["groups"]["demand"]["n"] == 2 and st["groups"]["info"]["n"] == 0
assert st["groups"]["demand"]["h30"]["reversal_rate"] == 0.5  # 上跳後 30 分反轉、下跳後維持
# 資訊組：skew 跳 +15 同期貨跌 50，之後期貨再跌 30 → 命中、skew 不反轉
rows = [(t0 + timedelta(minutes=i), -15.0 if i >= 30 else -30.0,
         39000.0 - (50 if i >= 30 else 0) - (30 if i >= 60 else 0)) for i in range(181)]
st = skew_events(rows)
assert st["groups"]["info"]["n"] == 1 and st["groups"]["demand"]["n"] == 0
assert st["groups"]["info"]["h30"] == {"n": 1, "reversal_rate": 0.0, "fut_hit_rate": 1.0, "fut_avg_pts": 30.0}
# 小變化不算事件；缺資料不爆
assert skew_events([(t0 + timedelta(minutes=i), -30.0 + (i % 3), None) for i in range(181)])["groups"]["demand"]["n"] == 0
assert skew_events([])["groups"]["other"]["h60"]["reversal_rate"] is None

# C−P spread_atm / skew_norm：用上面 live 數字，價平 Call 1210 − Put 1180 = +30；
# skew_norm = -30 / (1210+1180)；缺值或跨式 <= 0 回 None（分母不可跨零）
assert spread_atm(live) == 30
assert close(skew_norm(live), -30 / 2390)
assert spread_atm(vr(100, [(100, None, 30)])) is None and spread_atm(VolResult("x")) is None
assert skew_norm(vr(100, [(0, 30, 5), (50, 30, 5), (100, 0, 0)])) is None  # 跨式 = 0
assert skew_norm(vr(100, [(100, 30, 30)])) is None  # 缺 -2 檔，skew 本身算不出來

# PC ratio：只計有值的檔；Call 合計 0 或任一邊全缺回 None
assert pc_ratio([100, 50, None], [200, 100]) == {"ratio": 2.0, "call": 150, "put": 300, "n_call": 2, "n_put": 2}
assert pc_ratio([0, 0], [10])["ratio"] is None and pc_ratio([], [10])["ratio"] is None
assert pc_ratio([10], [0])["ratio"] == 0.0

# spread 驗證：spread 恆正、期貨持續上漲 → 方向命中 100%；|spread| 門檻用分位數
t0 = at(MON, 9)
rows = [(t0 + timedelta(minutes=15 * i), float(i % 10 + 1), 39000.0 + 15 * i) for i in range(40)]
st = spread_stats(rows)
assert st["threshold"] == 9.0 and st["groups"]["pos"]["n"] == 40 and st["groups"]["neg"]["n"] == 0
assert st["groups"]["extreme"]["n"] == 8 and st["groups"]["middle"]["n"] == 12
assert st["groups"]["pos"]["h30"]["fut_hit_rate"] == 1.0 and st["groups"]["extreme"]["h30"]["avg_range"] > 0
assert spread_stats([]) == {"threshold": None, "groups": {}}
assert spread_stats([(t0, None, 39000.0)])["threshold"] is None

# pinning：到期 proxy 星期×契約；到期日現貨貼履約價（dist 小）、非到期日 dist 大
assert is_expiry_proxy("週三", WED) and not is_expiry_proxy("週三", THU)
assert is_expiry_proxy("週五", FRI) and not is_expiry_proxy("週五", WED)
rows = []
for day, contract, spot in [(WED, "週三", 39002.0), (THU, "週三", 39024.0)]:
    for i in range(121):  # 09:00 起每分鐘，期貨固定 39000、平衡價 39010（距離 10 點箱）
        rows.append((at(day, 9) + timedelta(minutes=i), contract, spot, 39000.0 + (10 if i >= 30 else 0), 39010.0))
pn = pinning_stats(rows)
assert pn["dist"]["expiry"]["mean"] == 2.0 and pn["dist"]["expiry"]["share_le5"] == 1.0
assert pn["dist"]["non_expiry"]["mean"] == 24.0 and pn["dist"]["non_expiry"]["share_le10"] == 0.0
assert pn["balance"]["expiry"]["0-25"]["h30"]["hit_rate"] == 1.0  # 30 分內期貨碰到平衡價
assert pn["balance"]["expiry"]["100+"]["n"] == 0 and pn["balance"]["expiry"]["100+"]["h30"]["hit_rate"] is None
# 夜盤現貨是舊值，不計入距離分布
assert pinning_stats([(at(WED, 20), "週三", 39000.0, 39000.0, 39000.0)])["dist"]["expiry"]["n"] == 0

# 1-11、1-12 開盤基準：同一日曆日只鎖一次
def block(c, p):
    return calc_block("x", [(150, c, c, p, p)])[0]

j, c = block(10, 20), block(30, 40)
b = apply_opening(None, at(THU, 9), j, c)
assert b[1:] == (10, 20, 30, 40) and (j.open_call_vol, c.open_put_vol) == (10, 40)
j2, c2 = block(11, 21), block(31, 41)
assert apply_opening(b, at(THU, 13), j2, c2) == b and j2.open_call_vol == 10
# 以下照 VBA 日曆日行為（待討論，見 PLAN.md）
jn = block(50, 60)
assert apply_opening(b, at(THU, 15), jn, block(70, 80)) == b and jn.open_call_vol == 10  # 夜盤沿用當天日盤基準
bm = apply_opening(b, at(FRI, 0, 30), block(99, 98), block(97, 96))
assert bm == (FRI.date(), 99, 98, 97, 96)  # 過午夜重鎖
je = block("--", "--")
assert apply_opening(b, at(FRI, 8, 45), je, block(1, 1)) == b and je.open_call_vol == 10  # 新的一天還沒鎖：沿用舊基準

# 權值股
assert stock_flow(2105, 2110, 2110, 3, 0.4) == (2110 * 3 * 1000, 2110 * 3 * 1000 * 0.4, 0.0)
assert stock_flow(2105, 2110, 2105, 3, 0.4)[1:] == (0.0, 2105 * 3 * 1000 * 0.4)
assert stock_flow("--", "--", "--", "--", 0.4) == (0.0, 0.0, 0.0)
stocks = [(2105, 2110, 2110, 50000, 3, 0.4), (100, 101, 100, "2,000", 10, 0.1)]
t = totals(stocks, at(THU, 10))
assert t[:2] == (52000, 13) and close(t[3], 2110 * 3000 * 0.4) and close(t[4], 100 * 10000 * 0.1) and close(t[5], t[3] - t[4])
assert totals(stocks, at(THU, 13, 31))[2:] == (0, 0, 0, 0)  # 13:30 後金額與買賣不加總


# 1-13、1-14 golden：v5 真實紀錄 → 與 VBA 彙整結果比對
def excel_dt(x):
    return datetime(1899, 12, 30) + timedelta(seconds=round(x * 86400))


vol = json.loads((FIX / "vol_10s.json").read_text(encoding="utf-8"))
recs = [(excel_dt(t), c, p, cp) for t, blk, c, p, cp in vol["source"] if t is not None and blk == "判斷價平"]
got = agg_10s(recs)[-360:]  # VBA 只輸出最後 360 筆
assert len(got) == len(vol["expected"]), (len(got), len(vol["expected"]))
for g, e in zip(got, vol["expected"]):
    assert g[0] == excel_dt(e[0]) and all(close(a, b) for a, b in zip(g[1:], e[1:])), (g, e)

wt = json.loads((FIX / "weighted_1m.json").read_text(encoding="utf-8"))
recs = [(excel_dt(r[0]), *r[1:]) for r in wt["source"] if r[0] is not None]
got = macd_1m(recs)[-600:]  # VBA 只輸出最後 600 筆
assert len(got) == len(wt["expected"]), (len(got), len(wt["expected"]))
for g, e in zip(got, wt["expected"]):
    assert g[0] == excel_dt(e[0]) and all(close(a, b) for a, b in zip(g[1:], e[1:])), (g, e)

print(f"PASS（10 秒彙整 {len(vol['expected'])} 筆、1 分 MACD {len(wt['expected'])} 筆與 VBA 一致）")
