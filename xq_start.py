"""啟動系統前先確認 XQ（中信 XQCTS）：沒開就自動開啟並登入，開著但停在登入畫面也補登入，
再等到 DDE 讀得到報價。start.bat 會先跑這支。

帳密從使用者環境變數 CTS_USER / CTS_PWD 讀，不寫在程式或設定檔裡。設定方式（設一次即可，新開的視窗才生效）：
    setx CTS_USER "帳號"
    setx CTS_PWD "密碼"
注意：setx 存的是明文，同一個 Windows 帳號下的程式都讀得到，不要在共用電腦上設定。

結束碼：0 = DDE 讀得到報價；1 = 沒有帳密、無法自動登入；2 = 等太久 DDE 仍讀不到值。
"""
import os
import subprocess
import sys
import time

from collector import load_config
from calc.common import parse_number

EXE = "daqCTS.exe"
LOGIN_TIMEOUT = 30   # 等登入視窗出現（秒）
DDE_TIMEOUT = 120    # 按下登入後，XQ 載入完、DDE 開始回值通常要幾十秒


def running(exe=EXE):
    out = subprocess.run(["tasklist", "/FI", f"IMAGENAME eq {exe}", "/NH"], capture_output=True, text=True, errors="replace").stdout
    return exe.lower() in out.lower()


def _fill_login(dlg):
    dlg.child_window(control_type="Edit", found_index=0).set_text(os.getenv("CTS_USER"))
    dlg.child_window(control_type="Edit", found_index=1).set_text(os.getenv("CTS_PWD"))
    dlg.child_window(title="登入", control_type="Button").click()


def login(path):
    """開 XQ、填帳密、按登入（同 D:\\04_Software_Development\\中信\\login.py）。"""
    from pywinauto import Application  # 只有要登入時才載入（載入要幾秒）

    app = Application(backend="uia").start(path)
    dlg = app.window(title_re=".*新致富王.*")
    dlg.wait("visible", timeout=LOGIN_TIMEOUT)
    _fill_login(dlg)


def login_if_window_open():
    """XQ 已在執行但停在登入畫面時補登入；沒有登入視窗（已登入）回 False。"""
    from pywinauto import Desktop

    for w in Desktop(backend="uia").windows(title_re=".*新致富王.*"):
        try:
            if w.child_window(title="登入", control_type="Button").exists(timeout=1):
                _fill_login(w)
                return True
        except Exception:
            continue  # 視窗剛關閉等競態，略過
    return False


def dismiss_server_error():
    """關掉「中國信託證券／伺服器錯誤」對話框（週末維護常見）。有關掉回 True。"""
    from pywinauto import Desktop

    for w in Desktop(backend="uia").windows(title="中國信託證券"):
        try:
            btn = w.child_window(title="確定", control_type="Button")
            if btn.exists(timeout=1):
                btn.click()
                return True
        except Exception:
            continue
    return False


def check_items(cfg):
    # 用台指期近月檢查 DDE：日夜盤都有值；加權指數 09:00 前沒值會白等到逾時
    near = cfg["futures"]["near"]
    return [f"FITX{near}.TF-Price", f"FITXN{near}.TF-Price"]


def dde_value(service, topic, item):
    """只做一次 request（不 advise），用完一定斷開，XQ 不會留下訂閱。讀不到回 None。"""
    from dde import DdeClient  # Windows only；延後載入讓 wait_for 測試能在 Linux 跑

    c = DdeClient(service, topic, lambda *_: None)
    try:
        return parse_number(c.request(item)) if c.connect() else None
    finally:
        c.close()


def wait_for(check, timeout, interval=2, sleep=time.sleep, clock=time.monotonic, on_poll=None):
    """每 interval 秒呼叫 check()，第一次回非 None 就回傳該值；超過 timeout 回 None。
    on_poll 在每次 check 沒值時呼叫（例如關掉錯誤對話框），例外不中斷等待。"""
    end = clock() + timeout
    while True:
        v = check()
        if v is not None:
            return v
        if clock() >= end:
            return None
        if on_poll:
            try:
                on_poll()
            except Exception:
                pass
        sleep(interval)


def main():
    cfg = load_config()
    service, topic = cfg["dde"]["service"], cfg["dde"]["topic"]
    have_creds = bool(os.getenv("CTS_USER") and os.getenv("CTS_PWD"))
    if running():
        print("XQ 已在執行，檢查 DDE ...")
        if all(dde_value(service, topic, i) is None for i in check_items(cfg)) and have_creds:
            try:
                if login_if_window_open():
                    print("XQ 停在登入畫面，已自動登入。")
            except Exception as e:
                print(f"自動登入失敗：{e!r}。請在 XQ 視窗手動登入，這裡會繼續等 DDE。")
    else:
        if not have_creds:
            print("XQ 沒有開，也沒有設定 CTS_USER / CTS_PWD，無法自動登入。請手動開 XQ 並登入，或先 setx 設定帳密。")
            return 1
        path = cfg.get("xq", {}).get("exe", r"C:\CTS_PLUS\daqCTS.exe")
        print(f"開啟並登入 XQ：{path}")
        try:
            login(path)
        except Exception as e:  # 登入畫面改版、找不到視窗等：交給使用者手動登入，DDE 檢查照做
            print(f"自動登入失敗：{e!r}。請在 XQ 視窗手動登入，這裡會繼續等 DDE。")
    items = check_items(cfg)
    print(f"等待 DDE（{service}|{topic} {' / '.join(items)}，最多 {DDE_TIMEOUT} 秒）...")
    server_error = []

    def on_poll():
        if dismiss_server_error() and not server_error:
            server_error.append(True)
            print("XQ 跳出「伺服器錯誤」已關閉：多半是週末維護或中信伺服器未回應，登入不會成功。")

    v = wait_for(lambda: next((x for i in items if (x := dde_value(service, topic, i)) is not None), None),
                 DDE_TIMEOUT, on_poll=on_poll)
    if v is None:
        if server_error:
            print("DDE 讀不到值，且 XQ 回報伺服器錯誤：請等交易時段再試，或確認網路後重新登入。")
        else:
            print("DDE 讀不到值。XQ 若已登入且畫面有報價，多半是 XQ 殘留了舊訂閱：請重開 XQ 後再執行 start.bat。")
        return 2
    print(f"DDE 測試成功：台指期近月 = {v}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
