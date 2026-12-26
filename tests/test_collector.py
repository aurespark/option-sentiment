"""python -m tests.test_collector（在專案根目錄執行，不需要 XQ）：DDE 訂閱失敗重試與看門狗判斷。"""
from datetime import datetime

from collector import RELOGIN_COOLDOWN, Subscriber, relogin_due, run_relogin, stalled
from store import Store


class FakeClient:
    """可指定哪些 item 的 advise/unadvise 先失敗幾次。"""

    def __init__(self):
        self.hconv = object()
        self.values = {}
        self.advise_fail, self.unadvise_fail = {}, {}
        self.advised = set()

    def err(self):
        return "DMLERR=0x400a"

    def request(self, item):
        return self.values.get(item)

    def advise(self, item):
        if self.advise_fail.get(item, 0) > 0:
            self.advise_fail[item] -= 1
            return False
        self.advised.add(item)
        return True

    def unadvise(self, item):
        if self.unadvise_fail.get(item, 0) > 0:
            self.unadvise_fail[item] -= 1
            return False
        self.advised.discard(item)
        return True


def logs(store):
    return store.db.execute("SELECT level, message FROM log ORDER BY rowid").fetchall()


# advise 失敗不算訂成功，retry 後補上；失敗只寫一次 log，成功後寫恢復
c, q, store = FakeClient(), {}, Store(":memory:")
c.values = {"A": "1", "B": "2"}
c.advise_fail = {"B": 1}
sub = Subscriber(c, q, store)
sub({"A", "B"})
assert sub.items == {"A"} and sub.pending == {"B"} and q == {"A": "1", "B": "2"}
sub.retry()
assert sub.items == {"A", "B"} and not sub.pending
assert [lv for lv, _ in logs(store)] == ["WARNING", "INFO"], logs(store)

# unadvise 失敗先留著（還訂著），retry 成功才移除並清掉報價
c.unadvise_fail = {"B": 1}
sub({"A"})
assert sub.items == {"A", "B"} and sub.pending == {"B"} and "B" in q
sub.retry()
assert sub.items == {"A"} and "B" not in q and c.advised == {"A"}

# request 取不到初值：清掉舊值，不拿過期報價當即時值
q["C"] = "舊值"
sub({"A", "C"})
assert "C" not in q and sub.items == {"A", "C"}

# 斷線中只記 wanted；重連 resync 重新訂閱，並清掉不在清單內的舊報價
c.hconv = None
q["ZZZ"] = "舊值"
sub({"A", "D"})
assert sub.items == set() and sub.wanted == {"A", "D"}
c.hconv, c.values["D"] = object(), "4"
sub.resync()
assert sub.items == {"A", "D"} and q["D"] == "4" and "ZZZ" not in q

# 停止中途：不要再做後面的交易（close 會斷開整條對話）
c2, q2 = FakeClient(), {}
c2.values = {k: "1" for k in "ABC"}
sub2 = Subscriber(c2, q2, Store(":memory:"), should_stop=lambda: len(c2.advised) >= 1)
sub2({"A", "B", "C"})
assert len(c2.advised) == 1 and sub2.pending == {"B", "C"}

# 全部 item 都取不到值：寫一次 ERROR 診斷；恢復後寫 INFO
c3, store3 = FakeClient(), Store(":memory:")
sub3 = Subscriber(c3, {}, store3)
sub3({f"I{i}" for i in range(12)})
sub3.retry()  # 已訂成功、沒有 pending，不應重複寫 log
assert [lv for lv, _ in logs(store3)] == ["ERROR"], logs(store3)
c3.values["I0"] = "1"
sub3.resync()
assert [lv for lv, _ in logs(store3)] == ["ERROR", "INFO"], logs(store3)

# 看門狗：交易時段停滯才重連；週末不算；從沒資料也要觸發，但重連後拉長間隔
mon_10am = datetime(2026, 12, 7, 10, 0)    # 星期一
sat_2am = datetime(2026, 12, 12, 2, 0)     # 星期六凌晨（週五夜盤延續）
sun_10am = datetime(2026, 12, 13, 10, 0)   # 星期日
assert stalled(mon_10am, 1000, 900, 0)             # 100 秒沒資料
assert not stalled(mon_10am, 1000, 990, 0)         # 只停 10 秒
assert stalled(mon_10am, 1000, None, 0, connected_since=900)       # 連上 100 秒從沒資料（XQ 不給值）
assert not stalled(mon_10am, 1000, None, 0, connected_since=990)   # 剛連上，先等
assert not stalled(mon_10am, 1000, 900, 950, connected_since=960)  # 看門狗已重連、之後沒新資料
assert stalled(mon_10am, 2000, 900, 950, connected_since=960)      # 隔了 10 分鐘仍沒資料 → 再試
assert stalled(mon_10am, 2000, 1900, 950)          # 資料恢復後又停滯 → 再觸發
assert stalled(sat_2am, 1000, 900, 0)
assert not stalled(sun_10am, 1000, 900, 0)
assert not stalled(datetime(2026, 12, 7, 14, 0), 1000, 900, 0)  # 日夜盤之間
assert not stalled(datetime(2026, 12, 25, 10, 0), 1000, 900, 0)  # 休市日盤不觸發
assert not stalled(datetime(2026, 12, 25, 16, 0), 1000, 900, 0)  # 休市當晚無夜盤
assert stalled(datetime(2026, 12, 25, 2, 0), 1000, 900, 0)       # 12/24 夜盤尾段照常判斷

# 自動重新登入判斷：沒帳密不試、冷卻內不試、冷卻過了才試
assert not relogin_due(10000, 0, False)
assert relogin_due(10000, 0, True)
assert not relogin_due(10000, 10000 - RELOGIN_COOLDOWN + 1, True)
assert relogin_due(10000, 10000 - RELOGIN_COOLDOWN, True)
# run_relogin 結果寫 log、例外不往外拋（不可弄死 collector）
s4 = Store(":memory:")
run_relogin(s4, login_fn=lambda: True, dismiss_fn=lambda: False)
run_relogin(s4, login_fn=lambda: False, dismiss_fn=lambda: True)
run_relogin(s4, login_fn=lambda: (_ for _ in ()).throw(RuntimeError("no window")), dismiss_fn=lambda: False)
assert [lv for lv, _ in logs(s4)] == ["INFO", "WARNING", "WARNING", "ERROR"], logs(s4)
print("PASS")
