"""python -m tests.test_engine（在專案根目錄執行，不需要 XQ）。編號對應 PLAN.md 階段 2。"""
import csv
import tempfile
import tomllib
from datetime import datetime, timedelta
from pathlib import Path

from collector import run_replay
from engine import Engine
from fetchers.taifex import parse_top
from store import Store

ROOT = Path(__file__).parent.parent
CFG = tomllib.loads((ROOT / "config.toml").read_text(encoding="utf-8"))
TOP = parse_top((ROOT / "tests/fixtures/taifex_top.html").read_text(encoding="utf-8"))
MON = datetime(2026, 12, 7)  # 星期一：週三契約 09:00–13:45 用現貨算價平


def at(day, hh, mm=0, ss=0):
    return day.replace(hour=hh, minute=mm, second=ss)


def fake_quotes(spot, quotes=None):
    """價平附近 ±10 檔都給報價；權值股成交價=委賣價（算買進）。"""
    q = quotes if quotes is not None else {}
    q.update({"TSE.TW-Price": str(spot), "FITXN12.TF-Price": str(spot + 50),
              "FITXN12.TF-TotalVolume": "12345", "FITXN12.TF-NWTotalBidSize": "300",
              "FITXN12.TF-NWTotalAskSize": "280", "FITXN12.TF-NWTotalBidContract": "40",
              "FITXN12.TF-NWTotalAskContract": "38"})
    for k in range(int(spot) // 50 * 50 - 500, int(spot) // 50 * 50 + 550, 50):
        for wk in ("4",):
            q[f"TX{wk}N12C{k}.TF-Bid"], q[f"TX{wk}N12C{k}.TF-Ask"] = str(max(1, spot - k + 100)), str(max(2, spot - k + 102))
            q[f"TX{wk}N12P{k}.TF-Bid"], q[f"TX{wk}N12P{k}.TF-Ask"] = str(max(1, k - spot + 100)), str(max(2, k - spot + 102))
            q[f"TX{wk}N12C{k}.TF-Price"] = q[f"TX{wk}N12C{k}.TF-Bid"]
            q[f"TX{wk}N12P{k}.TF-Price"] = q[f"TX{wk}N12P{k}.TF-Bid"]
    for code, _, _ in TOP:
        q.update({f"{code}.TW-Bid": "99", f"{code}.TW-Ask": "100", f"{code}.TW-Price": "100",
                  f"{code}.TW-TotalVolume": "5000", f"{code}.TW-Volume": "2"})
    return q


def make(tmp, quotes, csv_dir=None):
    cfg = {**CFG, "paths": {"db": ":memory:", "csv_dir": str(csv_dir or Path(tmp) / "csv")}}
    subs = []
    e = Engine(cfg, Store(":memory:"), quotes, subs.append, fetch_top=lambda: TOP)
    return e, subs


def count(e, table, where="1"):
    return e.store.db.execute(f"SELECT COUNT(*) FROM {table} WHERE {where}").fetchone()[0]


def run(e, start, seconds):
    for i in range(seconds):
        e.tick(start + timedelta(seconds=i))


with tempfile.TemporaryDirectory() as tmp:
    # 2-1 排程：每個任務每天只跑一次；中途啟動會補跑已過時間的任務
    e, _ = make(tmp, fake_quotes(38880))
    calls = []
    for name in ("export_night", "premarket", "spot_close", "export_day"):
        setattr(e, f"task_{name}", lambda now, n=name: calls.append((now.date(), n)))
    run(e, at(MON, 7, 59, 58), 4)
    assert calls == [(MON.date(), "export_night"), (MON.date(), "premarket")], calls  # 07:59:58 啟動補跑 05:30
    run(e, at(MON, 14, 14, 59), 3)
    run(e, at(MON, 14, 20), 2)
    assert [n for _, n in calls] == ["export_night", "premarket", "spot_close", "export_day"], calls
    run(e, at(MON + timedelta(days=1), 5, 30), 1)
    assert calls[-1] == ((MON + timedelta(days=1)).date(), "export_night")

    # 記錄時段：波動 08:45–13:45、15:00–05:00；權值股 09:00–13:30
    e, _ = make(tmp, fake_quotes(38880))
    for t, vol, w in [((8, 44, 59), 0, 0), ((8, 45), 2, 0), ((9, 0), 2, 1), ((13, 30), 2, 1), ((13, 30, 1), 2, 0),
                      ((13, 45), 2, 0), ((13, 45, 1), 0, 0), ((14, 59, 59), 0, 0), ((15, 0), 2, 0), ((23, 59, 59), 2, 0)]:
        now = at(MON, *t)
        v0, w0 = count(e, "volatility"), count(e, "weighted")
        e.tick(now)
        assert (count(e, "volatility") - v0, count(e, "weighted") - w0) == (vol, w), (t, vol, w)
    for t, vol in [((0, 0), 2), ((5, 0), 2), ((5, 0, 1), 0)]:
        v0 = count(e, "volatility")
        e.tick(at(MON + timedelta(days=1), *t))
        assert count(e, "volatility") - v0 == vol, t

    # 2-2 中途啟動（10:30）：第一秒就有紀錄，權值股清單當場抓
    e, subs = make(tmp, fake_quotes(38880))
    e.tick(at(MON, 10, 30))
    assert count(e, "volatility") == 2 and count(e, "weighted") == 1
    assert "2330.TW-Bid" in subs[-1] and "TX4N12C38900.TF-Bid" in subs[-1]
    vol = e.store.db.execute("SELECT block, atm, valid_call, valid_put, open_call FROM volatility").fetchall()
    assert vol[0][:4] == ("判斷價平", 38900.0, 11, 11) and vol[0][4] > 0, vol  # 開盤基準已鎖

    # 2-4 價平跨檔只重掛一次（星期一盤中用現貨：38880→38900，38930→38950）
    q = fake_quotes(38880)
    e, subs = make(tmp, q)
    run(e, at(MON, 10), 3)
    n = len(subs)
    fake_quotes(38930, q)
    run(e, at(MON, 10, 0, 3), 5)
    assert len(subs) == n + 1 and "TX4N12C38950.TF-Bid" in subs[-1] and "TX4N12C38650.TF-Bid" not in subs[-1]
    assert e.opt_key == (38950, 38950)

    # 2-5 每秒寫入：60 秒 → 波動 120 列、權值股 60 列，序號連續
    e, _ = make(tmp, fake_quotes(38880))
    run(e, at(MON, 10), 60)
    assert count(e, "volatility") == 120 and count(e, "weighted") == 60
    assert [r[0] for r in e.store.db.execute("SELECT seq FROM weighted ORDER BY rowid")] == list(range(1, 61))
    w = e.store.db.execute("SELECT amount, buy, sell, diff FROM weighted LIMIT 1").fetchone()
    assert w[0] == 10 * 2 * 100 * 1000 and w[1] > 0 and w[2] == 0 and w[3] == w[1]
    # 研究資料：每秒 1 列 research + 11 列 option_quote 原始報價，期貨深度與 skew 有存
    assert count(e, "research") == 60 and count(e, "option_quote") == 60 * 11
    r = e.store.db.execute("SELECT atm, futures, skew, fut_volume, fut_bid_size, weighted_diff "
                           "FROM research ORDER BY rowid DESC LIMIT 1").fetchone()
    assert r[0] == 38900 and r[1] == 38930 and r[2] is not None and r[3] == 12345 and r[4] == 300 and r[5] > 0, r
    oq = e.store.db.execute("SELECT offset, strike, call_bid, call_price, put_ask FROM option_quote "
                            "WHERE offset = 0 ORDER BY rowid DESC LIMIT 1").fetchone()
    assert oq[1] == 38900 and oq[2] is not None and oq[3] == oq[2] and oq[4] is not None, oq

    # 開盤基準：重啟同一天沿用 DB 裡的值
    e2 = Engine(e.cfg, e.store, fake_quotes(39500), lambda s: None)
    e2.tick(at(MON, 11))
    opens = [r[0] for r in e.store.db.execute("SELECT open_call FROM volatility WHERE block='判斷價平' ORDER BY rowid")]
    assert len(opens) == 61 and opens[-1] == opens[0], (opens[0], opens[-1])

    # 2-6 CSV：檔名、欄位、時間格式與 v6.1 相同，UTF-8 BOM
    e.task_export_day(at(MON, 14, 15))
    p = Path(tmp) / "csv" / "Volatility_20261207_Day.csv"
    raw = p.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")
    rows = list(csv.reader(raw.decode("utf-8-sig").splitlines()))
    assert rows[0][:4] == ["時間", "契約", "區塊", "價平"] and len(rows[0]) == 16 and len(rows) == 1 + 122
    assert rows[1][0] == "2026/12/07 10:00:00" and rows[1][2] == "判斷價平"
    wrows = list(csv.reader((Path(tmp) / "csv" / "Weighted_stock_20261207_Day.csv").read_text(encoding="utf-8-sig").splitlines()))
    assert wrows[0][-1] == "秒Key" and wrows[1][-1] == "20261207100000" and len(wrows) == 1 + 61

    # 2-7 匯出失敗：寫 log、DB 資料不刪
    blocker = Path(tmp) / "not_a_dir"
    blocker.write_text("x")
    e, _ = make(tmp, fake_quotes(38880), csv_dir=blocker)
    run(e, at(MON, 14, 14, 58), 3)
    e.store.db.execute("INSERT INTO volatility(ts) VALUES('2026-12-07 10:00:00')")
    e.done.discard((MON.date(), "export_day"))
    e.tick(at(MON, 14, 16))
    assert count(e, "log", "module='export_day' AND level='ERROR'") == 1 and count(e, "volatility") >= 1

    # 2-8 重播：同一份 DDE 紀錄重播兩次，結果完全相同
    log = Path(tmp) / "dde.csv"
    with open(log, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["recv_time", "item", "value"])
        t0 = at(MON, 10)
        for i, (item, v) in enumerate(sorted(fake_quotes(38880).items())):
            w.writerow([(t0 + timedelta(milliseconds=5 * i)).isoformat(timespec="milliseconds"), item, v])
        for s in range(1, 30):
            w.writerow([(t0 + timedelta(seconds=s, milliseconds=300)).isoformat(timespec="milliseconds"), "TX4N12C38900.TF-Bid", str(80 + s)])

    def replay():
        st = Store(":memory:")
        st.set_list(MON.date(), TOP)
        run_replay({**CFG, "paths": {"db": ":memory:", "csv_dir": str(Path(tmp) / "r")}}, st, log)
        return st.db.execute("SELECT * FROM volatility ORDER BY rowid").fetchall(), st.db.execute("SELECT * FROM weighted ORDER BY rowid").fetchall()

    a, b = replay(), replay()
    assert a == b and len(a[0]) > 50 and len(a[1]) > 25
    adv = [r[11] for r in a[0] if r[2] == "判斷價平"]
    assert any(x == 1.0 for x in adv)  # Call 委買每秒 +1 → 進退 +1

# 終端機管道斷掉（WinError 233）時，log 仍寫進 DB、不拋例外
import sys


class BrokenPipe:
    def write(self, s):
        raise OSError(233, "管道的另一端上無任何處理程序")

    def flush(self):
        raise OSError(233, "管道的另一端上無任何處理程序")


st, out = Store(":memory:"), sys.stdout
sys.stdout = BrokenPipe()
try:
    st.log("t", "INFO", "x")
finally:
    sys.stdout = out
assert st.db.execute("SELECT COUNT(*) FROM log").fetchone()[0] == 1

print("PASS")
