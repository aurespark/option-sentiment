"""Black-Scholes IV 反解與 Delta（歐式、無股息，期貨價當標的）。

shortcut: 利率固定 1.5%、到期以星期×契約 proxy 推算，假日順延會錯；
IV 只作微笑形狀與異常檔位監控，不作定價依據。
"""
import math
from datetime import datetime, time, timedelta

RATE = 0.015


def _ncdf(x):
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def bs_price(s, k, t, sigma, call=True, r=RATE):
    if s is None or k is None or t is None or sigma is None or s <= 0 or k <= 0 or t <= 0 or sigma <= 0:
        return None
    d1 = (math.log(s / k) + (r + sigma ** 2 / 2) * t) / (sigma * math.sqrt(t))
    d2 = d1 - sigma * math.sqrt(t)
    if call:
        return s * _ncdf(d1) - k * math.exp(-r * t) * _ncdf(d2)
    return k * math.exp(-r * t) * _ncdf(-d2) - s * _ncdf(-d1)


def implied_vol(price, s, k, t, call=True, r=RATE):
    """二分法反解；價格低於內含價值或無解回 None。"""
    if price is None or s is None or k is None or t is None or price <= 0 or s <= 0 or k <= 0 or t <= 0:
        return None
    intrinsic = max(s - k, 0) if call else max(k - s, 0)
    if price <= intrinsic:
        return None
    lo, hi = 0.01, 3.0
    if bs_price(s, k, t, hi, call, r) < price:
        return None
    for _ in range(60):
        mid = (lo + hi) / 2
        if bs_price(s, k, t, mid, call, r) < price:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def delta(s, k, t, sigma, call=True, r=RATE):
    if not sigma or s is None or k is None or t is None or s <= 0 or k <= 0 or t <= 0:
        return None
    d1 = (math.log(s / k) + (r + sigma ** 2 / 2) * t) / (sigma * math.sqrt(t))
    return _ncdf(d1) if call else _ncdf(d1) - 1


def years_to_expiry(now, contract):
    """週三契約到期週三 13:30、週五契約到期週五 13:30；已過則推到下週。
    shortcut: 假日順延未處理。"""
    weekday = 2 if contract == "週三" else 4
    days = (weekday - now.weekday()) % 7
    expiry = datetime.combine(now.date() + timedelta(days=days), time(13, 30))
    if expiry <= now:
        expiry += timedelta(days=7)
    return max((expiry - now).total_seconds(), 3600) / (365 * 86400)
