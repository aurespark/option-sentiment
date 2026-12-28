"""python -m tests.test_gap（不需 XQ）。缺口計算與 K 線聚合。"""
from calc.gap import butterfly, candles, iv_residual, mid, price_volume, sr_strength

assert mid(18, 21) == 19.5 and mid(None, 21) is None
assert butterfly([10, 8, 7, 7]) == [None, 1, 1, None]  # 10-16+7=1；8-14+7=1
assert butterfly([10, None, 7]) == [None, None, None]
assert iv_residual([0.30, 0.36, 0.32]) == [None, 0.05, None] or abs(iv_residual([0.30, 0.36, 0.32])[1] - 0.05) < 1e-9
assert iv_residual([0.3, None, 0.32]) == [None, None, None]

rows = [("2026-12-28 09:00:10", 100), ("2026-12-28 09:03:00", 105),
        ("2026-12-28 09:04:59", 102), ("2026-12-28 09:05:00", 108),
        ("2026-12-28 09:06:00", None)]
assert candles(rows) == [["2026-12-28 09:00", 100, 105, 100, 102],
                         ["2026-12-28 09:05", 108, 108, 108, 108]]
assert candles([]) == []

# 分價量：增量歸到當下價位；歸零、中斷超過 60 秒、缺值都不計
pv = [("2026-12-28 09:00:00", 10, 100), ("2026-12-28 09:00:01", 10, 105), ("2026-12-28 09:00:02", None, 106),
      ("2026-12-28 09:00:03", 20, 108), ("2026-12-28 09:05:00", 20, 900),
      ("2026-12-28 09:05:01", 999, 0), ("2026-12-28 09:05:02", 14, 2)]  # 999 = 沒成交的離譜報價
assert price_volume(pv, bins=2) == [[10, 15, 7], [15, 20, 3]]
assert price_volume([]) == [] and price_volume(pv[:2]) == []

ladder = [{"offset": 1, "strike": 37500, "call_oi": 900, "put_oi": 0, "call_volume": 900, "put_volume": 0},
          {"offset": 0, "strike": 37450, "call_oi": 100, "put_oi": 100, "call_volume": 100, "put_volume": 100},
          {"offset": -1, "strike": 37400, "call_oi": 0, "put_oi": 100, "put_volume": 100, "call_volume": 0}]
sr = sr_strength(ladder)
assert sr[0][0] == "壓力" and sr[2][0] == "支撐" and sr[0][1] > sr[2][1] > 0
assert sr_strength([]) == []
print("PASS")
