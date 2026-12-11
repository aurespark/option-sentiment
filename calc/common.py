import math
from decimal import ROUND_HALF_UP, Decimal


def parse_number(v):
    """對應 VBA TryGetNumber：XQ 原始值 → float；無效（None、''、'-'、'--'、#N/A 等）回傳 None。0 是有效值。"""
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v) if math.isfinite(v) else None
    s = str(v).strip().replace(",", "")
    if s in ("", "-", "--"):
        return None
    try:
        x = float(s)
    except ValueError:
        return None
    return x if math.isfinite(x) else None


def round_to_strike(price, step=50):
    """與 Excel ROUND 相同（四捨五入、遠離 0）；Python round() 是銀行家捨入，剛好一半時會差一檔。"""
    if step <= 0:
        step = 50
    return int((Decimal(str(price)) / step).quantize(Decimal(1), ROUND_HALF_UP)) * step
