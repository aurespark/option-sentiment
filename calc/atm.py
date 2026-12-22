"""價平判斷（對應 modOptionquotes）。

weights 權重表（對應 Option_data!O3:S4 週三、O7:S8 週五），每列星期一到星期五 5 格，例如：
    {"wed": {"am": ["60:40", ...], "pm": [...]}, "fri": {"am": [...], "pm": [...]}}
"""
from datetime import time

from .common import parse_number

SPOT_START, SPOT_END = time(9), time(13, 45)  # 指定日在這段用現貨算價平
MORNING_END = time(12)  # 權重表早/午分界
DAY_START, DAY_END = time(8, 45), time(13, 45)  # 備援價格的日盤判斷


def is_friday_contract(text):
    s = str(text).strip()
    return any(k in s for k in ("週五", "周五", "五")) or "fri" in s.lower() or s == "5"


def parse_weight(text):
    """'60:40' → (0.6, 0.4)；'現貨'/'現' → (1, 0)；'期貨'/'期' → (0, 1)；無法解析 → (0, 0)。"""
    s = str(text or "").replace(" ", "").replace("　", "").replace("：", ":").replace("%", "")
    if s in ("現貨", "現"):
        return 1.0, 0.0
    if s in ("期貨", "期"):
        return 0.0, 1.0
    parts = s.split(":")
    if len(parts) == 2:
        a, b = parse_number(parts[0]), parse_number(parts[1])
        if a is not None and b is not None and a + b > 0:
            return a / (a + b), b / (a + b)
    return 0.0, 0.0


def _is_spot_day(friday, dt):
    # 週三契約：一二三；週五契約：四五
    return dt.isoweekday() in ((4, 5) if friday else (1, 2, 3))


def _day_index(isoweekday):
    # 星期一=0 … 星期五=4；週末用星期五（同 VBA GetWeightColumnByWeekday 的 Case Else）
    return isoweekday - 1 if isoweekday <= 5 else 4


def should_use_spot(friday, now):
    return SPOT_START <= now.time() <= SPOT_END and _is_spot_day(friday, now)


def fallback_price(spot, futures, now):
    # 日盤優先現貨，其他時段優先期貨
    if DAY_START <= now.time() <= DAY_END:
        return spot if spot > 0 else futures
    return futures if futures > 0 else spot


def target_price(contract, spot, futures, weights, now):
    """回傳 (價平判斷用價格, 模式, 權重文字)。模式：自動現貨 / 目前權重 / 前一日下午權重。"""
    spot, futures = parse_number(spot) or 0.0, parse_number(futures) or 0.0
    if spot <= 0 and futures <= 0:
        raise ValueError("無法取得有效現貨或期貨價格")
    friday = is_friday_contract(contract)

    if should_use_spot(friday, now) and spot > 0:
        return spot, "自動現貨", "現貨"

    table = weights["fri" if friday else "wed"]
    # 待討論 D-2（PLAN.md）：照 VBA，夜盤過 00:00 會改用隔天上午那格
    text = table["am" if now.time() < MORNING_END else "pm"][_day_index(now.isoweekday())]
    mode = "目前權重"
    # 現貨日 09:00 前現貨還沒開，目前格若含現貨就改用前一交易日下午的權重
    if _is_spot_day(friday, now) and now.time() < SPOT_START and parse_weight(text)[0] > 0:
        prev = now.isoweekday() - 1 if now.isoweekday() > 1 else 5
        text, mode = table["pm"][_day_index(prev)], "前一日下午權重"

    sw, fw = parse_weight(text)
    # 08:45-09:00 現貨未開（spot=0）時權重含現貨會把目標價拉低（例 70:30 → 只剩期貨 30%），缺一邊就全用另一邊
    if spot <= 0 and futures > 0:
        sw, fw = 0.0, 1.0
    elif futures <= 0 and spot > 0:
        sw, fw = 1.0, 0.0
    price = spot * sw + futures * fw
    if (sw == 0 and fw == 0) or price <= 0:
        price = fallback_price(spot, futures, now)  # VBA 在這裡不改模式文字，照搬
    return price, mode, text


def strike_ladder(atm, step=50, levels=11):
    """由低到高的履約價，價平在正中間（對應 FillOptionQuoteBlock）。"""
    half = (levels - 1) // 2
    return [atm + (i - half) * step for i in range(levels)]


def option_symbol(week_code, month, cp, strike):
    """TX{週代號}N{月}{C/P}{履約價}.TF，例：TX4N12C38900.TF、TXXN12P38900.TF。"""
    return f"TX{week_code}N{int(month):02d}{cp}{strike}.TF"
