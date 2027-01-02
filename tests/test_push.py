"""結算尾盤旗標 + 原始數字推送端（預設關、非阻塞、失敗不拖垮收集）。"""
import json
from datetime import datetime
from types import SimpleNamespace

from calc.contract import settlement_tail
from push import Pusher, build_payload


def test_settlement_tail_window():
    exp = "2027-01-06"  # 週三
    assert settlement_tail(datetime(2027, 1, 6, 13, 0), exp)
    assert settlement_tail(datetime(2027, 1, 6, 13, 44, 59), exp)
    assert not settlement_tail(datetime(2027, 1, 6, 12, 59, 59), exp)
    assert not settlement_tail(datetime(2027, 1, 6, 13, 45), exp)  # 已換約
    assert not settlement_tail(datetime(2027, 1, 5, 13, 30), exp)   # 非結算日


def _latest():
    judge = SimpleNamespace(balance=SimpleNamespace(price=39010, strike=39000), skew=12, skew_norm=0.1,
                            spread_atm=-5, strikes=[{"strike": 39000, "offset": 0,
                            "call_bid": 10, "call_ask": 12, "put_bid": 20, "put_ask": 22,
                            "call_buy_vol": 3, "call_sell_vol": 1,
                            "put_buy_vol": 2, "put_sell_vol": 4, "extra": 9}])
    return {"time": datetime(2027, 1, 6, 13, 10), "primary": "wed",
            "settlement_tail": True,
            "legs": {"wed": {"info": {"contract": "週三", "expiry": "2027-01-06"},
                             "atm": {"judge": 39000}, "pcr": {}, "settlement_tail": True,
                             "volatility": (judge, judge)}}}


def test_build_payload_raw_numbers_jsonable():
    p = build_payload(_latest(), 38950, 39020)
    json.dumps(p)  # 可序列化
    assert p["settlementTail"] and p["legs"][0]["balancePrice"] == 39010
    assert p["legs"][0]["callOut"] == 3 and p["legs"][0]["putIn"] == 4
    assert p["ts"] > 0 and p["primary"] == "wed"


def test_pusher_default_off_and_no_url():
    assert not Pusher({}).enabled
    assert not Pusher({"push": {"enabled": True, "url": ""}}).enabled
    Pusher({}).maybe_send(datetime.now(), lambda: {})  # 關閉時不送、不炸


def test_pusher_sends_json_with_token():
    sent = {}
    class Resp:
        status = 200
        def __enter__(self): return self
        def __exit__(self, *a): pass
    def opener(req, timeout):
        sent["url"], sent["body"] = req.full_url, json.loads(req.data)
        sent["auth"] = req.headers.get("Authorization")
        return Resp()
    p = Pusher({"push": {"enabled": True, "url": "https://example.invalid/ingest",
                         "token": "t", "interval_seconds": 1}}, opener=opener)
    p.maybe_send(datetime(2027, 1, 6, 13, 10), lambda: {"a": 1})
    p._busy.acquire(timeout=5)  # 等背景執行緒送完
    assert sent == {"url": "https://example.invalid/ingest", "body": {"a": 1, "token": "t"},
                    "auth": "Bearer t"} and p.state is True


if __name__ == "__main__":
    test_settlement_tail_window(); test_build_payload_raw_numbers_jsonable()
    test_pusher_default_off_and_no_url(); test_pusher_sends_json_with_token()
    print("test_push PASS")
