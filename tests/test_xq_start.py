"""python -m tests.test_xq_start（在專案根目錄執行，不需要 XQ）：等 DDE 的輪詢邏輯。"""
from xq_start import check_items, wait_for


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += s


# 第 3 次才有值：回傳該值，只睡 2 次
c, calls = Clock(), iter([None, None, 38880.12])
assert wait_for(lambda: next(calls), 10, 2, c.sleep, c) == 38880.12 and c.t == 4
# 0 是有效報價，不能當成「沒值」
c = Clock()
assert wait_for(lambda: 0.0, 10, 2, c.sleep, c) == 0.0
# 一直沒值：逾時回 None，且不會超過逾時太多
c, n = Clock(), []
assert wait_for(lambda: n.append(1), 10, 2, c.sleep, c) is None and c.t == 10 and len(n) == 6
# on_poll 在沒值時呼叫、例外不中斷等待
c, calls, polls = Clock(), iter([None, None, 1.0]), []
def boom():
    polls.append(1); raise RuntimeError("dialog race")
assert wait_for(lambda: next(calls), 10, 2, c.sleep, c, on_poll=boom) == 1.0 and len(polls) == 2
assert check_items({"futures": {"near": "01"}}) == ["FITX01.TF-Price", "FITXN01.TF-Price"]
print("PASS")
