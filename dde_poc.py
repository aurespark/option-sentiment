"""階段 0：DDE PoC。以 ctypes 呼叫 Windows DDEML，對 XQ 做 advise 熱連結並記錄每筆更新。

用法：
  python dde_poc.py TSE.TW-Price 2330.TW-Price               # 指定 item
  python dde_poc.py --items-file items_v6.1.txt --duration 300 # 全量
  python dde_poc.py --request TSE.TW-Price                     # 只做一次 request（測試 0-2）
  python dde_poc.py --swap-after 30 --swap-file new.txt A-Bid  # 30 秒後退訂原 item、改訂 new.txt（測試 0-6）
輸出：CSV（收到時間, item, 值），每 10 秒印統計；XQ 斷線時每 5 秒自動重連並重新訂閱（測試 0-7）。
"""
import argparse
import csv
import sys
import time
from datetime import datetime

from dde import DdeClient


def read_items(path):
    with open(path, encoding="utf-8") as f:
        return [s.strip() for s in f if s.strip() and not s.startswith("#")]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("items", nargs="*")
    ap.add_argument("--items-file")
    ap.add_argument("--service", default="XQCTS")  # 中信版 XQ；v6.1 原本是 XQFAP
    ap.add_argument("--topic", default="Quote")
    ap.add_argument("--duration", type=float, default=60, help="秒；0 = 直到 Ctrl+C")
    ap.add_argument("--out", default=f"dde_log_{datetime.now():%Y%m%d_%H%M%S}.csv")
    ap.add_argument("--request", action="store_true", help="只做一次 request 後結束")
    ap.add_argument("--swap-after", type=float)
    ap.add_argument("--swap-file")
    a = ap.parse_args()

    items = a.items + (read_items(a.items_file) if a.items_file else [])
    if not items:
        ap.error("請給 item 或 --items-file")
    if (a.swap_after is None) != (a.swap_file is None):
        ap.error("--swap-after 與 --swap-file 要一起給")

    f = w = None
    seen, total = {}, 0

    def on_data(item, value):
        nonlocal total
        total += 1
        seen[item] = seen.get(item, 0) + 1
        w.writerow([datetime.now().isoformat(timespec="milliseconds"), item, value])

    c = DdeClient(a.service, a.topic, on_data)
    try:
        if not c.connect():
            sys.exit(f"連線 {a.service}|{a.topic} 失敗（{c.err()}）。XQ 是否已開啟並登入？")
        print(f"已連線 {a.service}|{a.topic}")

        if a.request:
            for it in items:
                print(f"{it} = {c.request(it)!r}")
            return

        f = open(a.out, "w", newline="", encoding="utf-8-sig")
        w = csv.writer(f)
        w.writerow(["recv_time", "item", "value"])

        def subscribe(lst):
            bad = [it for it in lst if not c.advise(it)]
            print(f"advise {len(lst) - len(bad)}/{len(lst)} 成功" + (f"，失敗：{bad[:20]}{' ...' if len(bad) > 20 else ''}" if bad else ""))

        subscribe(items)
        start = last_stat = last_retry = time.monotonic()
        swapped = False
        while not a.duration or time.monotonic() - start < a.duration:
            c.pump()
            now = time.monotonic()
            if c.hconv is None and now - last_retry >= 5:
                last_retry = now
                print(f"{datetime.now():%H:%M:%S} 斷線，嘗試重連...")
                if c.connect():
                    subscribe(items)
            if a.swap_after is not None and not swapped and now - start >= a.swap_after:
                swapped = True
                stopped = sum(c.unadvise(it) for it in items)
                print(f"退訂 {stopped}/{len(items)}")
                items = read_items(a.swap_file)
                subscribe(items)
            if now - last_stat >= 10:
                last_stat = now
                f.flush()
                print(f"{datetime.now():%H:%M:%S} 更新 {total} 筆；有更新的 item {len(seen)}/{len(items)}")
            time.sleep(0.005)
    except KeyboardInterrupt:
        pass
    finally:
        c.close()
        if f:
            f.close()

    silent = [it for it in items if it not in seen]
    print(f"結束。總更新 {total} 筆，紀錄：{a.out}")
    if silent:
        print(f"期間沒有收到更新的 item（{len(silent)}）：{silent[:20]}{' ...' if len(silent) > 20 else ''}")


if __name__ == "__main__":
    main()
