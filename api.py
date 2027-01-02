"""階段 3：API。同一個程序內在背景執行緒跑 collector，前台跑 FastAPI。

啟動（XQ 須已開啟）：雙擊 start.bat（一鍵：建置、啟動、開瀏覽器），
或手動 .venv\\Scripts\\python api.py   → 畫面 http://127.0.0.1:8000/，API 文件 /docs
前端要先建置一次：cd web; npm install; npm run build（start.bat 會自動做）
預設只綁 127.0.0.1，沒有登入機制；遠端看只綁 Tailscale 私人 IP，不要 0.0.0.0 對外開放。
"""
import argparse
import asyncio
import copy
import json
import os
import sqlite3
import threading
import time
from dataclasses import asdict
from itertools import groupby
from datetime import datetime, timedelta
from statistics import median
from pathlib import Path
from typing import Annotated, Literal

from fastapi import FastAPI, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator

from calc.aggregate import agg_10s, macd_1m, pinning_stats, skew_events, skew_series, spread_stats
from calc.atm import parse_weight
from calc.common import parse_number
from calc.contract import LEGS, resolve_contracts
from calc.gap import butterfly, candles, iv_residual, mid, price_volume, sr_strength
from calc.iv import delta as bs_delta, implied_vol, years_to_expiry
from calc.volatility import VolResult, balance, call_vol as strike_call_vol, put_vol as strike_put_vol
from collector import merge
from engine import FUT_ROOTS, SPOT, tsmc_futures_value
from store import TS

MAX_RANGE = timedelta(days=3)  # 一次查詢的時間上限，避免整個 DB 撈出來

# ---- 可從網頁修改的設定（信任邊界：全部驗證） ----
Month = Annotated[str, StringConstraints(pattern=r"^(0[1-9]|1[0-2])$")]


class Leg(BaseModel):
    model_config = ConfigDict(extra="forbid")
    month: Month
    code: Annotated[str, StringConstraints(pattern=r"^[0-9A-Z]$")]


class Options(BaseModel):
    model_config = ConfigDict(extra="forbid")
    auto: bool = True  # 自動換約（預設開）；關掉才用下面手動 contract/month/code
    contract: Literal["週三", "週五"]
    levels: int = Field(ge=3, le=41)
    step: int = Field(gt=0, le=1000)
    custom_atm: int = Field(ge=0, le=200000)
    wed: Leg
    fri: Leg

    @model_validator(mode="after")
    def _check(self):
        if self.levels % 2 == 0:
            raise ValueError("levels 要是奇數，價平才會在正中間")
        if self.custom_atm % self.step:
            raise ValueError(f"custom_atm 要是履約價間距 {self.step} 的倍數（0 = 跟判斷價平相同）")
        return self


class WeightTable(BaseModel):
    model_config = ConfigDict(extra="forbid")
    am: list[str] = Field(min_length=5, max_length=5)
    pm: list[str] = Field(min_length=5, max_length=5)

    @field_validator("am", "pm")
    @classmethod
    def _parse(cls, v):
        bad = [x for x in v if parse_weight(x) == (0, 0)]
        if bad:
            raise ValueError(f"權重格式錯誤：{bad}（例：60:40、現貨、期貨）")
        return v


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    futures: dict[Literal["near", "far"], Month]
    options: Options
    weights: dict[Literal["wed", "fri"], WeightTable]

    @model_validator(mode="after")
    def _complete(self):
        if set(self.futures) != {"near", "far"} or set(self.weights) != {"wed", "fri"}:
            raise ValueError("futures 需要 near/far，weights 需要 wed/fri")
        return self


def editable(cfg):
    return {k: cfg[k] for k in ("futures", "options", "weights")}


# ---- 即時快照 ----
# 期貨 28 列全訂 Price+量+深度（2026-12-23）；非交易時段的列沒值回 None（前端顯示 --）。
FUT_FIELDS = {"price": "Price", "volume": "TotalVolume", "bid_contract": "NWTotalBidContract",
              "bid_size": "NWTotalBidSize", "ask_contract": "NWTotalAskContract", "ask_size": "NWTotalAskSize"}
# 商品名稱寫死對照，不訂閱 Name 欄位（精簡訂閱省下的就是這類不變欄位）
FUT_NAMES = {"FITX": "台指期貨", "FIMTX": "小型台指", "FITM": "微型台指", "FITE": "電子期貨",
             "FITF": "金融期貨", "FICDF": "台積電期貨", "FIQFF": "小型台積電期"}


def snapshot(cfg, src):
    """src：有 quotes、engine、status 的物件（LiveCollector）。"""
    q, e = dict(src.quotes), src.engine
    latest = dict(e.latest) if e else {}
    near, far = cfg["futures"]["near"], cfg["futures"]["far"]
    last = src.status.get("last_data")

    buysell = []
    for n in ("", "N"):  # 日盤（不含 N）、夜盤（含 N）；對應 Buy_Sell 工作表
        for m in (near, far):
            for root in FUT_ROOTS:
                sym = f"{root}{n}{m}.TF"
                r = {"symbol": sym, "name": f"{FUT_NAMES.get(root, root)} {int(m)}月", "session": "night" if n else "day"}
                r.update({k: parse_number(q.get(f"{sym}-{f}")) for k, f in FUT_FIELDS.items()})
                d = lambda a, b: None if r[a] is None or r[b] is None else r[a] - r[b]
                r["diff_contract"], r["diff_size"] = d("bid_contract", "ask_contract"), d("bid_size", "ask_size")
                buysell.append(r)

    def leg_options(leg):
        if not e or e.legs[leg]["info"] is None:
            return {}
        return {block: [{"strike": k, **{f"{cp.lower()}_{f.lower()}": parse_number(q.get(e.sym(leg, cp, k, f)))
                                          for cp in "CP" for f in ("Bid", "Price", "Ask")}} for k in strikes]
                for block, strikes in e.legs[leg]["blocks"].items()}

    legs_latest = latest.get("legs") or {}
    legs = {}
    for leg in LEGS:
        ll = legs_latest.get(leg) or {}
        legs[leg] = {"info": ll.get("info"), "atm": ll.get("atm"),
                     "settlement_tail": bool(ll.get("settlement_tail")),
                     "volatility": [asdict(r) for r in ll["volatility"]] if ll.get("volatility") else None,
                     "pcr": ll.get("pcr") or {"enabled": bool(cfg.get("research", {}).get("pcr_enabled", False))},
                     "options": leg_options(leg)}
    primary = latest.get("primary") or "wed"
    options = legs[primary]["options"]

    vol = latest.get("volatility")
    w = latest.get("weighted")
    return jsonable_encoder({
        "time": latest.get("time"),
        "connected": src.status.get("connected"),
        "data_age": round(time.time() - last, 1) if last else None,  # 距離上一筆 DDE 更新的秒數
        "quotes": {"spot": parse_number(q.get(SPOT)), "futures": parse_number(q.get(f"FITXN{near}.TF-Price")),
                   "tsmc": parse_number(q.get("2330.TW-Price")),
                   "tsmc_futures": tsmc_futures_value(q, latest.get("time") or datetime.now(), near),
                   "otc": parse_number(q.get("TPFI.TW-Price"))},
        "adr": latest.get("adr"),  # ADR 換算（Investing 抓取，含結構溢價，見 fetchers/adr.py）
        "prev": latest.get("prev"),  # 漲跌基準（昨收/日盤收盤，engine 13:45 記錄，無值前端顯示 --）
        "atm": latest.get("atm"),
        # 雙契約實際推導結果；engine 還沒 tick 就用現在時間推導
        "contracts": latest.get("contracts") or {"auto": bool(cfg["options"].get("auto", True)),
                                                  **resolve_contracts(cfg["options"], datetime.now())},
        "legs": legs, "primary": primary,
        "settlement_tail": bool(latest.get("settlement_tail")),  # 結算日 13:00–13:45 Call 降權、Put 優先
        "volatility": [asdict(r) for r in vol] if vol else None,
        "pcr": latest.get("pcr") or {"enabled": bool(cfg.get("research", {}).get("pcr_enabled", False))},
        "weighted": dict(zip(("total_vol", "instant_vol", "amount", "buy", "sell", "diff"), w)) if w else None,
        "options": options,
        "buysell": buysell,
        "errors": dict(e.errors) if e else {},
    })


# ---- App ----
class Utf8JSONResponse(JSONResponse):
    media_type = "application/json; charset=utf-8"  # 不寫 charset 時 PowerShell 5.1 會把中文訊息解成亂碼


def create_app(cfg, src):
    app = FastAPI(title="選擇權市場情緒系統", default_response_class=Utf8JSONResponse)
    db_path = cfg["paths"]["db"]

    def query(sql, args=()):
        # 每個請求自己開唯讀連線：collector 執行緒在寫，WAL 模式下讀寫互不阻擋
        con = sqlite3.connect(f"file:{Path(db_path).as_posix()}?mode=ro", uri=True)
        try:
            return con.execute(sql, args).fetchall()
        finally:
            con.close()

    def time_range(start, end, default_start):
        end = end or datetime.now()
        start = start or default_start(end)
        if start >= end:
            raise HTTPException(400, "start 要早於 end")
        if end - start > MAX_RANGE:
            raise HTTPException(400, f"查詢區間最長 {MAX_RANGE.days} 天")
        return start.strftime(TS), end.strftime(TS)

    two_hours = lambda end: end - timedelta(hours=2)

    def from_0800(end):  # 同 VBA：每天 08:00 清空後重新累積，EMA 從當天第一筆開始算
        d = end if end.hour >= 8 else end - timedelta(days=1)
        return d.replace(hour=8, minute=0, second=0, microsecond=0)

    Start = Annotated[datetime | None, Query(description="預設依端點而定")]
    End = Annotated[datetime | None, Query(description="預設現在")]
    Contract = Annotated[Literal["週三", "週五"] | None, Query(description="雙契約分開查；不給=全部")]

    def cfilter(contract, legacy_null=False):
        """contract 查詢條件；vol_strike 舊列 contract=NULL（單契約時代）一併算入。"""
        if contract is None:
            return "", ()
        return (" AND (contract=? OR contract IS NULL)" if legacy_null else " AND contract=?"), (contract,)

    @app.get("/api/snapshot")
    def get_snapshot():
        return snapshot(cfg, src)

    @app.get("/api/volatility")
    def get_volatility(start: Start = None, end: End = None, block: Literal["判斷價平", "自定價平"] | None = None):
        s, e = time_range(start, end, two_hours)
        sql = "SELECT * FROM volatility WHERE ts >= ? AND ts < ?" + (" AND block = ?" if block else "") + " ORDER BY rowid"
        rows = query(sql, (s, e, block) if block else (s, e))
        cols = ["ts", "contract", "block", "atm", "call_vol", "put_vol", "cp_vol", "atm_call", "atm_put", "open_call",
                "open_put", "call_adv", "put_adv", "adv_diff", "valid_call", "valid_put"]
        return {"columns": cols, "rows": rows}

    @app.get("/api/volatility/10s")
    def get_volatility_10s(start: Start = None, end: End = None, contract: Contract = None):
        s, e = time_range(start, end, two_hours)
        cf, ca = cfilter(contract)
        rows = query("SELECT ts, call_vol, put_vol, cp_vol FROM volatility WHERE block='判斷價平' "
                     f"AND ts >= ? AND ts < ?{cf} ORDER BY rowid", (s, e, *ca))
        out = agg_10s([(datetime.strptime(r[0], TS), *r[1:]) for r in rows])
        return {"columns": ["time", "call", "put", "cp"], "rows": jsonable_encoder(out)}

    @app.get("/api/volatility/strikes")
    def get_volatility_strikes(start: Start = None, end: End = None, contract: Contract = None):
        """判斷價平上下各檔：每 10 秒、每檔（offset，價平 = 0）的波動平均與進退加總。"""
        s, e = time_range(start, end, two_hours)
        # shortcut: strike 取 10 秒內最大值，價平在這 10 秒內換檔時會顯示新的履約價；只當標示用，不影響波動值
        cf, ca = cfilter(contract, legacy_null=True)
        rows = query("SELECT substr(ts, 1, 18) || '0', offset, MAX(strike), AVG(call_vol), AVG(put_vol), SUM(call_adv), SUM(put_adv) "
                     f"FROM vol_strike WHERE ts >= ? AND ts < ?{cf} GROUP BY 1, 2 ORDER BY 1, 2", (s, e, *ca))
        return {"columns": ["time", "offset", "strike", "call_vol", "put_vol", "call_adv", "put_adv"], "rows": rows}

    @app.get("/api/volatility/balance")
    def get_balance(start: Start = None, end: End = None, contract: Contract = None):
        """平衡價走勢：每 10 秒用各檔平均波動重算兩種平衡（同 calc.volatility.balance），並附期貨均價驗證是否到達。"""
        s, e = time_range(start, end, two_hours)
        cf, ca = cfilter(contract, legacy_null=True)
        rows = query("SELECT substr(ts, 1, 18) || '0', offset, MAX(strike), AVG(call_vol), AVG(put_vol) "
                     f"FROM vol_strike WHERE ts >= ? AND ts < ?{cf} GROUP BY 1, 2 ORDER BY 1, 2", (s, e, *ca))
        fut = dict(query("SELECT substr(ts, 1, 18) || '0', AVG(futures) FROM market WHERE ts >= ? AND ts < ? GROUP BY 1", (s, e)))
        out = []
        for t, grp in groupby(rows, key=lambda r: r[0]):
            grp = list(grp)
            center = next((r[2] for r in grp if r[1] == 0), None)
            if center is None:
                continue
            b = balance(VolResult("", atm_strike=center, strikes=[
                {"offset": o, "strike": k, "call_vol": c, "put_vol": p} for _, o, k, c, p in grp]), cfg["options"]["step"])
            out.append([t, center, *((b["price"], b["strike"], b["closest_strike"]) if b else (None,) * 3), fut.get(t)])
        return {"columns": ["time", "atm", "balance_price", "balance_strike", "closest_strike", "futures"], "rows": out}

    @app.get("/api/volatility/skew")
    def get_skew(start: Start = None, end: End = None, contract: Contract = None):
        """下檔偏斜（點數版，見 calc.volatility.skew）：每 10 秒 skew 與 15 分鐘變化，附期貨對照，
        以及本區間 Δskew 事件分組統計（需求壓力疑似 vs 資訊疑似，見 calc.aggregate.skew_events）。
        另並排基準校正版 skew_norm = skew / 價平跨式 mid（見 calc.volatility.skew_norm），
        其事件門檻 = 現行 10 點門檻除以本區間跨式中位數，兩版事件數可直接對照；
        既有點數版門檻不變。預設從今天 08:00 起，統計才有足夠的 30/60 分鐘後續資料。"""
        s, e = time_range(start, end, from_0800)
        # shortcut: 同 balance 端點，10 秒內價平換檔時該桶混到新舊履約價；只影響換檔那一桶
        cf, ca = cfilter(contract, legacy_null=True)
        rows = query("SELECT substr(ts, 1, 18) || '0', offset, AVG(call_vol), AVG(put_vol) FROM vol_strike "
                     f"WHERE ts >= ? AND ts < ? AND offset IN (-2, 0){cf} GROUP BY 1, 2 ORDER BY 1, 2", (s, e, *ca))
        fut = dict(query("SELECT substr(ts, 1, 18) || '0', AVG(futures) FROM market WHERE ts >= ? AND ts < ? GROUP BY 1", (s, e)))
        by_t = {}
        for t, offset, call, put in rows:
            by_t.setdefault(t, {})[offset] = (call, put)
        series, norm_series, straddles = [], [], []
        for t in sorted(by_t):
            p = by_t[t]
            put_m2 = p.get(-2, (None, None))[1]
            call0, put0 = p.get(0, (None, None))
            sk = put_m2 - put0 if put_m2 is not None and put0 is not None else None
            straddle = call0 + put0 if call0 is not None and put0 is not None else None
            if straddle and straddle > 0:
                straddles.append(straddle)
            norm = sk / straddle if sk is not None and straddle and straddle > 0 else None
            ts = datetime.strptime(t, TS)
            series.append((ts, sk, fut.get(t)))
            norm_series.append((ts, norm, fut.get(t)))
        dnorm = {t: ds for t, _s, ds, _f, _df in skew_series(norm_series)}
        out = [[t.strftime(TS), sk, ds, f, df, norm, dnorm.get(t)]
               for (t, sk, ds, f, df), (_t, norm, _f) in zip(skew_series(series), norm_series)]
        stats_norm = None
        if straddles:
            stats_norm = skew_events(norm_series, thresh=10.0 / median(straddles))
        return {"columns": ["time", "skew", "dskew15", "futures", "dfut15", "skew_norm", "dskew_norm15"],
                "rows": out, "stats": skew_events(series), "stats_norm": stats_norm}

    def current_ladder(ts, contract):
        """{履約價: offset}，只取 ts 這一秒的檔位。價平在同一分鐘內換檔時會有新舊兩組，
        整分鐘平均若照 (offset, strike) 分組，每檔會列兩次、殘差與支撐壓力也算錯。"""
        return dict(query("SELECT strike, offset FROM option_quote WHERE ts=? AND contract=?", (ts, contract)))

    @app.get("/api/volatility/smile")
    def get_smile(contract: Contract = None):
        """IV 微笑（分契約）：最新一分鐘各檔 Call/Put IV（BS 反解 mid）+ 量/OI 柱，
        附前一交易日最後一分鐘 IV 對照（異常檔位監控）。到期推導共用 calc.contract。"""
        contract = contract or min(resolve_contracts(cfg["options"], datetime.now()).values(),
                                   key=lambda c: c["expiry"])["contract"]
        latest = query("SELECT MAX(ts) FROM option_quote WHERE contract=?", (contract,))[0][0]
        if not latest:
            return {"time": None, "futures": None, "rows": []}
        minute = latest[:16]

        def fut_at(m):  # 該分鐘 research 沒期貨值時退回 market 最新一筆，缺值不讓端點 500
            v = query("SELECT AVG(futures) FROM research WHERE substr(ts,1,16)=?", (m,))[0][0]
            if v is None:
                r = query("SELECT futures FROM market WHERE futures IS NOT NULL AND substr(ts,1,16)<=? "
                          "ORDER BY ts DESC LIMIT 1", (m,))
                v = r[0][0] if r else None
            return v

        fut = fut_at(minute)
        prev_day = query("SELECT MAX(substr(ts,1,10)) FROM option_quote WHERE substr(ts,1,10) < ? AND contract=?",
                         (minute[:10], contract))[0][0]
        prev = {}
        if prev_day:
            pm = query("SELECT MAX(substr(ts,1,16)) FROM option_quote WHERE substr(ts,1,10)=? AND contract=?",
                       (prev_day, contract))[0][0]
            pfut = fut_at(pm)
            pdt = datetime.strptime(pm, "%Y-%m-%d %H:%M")
            pt = years_to_expiry(pdt, contract)
            for strike, cb, ca, pb, pa in query(
                    "SELECT strike, AVG(call_bid), AVG(call_ask), AVG(put_bid), AVG(put_ask) "
                    "FROM option_quote WHERE substr(ts,1,16)=? AND contract=? GROUP BY strike", (pm, contract)):
                prev[strike] = (
                    implied_vol((cb + ca) / 2 if cb is not None and ca is not None else None, pfut, strike, pt, True),
                    implied_vol((pb + pa) / 2 if pb is not None and pa is not None else None, pfut, strike, pt, False))
        mdt = datetime.strptime(minute, "%Y-%m-%d %H:%M")
        t = years_to_expiry(mdt, contract)
        rows, ladder = [], current_ladder(latest, contract)
        for r in query("SELECT strike, AVG(call_bid), AVG(call_ask), AVG(put_bid), AVG(put_ask), "
                       "AVG(call_volume), AVG(put_volume), AVG(call_oi), AVG(put_oi) "
                       "FROM option_quote WHERE substr(ts,1,16)=? AND contract=? GROUP BY strike ORDER BY strike",
                       (minute, contract)):
            strike, cb, ca, pb, pa, cv, pv, coi, poi = r
            if strike not in ladder:
                continue
            civ = implied_vol((cb + ca) / 2 if cb is not None and ca is not None else None, fut, strike, t, True)
            piv = implied_vol((pb + pa) / 2 if pb is not None and pa is not None else None, fut, strike, t, False)
            pc, pp = prev.get(strike, (None, None))
            rows.append({"offset": ladder[strike], "strike": strike,
                         "call_iv": civ, "put_iv": piv,
                         "call_iv_prev": pc, "put_iv_prev": pp,
                         "call_delta": bs_delta(fut, strike, t, civ, True),
                         "put_delta": bs_delta(fut, strike, t, piv, False),
                         "call_volume": cv, "put_volume": pv, "call_oi": coi, "put_oi": poi})
        return {"time": minute, "futures": fut, "contract": contract,
                "days_to_expiry": round(t * 365, 2), "rows": rows}

    @app.get("/api/volatility/gap")
    def get_gap(contract: Contract = None):
        """履約價缺口監控（繪圖）：最新一分鐘 11 檔梯表（Bid/Ask、量增量、缺口 1A/1B、
        壓力支撐強度未驗證）+ 加權指數與各檔權利金今日 5 分鐘 K 線 + 平衡價。
        買量=外盤增量、賣量=內盤增量（option_quote call_in/out、put_in/out 最近 1 分鐘差）；
        內外盤無值時買/賣/net 回 None（前端 --），量條退回總量增量代理。空資料回空結構，不 500。"""
        contract = contract or min(resolve_contracts(cfg["options"], datetime.now()).values(),
                                   key=lambda c: c["expiry"])["contract"]
        latest = query("SELECT MAX(ts) FROM option_quote WHERE contract=?", (contract,))[0][0]
        if not latest:
            return {"time": None, "contract": contract, "rows": [], "index_candles": [],
                    "strike_candles": {}, "strike_profile": {}, "balance_price": None, "balance": None}
        minute = latest[:16]
        fut = query("SELECT AVG(futures) FROM research WHERE substr(ts,1,16)=?", (minute,))[0][0]
        if fut is None:
            r = query("SELECT futures FROM market WHERE futures IS NOT NULL AND substr(ts,1,16)<=? "
                      "ORDER BY ts DESC LIMIT 1", (minute,))
            fut = r[0][0] if r else None
        t = years_to_expiry(datetime.strptime(minute, "%Y-%m-%d %H:%M"), contract)
        prev_min = (datetime.strptime(minute, "%Y-%m-%d %H:%M") - timedelta(minutes=1)).strftime("%Y-%m-%d %H:%M")
        have_flow = {"call_in", "call_out", "put_in", "put_out"} <= \
            {r[1] for r in query("PRAGMA table_info(option_quote)")}  # 舊 DB 未補欄時降級
        flow_cols = "MAX(call_in), MAX(call_out), MAX(put_in), MAX(put_out)" if have_flow else "NULL, NULL, NULL, NULL"
        prev_vol = {k: rest for k, *rest in query(
            f"SELECT strike, MAX(call_volume), MAX(put_volume), {flow_cols} FROM option_quote "
            "WHERE substr(ts,1,16)=? AND contract=? GROUP BY strike", (prev_min, contract))}
        rows, ladder = [], current_ladder(latest, contract)
        for r in query("SELECT strike, AVG(call_bid), AVG(call_ask), AVG(put_bid), AVG(put_ask), "
                       f"MAX(call_volume), MAX(put_volume), AVG(call_oi), AVG(put_oi), {flow_cols} "
                       "FROM option_quote WHERE substr(ts,1,16)=? AND contract=? GROUP BY strike ORDER BY strike",
                       (minute, contract)):
            strike, cb, ca, pb, pa, cv, pv, coi, poi, ci, co, pi, po = r
            if strike not in ladder:
                continue
            pcv, ppv, pci, pco, ppi, ppo = prev_vol.get(strike, (None,) * 6)
            def fdelta(cur, prev):  # 累計內外盤 1 分鐘增量；歸零重計時用目前累計
                if cur is None or prev is None:
                    return None
                return cur - prev if cur >= prev else cur
            cbv, csv_, pbv, psv = fdelta(co, pco), fdelta(ci, pci), fdelta(po, ppo), fdelta(pi, ppi)
            rows.append({"offset": ladder[strike], "strike": strike, "call_bid": cb, "call_ask": ca,
                         "put_bid": pb, "put_ask": pa, "call_volume": cv, "put_volume": pv,
                         "call_oi": coi, "put_oi": poi,
                         "call_vol_delta": cv - pcv if cv is not None and pcv is not None else None,
                         "put_vol_delta": pv - ppv if pv is not None and ppv is not None else None,
                         "call_net": cbv - csv_ if cbv is not None and csv_ is not None else None,
                         "put_net": pbv - psv if pbv is not None and psv is not None else None,
                         "call_buy_vol": cbv, "call_sell_vol": csv_,
                         "put_buy_vol": pbv, "put_sell_vol": psv,
                         "call_iv": implied_vol(mid(cb, ca), fut, strike, t, True),
                         "put_iv": implied_vol(mid(pb, pa), fut, strike, t, False)})
        atm_strike = next((r["strike"] for r in rows if r["offset"] == 0), None)
        for r in rows:  # 波動=時間價值點數，同 calc.volatility 定義，梯表橘柱與 C−P 差用
            cm, pm = mid(r["call_bid"], r["call_ask"]), mid(r["put_bid"], r["put_ask"])
            r["call_vol"] = strike_call_vol(atm_strike, r["strike"], cm) if atm_strike is not None and cm is not None else None
            r["put_vol"] = strike_put_vol(atm_strike, r["strike"], pm) if atm_strike is not None and pm is not None else None
            r["cp_diff"] = r["call_vol"] - r["put_vol"] if r["call_vol"] is not None and r["put_vol"] is not None else None
        for key, vals in [("call_bfly", butterfly([mid(r["call_bid"], r["call_ask"]) for r in rows])),
                          ("put_bfly", butterfly([mid(r["put_bid"], r["put_ask"]) for r in rows])),
                          ("call_iv_resid", iv_residual([r["call_iv"] for r in rows])),
                          ("put_iv_resid", iv_residual([r["put_iv"] for r in rows]))]:
            for r, v in zip(rows, vals):
                r[key] = v
        for r, (typ, strength) in zip(rows, sr_strength(rows)):
            r["sr_type"], r["sr_strength"] = typ, strength
        day = minute[:10] + " 08:00"
        # 加權 K 線只畫日盤 09:00-13:30，夜盤 spot 是收盤常數不畫（均 2026-12-28）
        index_candles = candles(query(
            "SELECT ts, spot FROM market WHERE ts>=? AND spot IS NOT NULL "
            "AND substr(ts,12,5) BETWEEN '09:00' AND '13:30' ORDER BY ts", (day,)))
        strike_candles, strike_profile = {}, {}
        strikes = [r["strike"] for r in rows]
        if strikes:
            marks = ",".join("?" * len(strikes))
            per = {}
            for ts, strike, cb, ca, pb, pa, cv, pv in query(
                    f"SELECT ts, strike, call_bid, call_ask, put_bid, put_ask, call_volume, put_volume FROM option_quote "
                    f"WHERE ts>=? AND contract=? AND strike IN ({marks}) ORDER BY ts", (day, contract, *strikes)):
                per.setdefault(f"{int(strike)}C", []).append((ts, mid(cb, ca), cv))
                per.setdefault(f"{int(strike)}P", []).append((ts, mid(pb, pa), pv))
            strike_candles = {k: candles([r[:2] for r in v]) for k, v in per.items()}
            strike_profile = {k: price_volume(v) for k, v in per.items()}
        bal = query("SELECT balance_price FROM research WHERE contract=? AND balance_price IS NOT NULL "
                    "ORDER BY ts DESC LIMIT 1", (contract,))
        # 梯表標記沿用既有 balance()（中位/最小差），不重算一套
        bal_obj = balance(VolResult("", atm_strike=atm_strike or 0, strikes=rows), cfg["options"]["step"]) if atm_strike else None
        return {"time": minute, "contract": contract, "futures": fut, "rows": rows,
                "index_candles": index_candles, "strike_candles": strike_candles,
                "strike_profile": strike_profile,
                "balance": bal_obj,
                "balance_price": (bal_obj or {}).get("price", bal[0][0] if bal else None)}

    @app.get("/api/adr/history")
    def get_adr_history():
        """ADR 折溢價歷史（research 存表，每分鐘平均，近 3 天）：ADR 頁趨勢圖用。
        無資料回空陣列，不假裝。"""
        since = (datetime.now() - timedelta(days=3)).strftime(TS)
        rows = query("SELECT substr(ts,1,16), AVG(adr_premium), AVG(adr_usd), AVG(usd_twd) "
                     "FROM research WHERE ts>=? AND adr_premium IS NOT NULL GROUP BY 1 ORDER BY 1",
                     (since,))
        return {"rows": [{"time": t, "premium": pr, "adr_usd": a, "usd_twd": f}
                         for t, pr, a, f in rows]}

    @app.get("/api/volatility/spread")
    def get_spread(start: Start = None, end: End = None, contract: Contract = None):
        """C−P 波動差 spread_atm = 價平 call_vol − put_vol（點，見 calc.volatility.spread_atm）：
        每 10 秒走勢與 |spread|，附期貨對照，以及分方向/波動兩件事的驗證統計
        （見 calc.aggregate.spread_stats，門檻用本區間歷史分位數）。舊 vol_strike 可重算。
        預設從今天 08:00 起。"""
        s, e = time_range(start, end, from_0800)
        cf, ca = cfilter(contract, legacy_null=True)
        rows = query("SELECT substr(ts, 1, 18) || '0', AVG(call_vol), AVG(put_vol) FROM vol_strike "
                     f"WHERE ts >= ? AND ts < ? AND offset = 0{cf} GROUP BY 1 ORDER BY 1", (s, e, *ca))
        fut = dict(query("SELECT substr(ts, 1, 18) || '0', AVG(futures) FROM market WHERE ts >= ? AND ts < ? GROUP BY 1", (s, e)))
        series = [(datetime.strptime(t, TS),
                   call - put if call is not None and put is not None else None, fut.get(t))
                  for t, call, put in rows]
        out = [[t.strftime(TS), sp, abs(sp) if sp is not None else None, f] for t, sp, f in series]
        return {"columns": ["time", "spread_atm", "spread_abs", "futures"], "rows": out,
                "stats": spread_stats(series)}

    @app.get("/api/research/pinning")
    def get_pinning(start: Start = None, end: End = None, contract: Contract = None):
        """到期日 pinning 分層驗證（見 calc.aggregate.pinning_stats）：現貨到最近
        50 點履約價距離、平衡價 30/60 分到達率，分到期/非到期日（含假日順延、
        結算區間未寫死）並加距離分箱。預設近 14 天、最長 31 天，
        每分鐘取最後一筆研究快照，避免把整月每秒資料撈出來。"""
        end = end or datetime.now()
        start = start or end - timedelta(days=14)
        if start >= end:
            raise HTTPException(400, "start 要早於 end")
        if end - start > timedelta(days=31):
            raise HTTPException(400, "查詢區間最長 31 天")
        cf, ca = cfilter(contract)
        rows = query("SELECT ts, contract, spot, futures, balance_price FROM research "
                     f"WHERE ts >= ? AND ts < ?{cf} AND rowid IN (SELECT MAX(rowid) FROM research "
                     "WHERE ts >= ? AND ts < ? GROUP BY substr(ts, 1, 16), contract) ORDER BY rowid",
                     (start.strftime(TS), end.strftime(TS), *ca, start.strftime(TS), end.strftime(TS)))
        series = [(datetime.strptime(t, TS), contract, spot, fut, bal) for t, contract, spot, fut, bal in rows]
        return {"start": start.strftime(TS), "end": end.strftime(TS), "rows": len(series),
                "stats": pinning_stats(series, cfg["options"]["step"])}

    @app.get("/api/research/pcr")
    def get_pcr(start: Start = None, end: End = None, contract: Contract = None):
        """PC ratio 走勢（價平上下檔 Put/Call 成交量比與未平倉比，每 10 秒平均）。
        無身分拆分的總量 PCR 只當情緒對照、不當方向訊號；config [research]
        pcr_enabled 關閉（預設）時沒有資料，enabled 回 false。預設從今天 08:00 起。"""
        s, e = time_range(start, end, from_0800)
        cf, ca = cfilter(contract)
        rows = query("SELECT substr(ts, 1, 18) || '0', AVG(pc_vol_ratio), AVG(pc_oi_ratio), "
                     "AVG(call_volume), AVG(put_volume), AVG(call_oi), AVG(put_oi) "
                     f"FROM research WHERE ts >= ? AND ts < ?{cf} GROUP BY 1 ORDER BY 1", (s, e, *ca))
        return {"enabled": bool(cfg.get("research", {}).get("pcr_enabled", False)),
                "columns": ["time", "pc_vol_ratio", "pc_oi_ratio", "call_volume", "put_volume", "call_oi", "put_oi"],
                "rows": rows}

    @app.get("/api/research/status")
    def get_research_status(start: Start = None, end: End = None):
        """研究資料收集狀況：筆數、時間範圍、skew/期貨深度欄位完整率，確認資料夠不夠做驗證。"""
        s, e = time_range(start, end, from_0800)
        r = query("SELECT COUNT(*), MIN(ts), MAX(ts), COUNT(skew), COUNT(fut_bid_size), COUNT(weighted_diff), "
                  "COUNT(spread_atm), COUNT(skew_norm), COUNT(pc_vol_ratio), COUNT(pc_oi_ratio) "
                  "FROM research WHERE ts >= ? AND ts < ?", (s, e))[0]
        q = query("SELECT COUNT(*), COUNT(call_bid), COUNT(put_bid) FROM option_quote WHERE ts >= ? AND ts < ?", (s, e))[0]
        return {"start": s, "end": e, "research_rows": r[0], "first": r[1], "last": r[2],
                "skew_rows": r[3], "fut_depth_rows": r[4], "weighted_rows": r[5],
                "spread_rows": r[6], "skew_norm_rows": r[7], "pc_vol_rows": r[8], "pc_oi_rows": r[9],
                "option_quote_rows": q[0], "call_bid_rows": q[1], "put_bid_rows": q[2]}

    @app.get("/api/research/export")
    def export_research(table: Literal["research", "option_quote"] = "research",
                        start: Start = None, end: End = None):
        """匯出研究資料 CSV（UTF-8 BOM，Excel 可直接開），供離線驗證分析。"""
        s, e = time_range(start, end, from_0800)
        rows = query(f"SELECT * FROM {table} WHERE ts >= ? AND ts < ? ORDER BY rowid", (s, e))
        cols = [d[1] for d in query(f"PRAGMA table_info({table})")]
        body = "\ufeff" + "\n".join([",".join(cols)] + [",".join("" if v is None else str(v) for v in r) for r in rows])
        return Response(body, media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="{table}.csv"'})

    @app.get("/api/weighted")
    def get_weighted(start: Start = None, end: End = None):
        s, e = time_range(start, end, two_hours)
        rows = query("SELECT ts, seq, total_vol, instant_vol, amount, buy, sell, diff FROM weighted WHERE ts >= ? AND ts < ? ORDER BY rowid", (s, e))
        return {"columns": ["ts", "seq", "total_vol", "instant_vol", "amount", "buy", "sell", "diff"], "rows": rows}

    @app.get("/api/weighted/macd")
    def get_weighted_macd(start: Start = None, end: End = None):
        s, e = time_range(start, end, from_0800)
        # 權值股只在日盤 09:00-13:30 有意義，夜盤段不畫 MACD（均 2026-12-28）
        rows = query("SELECT ts, total_vol, instant_vol, amount, buy, sell, diff FROM weighted "
                     "WHERE ts >= ? AND ts < ? AND substr(ts,12,5) BETWEEN '09:00' AND '13:30' ORDER BY rowid", (s, e))
        out = macd_1m([(datetime.strptime(r[0], TS), *r[1:]) for r in rows])
        cols = ["minute", "total_vol", "instant_vol", "amount", "buy", "sell", "diff", "buy_ratio", "sell_ratio",
                "net", "ema_fast", "ema_slow", "dif", "macd", "osc", "signal"]
        return {"columns": cols, "rows": jsonable_encoder(out)}

    @app.get("/api/log")
    def get_log(limit: int = Query(200, ge=1, le=5000), all: int = Query(0)):
        # 預設只看連線/斷線/重連/警告/錯誤：掛載類 DEBUG 與舊版 INFO 掛載洗版不顯示
        where = "" if all else "WHERE level != 'DEBUG' AND message NOT LIKE '掛載選擇權%' "
        return query(f"SELECT ts, module, level, message FROM log {where}ORDER BY rowid DESC LIMIT ?", (limit,))

    @app.get("/api/config")
    def get_config():
        return editable(cfg)

    app.state.shutdown = None  # main() 填入；測試或未掛 uvicorn 時為 None

    # 用 PUT 而非 POST：跨站網頁無法不經 CORS 預檢就送 PUT，而本服務不開 CORS，所以只有本機頁面/指令能關掉它
    @app.put("/api/shutdown", status_code=202)
    def shutdown():
        if app.state.shutdown is None:
            raise HTTPException(503, "這個執行方式不支援從網頁停止")
        app.state.shutdown()
        return {"message": "正在停止：關閉網頁服務並斷開 DDE"}

    @app.put("/api/config")
    def put_config(s: Settings):
        data = s.model_dump()
        p = Path(cfg["paths"]["settings"])
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, p)  # 先寫暫存檔再改名，寫到一半當機也不會壞掉
        new = merge(copy.deepcopy(cfg), data)
        cfg.update(new)
        if src.engine:
            src.engine.pending_cfg = copy.deepcopy(new)
        return editable(cfg)

    @app.websocket("/ws")
    async def ws(sock: WebSocket):
        await sock.accept()
        try:
            while True:
                await sock.send_json(snapshot(cfg, src))
                await asyncio.sleep(1)
        except WebSocketDisconnect:
            pass

    dist = Path(__file__).parent / "web" / "dist"
    if dist.exists():  # cd web && npm run build 之後才有；要放在所有 API 路由之後
        app.mount("/", StaticFiles(directory=dist, html=True), name="web")
    return app


def ensure_port_free(port):
    """啟動 collector（開始 DDE 訂閱）之前先確認 port 沒被占用。
    否則第二份程式會先訂閱一輪、才在 uvicorn 綁 port 時失敗，白白消耗 XQ 訂閱數。"""
    import socket

    with socket.socket() as s:
        try:
            s.bind(("127.0.0.1", port))
        except OSError:
            raise SystemExit(f"127.0.0.1:{port} 已被占用：系統可能已經在執行，不要重複啟動。"
                             f"請開 http://127.0.0.1:{port}/")
    # shortcut: 檢查後放開、uvicorn 再綁，中間有極小競態；同機手動啟動可接受


def pick_host(host, port):
    """遠端看的 host（Tailscale IP）綁不到就退回本機，不要讓看盤設定拖垮收資料：
    Tailscale 沒連上、IP 打錯、開機後服務還沒起來，都只影響手機看、本機照常收集。
    0.0.0.0 一律退回：本服務沒有登入機制，對外開放等於誰都能改設定、停收資料。"""
    import socket

    if host == "127.0.0.1":
        return host
    if host in ("0.0.0.0", "::"):
        print(f"警告：server host={host} 是對外開放，已退回 127.0.0.1；遠端看請設 Tailscale IP")
        return "127.0.0.1"
    with socket.socket() as s:
        try:
            s.bind((host, port))
        except OSError:
            print(f"警告：綁不到 {host}:{port}（Tailscale 沒連上或 IP 打錯），先只開本機 127.0.0.1，收資料不受影響")
            return "127.0.0.1"
    return host


def main():
    import uvicorn

    from collector import LiveCollector, load_config
    from store import Store

    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", default="config.toml")
    ap.add_argument("--db", help="覆寫 config 的 DB 路徑")
    ap.add_argument("--port", type=int, default=8000)
    a = ap.parse_args()
    cfg = load_config(a.config)
    if a.db:
        cfg["paths"]["db"] = a.db
    ensure_port_free(a.port)
    host = pick_host(cfg.get("server", {}).get("host", "127.0.0.1"), a.port)
    col = LiveCollector(copy.deepcopy(cfg), Store(cfg["paths"]["db"]))
    col.stop_on_console_close()
    th = threading.Thread(target=col.run, name="collector", daemon=True)
    th.start()
    if not col.ready.wait(30):
        col.stop.set()  # 先讓 collector 斷開 DDE 再結束，不要直接殺掉執行緒留殘留訂閱
        th.join(10)
        raise SystemExit("collector 30 秒內沒有啟動完成，已停止並斷開 DDE")
    app = create_app(cfg, col)
    # 網頁開著的 WebSocket 不擋停止；Claude 終端機分頁送不到 Ctrl+C，所以另開 PUT /api/shutdown
    server = uvicorn.Server(uvicorn.Config(app, host=host, port=a.port, timeout_graceful_shutdown=3))
    if host != "127.0.0.1":  # 本機 start.bat 檢查與瀏覽器仍走 127.0.0.1，另開一個同 app 伺服器
        local = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=a.port, timeout_graceful_shutdown=3))
        threading.Thread(target=local.run, name="local-server", daemon=True).start()
    app.state.shutdown = lambda: setattr(server, "should_exit", True)
    try:
        server.run()
    finally:
        col.stop.set()
        th.join(10)  # 等 collector 斷開 DDE 再結束；正常不到 1 秒，卡住時寧可多等也不要留殘留訂閱
        if th.is_alive():
            print("警告：collector 10 秒內未結束，XQ 端可能留有 DDE 訂閱；若之後連不上請重開 XQ")


if __name__ == "__main__":
    main()
