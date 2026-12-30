"""台積電 ADR（TSM）換算（對應 v6.1 modAdr：抓 Yahoo 報價換算台股價）。

XQ DDE 官方文件明寫「不提供海外資訊輸出」（代碼表雖列 .US 美國個股，
中信版 XQCTS 未實機驗證有值），Investing 2026-12-30 實測回 403 擋抓取，改抓 Yahoo chart API（含盤前盤後）。
抓取在背景執行緒、60 秒一次節制頻率；抓不到沿用前值並寫 log，不崩 collector。
匯率同抓 Yahoo TWD=X，抓不到用 config [adr] usd_twd 預設值。
公式（均定案）：
  換算價 = ADR(USD) × USD/TWD ÷ 5（1 ADR = 5 股台積電）
  折溢價率 = (換算價 − 2330 收盤) / 2330 收盤（含長期結構溢價，不可直接當隔日漲幅；
             日盤 2330 為即時價、夜盤為收盤殘值）
  推估指數影響 = 折溢價率 × 權重（config [adr] weight，預設 0.44）× 加權指數
    （絕對溢價含結構溢價，方向看溢價變化：基準 = 台股收盤時對應溢價，
      增量點數 = (目前溢價 − 基準溢價) × 權重 × 加權指數）
匯率敏感度：匯率升貶 1% 使換算價同向變動 1%（fx_sensitivity_twd = 換算價 × 1%），
指數點數敏感度 = 權重 × (換算價×1% / 2330) × 加權指數，可拆匯率貢獻與 ADR 本身漲跌。
"""
import json
import re
import threading
import urllib.request

ADR_URL = "https://query1.finance.yahoo.com/v8/finance/chart/TSM?interval=1m&range=1d&includePrePost=true"
FX_URL = "https://query1.finance.yahoo.com/v8/finance/chart/TWD=X?interval=1m&range=1d"
# Investing 頁面價格標記（改版時改這裡）：data-test="instrument-price-last" 或 JSON-LD "price"
PRICE_RES = (
    re.compile(r'data-test="instrument-price-last"[^>]*>([\d,]+(?:\.\d+)?)<'),
    re.compile(r'"price"\s*:\s*"?([\d,]+(?:\.\d+)?)"?'),
)


def parse_price(page):
    """解析最新價：Yahoo chart JSON 取最後一筆 close（含盤前盤後），
    退回 meta.regularMarketPrice；Investing HTML 標記保留相容。解析不到回 None。"""
    try:
        result = json.loads(page)["chart"]["result"][0]
        closes = [c for c in result["indicators"]["quote"][0]["close"] if c]
        if closes:
            return float(closes[-1])
        v = result["meta"].get("regularMarketPrice")
        return float(v) if v else None
    except Exception:
        pass
    for rx in PRICE_RES:
        m = rx.search(page or "")
        if m:
            try:
                v = float(m.group(1).replace(",", ""))
            except ValueError:
                continue
            if v > 0:
                return v
    return None


def fetch_html(url, timeout=10):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        if r.status != 200:
            raise OSError(f"ADR 來源回應 {r.status}：{url}")
        return r.read().decode("utf-8", errors="replace")


def choose_ref(tsmc_spot, tsmc_fut, in_day_window):
    """溢價換算基準（均 2026-12-30 定案）：09:00–13:30 用台積電現貨；
    現貨無數字或非該時段改用台積電期貨。期貨也無值才退回現貨殘值。
    回傳 (價格, 來源)；都無值 (None, None)。"""
    if in_day_window and tsmc_spot:
        return tsmc_spot, "現貨"
    if tsmc_fut:
        return tsmc_fut, "期貨"
    return (tsmc_spot, "現貨") if tsmc_spot else (None, None)


def convert(adr_usd, usd_twd, tsmc_spot, index, weight=0.44, base_premium=None):
    """換算結果 dict；任一必要值缺失回 None 欄位，不假裝有值。
    base_premium：台股收盤時對應溢價（基準），溢價變化與增量點數以此為準。"""
    out = {"adr_usd": adr_usd, "usd_twd": usd_twd, "adr_twd": None,
           "adr_premium": None, "adr_index_points": None,
           "adr_base_premium": base_premium, "adr_premium_change": None,
           "adr_delta_points": None,
           "fx_sensitivity_twd": None, "fx_sensitivity_points": None}
    if adr_usd and usd_twd:
        out["adr_twd"] = adr_usd * usd_twd / 5
        out["fx_sensitivity_twd"] = out["adr_twd"] * 0.01  # 匯率變動 1% 的換算價影響
        if tsmc_spot:
            out["adr_premium"] = (out["adr_twd"] - tsmc_spot) / tsmc_spot
            if base_premium is not None:
                out["adr_premium_change"] = out["adr_premium"] - base_premium
            if index:
                out["adr_index_points"] = out["adr_premium"] * weight * index
                if out["adr_premium_change"] is not None:
                    out["adr_delta_points"] = out["adr_premium_change"] * weight * index
                out["fx_sensitivity_points"] = weight * (out["fx_sensitivity_twd"] / tsmc_spot) * index
    return out


class AdrFetcher:
    """背景抓 ADR + 匯率，get() 非阻塞回最近值 {"adr_usd", "usd_twd", "ts"}。
    抓取失敗沿用前值、錯誤只 log 一次（同 collector 看門狗風格）。"""

    def __init__(self, cfg, log, fetch=fetch_html):
        adr = cfg.get("adr", {})
        self.enabled = bool(adr.get("enabled", True))
        self.interval = max(30, int(adr.get("interval_seconds", 60)))  # 節制：最快 30 秒一次
        self.adr_url = adr.get("url") or ADR_URL
        self.fx_url = adr.get("fx_url") or FX_URL
        self.fx_fallback = adr.get("usd_twd")  # 匯率抓不到時的預設值（config 寫明日期）
        self.log, self.fetch = log, fetch
        self._value = {"adr_usd": None, "usd_twd": self.fx_fallback, "ts": None}
        self._error = None
        self._stop = threading.Event()
        self._thread = None

    def get(self):
        return dict(self._value)

    def poll_once(self):
        """抓一次（測試可直接呼叫）；成功更新、失敗沿用前值。回傳目前值。"""
        if not self.enabled:
            return self.get()
        try:
            adr = parse_price(self.fetch(self.adr_url))
            fx = parse_price(self.fetch(self.fx_url)) or self.fx_fallback
            if adr is None:
                raise ValueError("ADR 來源解析不到價格（可能改版）")
            from datetime import datetime
            self._value = {"adr_usd": adr, "usd_twd": fx, "ts": datetime.now().strftime("%Y-%m-%d %H:%M:%S")}
            if self._error:
                self.log("adr", "INFO", f"ADR 抓取恢復：TSM {adr} USD、匯率 {fx}")
                self._error = None
        except Exception as e:  # 網頁改版/斷網：沿用前值，不影響收資料
            msg = f"{type(e).__name__}: {e}"
            if msg != self._error:
                self._error = msg
                self.log("adr", "WARNING", f"ADR 抓取失敗，沿用前值 {self._value['adr_usd']}：{msg}")
        return self.get()

    def start(self):
        if not self.enabled or self._thread:
            return
        def run():
            while not self._stop.is_set():
                self.poll_once()
                self._stop.wait(self.interval)
        self._thread = threading.Thread(target=run, name="adr-fetcher", daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
