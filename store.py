"""SQLite 儲存與 CSV 匯出（取代 v6.1 的 Volatility / Weighted_stock / Log 工作表與 modCsvExport）。
與 VBA 不同：匯出後不清除資料，全部保留在 DB。"""
import csv
import io
import os
import sqlite3
import zipfile
from datetime import datetime
from pathlib import Path

TS = "%Y-%m-%d %H:%M:%S"
SCHEMA = """
CREATE TABLE IF NOT EXISTS volatility(
    ts TEXT, contract TEXT, block TEXT, atm REAL, call_vol REAL, put_vol REAL, cp_vol REAL,
    atm_call REAL, atm_put REAL, open_call REAL, open_put REAL,
    call_adv REAL, put_adv REAL, adv_diff REAL, valid_call INT, valid_put INT);
CREATE INDEX IF NOT EXISTS ix_volatility_ts ON volatility(ts);
CREATE TABLE IF NOT EXISTS vol_strike(
    ts TEXT, contract TEXT, offset INT, strike REAL, call_vol REAL, put_vol REAL, call_adv REAL, put_adv REAL);
CREATE INDEX IF NOT EXISTS ix_vol_strike_ts ON vol_strike(ts);
CREATE TABLE IF NOT EXISTS market(ts TEXT, spot REAL, futures REAL, target REAL);  -- 波動記錄時段每秒一列，驗證平衡價用
CREATE INDEX IF NOT EXISTS ix_market_ts ON market(ts);
CREATE TABLE IF NOT EXISTS weighted(
    ts TEXT, seq INT, total_vol REAL, instant_vol REAL, amount REAL, buy REAL, sell REAL, diff REAL);
CREATE INDEX IF NOT EXISTS ix_weighted_ts ON weighted(ts);
CREATE TABLE IF NOT EXISTS weighted_list(date TEXT, rank INT, code TEXT, name TEXT, share REAL, PRIMARY KEY(date, rank));
CREATE TABLE IF NOT EXISTS opening(date TEXT, contract TEXT, judge_call REAL, judge_put REAL, custom_call REAL, custom_put REAL, PRIMARY KEY(date, contract));
CREATE TABLE IF NOT EXISTS daily(date TEXT, key TEXT, value REAL, PRIMARY KEY(date, key));
CREATE TABLE IF NOT EXISTS log(ts TEXT, module TEXT, level TEXT, message TEXT);
-- 研究用即時原始資料（驗證 skew/平衡價/價差假設；衍生表只有波動點數，無法重算或稽核報價品質）
CREATE TABLE IF NOT EXISTS option_quote(
    ts TEXT, contract TEXT, offset INT, strike REAL,
    call_bid REAL, call_price REAL, call_ask REAL, put_bid REAL, put_price REAL, put_ask REAL,
    call_volume REAL, put_volume REAL, call_oi REAL, put_oi REAL,
    call_in REAL, call_out REAL, put_in REAL, put_out REAL);
CREATE INDEX IF NOT EXISTS ix_option_quote_ts ON option_quote(ts);
CREATE TABLE IF NOT EXISTS research(
    ts TEXT, contract TEXT, atm REAL, spot REAL, futures REAL, target REAL,
    skew REAL, cp_vol REAL, balance_price REAL, balance_strike REAL,
    fut_volume REAL, fut_bid_size REAL, fut_ask_size REAL, fut_bid_contract REAL, fut_ask_contract REAL,
    weighted_buy REAL, weighted_sell REAL, weighted_diff REAL,
    spread_atm REAL, spread_abs REAL, skew_norm REAL,
    pc_vol_ratio REAL, pc_oi_ratio REAL, call_volume REAL, put_volume REAL, call_oi REAL, put_oi REAL,
    tsmc_spot REAL, tsmc_fut REAL, adr_usd REAL, usd_twd REAL, adr_twd REAL,
    adr_premium REAL, adr_index_points REAL);
CREATE INDEX IF NOT EXISTS ix_research_ts ON research(ts);
"""
# 舊 DB 升級：CREATE TABLE IF NOT EXISTS 不會加欄位，缺的欄位在開檔時補上（舊資料該欄為 NULL）
_ADDED_COLUMNS = {
    "option_quote": ("call_volume", "put_volume", "call_oi", "put_oi",
                     "call_in", "call_out", "put_in", "put_out"),
    "research": ("spread_atm", "spread_abs", "skew_norm", "pc_vol_ratio", "pc_oi_ratio",
                 "call_volume", "put_volume", "call_oi", "put_oi",
                 "tsmc_spot", "tsmc_fut", "adr_usd", "usd_twd", "adr_twd",
                 "adr_premium", "adr_index_points"),
    # 雙契約（2026-12-23）：舊列 contract 為 NULL，查詢端把 NULL 當舊單契約資料
    "vol_strike": (("contract", "TEXT"),),
    "opening": (("contract", "TEXT"),),
}
# 欄位標題與 v6.1 匯出的 CSV 相同
VOL_HEADER = ["時間", "契約", "區塊", "價平", "Call波動", "Put波動", "C-P波動", "價平Call波動", "價平Put波動",
              "開盤Call波動", "開盤Put波動", "Call進退強弱", "Put進退強弱", "進退差", "Call有效檔數", "Put有效檔數"]
WEIGHTED_HEADER = ["時間", "序號", "總量", "瞬間量", "金額", "買進", "賣出", "買賣差", "秒Key"]


class Store:
    def __init__(self, path):
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.execute("PRAGMA journal_mode=WAL")  # 之後 API 讀取時不擋寫入
        self.db.executescript(SCHEMA)
        for table, cols in _ADDED_COLUMNS.items():
            have = {r[1] for r in self.db.execute(f"PRAGMA table_info({table})")}
            for col in cols:
                name, typ = col if isinstance(col, tuple) else (col, "REAL")
                if name not in have:
                    self.db.execute(f"ALTER TABLE {table} ADD COLUMN {name} {typ}")
        self.db.commit()

    def commit(self):
        self.db.commit()

    def log(self, module, level, message, now=None):
        ts = (now or datetime.now()).strftime(TS)
        self.db.execute("INSERT INTO log VALUES(?,?,?,?)", (ts, module, level, message))
        try:
            print(f"{ts} [{level}] {module}: {message}", flush=True)
        except OSError:  # 終端機關掉或管道斷了：畫面印不出來不能影響收資料，log 已在 DB
            pass

    def add_vol(self, now, contract, r):
        self.db.execute("INSERT INTO volatility VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (
            now.strftime(TS), contract, r.block, r.atm_strike, r.call_vol, r.put_vol, r.cp_vol,
            r.atm_call_vol, r.atm_put_vol, r.open_call_vol, r.open_put_vol,
            r.call_adv, r.put_adv, r.adv_diff, r.valid_call, r.valid_put))

    def add_strikes(self, now, contract, r):
        """判斷價平區塊的每一檔（上下 N 檔）每秒一列，雙契約各寫一份。"""
        self.db.executemany(
            "INSERT INTO vol_strike(ts, contract, offset, strike, call_vol, put_vol, call_adv, put_adv) "
            "VALUES(?,?,?,?,?,?,?,?)", [
                (now.strftime(TS), contract, d["offset"], d["strike"], d["call_vol"], d["put_vol"],
                 d["call_adv"], d["put_adv"]) for d in r.strikes])

    def add_market(self, now, spot, futures, target):
        self.db.execute("INSERT INTO market VALUES(?,?,?,?)", (now.strftime(TS), spot, futures, target))

    def add_option_quotes(self, now, contract, rows):
        """判斷價平上下檔的原始報價每秒各一列；
        rows=(offset, strike, cb, cp, ca, pb, pp, pa, call_volume, put_volume, call_oi, put_oi,
        call_in, call_out, put_in, put_out)，量/OI 在 PCR 關閉時為 None，
        內外盤（InSize/OutSize）XQ 無值時為 None。"""
        self.db.executemany(
            "INSERT INTO option_quote(ts, contract, offset, strike, call_bid, call_price, call_ask, "
            "put_bid, put_price, put_ask, call_volume, put_volume, call_oi, put_oi, "
            "call_in, call_out, put_in, put_out) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", [
                (now.strftime(TS), contract, *r) for r in rows])

    def add_research(self, now, contract, atm, spot, futures, target, r,
                     fut_volume, fut_bid_size, fut_ask_size, fut_bid_contract, fut_ask_contract, weighted,
                     pcr=None, tsmc_spot=None, tsmc_fut=None, adr=None):
        """每秒一列研究快照：指標（skew/skew_norm/C-P/spread_atm/平衡價/PCR）
        + 期貨量與委買賣量 + 權值股買賣力道。weighted 夜盤無資料時為 None；
        pcr 為 {"volume": pc_ratio(...), "oi": pc_ratio(...)}，開關關閉時為 None。"""
        b = r.balance or {}
        buy, sell, diff = (weighted[3], weighted[4], weighted[5]) if weighted else (None, None, None)
        vol, oi = (pcr or {}).get("volume") or {}, (pcr or {}).get("oi") or {}
        adr = adr or {}
        self.db.execute(
            "INSERT INTO research(ts, contract, atm, spot, futures, target, skew, cp_vol, "
            "balance_price, balance_strike, fut_volume, fut_bid_size, fut_ask_size, "
            "fut_bid_contract, fut_ask_contract, weighted_buy, weighted_sell, weighted_diff, "
            "spread_atm, spread_abs, skew_norm, pc_vol_ratio, pc_oi_ratio, call_volume, put_volume, "
            "call_oi, put_oi, tsmc_spot, tsmc_fut, adr_usd, usd_twd, adr_twd, adr_premium, "
            "adr_index_points) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (
                now.strftime(TS), contract, atm, spot, futures, target, r.skew, r.cp_vol,
                b.get("price"), b.get("strike"), fut_volume, fut_bid_size, fut_ask_size,
                fut_bid_contract, fut_ask_contract, buy, sell, diff,
                r.spread_atm, abs(r.spread_atm) if r.spread_atm is not None else None, r.skew_norm,
                vol.get("ratio"), oi.get("ratio"), vol.get("call"), vol.get("put"),
                oi.get("call"), oi.get("put"), tsmc_spot, tsmc_fut,
                adr.get("adr_usd"), adr.get("usd_twd"), adr.get("adr_twd"),
                adr.get("adr_premium"), adr.get("adr_index_points")))

    def add_weighted(self, now, seq, totals):
        self.db.execute("INSERT INTO weighted VALUES(?,?,?,?,?,?,?,?)", (now.strftime(TS), seq, *totals))

    def max_seq(self, date):
        row = self.db.execute("SELECT MAX(seq) FROM weighted WHERE ts LIKE ?", (f"{date:%Y-%m-%d}%",)).fetchone()
        return row[0] or 0

    def set_list(self, date, stocks):
        self.db.execute("DELETE FROM weighted_list WHERE date=?", (date.isoformat(),))
        self.db.executemany("INSERT INTO weighted_list VALUES(?,?,?,?,?)",
                            [(date.isoformat(), i + 1, *s) for i, s in enumerate(stocks)])

    def latest_list(self):
        return self.db.execute(
            "SELECT code, name, share FROM weighted_list WHERE date=(SELECT MAX(date) FROM weighted_list) ORDER BY rank").fetchall()

    def get_opening(self, date, contract):
        row = self.db.execute(
            "SELECT judge_call, judge_put, custom_call, custom_put FROM opening WHERE date=? AND contract=?",
            (date.isoformat(), contract)).fetchone()
        return (date, *row) if row else None

    def save_opening(self, b, contract):
        self.db.execute(
            "INSERT OR REPLACE INTO opening(date, contract, judge_call, judge_put, custom_call, custom_put) "
            "VALUES(?,?,?,?,?,?)", (b[0].isoformat(), contract, *b[1:]))

    def set_daily(self, date, key, value):
        self.db.execute("INSERT OR REPLACE INTO daily VALUES(?,?,?)", (date.isoformat(), key, value))

    def latest_daily(self, key, on_or_before):
        row = self.db.execute("SELECT value FROM daily WHERE key=? AND date<=? ORDER BY date DESC LIMIT 1",
                              (key, on_or_before.isoformat())).fetchone()
        return row[0] if row else None

    def export_csv(self, table, start, end, path):
        """匯出 [start, end) 的紀錄；沒有資料就不產生檔案（同 VBA）。先寫暫存檔再改名，避免留下半個檔案。回傳筆數。"""
        cols = "ts, contract, block, atm, call_vol, put_vol, cp_vol, atm_call, atm_put, open_call, open_put, " \
               "call_adv, put_adv, adv_diff, valid_call, valid_put" if table == "volatility" else \
               "ts, seq, total_vol, instant_vol, amount, buy, sell, diff"
        rows = self.db.execute(f"SELECT {cols} FROM {table} WHERE ts >= ? AND ts < ? ORDER BY rowid",
                               (start.strftime(TS), end.strftime(TS))).fetchall()
        if not rows:
            return 0
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        tmp = f"{path}.tmp"
        with open(tmp, "w", newline="", encoding="utf-8-sig") as f:  # Excel「CSV UTF-8」也帶 BOM
            w = csv.writer(f)
            w.writerow(VOL_HEADER if table == "volatility" else WEIGHTED_HEADER)
            for r in rows:
                t = datetime.strptime(r[0], TS)
                extra = [t.strftime("%Y%m%d%H%M%S")] if table == "weighted" else []
                w.writerow([t.strftime("%Y/%m/%d %H:%M:%S"), *r[1:], *extra])
        os.replace(tmp, path)
        return len(rows)

    def export_research_zip(self, start, end, path):
        """把 [start, end) 的 research + option_quote 打包成一個 zip（內含
        research.csv、option_quote.csv，UTF-8 BOM 同 export API），供離線分析。
        兩表都沒資料就不產生檔案；先寫暫存檔再改名，重複執行覆寫同名檔。
        回傳 (research 筆數, option_quote 筆數)。"""
        data = {}
        for table in ("research", "option_quote"):
            cols = [r[1] for r in self.db.execute(f"PRAGMA table_info({table})")]
            rows = self.db.execute(f"SELECT * FROM {table} WHERE ts >= ? AND ts < ? ORDER BY rowid",
                                   (start.strftime(TS), end.strftime(TS))).fetchall()
            buf = io.StringIO()
            w = csv.writer(buf)
            w.writerow(cols)
            w.writerows(rows)
            data[table] = (len(rows), buf.getvalue())
        if not any(n for n, _ in data.values()):
            return 0, 0
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        tmp = f"{path}.tmp"
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
            for table, (_, text) in data.items():
                z.writestr(f"{table}.csv", text.encode("utf-8-sig"))
        os.replace(tmp, path)
        return data["research"][0], data["option_quote"][0]
