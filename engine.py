"""每秒 tick 與每日排程（對應 modTimer / modSchedule / modMain）。

Engine 不碰 DDE 與系統時間：quotes 由外部更新、時間由 tick(now) 傳入，測試與重播可用假時鐘。
排程以「時間已過且今天還沒跑」觸發，所以中途啟動會補跑；任務都可重複執行（匯出會覆寫同名檔）。
與 VBA 不同：不另外做 10 秒 / 1 分彙整，圖表需要時由 calc.aggregate 從 DB 即時算。
"""
from datetime import time, timedelta
from pathlib import Path

from calc.atm import option_symbol, strike_ladder, target_price
from calc.contract import LEGS, in_session, is_trading_day, resolve_contracts, settlement_tail
from calc.common import parse_number, round_to_strike
from calc.volatility import apply_opening, balance, calc_block, pc_ratio, skew, skew_norm, spread_atm
from calc.weighted import totals
from compare import compare_file, ok, summary
from push import Pusher, build_payload

SPOT = "TSE.TW-Price"
FUT_ROOTS = ("FITX", "FIMTX", "FITM", "FITE", "FITF", "FICDF", "FIQFF")
# 精簡訂閱（2026-12-19）：期貨矩陣原本 7 種×日/夜×近/遠×9 欄位=252 個 item。
# 2026-12-23 均要看全部期貨列的量/口差/筆差：28 列全訂 Price+量+深度（168 個），
# 研究用 depth 欄位仍只取台指期近月。Name/EachBid/EachAsk 計算未用、不訂閱。
FUT_DEPTH_FIELDS = ("TotalVolume", "NWTotalBidContract", "NWTotalBidSize",
                    "NWTotalAskContract", "NWTotalAskSize")
STOCK_FIELDS = ("Bid", "Ask", "Price", "TotalVolume", "Volume")
OPT_FIELDS = ("Bid", "Price", "Ask")  # Price 是研究原始資料，保留
PCR_FIELDS = ("TotalVolume", "OI")  # PCR 用；欄位名查 XQ 官方 DDE 文件（未平倉=OI 不是 OpenInterest），2026-12-20 實機驗證有值
FLOW_FIELDS = ("InSize", "OutSize")  # 內盤（主動賣）/外盤（主動買）；XQ 官方欄位表有，中信版選擇權有無值未實機驗證，無值降級顯示 --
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


def tsmc_futures_value(q, now, near):
    """台積電期貨價：日盤取代號不含 N、夜盤含 N（舊 snapshot 固定夜盤代號，日盤無值）。
    該時段代號沒值時退回另一時段（收盤殘值），都沒值回 None。"""
    day = time(8, 45) <= now.time() <= time(13, 45)
    first, second = (f"FICDF{near}.TF-Price", f"FICDFN{near}.TF-Price") if day else \
        (f"FICDFN{near}.TF-Price", f"FICDF{near}.TF-Price")
    v = parse_number(q.get(first))
    return v if v is not None else parse_number(q.get(second))


class Engine:
    def __init__(self, cfg, store, quotes, subscribe, fetch_top=None, adr_source=None):
        """quotes：{item: XQ 原始值}，由 DDE callback 更新。subscribe(set)：要訂閱的完整 item 集合。
        fetch_top()：回傳權值股 [(代號, 名稱, 占比)]；None 表示不上網（重播用），只用 DB 裡最近一份清單。"""
        self.store, self.q, self.subscribe, self.fetch_top = store, quotes, subscribe, fetch_top
        self.adr_source = adr_source  # AdrFetcher（背景抓 Investing）；None = 不抓（重播/測試）
        self._flow_state = None  # 內外盤有無值狀態，log 只記變化
        self.pusher = None  # 原始數字推送端，reconfigure 依 config 建立（預設關）
        self.done = set()
        self.errors = {}
        self.seq_date, self.seq = None, 0
        self.stocks = [tuple(s) for s in store.latest_list()]
        self.latest = {}  # 給 API：最近一次計算結果
        self.pending_cfg = None  # API 執行緒放新設定，下一個 tick 由本執行緒套用
        # 雙契約同時收集：每 leg 各自的契約/區塊/快照/開盤基準
        self.legs = {leg: {"info": None, "blocks": {}, "snaps": {}, "opt_key": None,
                           "baseline": None, "items": set()} for leg in LEGS}
        self.reconfigure(cfg)

    def reconfigure(self, cfg):
        self.cfg = cfg
        self.fut_item = f"FITXN{cfg['futures']['near']}.TF-Price"
        self.csv_dir = Path(cfg["paths"]["csv_dir"])
        self.export_dir = Path(cfg["paths"].get("export_dir") or self.csv_dir.parent / "export")
        self.pcr_enabled = bool(cfg.get("research", {}).get("pcr_enabled", False))
        self.pusher = Pusher(cfg)
        for st in self.legs.values():  # 下一秒重掛選擇權，舊報價不要留著誤用
            for item in st["items"]:
                self.q.pop(item, None)
            st.update(blocks={}, snaps={}, opt_key=None, items=set())
        self._resubscribe()

    # ---- 訂閱 ----
    def base_items(self):
        f = self.cfg["futures"]
        items = {SPOT, "TPFI.TW-Price", "2330.TW-Price"}  # 台積電現股存表用，不靠權值股清單
        for root in FUT_ROOTS:  # 顯示的 28 列全訂 Price+量+深度，日盤不含 N、夜盤含 N
            for n in ("", "N"):
                for m in (f["near"], f["far"]):
                    items |= {f"{root}{n}{m}.TF-{fld}" for fld in ("Price", *FUT_DEPTH_FIELDS)}
        items |= {f"{code}.TW-{fld}" for code, _, _ in self.stocks for fld in STOCK_FIELDS}
        return items

    @property
    def opt_items(self):
        return set().union(*(st["items"] for st in self.legs.values()))

    def _resubscribe(self):
        self.subscribe(self.base_items() | self.opt_items)

    def _check_contract(self, now):
        """自動換約（雙 leg）：結算日 13:45 起該 leg 滾下一個同星期契約，
        另一 leg 不受影響。換約的 leg 清舊報價/區塊/開盤基準並重新訂閱。"""
        infos = resolve_contracts(self.cfg["options"], now)
        changed = False
        for leg in LEGS:
            st, info = self.legs[leg], infos[leg]
            if info == st["info"]:
                continue
            old = st["info"]
            for item in st["items"]:
                self.q.pop(item, None)
            st.update(info=info, blocks={}, snaps={}, opt_key=None, baseline=None, items=set())
            changed = True
            if old is not None:
                self.store.log("contract", "INFO",
                               f"換約：{old['contract']} TX{old['code']}N{old['month']}（到期 {old['expiry']}）"
                               f" → {info['contract']} TX{info['code']}N{info['month']}（到期 {info['expiry']}）", now)
        self.latest["contracts"] = {"auto": infos["wed"]["auto"], **infos}
        if changed:
            self._resubscribe()

    # ---- 每秒 ----
    def tick(self, now):
        if self.pending_cfg is not None:
            cfg, self.pending_cfg = self.pending_cfg, None
            self.reconfigure(cfg)
            self.store.log("config", "INFO", "已套用新設定", now)
        self._guard("contract", self._check_contract, now)
        for at, name in TASKS:
            # 休市日不跑日盤任務；夜盤匯出/研究匯出在假日清晨仍要跑（前一交易日夜盤）
            if name in ("premarket", "spot_close", "export_day", "compare_day") \
                    and not is_trading_day(now.date()):
                continue
            if now.time() >= at and (now.date(), name) not in self.done:
                self.done.add((now.date(), name))
                self._guard(name, getattr(self, f"task_{name}"), now)
        self._guard("adr", self._update_adr, now)
        if in_session(now):  # 休市日不收資料（假日前一晚夜盤到清晨仍收，見 calc.contract）
            self._guard("volatility", self._volatility, now)
        if in_weighted_window(now.time()) and is_trading_day(now.date()):
            self._guard("weighted", self._weighted, now)
        if self.pusher and self.pusher.enabled and self.latest.get("legs"):
            self.pusher.maybe_send(now, lambda: build_payload(
                self.latest, parse_number(self.q.get(SPOT)),
                parse_number(self.q.get(self.fut_item)),
                parse_number(self.q.get("2330.TW-Price")),
                tsmc_futures_value(self.q, now, self.cfg["futures"]["near"])))
            log = getattr(self.pusher, "pending_log", None)
            if log:
                self.pusher.pending_log = None
                self.store.log("push", log[0], log[1], now)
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

    def sym(self, leg, cp, k, field):
        info = self.legs[leg]["info"]
        return f"{option_symbol(info['code'], info['month'], cp, k)}-{field}"

    def _update_adr(self, now):
        """ADR 換算快照（給 Dashboard 與 research 存表）：抓取值來自背景 AdrFetcher，
        這裡只做換算、不上網。台積電現股夜盤為收盤殘值，溢價以此為基準。"""
        from fetchers.adr import choose_ref, convert
        raw = self.adr_source.get() if self.adr_source else {}
        spot = parse_number(self.q.get(SPOT)) or self.store.latest_daily("spot_close", now.date())
        # 溢價基準：09:00–13:30 台積電現貨；無數字或非該時段改台積電期貨（均定案，畫面標來源）
        ref, ref_source = choose_ref(parse_number(self.q.get("2330.TW-Price")),
                                     tsmc_futures_value(self.q, now, self.cfg["futures"]["near"]),
                                     in_weighted_window(now.time()))
        # 漲跌基準：加權/台積電用昨收；期貨日盤用昨收、夜盤用當日日盤收盤（13:45 記錄）
        before = now.date() - timedelta(days=1)
        night = now.time() >= time(15) or now.time() < time(8, 45)
        fut_base_date = now.date() if night else before
        self.latest["prev"] = {
            "spot": self.store.latest_daily("spot_close", before),
            "tsmc": self.store.latest_daily("tsmc_close", before),
            "futures": self.store.latest_daily("fut_close", fut_base_date),
            "tsmc_futures": self.store.latest_daily("tsmc_fut_close", fut_base_date)}
        # ADR 基準溢價：最近一次台股收盤（13:45）記錄的對應溢價
        base = self.store.latest_daily("adr_base_premium", now.date())
        self.latest["adr"] = {**convert(raw.get("adr_usd"), raw.get("usd_twd"),
                                         ref, spot,
                                         float(self.cfg.get("adr", {}).get("weight", 0.44)),
                                         base_premium=base),
                              "adr_ref": ref, "adr_ref_source": ref_source,
                              "ts": raw.get("ts")}

    def _volatility(self, now):
        """雙契約同時算：每 leg 各有判斷價平（權重表分週三/週五）與自定價平
        （自定值兩邊共用設定，0 = 跟各自判斷價平）。資料每契約各寫一份。"""
        o = self.cfg["options"]
        # 夜盤與隔天 09:00 前現貨沒值：用最近一次記錄的加權收盤價當權重裡的現貨基準
        spot = parse_number(self.q.get(SPOT))
        if not spot:
            spot = self.store.latest_daily("spot_close", now.date())
        spot_v, fut_v = parse_number(self.q.get(SPOT)), parse_number(self.q.get(self.fut_item))
        fut = self.fut_item.rsplit("-", 1)[0]
        depth = [parse_number(self.q.get(f"{fut}-{f}")) for f in
                 ("TotalVolume", "NWTotalBidSize", "NWTotalAskSize", "NWTotalBidContract", "NWTotalAskContract")]
        legs_latest, primary = {}, None
        for leg in LEGS:
            st, info = self.legs[leg], self.legs[leg]["info"]
            price, mode, wtext = target_price(info["contract"], spot, self.q.get(self.fut_item),
                                              self.cfg["weights"], now)
            judge = round_to_strike(price, o["step"])
            custom = int(o.get("custom_atm") or 0) or judge
            if (judge, custom) != st["opt_key"]:  # 價平改變：重掛該 leg 報價並清快照
                st["opt_key"], st["snaps"] = (judge, custom), {}
                st["blocks"] = {BLOCKS[0]: strike_ladder(judge, o["step"], o["levels"]),
                                BLOCKS[1]: strike_ladder(custom, o["step"], o["levels"])}
                st["items"] = {self.sym(leg, cp, k, f) for ks in st["blocks"].values()
                               for k in ks for cp in "CP" for f in OPT_FIELDS}
                # 量/OI 與內外盤只訂判斷價平上下檔，不為自定區塊多訂（雙契約內外盤 +88）
                fields = FLOW_FIELDS + (PCR_FIELDS if self.pcr_enabled else ())
                st["items"] |= {self.sym(leg, cp, k, f) for k in st["blocks"][BLOCKS[0]]
                                for cp in "CP" for f in fields}
                self._resubscribe()
                self.store.log("options", "DEBUG",  # 價平跳動就洗版，Log 頁預設不顯示
                               f"掛載選擇權 {info['contract']} TX{info['code']}N{info['month']}："
                               f"{mode} {wtext} 目標價 {price:.2f}，判斷價平 {judge}，自定價平 {custom}", now)
            res = {}
            for name, ks in st["blocks"].items():
                rows = [(k, self.q.get(self.sym(leg, "C", k, "Bid")), self.q.get(self.sym(leg, "C", k, "Ask")),
                         self.q.get(self.sym(leg, "P", k, "Bid")), self.q.get(self.sym(leg, "P", k, "Ask")))
                        for k in ks]
                res[name], st["snaps"][name] = calc_block(name, rows, st["snaps"].get(name))
            judge_r, custom_r = res[BLOCKS[0]], res[BLOCKS[1]]
            # 梯表量條：買量=外盤（OutSize）1 分鐘增量、賣量=內盤（InSize）增量；
            # 內外盤無值時買/賣為 None（前端 --），總量增量保留當代理對照
            hist = st.setdefault("vol_hist", [])
            cur_vol = {(cp, k, f): parse_number(self.q.get(self.sym(leg, cp, k, f)))
                       for k in st["blocks"][BLOCKS[0]] for cp in "CP"
                       for f in ("TotalVolume", *FLOW_FIELDS)}
            hist.append((now, cur_vol))
            while hist and (now - hist[0][0]).total_seconds() > 70:
                hist.pop(0)
            old_vol = next((v for t, v in hist if (now - t).total_seconds() >= 50), {})
            def delta(cp, k, f):
                cur, old = cur_vol.get((cp, k, f)), old_vol.get((cp, k, f))
                if cur is None or old is None:
                    return None
                return cur - old if cur >= old else cur  # 日/夜盤累計歸零重計
            for d in judge_r.strikes:
                for cp, side in (("C", "call"), ("P", "put")):
                    d[f"{side}_vol_delta"] = delta(cp, d["strike"], "TotalVolume") if self.pcr_enabled else None
                    d[f"{side}_buy_vol"] = delta(cp, d["strike"], "OutSize")
                    d[f"{side}_sell_vol"] = delta(cp, d["strike"], "InSize")
            flow_ok = any(v is not None for (cp, k, f), v in cur_vol.items() if f in FLOW_FIELDS)
            if leg == LEGS[0] and flow_ok != self._flow_state:
                if self._flow_state is not None or not flow_ok:
                    self.store.log("options", "INFO" if flow_ok else "WARNING",
                                   "內外盤 InSize/OutSize 有值，梯表買/賣量顯示真值" if flow_ok else
                                   "內外盤 InSize/OutSize 目前無值（中信版可能不給），梯表買/賣量顯示 --，存表為 NULL", now)
                self._flow_state = flow_ok
            judge_r.balance = balance(judge_r, o["step"])
            judge_r.skew = skew(judge_r)
            judge_r.spread_atm = spread_atm(judge_r)
            judge_r.skew_norm = skew_norm(judge_r)
            if not (st["baseline"] and st["baseline"][0] == now.date()):  # 重啟沿用 DB 今天該契約開盤基準
                st["baseline"] = self.store.get_opening(now.date(), info["contract"]) or st["baseline"]
            new = apply_opening(st["baseline"], now, judge_r, custom_r)
            if new != st["baseline"]:
                self.store.save_opening(new, info["contract"])
                st["baseline"] = new
            for r in (judge_r, custom_r):
                self.store.add_vol(now, info["contract"], r)
            self.store.add_strikes(now, info["contract"], judge_r)
            pcr = None
            if self.pcr_enabled:
                ks = st["blocks"][BLOCKS[0]]
                pcr = {"volume": pc_ratio([parse_number(self.q.get(self.sym(leg, "C", k, "TotalVolume"))) for k in ks],
                                          [parse_number(self.q.get(self.sym(leg, "P", k, "TotalVolume"))) for k in ks]),
                       "oi": pc_ratio([parse_number(self.q.get(self.sym(leg, "C", k, "OI"))) for k in ks],
                                      [parse_number(self.q.get(self.sym(leg, "P", k, "OI"))) for k in ks])}
            if self.cfg.get("research", {}).get("enabled", True):
                # 研究原始資料雙契約各一份：option_quote 22 列/秒、research 2 列/秒（contract 欄分）
                half = o["levels"] // 2
                raw = []
                for i, k in enumerate(st["blocks"][BLOCKS[0]]):
                    quote = [parse_number(self.q.get(self.sym(leg, cp, k, f))) for cp in "CP" for f in OPT_FIELDS]
                    vols = [parse_number(self.q.get(self.sym(leg, cp, k, f))) if self.pcr_enabled else None
                            for f in PCR_FIELDS for cp in "CP"]  # call_volume, put_volume, call_oi, put_oi
                    flow = [parse_number(self.q.get(self.sym(leg, cp, k, f)))
                            for cp in "CP" for f in FLOW_FIELDS]  # call_in, call_out, put_in, put_out
                    raw.append((i - half, k, *quote, *vols, *flow))
                self.store.add_option_quotes(now, info["contract"], raw)
                self.store.add_research(now, info["contract"], judge, spot_v, fut_v, price, judge_r,
                                        *depth, self.latest.get("weighted"), pcr=pcr,
                                        tsmc_spot=parse_number(self.q.get("2330.TW-Price")),
                                        tsmc_fut=tsmc_futures_value(self.q, now, self.cfg["futures"]["near"]),
                                        adr=self.latest.get("adr"))
            legs_latest[leg] = {"info": info, "settlement_tail": settlement_tail(now, info["expiry"]),
                                "atm": dict(price=price, mode=mode, weight=wtext, judge=judge, custom=custom),
                                "volatility": (judge_r, custom_r),
                                "pcr": {"enabled": self.pcr_enabled, **(pcr or {})}}
            if primary is None or info["expiry"] < legs_latest[primary]["info"]["expiry"]:
                primary = leg
        # market 每秒一列：target 用最近到期 leg 的目標價（research 各 leg 有自己的 target）
        self.store.add_market(now, spot_v, fut_v, legs_latest[primary]["atm"]["price"])
        self.latest.update(time=now, legs=legs_latest, primary=primary,
                           settlement_tail=legs_latest[primary]["settlement_tail"],
                           atm=legs_latest[primary]["atm"],
                           volatility=legs_latest[primary]["volatility"],
                           pcr=legs_latest[primary]["pcr"])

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
        # 漲跌基準與 ADR 基準溢價：13:45 一併記錄（無值就不記，顯示 -- 不假裝）
        near = self.cfg["futures"]["near"]
        for key, item in (("tsmc_close", "2330.TW-Price"), ("fut_close", f"FITX{near}.TF-Price"),
                          ("tsmc_fut_close", f"FICDF{near}.TF-Price")):
            x = parse_number(self.q.get(item))
            if x:
                self.store.set_daily(now.date(), key, x)
        adr = self.latest.get("adr") or {}
        if adr.get("adr_premium") is not None:
            self.store.set_daily(now.date(), "adr_base_premium", adr["adr_premium"])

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
