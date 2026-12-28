"""python -m tests.test_engine（在專案根目錄執行，不需要 XQ）。編號對應 PLAN.md 階段 2。"""
import copy
import csv
import sqlite3
import tempfile
import tomllib
import zipfile
from datetime import datetime, timedelta
from pathlib import Path

from collector import run_replay
from engine import Engine
from fetchers.taifex import parse_top
from store import Store

ROOT = Path(__file__).parent.parent
CFG = tomllib.loads((ROOT / "config.toml").read_text(encoding="utf-8"))
CFG["futures"] = {"near": "12", "far": "01"}  # fixture 固定 12 月期，config 換月不該弄壞測試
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
        for wk in ("2", "V"):  # 雙契約：12/7 週一 wed leg=12/9 code2、fri leg=12/11 codeV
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
    for t, vol, w in [((8, 44, 59), 0, 0), ((8, 45), 4, 0), ((9, 0), 4, 1), ((13, 30), 4, 1), ((13, 30, 1), 4, 0),
                      ((13, 45), 4, 0), ((13, 45, 1), 0, 0), ((14, 59, 59), 0, 0), ((15, 0), 4, 0), ((23, 59, 59), 4, 0)]:
        now = at(MON, *t)
        v0, w0 = count(e, "volatility"), count(e, "weighted")
        e.tick(now)
        assert (count(e, "volatility") - v0, count(e, "weighted") - w0) == (vol, w), (t, vol, w)
    for t, vol in [((0, 0), 4), ((5, 0), 4), ((5, 0, 1), 0)]:
        v0 = count(e, "volatility")
        e.tick(at(MON + timedelta(days=1), *t))
        assert count(e, "volatility") - v0 == vol, t

    # 夜盤/開盤前現貨沒值：用前一日加權收盤價當權重基準（週二 08:50 前一日下午 70:30）
    e, _ = make(tmp, fake_quotes(38880))
    e.store.set_daily(MON.date(), "spot_close", 39000)
    e.q["TSE.TW-Price"] = "0"
    e.tick(at(MON + timedelta(days=1), 8, 50))
    assert e.latest["atm"]["price"] == 0.7 * 39000 + 0.3 * 38930, e.latest["atm"]

    # 2-2 中途啟動（10:30）：第一秒就有紀錄，權值股清單當場抓
    e, subs = make(tmp, fake_quotes(38880))
    e.tick(at(MON, 10, 30))
    assert count(e, "volatility") == 4 and count(e, "weighted") == 1  # 雙契約×判斷/自定
    assert "2330.TW-Bid" in subs[-1] and "TX2N12C38900.TF-Bid" in subs[-1] and "TXVN12C38950.TF-Bid" in subs[-1]
    vol = e.store.db.execute("SELECT block, atm, valid_call, valid_put, open_call FROM volatility WHERE contract='週三'").fetchall()
    assert vol[0][:4] == ("判斷價平", 38900.0, 11, 11) and vol[0][4] > 0, vol  # 開盤基準已鎖

    # 2-4 價平跨檔只重掛一次（星期一盤中用現貨：38880→38900，38930→38950）
    q = fake_quotes(38880)
    e, subs = make(tmp, q)
    run(e, at(MON, 10), 3)
    n = len(subs)
    fake_quotes(38930, q)
    run(e, at(MON, 10, 0, 3), 5)
    assert len(subs) == n + 2 and "TX2N12C38950.TF-Bid" in subs[-1] and "TX2N12C38650.TF-Bid" not in subs[-1]
    assert e.legs["wed"]["opt_key"] == (38950, 38950)

    # 2-5 每秒寫入：60 秒 → 波動 240 列（雙契約）、權值股 60 列，序號連續
    e, _ = make(tmp, fake_quotes(38880))
    run(e, at(MON, 10), 60)
    assert count(e, "volatility") == 240 and count(e, "weighted") == 60
    assert [r[0] for r in e.store.db.execute("SELECT seq FROM weighted ORDER BY rowid")] == list(range(1, 61))
    w = e.store.db.execute("SELECT amount, buy, sell, diff FROM weighted LIMIT 1").fetchone()
    assert w[0] == 10 * 2 * 100 * 1000 and w[1] > 0 and w[2] == 0 and w[3] == w[1]
    # 研究資料：每秒 1 列 research + 11 列 option_quote 原始報價，期貨深度與 skew 有存
    assert count(e, "research") == 120 and count(e, "option_quote") == 60 * 22  # 雙契約各一份
    r = e.store.db.execute("SELECT atm, futures, skew, fut_volume, fut_bid_size, weighted_diff "
                           "FROM research WHERE contract='週三' ORDER BY rowid DESC LIMIT 1").fetchone()
    assert r[0] == 38900 and r[1] == 38930 and r[2] is not None and r[3] == 12345 and r[4] == 300 and r[5] > 0, r
    oq = e.store.db.execute("SELECT offset, strike, call_bid, call_price, put_ask FROM option_quote "
                            "WHERE offset = 0 AND contract='週三' ORDER BY rowid DESC LIMIT 1").fetchone()
    assert oq[1] == 38900 and oq[2] is not None and oq[3] == oq[2] and oq[4] is not None, oq

    # 開盤基準：重啟同一天沿用 DB 裡的值
    e2 = Engine(e.cfg, e.store, fake_quotes(39500), lambda s: None)
    e2.tick(at(MON, 11))
    opens = [r[0] for r in e.store.db.execute(
        "SELECT open_call FROM volatility WHERE block='判斷價平' AND contract='週三' ORDER BY rowid")]
    assert len(opens) == 61 and opens[-1] == opens[0], (opens[0], opens[-1])

    # 2-6 CSV：檔名、欄位、時間格式與 v6.1 相同，UTF-8 BOM
    e.task_export_day(at(MON, 14, 15))
    p = Path(tmp) / "csv" / "Volatility_20261207_Day.csv"
    raw = p.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")
    rows = list(csv.reader(raw.decode("utf-8-sig").splitlines()))
    assert rows[0][:4] == ["時間", "契約", "區塊", "價平"] and len(rows[0]) == 16 and len(rows) == 1 + 244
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
            w.writerow([(t0 + timedelta(seconds=s, milliseconds=300)).isoformat(timespec="milliseconds"), "TX2N12C38900.TF-Bid", str(80 + s)])

    def replay():
        st = Store(":memory:")
        st.set_list(MON.date(), TOP)
        run_replay({**CFG, "paths": {"db": ":memory:", "csv_dir": str(Path(tmp) / "r")}}, st, log)
        return st.db.execute("SELECT * FROM volatility ORDER BY rowid").fetchall(), st.db.execute("SELECT * FROM weighted ORDER BY rowid").fetchall()

    a, b = replay(), replay()
    assert a == b and len(a[0]) > 50 and len(a[1]) > 25
    adv = [r[11] for r in a[0] if r[2] == "判斷價平"]
    assert any(x == 1.0 for x in adv)  # Call 委買每秒 +1 → 進退 +1

    # 期貨 28 列全訂 Price+量+深度；雙契約同時收集：
    # 總訂閱（判斷=自定價平）528，自定價平不同時 660（含 PCR 雙契約 88 + 內外盤雙契約 88）
    e, subs = make(tmp, fake_quotes(38880))
    e.tick(at(MON, 10))
    items = subs[-1]
    assert len(items) == 528, len(items)
    assert "FITXN12.TF-TotalVolume" in items and "FITXN12.TF-NWTotalBidSize" in items
    assert "FITX12.TF-TotalVolume" in items and "FITX12.TF-NWTotalBidContract" in items  # 日盤近月也要量與深度
    assert "FICDFN01.TF-Price" in items and "FICDF01.TF-TotalVolume" in items  # 其他商品日盤也要量
    assert "FIQFFN01.TF-NWTotalAskSize" in items and "FITF01.TF-NWTotalBidContract" in items  # 夜盤/遠月深度
    assert not any("-Name" in i or "Each" in i for i in items)
    assert "TX2N12C38900.TF-Price" in items and "TXVN12P38950.TF-Ask" in items  # 雙契約 Bid/Price/Ask 保留
    assert any("-OI" in i for i in items)  # PCR 已開啟，訂量/OI
    assert "TX2N12C38900.TF-InSize" in items and "TXVN12P38950.TF-OutSize" in items  # 內外盤雙契約
    assert "2330.TW-Price" in items  # 台積電現股存表
    cfg2 = copy.deepcopy(e.cfg)
    cfg2["options"]["custom_atm"] = 39500
    e2 = Engine(cfg2, Store(":memory:"), fake_quotes(38880), subs.append, fetch_top=lambda: TOP)
    e2.tick(at(MON, 10))
    assert len(subs[-1]) == 660, len(subs[-1])
    # research 存 spread_atm/skew_norm；PCR 已開啟但假報價無量/OI，ratio 為 None
    r = e.store.db.execute("SELECT spread_atm, spread_abs, skew_norm, pc_vol_ratio FROM research LIMIT 1").fetchone()
    assert r[0] is not None and r[1] == abs(r[0]) and r[2] is not None and r[3] is None, r
    assert e.latest["pcr"]["enabled"] is True

    # PCR 開關開：多訂 44 個 item（判斷價平 11 檔×Call/Put×TotalVolume/OI），
    # 計算/儲存正確；自定區塊不訂量/OI
    q = fake_quotes(38880)
    for wk in ("2", "V"):
        for k in range(38650, 39201, 50):
            q[f"TX{wk}N12C{k}.TF-TotalVolume"], q[f"TX{wk}N12P{k}.TF-TotalVolume"] = "100", "200"
            q[f"TX{wk}N12C{k}.TF-OI"], q[f"TX{wk}N12P{k}.TF-OI"] = "1000", "1500"
            q[f"TX{wk}N12C{k}.TF-InSize"], q[f"TX{wk}N12C{k}.TF-OutSize"] = "30", "70"
            q[f"TX{wk}N12P{k}.TF-InSize"], q[f"TX{wk}N12P{k}.TF-OutSize"] = "80", "20"
    cfg3 = copy.deepcopy(CFG)
    cfg3["research"]["pcr_enabled"] = True
    cfg3["paths"] = {"db": ":memory:", "csv_dir": str(Path(tmp) / "csv")}
    subs3 = []
    e3 = Engine(cfg3, Store(":memory:"), q, subs3.append, fetch_top=lambda: TOP)
    e3.tick(at(MON, 10))
    assert len(subs3[-1]) == 528, len(subs3[-1])  # 雙契約含 PCR 88 + 內外盤 88
    assert e3.latest["pcr"]["volume"]["ratio"] == 2.0 and e3.latest["pcr"]["oi"]["ratio"] == 1.5
    r = e3.store.db.execute("SELECT pc_vol_ratio, pc_oi_ratio, call_volume, put_oi FROM research "
                            "WHERE contract='週三' LIMIT 1").fetchone()
    assert r == (2.0, 1.5, 1100.0, 16500.0), r
    oq = e3.store.db.execute("SELECT call_volume, put_volume, call_oi, put_oi, call_in, call_out, put_in, put_out "
                             "FROM option_quote WHERE offset=0 AND contract='週五'").fetchone()
    assert oq == (100.0, 200.0, 1000.0, 1500.0, 30.0, 70.0, 80.0, 20.0), oq
    # 台積電存表：現股（權值股假報價 100）與期貨日盤代號（假報價未給 FICDF 日盤 → None 不假裝）
    r = e3.store.db.execute("SELECT tsmc_spot, tsmc_fut, adr_usd FROM research LIMIT 1").fetchone()
    assert r == (100.0, None, None), r
    # 內外盤無值降級 log：假報價有值時不警告；拿掉後下一秒警告一次
    assert count(e3, "log", "module='options' AND message LIKE '%內外盤%無值%'") == 0

    # 雙契約換約只滾該 leg：12/23 週三結算 13:45 wed 滾 12/30 code5、fri 仍 12/25 Y
    q = fake_quotes(38880)
    for wk in ("4", "Y", "5"):
        for k in range(38350, 39451, 50):
            q[f"TX{wk}N12C{k}.TF-Bid"], q[f"TX{wk}N12C{k}.TF-Ask"] = "100", "102"
            q[f"TX{wk}N12P{k}.TF-Bid"], q[f"TX{wk}N12P{k}.TF-Ask"] = "100", "102"
            q[f"TX{wk}N12C{k}.TF-Price"] = q[f"TX{wk}N12P{k}.TF-Price"] = "100"
    e, subs = make(tmp, q)
    wed = datetime(2026, 12, 23)
    e.tick(at(wed, 13, 44))
    assert e.legs["wed"]["info"]["code"] == "4" and e.legs["fri"]["info"]["code"] == "Y"
    e.tick(at(wed, 13, 45))
    assert e.legs["wed"]["info"]["expiry"] == "2026-12-30" and e.legs["wed"]["info"]["code"] == "5"
    assert e.legs["fri"]["info"]["expiry"] == "2026-12-28" and e.legs["fri"]["info"]["code"] == "Y"
    assert any("TX5N12" in i for i in subs[-1]) and not any("TX4N12" in i for i in subs[-1])
    assert count(e, "log", "module='contract'") == 1
    assert {r[0] for r in e.store.db.execute("SELECT DISTINCT contract FROM research")} == {"週三", "週五"}

    # 每日研究資料 zip：檔名含日盤日期、內容列數、BOM；補跑不重複、重複執行覆寫同名
    e, _ = make(tmp, fake_quotes(38880))
    run(e, at(MON, 10), 5)              # 週一日盤 5 秒
    run(e, at(MON, 20), 3)              # 週一夜盤 3 秒（同一個交易日檔案）
    tue = MON + timedelta(days=1)
    e.task_export_research(at(tue, 5, 40))
    zpath = Path(tmp) / "export" / "research-2026-12-07.zip"
    assert zpath.exists() and [p.name for p in zpath.parent.iterdir()] == ["research-2026-12-07.zip"]
    with zipfile.ZipFile(zpath) as z:
        assert z.namelist() == ["research.csv", "option_quote.csv"]
        research_csv = z.read("research.csv")
        assert research_csv.startswith(b"\xef\xbb\xbf")
        assert research_csv.decode("utf-8-sig").count("\n") == 1 + 16  # 雙契約每秒 2 列
        assert z.read("option_quote.csv").decode("utf-8-sig").count("\n") == 1 + 8 * 22
    e.task_export_research(at(tue, 5, 40))   # 重複執行：覆寫同名、不多產生
    assert [p.name for p in zpath.parent.iterdir()] == ["research-2026-12-07.zip"]
    # 中途啟動補跑：刪掉檔案後週四才啟動，仍補出週一那份；沒資料的日子不產生
    zpath.unlink()
    e.task_export_research(at(MON + timedelta(days=3), 10))
    assert zpath.exists() and len(list(zpath.parent.iterdir())) == 1
    # config 可關閉
    cfg4 = copy.deepcopy(e.cfg)
    cfg4["research"] = {**cfg4.get("research", {}), "export_enabled": False}
    e4 = Engine(cfg4, e.store, fake_quotes(38880), lambda s: None, fetch_top=lambda: TOP)
    zpath.unlink()
    e4.task_export_research(at(tue, 5, 40))
    assert not zpath.exists()

    # 舊 DB 升級：沒有新欄位的 research/option_quote 開檔時自動補欄位
    old = Path(tmp) / "old.db"
    con = sqlite3.connect(old)
    con.execute("CREATE TABLE research(ts TEXT, contract TEXT, atm REAL, spot REAL, futures REAL, target REAL,"
                " skew REAL, cp_vol REAL, balance_price REAL, balance_strike REAL, fut_volume REAL,"
                " fut_bid_size REAL, fut_ask_size REAL, fut_bid_contract REAL, fut_ask_contract REAL,"
                " weighted_buy REAL, weighted_sell REAL, weighted_diff REAL)")
    con.execute("CREATE TABLE option_quote(ts TEXT, contract TEXT, offset INT, strike REAL, call_bid REAL,"
                " call_price REAL, call_ask REAL, put_bid REAL, put_price REAL, put_ask REAL)")
    con.commit()
    con.close()
    st_old = Store(str(old))
    cols = {r[1] for r in st_old.db.execute("PRAGMA table_info(research)")}
    assert {"spread_atm", "skew_norm", "pc_vol_ratio", "tsmc_spot", "tsmc_fut", "adr_usd",
            "usd_twd", "adr_twd", "adr_premium", "adr_index_points"} <= cols
    oq_cols = {r[1] for r in st_old.db.execute("PRAGMA table_info(option_quote)")}
    assert {"call_oi", "call_in", "call_out", "put_in", "put_out"} <= oq_cols
    st_old.db.close()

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
