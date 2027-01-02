"""每秒原始數字推送端（2026-12-29 均定案：推到台股監控空間顯示，不經 LLM）。

預設關閉：config [push] enabled=true 且 url 非空才送。url/token 只放
config.local.toml（不進 git）。POST JSON 原始數字，不做判讀；背景執行緒送、
上一筆未回就丟棄新筆，絕不拖慢每秒收集。失敗只回報狀態變化（呼叫端記 log）。
shortcut: 台股監控空間目前沒有公開接收端點，url 需填之後的 relay/接收服務；
空間端 ingestoption action 先備好，傳輸通了才算端到端完成。
"""
import json
import threading
import urllib.request


def build_payload(latest, spot, futures, tsmc=None, tsmc_futures=None, token=""):
    """engine.latest → 台股監控空間 pushoptionlive 的原始數字格式（不做判讀）。
    callIn/callOut/putIn/putOut 為上下 5 檔 1 分鐘增量合計（買=外盤、賣=內盤）。"""
    legs = []
    for leg in ("wed", "fri"):
        ll = (latest.get("legs") or {}).get(leg)
        if not ll:
            continue
        judge = ll["volatility"][0] if ll.get("volatility") else None
        strikes = judge.strikes if judge else []
        total = lambda k: (sum(d[k] for d in strikes if d.get(k) is not None)
                           if any(d.get(k) is not None for d in strikes) else None)
        pcr = ll.get("pcr") or {}
        legs.append({
            "leg": leg, "contract": (ll.get("info") or {}).get("contract"),
            "atm": (ll.get("atm") or {}).get("judge"),
            "balancePrice": getattr(judge.balance, "price", None) if judge else None,
            "balanceStrike": getattr(judge.balance, "strike", None) if judge else None,
            "skew": getattr(judge, "skew", None), "skewNorm": getattr(judge, "skew_norm", None),
            "spreadAtm": getattr(judge, "spread_atm", None),
            "pcVolRatio": pcr.get("volume"), "pcOiRatio": pcr.get("oi"),
            "callIn": total("call_sell_vol"), "callOut": total("call_buy_vol"),
            "putIn": total("put_sell_vol"), "putOut": total("put_buy_vol"),
        })
    t = latest.get("time")
    w = latest.get("weighted")
    adr = latest.get("adr") or {}
    return {"ts": int(t.timestamp() * 1000) if t else 0, "token": token,
            "spot": spot, "futures": futures, "tsmc": tsmc, "tsmcFutures": tsmc_futures,
            "primary": latest.get("primary") or "wed", "legs": legs,
            "weighted": {"buy": w[3], "sell": w[4], "diff": w[5]} if w else None,
            "adr": {"premium": adr.get("adr_premium"),
                    "premiumChange": adr.get("adr_premium_change"),
                    "deltaPoints": adr.get("adr_delta_points"),
                    "indexPoints": adr.get("adr_index_points")} if adr else None,
            "settlementTail": bool(latest.get("settlement_tail"))}


class Pusher:
    def __init__(self, cfg, opener=None):
        p = cfg.get("push", {}) or {}
        self.url = (p.get("url") or "").strip()
        self.token = (p.get("token") or "").strip()
        self.interval = max(1, int(p.get("interval_seconds", 1)))
        self.enabled = bool(p.get("enabled", False)) and bool(self.url)
        self._opener = opener or urllib.request.urlopen
        self._busy = threading.Lock()
        self._last_sent = None
        self.state = None  # None/True/False，狀態變化才回報

    def maybe_send(self, now, payload_fn):
        """到間隔且沒在送就背景送一筆；回傳狀態變化訊息或 None（不阻塞 tick）。"""
        if not self.enabled:
            return None
        if self._last_sent and (now - self._last_sent).total_seconds() < self.interval:
            return None
        if not self._busy.acquire(blocking=False):
            return None  # 上一筆還沒回，丟棄這秒（原始數字下一秒就有新的）
        self._last_sent = now
        payload = payload_fn(); payload.setdefault("token", self.token)
        threading.Thread(target=self._send, args=(payload,), daemon=True).start()
        return None

    def _send(self, payload):
        try:
            req = urllib.request.Request(
                self.url, data=json.dumps(payload).encode(),
                headers={"Content-Type": "application/json",
                         **({"Authorization": f"Bearer {self.token}"} if self.token else {})})
            with self._opener(req, timeout=5) as r:
                ok = 200 <= r.status < 300
            self._report(ok, None if ok else f"HTTP {r.status}")
        except Exception as e:  # 推送失敗不影響收集
            self._report(False, f"{type(e).__name__}: {e}")
        finally:
            self._busy.release()

    def _report(self, ok, err):
        # 存給 engine 下一秒 tick 取走記 log（背景執行緒不碰 store）
        if self.state != ok:
            self.state = ok
            self.pending_log = ("INFO", "原始數字推送恢復正常") if ok else \
                ("WARNING", f"原始數字推送失敗（收集不受影響）：{err}")
