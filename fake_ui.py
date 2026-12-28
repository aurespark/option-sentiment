"""改版面用的假 DDE 後端：不連 XQ、不上網、不碰 data/，全天都有會跳動的假報價。

後端：.venv\\Scripts\\python fake_ui.py      → 127.0.0.1:8001
前端：cd web; npm run dev:fake               → http://127.0.0.1:8002/（存檔即時更新）
假資料只寫在系統暫存資料夾，每次啟動清掉重建。
"""
import math
import re
import shutil
import tempfile
import threading
import time
import tomllib
from datetime import datetime, time as clock, timedelta
from pathlib import Path

import uvicorn

import calc.weighted
import engine as eng
from api import create_app, ensure_port_free
from calc.contract import FRI_CODES
from calc.iv import bs_price, years_to_expiry
from fetchers.taifex import parse_top
from store import Store

ROOT = Path(__file__).parent
PORT = 8001
SEED_HOURS, SEED_STEP = 10, 10  # 啟動時先補的歷史：至少幾小時、間隔幾秒，讓走勢圖有東西
OPTION = re.compile(r"TX(.)N\d\d([CP])(\d+)\.TF-(\w+)")
STOCK = {"2330": 2000.0, "TPFI": 270.0}


def wave(now, phase=0.0):
    """約 -1～1 的平滑起伏，同一時間同一結果。"""
    t = now.timestamp()
    return 0.6 * math.sin(t / 2700 + phase) + 0.3 * math.sin(t / 410 + 2 * phase) + 0.1 * math.sin(t / 7 + 3 * phase)


def fake_value(item, now):
    spot = 38900 + 120 * wave(now)
    phase = sum(map(ord, item.split("-")[0])) % 63 / 10
    volume = (now.hour * 3600 + now.minute * 60 + now.second) * (1 + phase / 3)
    field = item.rsplit("-", 1)[1]
    if m := OPTION.match(item):
        code, cp, k = m[1], m[2], int(m[3])
        t = max(years_to_expiry(now, "週五" if code in FRI_CODES.values() else "週三"), 1e-4)
        iv = 0.2 + 0.02 * wave(now, phase) + 0.8 * abs(k / spot - 1)
        mid = bs_price(spot, k, t, iv, cp == "C")
        price = {"Bid": mid * 0.99, "Price": mid, "Ask": mid * 1.01 + 0.5}
        volume *= 8 if phase > 5.9 else 1  # 少數檔位爆量，才看得到異常標記
        size = {"TotalVolume": volume / 10, "OI": 500 + 300 * phase, "InSize": volume / 22, "OutSize": volume / 19}
    elif ".TF-" in item:
        base = STOCK["2330"] * (1 + 0.01 * wave(now)) if item.startswith(("FICDF", "FIQFF")) else spot + 40
        price = {"Price": base}
        size = {"TotalVolume": volume, "NWTotalBidContract": 400 + 80 * wave(now, phase),
                "NWTotalAskContract": 400 - 80 * wave(now, phase), "NWTotalBidSize": 900 + 200 * wave(now, phase),
                "NWTotalAskSize": 900 - 200 * wave(now, phase)}
    else:
        base = spot if item == eng.SPOT else STOCK.get(item.split(".")[0], 100 + 40 * phase) * (1 + 0.01 * wave(now, phase))
        # 成交價輪流落在委買/委賣，權值股買賣力道才會兩邊都有
        price = {"Bid": base * 0.999, "Ask": base * 1.001, "Price": base * (1.001 if wave(now, 9 * phase) > 0 else 0.999)}
        if item in (eng.SPOT, "TPFI.TW-Price"):
            price["Price"] = base
        size = {"TotalVolume": volume, "Volume": 5 + 4 * wave(now, phase)}
    return f"{price[field]:.{1 if OPTION.match(item) else 2}f}" if field in price else str(round(size[field]))


class FakeSource:
    """取代 LiveCollector，提供 create_app 要的 quotes / engine / status。"""

    def __init__(self, cfg, store):
        self.quotes, self.items, self.now = {}, set(), datetime.now()
        self.status = {"connected": True, "last_data": time.time()}
        self.engine = eng.Engine(cfg, store, self.quotes, self.subscribe, adr_source=self)

    def subscribe(self, items):  # 同真 DDE：訂閱當下就取得初值
        self.items = set(items)
        self.quotes.update({i: fake_value(i, self.now) for i in self.items})

    def get(self):  # AdrFetcher 介面
        return {"adr_usd": 325 + 4 * wave(self.now, 1), "usd_twd": 33.04, "ts": self.now.strftime("%Y-%m-%d %H:%M:%S")}

    def tick(self, now):
        self.now = now
        self.subscribe(self.items)
        self.status["last_data"] = time.time()
        self.engine.tick(now)

    def run(self):
        while True:
            self.tick(datetime.now().replace(microsecond=0))
            time.sleep(1)


def main():
    ensure_port_free(PORT)
    tmp = Path(tempfile.gettempdir()) / "option-sentiment-fake-ui"
    shutil.rmtree(tmp, ignore_errors=True)
    # 只讀 config.toml，不讀 config.local.toml / settings.json；所有輸出路徑都改到暫存資料夾
    cfg = tomllib.loads((ROOT / "config.toml").read_text(encoding="utf-8"))
    cfg["paths"] = {"db": str(tmp / "fake.db"), "csv_dir": str(tmp / "csv"),
                    "export_dir": str(tmp / "export"), "settings": str(tmp / "settings.json")}
    # 休市、收盤後也要有畫面；每日匯出/抓期交所的排程不跑
    eng.in_session = eng.in_weighted_window = eng.is_trading_day = lambda _: True
    calc.weighted.SUM_START, calc.weighted.SUM_END = clock.min, clock.max
    eng.TASKS = ()

    store = Store(cfg["paths"]["db"])
    store.db.execute("PRAGMA synchronous=OFF")
    now = datetime.now().replace(microsecond=0)
    store.set_list(now.date(), parse_top((ROOT / "tests/fixtures/taifex_top.html").read_text(encoding="utf-8")))
    for d in range(3):
        for key, v in (("spot_close", 38850), ("tsmc_close", 1990), ("fut_close", 38880),
                       ("tsmc_fut_close", 1995), ("adr_base_premium", 0.07)):
            store.set_daily(now.date() - timedelta(days=d), key, v)
    src = FakeSource(cfg, store)
    print("產生假歷史資料中…", flush=True)
    for s in range(60, 0, -SEED_STEP):  # 前一日最後一分鐘，給 IV 微笑的前日對照
        src.tick(now - timedelta(days=1, seconds=s))
    since_open = (now - now.replace(hour=8, minute=45, second=0)).seconds  # 日盤圖只畫 09:00–13:30，至少補到最近一次開盤
    for s in range(max(SEED_HOURS * 3600, since_open), 0, -SEED_STEP):
        src.tick(now - timedelta(seconds=s))
    assert not src.engine.errors, src.engine.errors
    threading.Thread(target=src.run, daemon=True).start()
    uvicorn.run(create_app(cfg, src), host="127.0.0.1", port=PORT, log_level="warning")


if __name__ == "__main__":
    main()
