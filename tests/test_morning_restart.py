"""python -m tests.test_morning_restart（不需要 XQ）：時間護欄與步驟順序/失敗處理。"""
from datetime import datetime

from morning_restart import in_window, run

# 護欄邊界：05:10 含、08:30 不含、收資料時段擋下
assert in_window(datetime(2026, 12, 24, 5, 10))
assert in_window(datetime(2026, 12, 24, 7, 30))
assert not in_window(datetime(2026, 12, 24, 5, 9))
assert not in_window(datetime(2026, 12, 24, 8, 30))
assert not in_window(datetime(2026, 12, 24, 10, 0))
assert not in_window(datetime(2026, 12, 24, 22, 0))


def fake(up_seq, shutdown_ret=True, relogin_rc=0):
    """up_seq：is_up 依序回傳值（用完重複最後一個）；回 (deps, calls)。"""
    calls, seq = [], list(up_seq)

    def is_up():
        calls.append("is_up")
        return seq.pop(0) if len(seq) > 1 else seq[0]

    deps = dict(
        log=lambda m: calls.append(("log", m)),
        shutdown=lambda: calls.append("shutdown") or shutdown_ret,
        is_up=is_up,
        relogin=lambda: calls.append("relogin") or relogin_rc,
        start=lambda: calls.append("start"),
        wait=lambda pred, timeout: pred(),  # 不睡，立刻判一次
    )
    return deps, calls


# 時段外：什麼都不做、回 0
deps, calls = fake([True])
assert run(now=datetime(2026, 12, 24, 10, 0), **deps) == 0
assert [c for c in calls if isinstance(c, str)] == []

# 正常流程：shutdown → 等停（is_up False）→ relogin → start → 等起（is_up True）
deps, calls = fake([False, True])
assert run(now=datetime(2026, 12, 24, 7, 30), **deps) == 0
assert [c for c in calls if isinstance(c, str)] == ["shutdown", "is_up", "relogin", "start", "is_up"]

# collector 沒在跑：shutdown 連不上也照走
deps, calls = fake([False, True], shutdown_ret=False)
assert run(now=datetime(2026, 12, 24, 7, 30), **deps) == 0
assert "start" in calls

# 舊程式停不掉：不啟動新的、回非 0（避免雙訂閱）
deps, calls = fake([True])
assert run(now=datetime(2026, 12, 24, 7, 30), **deps) == 4
assert "relogin" not in calls and "start" not in calls

# XQ 登入未確認：仍啟動 api.py，但 exit code 非 0 不假裝成功
deps, calls = fake([False, True], relogin_rc=2)
assert run(now=datetime(2026, 12, 24, 7, 30), **deps) == 2
assert "start" in calls

# 新程式起不來：回非 0
deps, calls = fake([False])
assert run(now=datetime(2026, 12, 24, 7, 30), **deps) == 5

# 休市日早上：不重啟、回 0（2026-12-25 行憲紀念日、2027-01-01 元旦）
for d in (datetime(2026, 12, 25, 7, 30), datetime(2027, 1, 1, 7, 30)):
    deps, calls = fake([True])
    assert run(now=d, **deps) == 0
    assert [c for c in calls if isinstance(c, str)] == []

# --force 繞過護欄（仍走正常 shutdown 順序）
deps, calls = fake([False, True])
assert run(force=True, now=datetime(2026, 12, 24, 10, 0), **deps) == 0
assert [c for c in calls if isinstance(c, str)][0] == "shutdown"

print("PASS")
