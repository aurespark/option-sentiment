"""產生當期 DDE item 清單（對應 v6.1 的 Config 設定）。

以 items_v6.1.txt 為底：
  - 股票、指數：原樣保留
  - 期貨：舊近月/遠月換成 --fut-month / --fut-next
  - 選擇權：依價平重新產生週三、週五契約各 --levels 檔（Bid/Price/Ask）

範例（2026-12 第 4 週週三、第 3 週週五）：
  python make_items.py --fut-month 12 --fut-next 01 --opt-month 12 --wed-code 4 --fri-code X
  不給 --atm 時，會向 XQ 以 DDE 取 TSE.TW-Price 當價平（XQ 須已開啟）。
"""
import argparse
import re

from calc.atm import option_symbol, strike_ladder
from calc.common import round_to_strike

OLD_NEAR, OLD_NEXT = "08", "09"  # items_v6.1.txt 裡的近月/遠月
FUT_RE = re.compile(r"^(FI[A-Z]+?N?)(\d\d)(\.TF-.+)$")
OPT_RE = re.compile(r"^TX\w+N\d\d[CP]\d+\.TF-")


def option_items(code, month, atm, step, levels):
    return [
        f"{option_symbol(code, month, cp, k)}-{field}"
        for k in strike_ladder(atm, step, levels)
        for cp in "CP"
        for field in ("Bid", "Price", "Ask")
    ]


def convert(base, fut_month, fut_next):
    out = []
    for it in base:
        if OPT_RE.match(it):
            continue
        m = FUT_RE.match(it)
        if m:
            month = {OLD_NEAR: fut_month, OLD_NEXT: fut_next}.get(m.group(2))
            if month is None:
                raise ValueError(f"未知月份：{it}")
            it = m.group(1) + month + m.group(3)
        out.append(it)
    return list(dict.fromkeys(out))  # 去重、保留順序


def month2(s):
    if not re.fullmatch(r"\d{1,2}", s) or not 1 <= int(s) <= 12:
        raise argparse.ArgumentTypeError(f"月份要是 1–12：{s}")
    return f"{int(s):02d}"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", default="items_v6.1.txt")
    ap.add_argument("--out", default="items_current.txt")
    ap.add_argument("--fut-month", type=month2, required=True, help="期貨近月，如 12")
    ap.add_argument("--fut-next", type=month2, required=True, help="期貨遠月，如 01")
    ap.add_argument("--opt-month", type=month2, required=True, help="週選月份，如 12")
    ap.add_argument("--wed-code", required=True, help="週三週選代號（v6.1 Config!B12），如 4")
    ap.add_argument("--fri-code", required=True, help="週五週選代號（v6.1 Config!B15），如 X")
    ap.add_argument("--atm", type=float, help="價平基準；省略則向 XQ 取 TSE.TW-Price")
    ap.add_argument("--step", type=int, default=50)
    ap.add_argument("--levels", type=int, default=11)
    ap.add_argument("--service", default="XQCTS")  # 中信版 XQ；v6.1 原本是 XQFAP
    a = ap.parse_args()

    atm = a.atm
    if atm is None:
        from dde import DdeClient
        c = DdeClient(a.service, "Quote", lambda *_: None)
        try:
            if not c.connect():
                ap.error(f"連不到 {a.service}|Quote，請開 XQ 或改用 --atm")
            v = c.request("TSE.TW-Price")
        finally:
            c.close()
        try:
            atm = float(v.replace(",", ""))
        except (AttributeError, ValueError):
            ap.error(f"TSE.TW-Price 取得的值無法解析：{v!r}，請改用 --atm")
    strike = round_to_strike(atm, a.step)

    with open(a.base, encoding="utf-8") as f:
        base = [s.strip() for s in f if s.strip()]
    items = convert(base, a.fut_month, a.fut_next)
    items += option_items(a.wed_code, a.opt_month, strike, a.step, a.levels)
    items += option_items(a.fri_code, a.opt_month, strike, a.step, a.levels)

    with open(a.out, "w", encoding="utf-8") as f:
        f.write("\n".join(items) + "\n")
    print(f"價平 {atm} → {strike}；共 {len(items)} 個 item → {a.out}")
    print(f"  週三：TX{a.wed_code}N{a.opt_month}C{strike}.TF  週五：TX{a.fri_code}N{a.opt_month}C{strike}.TF  期貨：FITXN{a.fut_month}.TF / FITXN{a.fut_next}.TF")


if __name__ == "__main__":
    main()
