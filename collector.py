"""階段 2：資料收集程序。

即時（XQ 須已開啟）：python collector.py
重播 dde_poc 錄下的 CSV：python collector.py --replay dde_log_xxx.csv --db data/replay.db
停止：Ctrl+C。設定在 config.toml。
"""
import argparse
import csv
import json
import threading
import time
import tomllib
from datetime import datetime, timedelta
from pathlib import Path

from engine import Engine
from store import Store


class Subscriber:
    """把 Engine 要的 item 集合同步到 DDE：多的退訂、少的先 request 取初值再 advise。"""

    def __init__(self, client, quotes, store):
        self.c, self.q, self.store, self.items, self.wanted = client, quotes, store, set(), set()

    def __call__(self, wanted):
        if self.c.hconv is None:  # 斷線中：記下來，重連後 resync
            self.items = set()
            self.wanted = set(wanted)
            return
        for it in self.items - wanted:
            self.c.unadvise(it)
            self.q.pop(it, None)
        failed = []
        for it in sorted(wanted - self.items):
            v = self.c.request(it)  # advise 不一定立刻推送目前值，先取一次
            if v is not None:
                self.q[it] = v
            if not self.c.advise(it):
                failed.append(it)
        if failed:
            self.store.log("dde", "WARNING", f"advise 失敗 {len(failed)} 個：{failed[:10]}")
        self.items, self.wanted = set(wanted), set(wanted)

    def resync(self):
        self.items = set()
        self(self.wanted)


class LiveCollector:
    """即時收集。DDE 物件在呼叫 run() 的執行緒建立：DDEML 的 callback 只會回到建立它的執行緒。
    API 從其他執行緒讀 quotes / engine.latest / status，只讀不寫。"""

    def __init__(self, cfg, store):
        self.cfg, self.store = cfg, store
        self.quotes, self.engine = {}, None
        self.status = {"connected": False, "last_data": None}
        self.ready, self.stop, self.done = threading.Event(), threading.Event(), threading.Event()

    def _on_data(self, item, value):
        self.quotes[item] = value
        self.status["last_data"] = time.time()

    def run(self):
        from dde import DdeClient
        from fetchers.taifex import fetch_html, parse_top

        cfg, store = self.cfg, self.store
        client = DdeClient(cfg["dde"]["service"], cfg["dde"]["topic"], self._on_data)
        connected = client.connect()
        store.log("dde", "INFO" if connected else "ERROR",
                  f"{'已連線' if connected else '連不到'} {cfg['dde']['service']}|{cfg['dde']['topic']}")
        sub = Subscriber(client, self.quotes, store)
        self.engine = Engine(cfg, store, self.quotes, sub, fetch_top=lambda: parse_top(fetch_html()))
        self.ready.set()
        last, last_retry = None, time.monotonic()
        try:
            while not self.stop.is_set():
                client.pump()
                self.status["connected"] = client.hconv is not None
                if client.hconv is None and time.monotonic() - last_retry >= 5:
                    last_retry = time.monotonic()
                    if client.connect():
                        store.log("dde", "INFO", "重新連線成功，重新訂閱")
                        sub.resync()
                now = datetime.now().replace(microsecond=0)
                if now != last:
                    last = now
                    try:
                        self.engine.tick(now)
                    except Exception as e:  # 某一秒出錯只跳過那一秒，不能讓整個收集執行緒結束
                        store.log("collector", "ERROR", f"tick 失敗：{type(e).__name__}: {e}", now)
                time.sleep(0.01)
        finally:
            client.close()
            store.log("dde", "INFO", "已斷開 DDE（XQ 端訂閱一併結束）")
            store.commit()
            self.done.set()

    def stop_on_console_close(self):
        """Ctrl+C、關掉視窗或終端機分頁、登出、關機時，先斷開 DDE 再結束（Windows 只給約 5 秒）。
        強制結束（工作管理員、taskkill /F）攔不到，XQ 端可能留下沒關的對話。"""
        import ctypes

        @ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_uint)
        def handler(event):
            self.stop.set()
            self.done.wait(4)
            return 0  # 交給下一個處理器：Ctrl+C 給 Python、關視窗走系統預設結束

        ctypes.windll.kernel32.SetConsoleCtrlHandler(handler, True)
        self._console_handler = handler  # 保留參考，避免 callback 被回收


def load_config(path="config.toml"):
    """config.toml 為預設值；同資料夾的 config.local.toml（本機路徑等，不進 git）覆蓋在上面；
    網頁改過的設定存在 paths.settings（JSON），最後再覆蓋。"""
    with open(path, "rb") as f:
        cfg = tomllib.load(f)
    local = Path(path).with_name("config.local.toml")
    if local.exists():
        with open(local, "rb") as f:
            merge(cfg, tomllib.load(f))
    p = Path(cfg["paths"]["settings"])
    if p.exists():
        merge(cfg, json.loads(p.read_text(encoding="utf-8")))
    return cfg


def merge(base, over):
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            merge(base[k], v)
        else:
            base[k] = v
    return base


def run_replay(cfg, store, path):
    """依 CSV 的收到時間重播：每跨過一秒就 tick 一次，tick 只看得到該秒之前收到的值。"""
    quotes = {}
    engine = Engine(cfg, store, quotes, subscribe=lambda items: None, fetch_top=None)
    nxt = None
    with open(path, encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            t = datetime.fromisoformat(row["recv_time"])
            if nxt is None:
                nxt = t.replace(microsecond=0) + timedelta(seconds=1)
            while nxt <= t:
                engine.tick(nxt)
                nxt += timedelta(seconds=1)
            quotes[row["item"]] = row["value"]
    if nxt:
        engine.tick(nxt)
    return engine


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", default="config.toml")
    ap.add_argument("--db", help="覆寫 config 的 DB 路徑")
    ap.add_argument("--replay", help="dde_poc.py 輸出的 CSV")
    a = ap.parse_args()
    cfg = load_config(a.config)
    if a.db:
        cfg["paths"]["db"] = a.db
    if a.replay:  # 重播的匯出檔放在重播 DB 旁邊，不覆蓋正式資料
        if not a.db:
            ap.error("--replay 需要搭配 --db，避免寫進正式 DB")
        cfg["paths"]["csv_dir"] = str(Path(a.db).parent / "replay_csv")
    store = Store(cfg["paths"]["db"])
    if a.replay:
        run_replay(cfg, store, a.replay)
        store.commit()
        for t in ("volatility", "weighted", "log"):
            print(t, store.db.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0])
    else:
        col = LiveCollector(cfg, store)
        col.stop_on_console_close()
        try:
            col.run()
        except KeyboardInterrupt:
            store.log("collector", "INFO", "使用者停止")
            store.commit()


if __name__ == "__main__":
    main()
