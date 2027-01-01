"""python -m tests.test_iv（不需要 XQ）。"""
from datetime import datetime

from calc.iv import bs_price, delta, implied_vol, years_to_expiry

for call in (True, False):
    price = bs_price(39000, 38900, 7 / 365, 0.20, call)
    iv = implied_vol(price, 39000, 38900, 7 / 365, call)
    assert abs(iv - 0.20) < 0.001, (call, iv)
assert implied_vol(1, 39000, 38000, 7 / 365, True) is None  # 低於內含價值
assert 0 < delta(39000, 39000, 7 / 365, 0.2, True) < 1
assert delta(39000, 39000, 7 / 365, 0.2, False) < 0
# 2026-12-21 週一，週三契約剩約 2 天
t = years_to_expiry(datetime(2026, 12, 21, 10, 0), "週三")
assert 2 / 365 < t < 3 / 365, t
# 缺值不炸：期貨價/履約價為 None 時回 None（smile 端點曾因此 500）
assert implied_vol(100, None, 38900, 7 / 365, True) is None
assert implied_vol(None, 39000, 38900, 7 / 365, True) is None
assert delta(None, 39000, 7 / 365, 0.2, True) is None
assert bs_price(None, 38900, 7 / 365, 0.2, True) is None
print("PASS")
