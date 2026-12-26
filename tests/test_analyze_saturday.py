"""python -m tests.test_analyze_saturday（合成資料，不需要 XQ/真 zip）。"""
import csv
import tempfile
import zipfile
from datetime import date, datetime, timedelta
from pathlib import Path

from analyze_saturday import load, mark_wide, minute_features, ols, winrate
from calc.iv import bs_price

# OLS：y = 1 + 2x 應還原
coef, r2 = ols([[x] for x in range(20)], [1 + 2 * x for x in range(20)])
assert abs(coef[0] - 1) < 1e-6 and abs(coef[1] - 2) < 1e-6 and r2 > 0.999

# 合成一個週三結算日（2026-12-23）：09:00-12:59 每分鐘一筆，期貨 39000 緩升，
# IV smile 左尾翹（put offset 越負 sigma 越高），Bid/Ask = mid ∓ 1
rows_r, rows_q = [], []
start = datetime(2026, 12, 23, 9, 0)
for i in range(240):
    m = start + timedelta(minutes=i)
    fut = 39000 + i * 0.5
    rows_r.append({"ts": m.strftime("%Y-%m-%d %H:%M:%S"), "contract": "週三",
                   "futures": fut, "skew_norm": -0.05, "balance_price": fut})
    t = max((datetime(2026, 12, 23, 13, 30) - m).total_seconds(), 3600) / (365 * 86400)
    for offset in range(-5, 6):
        strike = 39000 + offset * 50
        sigma_c = 0.15 + 0.01 * abs(offset)
        sigma_p = 0.15 + 0.03 * max(-offset, 0) + 0.005 * max(offset, 0)
        cm = bs_price(fut, strike, t, sigma_c, True)
        pm = bs_price(fut, strike, t, sigma_p, False)
        # 一分鐘故意交叉報價，應被剔除不炸
        cb, ca = (cm + 5, cm - 5) if i == 0 and offset == 0 else (cm - 1, cm + 1)
        rows_q.append({"ts": m.strftime("%Y-%m-%d %H:%M:%S"), "contract": "週三",
                       "offset": offset, "strike": strike,
                       "call_bid": cb, "call_ask": ca, "put_bid": pm - 1, "put_ask": pm + 1})

with tempfile.TemporaryDirectory() as td:
    zp = Path(td) / "research-2026-12-23.zip"
    with zipfile.ZipFile(zp, "w") as z:
        for name, rows in (("research.csv", rows_r), ("option_quote.csv", rows_q)):
            import io
            buf = io.StringIO()
            w = csv.DictWriter(buf, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(rows)
            z.writestr(name, buf.getvalue())
    research, quotes = load([str(zp)])
assert len(research) == 240 and len(quotes) == 240 * 11

features, fut_series, stats = minute_features(research, quotes)
assert len(features) == 240 and stats["crossed_legs"] == 1
f = features[60]
assert f["expiry"] == date(2026, 12, 23) and f["dte"] == 0
assert f["atm_iv"] is not None and 0.10 < f["atm_iv"] < 0.25, f["atm_iv"]
assert f["left_curve"] > 0, f["left_curve"]  # 左尾 sigma 凸性為正
assert f["iv_skew"] > 0 and f["qw_tail"] is not None and f["qw_tail"] > 0
assert features[0]["atm_iv"] is None  # 交叉報價分鐘 call 腿剔除

mark_wide(features, "qw_tail")
mark_wide(features, "qw_all")
assert any(x["qw_tail_wide"] for x in features)  # 後 20% 有被標

# 勝率：結算 39100，每 30 分鐘進場；買 Call offset0（strike 39000）payoff 100，
# bidask 進場價 = mid+1，pnl 應為 100-(mid+1)；mid 版 pnl 多 1 點
groups, expiries, skipped = winrate(features, {date(2026, 12, 23): 39100}, every_minutes=30)
assert expiries == {date(2026, 12, 23)}
buy_c = groups[("bidask", "週三", "0", 0, "買Call")]
buy_c_mid = groups[("mid", "週三", "0", 0, "買Call")]
assert buy_c and len(buy_c) == len(buy_c_mid)
assert all(abs((a[0] + 1) - b[0]) < 1e-9 for a, b in zip(buy_c, buy_c_mid))
# 賣 Put offset -5（strike 38750）結算 39100 payoff 0，pnl = bid > 0 全勝
sell_p = groups[("bidask", "週三", "0", -5, "賣Put")]
assert sell_p and all(p > 0 for p, _ in sell_p)
# 沒給結算價：不算、只回到期日
groups2, expiries2, _ = winrate(features, {}, every_minutes=30)
assert not groups2 and expiries2 == {date(2026, 12, 23)}

print("PASS")
