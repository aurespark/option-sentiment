"""階段 2：資料收集程序。

即時（XQ 須已開啟）：python collector.py
重播 dde_poc 錄下的 CSV：python collector.py --replay dde_log_xxx.csv --db data/replay.db
停止：Ctrl+C。設定在 config.toml。
"""
import argparse
import csv
import json
import os
import sys
import threading
import time
import tomllib
from datetime import datetime, timedelta
from pathlib import Path

from calc.contract import in_session
from engine import Engine
from store import Store

RETRY_SECONDS = 10   # advise/unadvise 失敗的 item 多久重試一次
STALL_SECONDS = 60   # 交易時段內多久沒收到任何報價，視為訂閱已默默失效
STALL_RETRY = 600    # 看門狗重連後還是沒報價，下一次重連至少隔這麼久（避免假日整天重連）
RECONNECT_MAX = 60   # 重連退避上限（秒）
RELOGIN_COOLDOWN = 600  # 自動重新登入冷卻（秒）：避免登入失敗時一直按登入被鎖帳號


def stalled(now, now_ts, last_data, last_watchdog, connected_since=0):
    """連線還在、但報價停了（或從來沒來過：XQ 接受對話卻不給值，2026-12-11 實測）。
    只在交易時段判斷（週末/假日沒報價是正常的）。資料曾經流動過就停滯 60 秒觸發；
    從沒資料、或看門狗重連後仍沒資料，則拉長到 STALL_RETRY 才再試，避免整天重連
    反而把 XQ 訂閱數耗掉。"""
    if not in_session(now):  # 休市日/週末沒報價正常，不觸發看門狗與自動重新登入
        return False
    if last_data and last_data > last_watchdog:
        return now_ts - last_data >= STALL_SECONDS
    start = max(connected_since or 0, last_watchdog or 0)
    return bool(start) and now_ts - start >= (STALL_RETRY if last_watchdog else STALL_SECONDS)


def relogin_due(now_ts, last_attempt, have_creds):
    """自動重新登入的純判斷：有帳密環境變數、且距上次嘗試已過冷卻才試。
    觸發前提（長時間無資料）由 stalled() 把關，這裡只管冷卻與帳密。"""
    return bool(have_creds) and now_ts - (last_attempt or 0) >= RELOGIN_COOLDOWN


def run_relogin(store, login_fn=None, dismiss_fn=None):
    """在背景執行緒跑：關伺服器錯誤對話框 → 若停在登入畫面就填帳密登入。
    結果寫 log；例外只記 log，不可弄死 collector。帳密只由 xq_start 讀環境變數，
    不經過這裡、不寫 log。login_fn/dismiss_fn 可注入供測試。"""
    try:
        if login_fn is None or dismiss_fn is None:
            from xq_start import dismiss_server_error, login_if_window_open  # 延後載入避免循環 import
            login_fn = login_fn or login_if_window_open
            dismiss_fn = dismiss_fn or dismiss_server_error
        if dismiss_fn():
            store.log("xq", "WARNING", "自動重新登入：已關閉 XQ「伺服器錯誤」對話框（維護或伺服器未回應時登入不會成功）")
        if login_fn():
            store.log("xq", "INFO", "自動重新登入：XQ 停在登入畫面，已填帳密按登入，等報價恢復")
        else:
            store.log("xq", "WARNING", "自動重新登入：找不到登入視窗（XQ 可能已登入但沒報價，或未開啟），"
                                       f"{RELOGIN_COOLDOWN // 60} 分鐘後若仍無資料再試")
    except Exception as e:
        store.log("xq", "ERROR", f"自動重新登入失敗：{type(e).__name__}: {e}，請手動確認 XQ 登入狀態")


def _single_instance():
    """Windows named mutex：同一時間只允許一個 collector。
    雙開會把每個 item 訂閱兩份，XQ 訂閱數累積到上限就拒絕所有 DDE（交接文件第 3 節）。"""
    if sys.platform != "win32":
        return None
    import ctypes

    k32 = ctypes.windll.kernel32
    k32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
    k32.CreateMutexW.restype = ctypes.c_void_p
    k32.CloseHandle.argtypes = [ctypes.c_void_p]
    handle = k32.CreateMutexW(None, False, "Local\\option-sentiment-collector")
    if handle and k32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
        k32.CloseHandle(handle)
        raise SystemExit("系統已經在執行，不要重複啟動（會讓 XQ 的 DDE 訂閱變兩份）。"
                         "請用已開啟的 http://127.0.0.1:8000/")
    return handle


class Subscriber:
    """把 Engine 要的 item 集合同步到 DDE：多的退訂、少的先 request 取初值再 advise。

    items 只記「真的訂成功」的 item。advise/unadvise 失敗的不假裝完成，
    留在 pending 裡由 collector 每 RETRY_SECONDS 秒重試（舊版失敗就不再訂，
    那個 item 會整天沒報價）。"""

    def __init__(self, client, quotes, store, should_stop=None):
        self.c, self.q, self.store = client, quotes, store
        self.items, self.wanted = set(), set()
        self.should_stop = should_stop or (lambda: False)
        self._failed = frozenset()  # 上次失敗集合，相同就不重複寫 log
        self._no_values = False     # 上次同步是否全部 request 都回 None（只寫一次 log）

    @property
    def pending(self):
        return (self.wanted - self.items) | (self.items - self.wanted)

    def __call__(self, wanted):
        self.wanted = set(wanted)
        if self.c.hconv is None:  # 斷線中：記下來，重連後 resync
            self.items = set()
            return
        failed = []
        for it in sorted(self.items - self.wanted):
            if self.should_stop():  # 停止中不要再做數百次交易，close() 會斷開整條對話
                return
            if self.c.unadvise(it):
                self.items.discard(it)
                self.q.pop(it, None)
            else:
                failed.append(it)  # 還訂著，留著下次再退
        added = got = 0
        for it in sorted(self.wanted - self.items):
            if self.should_stop():
                return
            added += 1
            v = self.c.request(it)  # advise 不一定立刻推送目前值，先取一次
            if v is not None:
                self.q[it] = v
                got += 1
            else:
                self.q.pop(it, None)  # 取不到初值就清掉舊值，不要拿過期報價當即時值
            if self.c.advise(it):
                self.items.add(it)
            else:
                failed.append(it)
        # 全部 item 都取不到值不是個別商品沒成交，是 XQ 不給值（未登入或殘留訂閱卡住）
        no_values = added >= 10 and got == 0
        if no_values and not self._no_values:
            self.store.log("dde", "ERROR",
                           f"XQ 連上了但 {added} 個 item 全部取不到值：請確認 XQ 已登入且報價有跳動，"
                           "必要時完全關閉 XQ 再重開（殘留訂閱卡住時只能這樣恢復）")
        elif got and self._no_values:
            self.store.log("dde", "INFO", "XQ 報價恢復")
        if added:
            self._no_values = no_values
        failed = frozenset(failed)
        if failed != self._failed:
            if failed:
                self.store.log("dde", "WARNING",
                               f"訂閱/退訂失敗 {len(failed)} 個（{self.c.err()}），{RETRY_SECONDS} 秒後重試："
                               f"{sorted(failed)[:10]}")
            elif self._failed:
                self.store.log("dde", "INFO", "訂閱已全部成功")
            self._failed = failed

    def retry(self):
        if self.pending and self.c.hconv is not None:
            self(self.wanted)

    def resync(self):
        self.items = set()
        for it in list(self.q):  # 重連後不要留著斷線前的舊報價
            if it not in self.wanted:
                self.q.pop(it)
        self(self.wanted)


class LiveCollector:
    """即時收集。DDE 物件在呼叫 run() 的執行緒建立：DDEML 的 callback 只會回到建立它的執行緒。
    API 從其他執行緒讀 quotes / engine.latest / status，只讀不寫。"""

    def __init__(self, cfg, store):
        self._mutex = _single_instance()  # 雙開先擋下，不要等訂閱兩份才發現
        self.cfg, self.store = cfg, store
        self.quotes, self.engine = {}, None
        self.status = {"connected": False, "last_data": None}
        self.ready, self.stop, self.done = threading.Event(), threading.Event(), threading.Event()
        self._relogin_at, self._relogin_thread = 0.0, None

    def _maybe_relogin(self, now, last_watchdog, connected_since):
        """長時間無資料（stalled）時背景嘗試重新登入：中信早上自動登出後，
        collector 整夜開著也能自己登回來。pywinauto 慢操作不阻塞收資料執行緒。"""
        if self._relogin_thread and self._relogin_thread.is_alive():
            return
        have_creds = bool(os.getenv("CTS_USER") and os.getenv("CTS_PWD"))
        if not relogin_due(time.time(), self._relogin_at, have_creds):
            return
        if not stalled(now, time.time(), self.status["last_data"], last_watchdog, connected_since):
            return
        self._relogin_at = time.time()
        self.store.log("xq", "WARNING", "長時間沒有報價，嘗試自動重新登入 XQ（背景執行，不影響收資料）")
        self._relogin_thread = threading.Thread(target=run_relogin, args=(self.store,), daemon=True)
        self._relogin_thread.start()

    def _on_data(self, item, value):
        self.quotes[item] = value
        self.status["last_data"] = time.time()

    def run(self):
        from dde import DdeClient
        from fetchers.adr import AdrFetcher
        from fetchers.taifex import fetch_html, parse_top

        cfg, store = self.cfg, self.store
        client = DdeClient(cfg["dde"]["service"], cfg["dde"]["topic"], self._on_data)
        try:
            connected = client.connect()
            store.log("dde", "INFO" if connected else "ERROR",
                      f"{'已連線' if connected else '連不到'} {cfg['dde']['service']}|{cfg['dde']['topic']}"
                      + ("" if connected else f"（{client.err()}），會自動重連。XQ 是否已開啟並登入？"))
            sub = Subscriber(client, self.quotes, store, should_stop=self.stop.is_set)
            adr = AdrFetcher(cfg, store.log)
            adr.start()  # 背景 60 秒抓一次 Investing，不阻塞收資料
            self.engine = Engine(cfg, store, self.quotes, sub,
                                 fetch_top=lambda: parse_top(fetch_html()), adr_source=adr)
            self.ready.set()
            last = None
            retry_at = time.monotonic() + 5      # 下次重連時間
            backoff = 5                          # 重連間隔，失敗就加倍到 RECONNECT_MAX
            pending_at = time.monotonic() + RETRY_SECONDS
            was_connected, last_watchdog = connected, 0.0
            connected_since = time.time() if connected else 0.0
            while not self.stop.is_set():
                client.pump()
                now = datetime.now().replace(microsecond=0)
                mono = time.monotonic()
                self._maybe_relogin(now, last_watchdog, connected_since)
                if client.hconv is not None and stalled(now, time.time(), self.status["last_data"],
                                                        last_watchdog, connected_since):
                    # 連線還在但報價停了/從沒來過：訂閱可能已失效，斷開重連
                    last_watchdog = time.time()
                    store.log("dde", "WARNING",
                              "交易時段沒有報價進來（XQ 可能未登入或殘留訂閱卡住），斷開並重新連線訂閱；"
                              f"若仍無報價，{STALL_RETRY // 60} 分鐘後再試，期間請確認 XQ 狀態")
                    client.disconnect()
                    retry_at, backoff, was_connected, connected_since = mono, 5, False, 0.0
                self.status["connected"] = client.hconv is not None
                if was_connected and client.hconv is None:
                    store.log("dde", "WARNING", "DDE 斷線，自動重連中（XQ 關閉或重開時屬正常）")
                    retry_at, connected_since = min(retry_at, mono + backoff), 0.0
                was_connected = client.hconv is not None
                if client.hconv is None and mono >= retry_at and not self.stop.is_set():
                    if client.connect():
                        store.log("dde", "INFO", "重新連線成功，重新訂閱")
                        backoff, was_connected, connected_since = 5, True, time.time()
                        self.status["connected"] = True
                        sub.resync()
                        pending_at = mono + RETRY_SECONDS
                    else:
                        backoff = min(backoff * 2, RECONNECT_MAX)
                        retry_at = mono + backoff
                        store.log("dde", "WARNING", f"重連失敗（{client.err()}），{backoff} 秒後再試")
                elif client.hconv is not None and mono >= pending_at:
                    pending_at = mono + RETRY_SECONDS
                    sub.retry()  # 之前 advise/unadvise 失敗的 item
                if now != last:
                    last = now
                    try:
                        self.engine.tick(now)
                    except Exception as e:  # 某一秒出錯只跳過那一秒，不能讓整個收集執行緒結束
                        store.log("collector", "ERROR", f"tick 失敗：{type(e).__name__}: {e}", now)
                time.sleep(0.01)
        finally:
            if 'adr' in locals():
                adr.stop()
            client.close()
            store.log("dde", "INFO", "已斷開 DDE（XQ 端訂閱一併結束）")
            store.commit()
            if self._mutex:
                import ctypes
                ctypes.windll.kernel32.CloseHandle(self._mutex)
                self._mutex = None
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
