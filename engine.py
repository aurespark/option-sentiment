"""每秒 tick 與每日排程（對應 modTimer / modSchedule / modMain）。

Engine 不碰 DDE 與系統時間：quotes 由外部更新、時間由 tick(now) 傳入，測試與重播可用假時鐘。
排程以「時間已過且今天還沒跑」觸發，所以中途啟動會補跑；任務都可重複執行（匯出會覆寫同名檔）。
與 VBA 不同：不另外做 10 秒 / 1 分彙整，圖表需要時由 calc.aggregate 從 DB 即時算。
"""
from datetime import time, timedelta
from pathlib import Path

from calc.atm import is_friday_contract, option_symbol, strike_ladder, target_price
from calc.common import parse_number, round_to_strike
from calc.volatility import apply_opening, balance, calc_block, pc_ratio, skew, skew_norm, spread_atm
from calc.weighted import totals
from compare import compare_file, ok, summary

SPOT = "TSE.TW-Price"
FUT_ROOTS = ("FITX", "FIMTX", "FITM", "FITE", "FITF", "FICDF", "FIQFF")
# 精簡訂閱（2026-12-19）：期貨矩陣原本 7 種×日/夜×近/遠×9 欄位=252 個 item，
# 計算只用台指期近月（FITXN近月）的 Price 與深度、其餘僅供顯示頁。
# 改為：台指期近月保留 Price+量+深度（研究用），其他期貨只訂 Price 顯示；
# Name/EachBid/EachAsk 計算未用、不再訂閱（顯示頁名稱改用代號、均買/均賣拿掉）。
FUT_DEPTH_FIELDS = ("TotalVolume", "NWTotalBidContract", "NWTotalBidSize",
                    "NWTotalAskContract", "NWTotalAskSize")
STOCK_FIELDS = ("Bid", "Ask", "Price", "TotalVolume", "Volume")
OPT_FIELDS = ("Bid", "Price", "Ask")  # Price 是研究原始資料，保留
PCR_FIELDS = ("TotalVolume", "OI")  # PCR 用；欄位名查 XQ 官方 DDE 文件（未平倉=OI 不是 OpenInterest），中信版未實機驗證，config 開關後、預設關
BLOCKS = ("判斷價平", "自定價平")

# (時間, 任務)；13:45 停止波動時記錄現貨收盤（VBA SaveDaySpotClose）
# 05:35 / 14:20 比對 Excel 同時段匯出的 CSV（階段 5 雙軌並行；Excel 也在 05:30 / 14:15 匯出）
# 05:40 夜盤結束後匯出研究資料 zip（一交易日一檔，見 task_export_research）
TASKS = ((time(5, 30), "export_night"), (time(5, 35), "compare_night"), (time(5, 40), "export_research"),
         (time(8, 0), "premarket"), (time(13, 45), "spot_close"), (time(14, 15), "export_day"),
         (time(14, 20), "compare_day"))


def in_vol_window(t):
    """波動記錄：日盤 08:45–13:45、夜盤 15:00–05:00。"""
    return time(8, 45) <= t <= time(13, 45) or t >= time(15) or t <= time(5)


def in_weighted_window(t):
    return time(9) <= t <= time(13, 30)


class Engine:
    def __init__(self, cfg, store, quotes, subscribe, fetch_top=None):
        """quotes：{item: XQ 原始值}，由 DDE callback 更新。subscribe(set)：要訂閱的完整 item 集合。
        fetch_top()：回傳權值股 [(代號, 名稱, 占比)]；None 表示不上網（重播用），只用 DB 裡最近一份清單。"""
        self.store, self.q, self.subscribe, self.fetch_top = store, quotes, subscribe, fetch_top
        self.done = set()
        self.errors = {}
        self.baseline = None
        self.seq_date, self.seq = None, 0
        self.stocks = [tuple(s) for s in store.latest_list()]
        self.latest = {}  # 給 API：最近一次計算結果
        self.pending_cfg = None  # API 執行緒放新設定，下一個 tick 由本執行緒套用
        self.reconfigure(cfg)

    def reconfigure(self, cfg):
        self.cfg = cfg
        self.contract = cfg["options"]["contract"]
        self.leg = cfg["options"]["fri" if is_friday_contract(self.contract) else "wed"]
        self.fut_item = f"FITXN{cfg['futures']['near']}.TF-Price"
        self.csv_dir = Path(cfg["paths"]["csv_dir"])
        self.export_dir = Path(cfg["paths"].get("export_dir") or self.csv_dir.parent / "export")
        self.pcr_enabled = bool(cfg.get("research", {}).get("pcr_enabled", False))
        self.opt_key, self.blocks, self.snaps, self.opt_items = None, {}, {}, set()  # 下一秒重掛選擇權
        self._resubscribe()

    # ---- 訂閱 ----
    def base_items(self):
        f = self.cfg["futures"]
        items = {SPOT, "TPFI.TW-Price"}
        for root in FUT_ROOTS:  # 其他期貨只訂 Price 顯示
            for n in ("", "N"):
                for m in (f["near"], f["far"]):
                    items.add(f"{root}{n}{m}.TF-Price")
        # 台指期近月保留量與深度（研究用）：日盤代號不含 N、夜盤含 N，兩邊都要訂，
        # 只訂夜盤會讓日盤成交量/口差/筆差全空（2026-12-21 實機發現）
        for n in ("", "N"):
            items |= {f"FITX{n}{f['near']}.TF-{fld}" for fld in FUT_DEPTH_FIELDS}
        items |= {f"{code}.TW-{fld}" for code, _, _ in self.stocks for fld in STOCK_FIELDS}
        return items

    def _resubscribe(self):
        self.subscribe(self.base_items() | self.opt_items)

    # ---- 每秒 ----
    def tick(self, now):
        if self.pending_cfg is not None:
            cfg, self.pending_cfg = self.pending_cfg, None
            self.reconfigure(cfg)
            self.store.log("config", "INFO", "已套用新設定", now)
        for at, name in TASKS:
            if now.time() >= at and (now.date(), name) not in self.done:
                self.done.add((now.date(), name))
                self._guard(name, getattr(self, f"task_{name}"), now)
        if in_vol_window(now.time()):
            self._guard("volatility", self._volatility, now)
        if in_weighted_window(now.time()):
            self._guard("weighted", self._weighted, now)
        self.store.commit()

    def _guard(self, module, fn, now):
        """錯誤寫 log 但不中斷 tick；同一個錯誤連續發生只記一次。"""
        try:
            fn(now)
            self.errors.pop(module, None)
        except Exception as e:  # 一個模組失敗不能拖垮整個收集程序
            msg = f"{type(e).__name__}: {e}"
            if self.errors.get(module) != msg:
                self.errors[module] = msg
                self.store.log(module, "ERROR", msg, now)

    def sym(self, cp, k, field):
        return f"{option_symbol(self.leg['code'], self.leg['month'], cp, k)}-{field}"

    def _volatility(self, now):
        o = self.cfg["options"]
        # 夜盤與隔天 09:00 前現貨沒值：用最近一次記錄的加權收盤價當權重裡的現貨基準
        spot = parse_number(self.q.get(SPOT))
        if not spot:
            spot = self.store.latest_daily("spot_close", now.date())
        price, mode, wtext = target_price(self.contract, spot, self.q.get(self.fut_item), self.cfg["weights"], now)
        judge = round_to_strike(price, o["step"])
        custom = int(o.get("custom_atm") or 0) or judge
        key = (judge, custom)
        if key != self.opt_key:  # 價平改變：重掛選擇權報價並清掉上一秒快照（VBA UpdateOptionQuotes + ResetVolatilitySnapshots）
            self.opt_key, self.snaps = key, {}
            self.blocks = {BLOCKS[0]: strike_ladder(judge, o["step"], o["levels"]),
                           BLOCKS[1]: strike_ladder(custom, o["step"], o["levels"])}
            self.opt_items = {self.sym(cp, k, f) for ks in self.blocks.values() for k in ks for cp in "CP" for f in OPT_FIELDS}
            if self.pcr_enabled:  # PCR 只算判斷價平上下檔，不為自定區塊多訂量/OI
                self.opt_items |= {self.sym(cp, k, f) for k in self.blocks[BLOCKS[0]]
                                   for cp in "CP" for f in PCR_FIELDS}
            self._resubscribe()
            self.store.log("options", "INFO", f"掛載選擇權：{mode} {wtext} 目標價 {price:.2f}，判斷價平 {judge}，自定價平 {custom}", now)

        res = {}
        for name, ks in self.blocks.items():
            rows = [(k, self.q.get(self.sym("C", k, "Bid")), self.q.get(self.sym("C", k, "Ask")),
                     self.q.get(self.sym("P", k, "Bid")), self.q.get(self.sym("P", k, "Ask"))) for k in ks]
            res[name], self.snaps[name] = calc_block(name, rows, self.snaps.get(name))
        judge_r, custom_r = res[BLOCKS[0]], res[BLOCKS[1]]
        judge_r.balance = balance(judge_r, o["step"])
        judge_r.skew = skew(judge_r)
        judge_r.spread_atm = spread_atm(judge_r)
        judge_r.skew_norm = skew_norm(judge_r)

        if not (self.baseline and self.baseline[0] == now.date()):  # 重啟時沿用 DB 裡今天的開盤基準
            self.baseline = self.store.get_opening(now.date()) or self.baseline
        new = apply_opening(self.baseline, now, judge_r, custom_r)
        if new != self.baseline:
            self.store.save_opening(new)
            self.baseline = new

        for r in (judge_r, custom_r):
            self.store.add_vol(now, self.contract, r)
        self.store.add_strikes(now, judge_r)
        spot_v, fut_v = parse_number(self.q.get(SPOT)), parse_number(self.q.get(self.fut_item))
        self.store.add_market(now, spot_v, fut_v, price)
        pcr = None
        if self.pcr_enabled:
            ks = self.blocks[BLOCKS[0]]
            pcr = {"volume": pc_ratio([parse_number(self.q.get(self.sym("C", k, "TotalVolume"))) for k in ks],
                                      [parse_number(self.q.get(self.sym("P", k, "TotalVolume"))) for k in ks]),
                   "oi": pc_ratio([parse_number(self.q.get(self.sym("C", k, "OI"))) for k in ks],
                                  [parse_number(self.q.get(self.sym("P", k, "OI"))) for k in ks])}
        if self.cfg.get("research", {}).get("enabled", True):
            # 研究用原始資料：選擇權 Bid/Price/Ask + 每秒研究快照；PCR 開關開時
            # 另存各檔 TotalVolume/OI。量約 option_quote 11 列/秒。
            half = o["levels"] // 2
            raw = []
            for i, k in enumerate(self.blocks[BLOCKS[0]]):
                quote = [parse_number(self.q.get(self.sym(cp, k, f))) for cp in "CP" for f in OPT_FIELDS]
                vols = [parse_number(self.q.get(self.sym(cp, k, f))) if self.pcr_enabled else None
                        for f in PCR_FIELDS for cp in "CP"]  # call_volume, put_volume, call_oi, put_oi
                raw.append((i - half, k, *quote, *vols))
            self.store.add_option_quotes(now, self.contract, raw)
            fut = self.fut_item.rsplit("-", 1)[0]
            depth = [parse_number(self.q.get(f"{fut}-{f}")) for f in
                     ("TotalVolume", "NWTotalBidSize", "NWTotalAskSize", "NWTotalBidContract", "NWTotalAskContract")]
            self.store.add_research(now, self.contract, judge, spot_v, fut_v, price, judge_r,
                                    *depth, self.latest.get("weighted"), pcr=pcr)
        self.latest.update(time=now, atm=dict(price=price, mode=mode, weight=wtext, judge=judge, custom=custom),
                           volatility=(judge_r, custom_r),
                           pcr={"enabled": self.pcr_enabled, **(pcr or {})})

    def _weighted(self, now):
        if not self.stocks:
            raise RuntimeError("沒有權值股清單（期交所抓取失敗且 DB 沒有舊清單）")
        if self.seq_date != now.date():
            self.seq_date, self.seq = now.date(), self.store.max_seq(now.date())
        stocks = [(*(self.q.get(f"{code}.TW-{f}") for f in STOCK_FIELDS), share) for code, _, share in self.stocks]
        t = totals(stocks, now)
        self.seq += 1
        self.store.add_weighted(now, self.seq, t)
        self.latest["weighted"] = t

    # ---- 每日任務 ----
    def task_premarket(self, now):
        if self.fetch_top is None:
            return
        top = self.fetch_top()
        if len(top) < 10:
            raise ValueError(f"期交所權值股只解析到 {len(top)} 檔，沿用舊清單")
        self.store.set_list(now.date(), top)
        self.stocks = top
        self._resubscribe()
        self.store.log("premarket", "INFO", "權值股：" + "、".join(f"{c}{n}" for c, n, _ in top), now)

    def task_spot_close(self, now):
        v = parse_number(self.q.get(SPOT))
        if v is None or v <= 0:  # 收盤後才啟動又沒報價時補跑到這裡，記不到就跳過，不要當計算錯誤嚇人
            self.store.log("spot_close", "WARNING", "沒有現貨價格，跳過記錄收盤價", now)
            return
        self.store.set_daily(now.date(), "spot_close", v)

    def task_export_day(self, now):
        d = now.date()
        start, end = now.replace(hour=8, minute=0, second=0), now.replace(hour=14, minute=15, second=0)
        n1 = self.store.export_csv("volatility", start, end, self.csv_dir / f"Volatility_{d:%Y%m%d}_Day.csv")
        n2 = self.store.export_csv("weighted", start, end, self.csv_dir / f"Weighted_stock_{d:%Y%m%d}_Day.csv")
        self.store.log("export", "INFO", f"日盤匯出：波動 {n1} 筆、權值股 {n2} 筆", now)

    def task_export_night(self, now):
        start = (now - timedelta(days=1)).replace(hour=14, minute=30, second=0)
        end = now.replace(hour=5, minute=30, second=0)
        n = self.store.export_csv("volatility", start, end, self.csv_dir / f"Volatility_{start:%Y%m%d}_Night.csv")
        self.store.log("export", "INFO", f"夜盤匯出：波動 {n} 筆", now)

    def task_export_research(self, now):
        """每日自動匯出研究資料：一交易日一 zip（data/export/research-YYYY-MM-DD.zip，
        檔名日期 = 日盤日期，涵蓋當日 08:00 到隔日 05:30 夜盤結束，內含 research.csv
        與 option_quote.csv）。05:40 觸發；中途啟動會補跑近 8 天缺的檔案，
        最近一個已結束的交易日重複執行覆寫同名檔、不重複產生；沒資料的日子不產生。
        config [research] export_enabled = false 可關閉。"""
        if not self.cfg.get("research", {}).get("export_enabled", True):
            return
        labels = [now.date() - timedelta(days=d) for d in range(8, 0, -1)
                  if now >= (now - timedelta(days=d - 1)).replace(hour=5, minute=30, second=0, microsecond=0)]
        for label in labels:
            path = self.export_dir / f"research-{label:%Y-%m-%d}.zip"
            if path.exists() and label != labels[-1]:
                continue  # 已匯出過的舊日不重寫；最近一日覆寫同名檔
            start = now.replace(year=label.year, month=label.month, day=label.day,
                                hour=8, minute=0, second=0, microsecond=0)
            n1, n2 = self.store.export_research_zip(start, start + timedelta(hours=21, minutes=30), path)
            if n1 or n2:
                self.store.log("export", "INFO", f"研究資料匯出：{path}（research {n1} 筆、option_quote {n2} 筆）", now)

    def task_compare_day(self, now):
        self._compare(f"{now:%Y%m%d}_Day", now)

    def task_compare_night(self, now):
        self._compare(f"{now - timedelta(days=1):%Y%m%d}_Night", now)

    def _compare(self, stamp, now):
        excel_dir = self.cfg.get("compare", {}).get("excel_csv_dir")
        if not excel_dir:
            return
        for name in (f"Volatility_{stamp}.csv", f"Weighted_stock_{stamp}.csv"):
            mine, theirs = self.csv_dir / name, Path(excel_dir) / name
            if not mine.exists():  # 這個時段沒有資料就不會匯出
                continue
            if not theirs.exists():
                self.store.log("compare", "WARNING", f"Excel 沒有 {theirs}", now)
                continue
            s = compare_file(theirs, mine, self.csv_dir.parent / "compare" / name.replace(".csv", "_diff.csv"))
            self.store.log("compare", "INFO" if ok(s) else "WARNING", summary(s), now)
