"""XQ DDE client：ctypes 呼叫 Windows DDEML（ANSI 版），advise 熱連結。callback 只在呼叫 pump() 的執行緒觸發。"""
import ctypes
import sys
from ctypes import wintypes as wt

u32 = ctypes.WinDLL("user32", use_last_error=True)
H = ctypes.c_void_p  # HCONV / HSZ / HDDEDATA 都是指標大小的 handle

CP_WINANSI = 1004  # XQ 是 ANSI 的 DDE 伺服器：用 W 版 API 時 advise 回報成功卻收不到資料
CF_TEXT = 1
APPCMD_CLIENTONLY = 0x10
XTYP_ADVDATA = 0x4010
XTYP_ADVSTART = 0x1030
XTYP_ADVSTOP = 0x8040
XTYP_REQUEST = 0x20B0
XTYP_DISCONNECT = 0x80C2
DDE_FACK = 0x8000
TIMEOUT_MS = 5000

CALLBACK = ctypes.WINFUNCTYPE(H, wt.UINT, wt.UINT, H, H, H, H, ctypes.c_size_t, ctypes.c_size_t)

u32.DdeInitializeA.argtypes = [ctypes.POINTER(wt.DWORD), CALLBACK, wt.DWORD, wt.DWORD]
u32.DdeInitializeA.restype = wt.UINT
u32.DdeUninitialize.argtypes = [wt.DWORD]
u32.DdeCreateStringHandleA.argtypes = [wt.DWORD, ctypes.c_char_p, ctypes.c_int]
u32.DdeCreateStringHandleA.restype = H
u32.DdeQueryStringA.argtypes = [wt.DWORD, H, ctypes.c_char_p, wt.DWORD, ctypes.c_int]
u32.DdeQueryStringA.restype = wt.DWORD
u32.DdeConnect.argtypes = [wt.DWORD, H, H, ctypes.c_void_p]
u32.DdeConnect.restype = H
u32.DdeDisconnect.argtypes = [H]
u32.DdeClientTransaction.argtypes = [ctypes.c_void_p, wt.DWORD, H, H, wt.UINT, wt.UINT, wt.DWORD, ctypes.POINTER(wt.DWORD)]
u32.DdeClientTransaction.restype = H
u32.DdeGetData.argtypes = [H, ctypes.c_void_p, wt.DWORD, wt.DWORD]
u32.DdeGetData.restype = wt.DWORD
u32.DdeFreeDataHandle.argtypes = [H]
u32.DdeGetLastError.argtypes = [wt.DWORD]
u32.DdeGetLastError.restype = wt.UINT
u32.PeekMessageA.argtypes = [ctypes.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT, wt.UINT]
u32.TranslateMessage.argtypes = [ctypes.POINTER(wt.MSG)]
u32.DispatchMessageA.argtypes = [ctypes.POINTER(wt.MSG)]


def decode(raw: bytes) -> str:
    # XQ 以 CF_TEXT 回傳 ANSI（繁中 Windows 為 cp950），結尾有 NUL
    return raw.split(b"\0", 1)[0].decode("cp950", errors="replace").strip()


class DdeClient:
    def __init__(self, service, topic, on_data):
        self.service, self.topic, self.on_data = service, topic, on_data
        self.inst = wt.DWORD(0)
        self.hconv = None
        self._cb = CALLBACK(self._callback)  # 保留參考，避免被 GC 後 DDEML 呼叫到已釋放的函式
        rc = u32.DdeInitializeA(ctypes.byref(self.inst), self._cb, APPCMD_CLIENTONLY, 0)
        if rc != 0:
            raise OSError(f"DdeInitialize 失敗，DMLERR={rc:#x}")
        self._hsz = {}

    def hsz(self, s):
        if s not in self._hsz:
            self._hsz[s] = u32.DdeCreateStringHandleA(self.inst, s.encode("cp950"), CP_WINANSI)
        return self._hsz[s]

    def name(self, hsz):
        buf = ctypes.create_string_buffer(256)
        u32.DdeQueryStringA(self.inst, hsz, buf, 256, CP_WINANSI)
        return buf.value.decode("cp950")

    def err(self):
        return f"DMLERR={u32.DdeGetLastError(self.inst):#x}"

    def connect(self):
        self.hconv = u32.DdeConnect(self.inst, self.hsz(self.service), self.hsz(self.topic), None)
        return bool(self.hconv)

    def _transact(self, item, xtyp):
        res = wt.DWORD(0)
        return u32.DdeClientTransaction(None, 0, self.hconv, self.hsz(item), CF_TEXT, xtyp, TIMEOUT_MS, ctypes.byref(res))

    def advise(self, item):
        return bool(self._transact(item, XTYP_ADVSTART))

    def unadvise(self, item):
        return bool(self._transact(item, XTYP_ADVSTOP))

    def request(self, item):
        hdata = self._transact(item, XTYP_REQUEST)
        if not hdata:
            return None
        try:
            return decode(self._read(hdata))
        finally:
            u32.DdeFreeDataHandle(hdata)

    @staticmethod
    def _read(hdata):
        n = u32.DdeGetData(hdata, None, 0, 0)
        buf = ctypes.create_string_buffer(n)
        u32.DdeGetData(hdata, buf, n, 0)
        return buf.raw

    def _callback(self, xtyp, fmt, hconv, hsz1, hsz2, hdata, d1, d2):
        try:
            if xtyp == XTYP_ADVDATA:
                self.on_data(self.name(hsz2), decode(self._read(hdata)) if hdata else "")
                return DDE_FACK
            if xtyp == XTYP_DISCONNECT:
                self.hconv = None
        except Exception as e:  # callback 內的例外不能往外丟，否則 DDEML 會卡住
            print(f"callback 例外：{e!r}", file=sys.stderr)
        return 0

    def pump(self):
        # DDEML 的 callback 只會在建立 instance 的執行緒處理訊息時被呼叫
        msg = wt.MSG()
        while u32.PeekMessageA(ctypes.byref(msg), None, 0, 0, 1):
            u32.TranslateMessage(ctypes.byref(msg))
            u32.DispatchMessageA(ctypes.byref(msg))

    def close(self):
        if self.hconv:
            u32.DdeDisconnect(self.hconv)
        u32.DdeUninitialize(self.inst)
