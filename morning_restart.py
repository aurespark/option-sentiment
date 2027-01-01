"""早上排程重啟：中信 XQ 每天早上自動登出的主方案（collector 的 stall 自動重新登入是備援）。

只在交易日 05:10–08:30 空檔執行（夜盤 05:00 結束後、08:45 開盤前），
休市日與時段外直接結束不重啟（--force 可繞過，供手動測試）。
步驟：PUT /api/shutdown 正常停 collector（絕不強制結束）→ 等 port 釋放 →
xq_start 重新登入 XQ 並等 DDE → 背景啟動 api.py → 輪詢 snapshot 確認起來。
每一步寫 data/morning_restart.log 也印 stdout；失敗 exit code 非 0。

排程註冊指令見 HANDOFF.md「早上排程重啟」。手動測試：--force 繞過時間護欄
（仍走正常 shutdown，收資料時段不要用，會中斷收資料）。
"""
import argparse
import contextlib
import io
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, time as dtime
from pathlib import Path

from calc.contract import is_trading_day

BASE = Path(__file__).resolve().parent
LOG_PATH = BASE / "data" / "morning_restart.log"
SNAPSHOT = "http://127.0.0.1:8000/api/snapshot"
SHUTDOWN = "http://127.0.0.1:8000/api/shutdown"
WINDOW = (dtime(5, 10), dtime(8, 30))  # 05:10 含、08:30 不含
STOP_TIMEOUT = 60    # 等舊 api.py 停掉（秒）
START_TIMEOUT = 60   # 等新 api.py 起來（秒）


def in_window(now):
    return WINDOW[0] <= now.time() < WINDOW[1]


def make_log(path=LOG_PATH, now=datetime.now):
    def log(msg):
        line = f"{now():%Y-%m-%d %H:%M:%S} {msg}"
        print(line, flush=True)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with open(path, "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except OSError:
            pass  # log 寫不進去不要擋重啟，stdout 還有
    return log


def snapshot_up(url=SNAPSHOT, timeout=3):
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return r.status == 200
    except (urllib.error.URLError, OSError):
        return False


def put_shutdown(url=SHUTDOWN, timeout=5):
    """送正常停止；連不上（沒在跑）回 False，視為已停。"""
    req = urllib.request.Request(url, method="PUT")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status < 400
    except urllib.error.HTTPError:
        return True  # 有回應代表程式在跑，交給等 port 釋放判斷成敗
    except (urllib.error.URLError, OSError):
        return False


def wait_until(pred, timeout, interval=2, sleep=time.sleep, clock=time.monotonic):
    end = clock() + timeout
    while True:
        if pred():
            return True
        if clock() >= end:
            return False
        sleep(interval)


def xq_relogin(log):
    """重用 xq_start 流程（開 XQ/補登入/等 DDE），把它的輸出收進 log。回 exit code。"""
    import xq_start

    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = xq_start.main()
    for line in buf.getvalue().splitlines():
        if line.strip():
            log(f"xq_start：{line}")
    return rc


def start_api(log):
    """背景啟動 api.py（.venv python、不開瀏覽器、不卡排程），輸出 append 到 data/api.log。"""
    venv_py = BASE / ".venv" / "Scripts" / "python.exe"
    py = str(venv_py) if venv_py.exists() else sys.executable
    (BASE / "data").mkdir(parents=True, exist_ok=True)
    out = open(BASE / "data" / "api.log", "a", encoding="utf-8")
    flags = 0
    if os.name == "nt":  # 脫離排程的 console，排程結束不帶走 api.py
        flags = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS
    p = subprocess.Popen([py, "api.py"], cwd=BASE, stdout=out, stderr=subprocess.STDOUT,
                         stdin=subprocess.DEVNULL, creationflags=flags, close_fds=True)
    log(f"已背景啟動 api.py（{py}，pid={p.pid}，輸出 data/api.log）")
    return p


def run(force=False, now=None, log=None, shutdown=put_shutdown, is_up=snapshot_up,
        relogin=None, start=None, wait=wait_until):
    """回 exit code：0 成功（含時段外護欄擋下）；非 0 失敗。相依函式可注入供測試。"""
    log = log or make_log()
    now = now or datetime.now()
    if not force and not is_trading_day(now.date()):
        log(f"今天 {now:%Y-%m-%d} 休市，不重啟。")
        return 0
    if not force and not in_window(now):
        log(f"不在 05:10–08:30 空檔（現在 {now:%H:%M}），不重啟。手動測試請加 --force。")
        return 0
    log("早上排程重啟開始" + ("（--force）" if force else ""))
    if shutdown():
        log("已送 PUT /api/shutdown，等舊程式停止 ...")
    else:
        log("collector 沒在跑（連不上 shutdown），視為已停。")
    if not wait(lambda: not is_up(), STOP_TIMEOUT):
        log(f"失敗：等 {STOP_TIMEOUT} 秒 snapshot 仍有回應，舊程式沒停乾淨，不啟動新的（避免雙訂閱）。")
        return 4
    rc = (relogin or (lambda: xq_relogin(log)))()
    if rc != 0:
        log(f"警告：xq_start 回 {rc}（XQ 登入/DDE 未確認），仍啟動 api.py，靠 collector 備援重新登入。")
    (start or (lambda: start_api(log)))()
    if not wait(is_up, START_TIMEOUT):
        log(f"失敗：等 {START_TIMEOUT} 秒 snapshot 沒起來，看 data/api.log。")
        return 5
    log("重啟完成，snapshot 正常。" if rc == 0 else "api.py 已起來，但 XQ 登入未確認（見上）。")
    return rc


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--force", action="store_true", help="繞過 05:10–08:30 護欄（手動測試用）")
    a = ap.parse_args()
    os.chdir(BASE)  # xq_start/api.py 用相對路徑讀 config.toml，排程的 cwd 不保證
    return run(force=a.force)


if __name__ == "__main__":
    sys.exit(main())
