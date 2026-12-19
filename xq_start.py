"""啟動系統前先確認 XQ（中信 XQCTS）：沒開就自動開啟並登入，再等到 DDE 讀得到報價。start.bat 會先跑這支。

帳密從使用者環境變數 CTS_USER / CTS_PWD 讀，不寫在程式或設定檔裡。設定方式（設一次即可，新開的視窗才生效）：
    setx CTS_USER "帳號"
    setx CTS_PWD "密碼"

結束碼：0 = DDE 讀得到報價；1 = 沒有帳密、無法自動登入；2 = 等太久 DDE 仍讀不到值。
"""
import os
import subprocess
import sys
import time

from collector import load_config
from dde import DdeClient
from calc.common import parse_number
from engine import SPOT

EXE = "daqCTS.exe"
LOGIN_TIMEOUT = 30   # 等登入視窗出現（秒）
DDE_TIMEOUT = 120    # 按下登入後，XQ 載入完、DDE 開始回值通常要幾十秒


def running(exe=EXE):
    out = subprocess.run(["tasklist", "/FI", f"IMAGENAME eq {exe}", "/NH"], capture_output=True, text=True, errors="replace").stdout
    return exe.lower() in out.lower()


def login(path):
    """同 D:\\04_Software_Development\\中信\\login.py：開 XQ、填帳密、按登入。"""
    from pywinauto import Application  # 只有要登入時才載入（載入要幾秒）

    user, pwd = os.getenv("CTS_USER"), os.getenv("CTS_PWD")
    app = Application(backend="uia").start(path)
    dlg = app.window(title_re=".*新致富王.*")
    dlg.wait("visible", timeout=LOGIN_TIMEOUT)
    dlg.child_window(control_type="Edit", found_index=0).set_text(user)
    dlg.child_window(control_type="Edit", found_index=1).set_text(pwd)
    dlg.child_window(title="登入", control_type="Button").click()


def dde_value(service, topic, item=SPOT):
    """只做一次 request（不 advise），用完一定斷開，XQ 不會留下訂閱。讀不到回 None。"""
    c = DdeClient(service, topic, lambda *_: None)
    try:
        return parse_number(c.request(item)) if c.connect() else None
    finally:
        c.close()


def wait_for(check, timeout, interval=2, sleep=time.sleep, clock=time.monotonic):
    """每 interval 秒呼叫 check()，第一次回非 None 就回傳該值；超過 timeout 回 None。"""
    end = clock() + timeout
    while True:
        v = check()
        if v is not None:
            return v
        if clock() >= end:
            return None
        sleep(interval)


def main():
    cfg = load_config()
    service, topic = cfg["dde"]["service"], cfg["dde"]["topic"]
    if running():
        print("XQ 已在執行，檢查 DDE ...")
    else:
        if not (os.getenv("CTS_USER") and os.getenv("CTS_PWD")):
            print("XQ 沒有開，也沒有設定 CTS_USER / CTS_PWD，無法自動登入。請手動開 XQ 並登入，或先 setx 設定帳密。")
            return 1
        path = cfg.get("xq", {}).get("exe", r"C:\CTS_PLUS\daqCTS.exe")
        print(f"開啟並登入 XQ：{path}")
        try:
            login(path)
        except Exception as e:  # 登入畫面改版、找不到視窗等：交給使用者手動登入，DDE 檢查照做
            print(f"自動登入失敗：{e!r}。請在 XQ 視窗手動登入，這裡會繼續等 DDE。")
    print(f"等待 DDE（{service}|{topic} {SPOT}，最多 {DDE_TIMEOUT} 秒）...")
    v = wait_for(lambda: dde_value(service, topic), DDE_TIMEOUT)
    if v is None:
        print("DDE 讀不到值。XQ 若已登入且畫面有報價，多半是 XQ 殘留了舊訂閱：請重開 XQ 後再執行 start.bat。")
        return 2
    print(f"DDE 測試成功：{SPOT} = {v}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
