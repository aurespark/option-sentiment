""".venv\\Scripts\\python -m tests.test_api（在專案根目錄執行，不需要 XQ）。編號對應 PLAN.md 階段 3。"""
import copy
import json
import tempfile
import threading
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient

from api import create_app, ensure_port_free, pick_host
from engine import Engine
from store import Store
from tests.test_engine import CFG, MON, TOP, at, fake_quotes, run

with tempfile.TemporaryDirectory() as tmp:
    cfg = copy.deepcopy(CFG)
    cfg["paths"] = {"db": f"{tmp}/c.db", "csv_dir": f"{tmp}/csv", "settings": f"{tmp}/settings.json"}
    store = Store(cfg["paths"]["db"])
    quotes = fake_quotes(38880)
    engine = Engine(copy.deepcopy(cfg), store, quotes, lambda s: None, fetch_top=lambda: TOP)
    run(engine, at(MON, 10), 30)
    src = SimpleNamespace(quotes=quotes, engine=engine, status={"connected": True, "last_data": None})
    app = create_app(cfg, src)
    c = TestClient(app)
    # 停止程式：未掛 uvicorn 時 503；只接受 PUT（跨站 POST 不能關掉它）
    assert c.put("/api/shutdown").status_code == 503
    stopped = []
    app.state.shutdown = lambda: stopped.append(1)
    assert c.post("/api/shutdown").status_code == 405 and c.get("/api/shutdown").status_code in (404, 405) and not stopped
    r = c.put("/api/shutdown")
    assert r.status_code == 202 and stopped == [1]
    assert "charset=utf-8" in r.headers["content-type"]  # PowerShell 5.1 才不會把中文解成亂碼
    day = dict(start="2026-12-07T09:00:00", end="2026-12-07T11:00:00")

    # 3-1 REST：格式固定、不合法參數回 4xx
    s = c.get("/api/snapshot").json()
    assert s["time"] == "2026-12-07T10:00:29" and s["atm"]["judge"] == 38900 and s["connected"] is True
    assert [v["block"] for v in s["volatility"]] == ["判斷價平", "自定價平"] and s["weighted"]["buy"] > 0
    assert len(s["options"]["判斷價平"]) == 11 and s["options"]["判斷價平"][5]["strike"] == 38900
    assert len(s["buysell"]) == 28 and s["quotes"]["spot"] == 38880
    assert s["contracts"]["wed"]["code"] == "2" and s["contracts"]["fri"]["code"] == "V" and s["contracts"]["auto"] is True
    assert s["legs"]["fri"]["atm"]["judge"] == 38950 and len(s["legs"]["fri"]["options"]["判斷價平"]) == 11
    v = c.get("/api/volatility", params={**day, "block": "判斷價平"}).json()
    assert len(v["rows"]) == 120  # 雙契約×判斷/自定×30 秒 and len(v["columns"]) == len(v["rows"][0]) == 16
    assert len(c.get("/api/volatility/10s", params=day).json()["rows"]) == 3
    assert len(c.get("/api/weighted", params=day).json()["rows"]) == 30
    st = c.get("/api/volatility/strikes", params={**day, "contract": "週三"}).json()
    assert len(st["rows"]) == 3 * 11 and st["rows"][5][:3] == ["2026-12-07 10:00:00", 0, 38900.0], st["rows"][5]
    assert len(s["volatility"][0]["strikes"]) == 11 and s["volatility"][0]["strikes"][5]["offset"] == 0
    assert s["volatility"][0]["balance"]["n"] == 11 and s["volatility"][1]["balance"] is None  # 只算判斷價平
    bal = c.get("/api/volatility/balance", params={**day, "contract": "週三"}).json()
    assert bal["columns"][-1] == "futures" and len(bal["rows"]) == 3, bal
    t, atm, price, strike, closest, fut = bal["rows"][0]
    assert (t, atm, strike, fut) == ("2026-12-07 10:00:00", 38900.0, round(price / 50) * 50, 38930.0), bal["rows"][0]
    assert isinstance(s["volatility"][0]["skew"], float) and s["volatility"][1]["skew"] is None  # 只算判斷價平
    assert isinstance(s["volatility"][0]["spread_atm"], float) and isinstance(s["volatility"][0]["skew_norm"], float)
    assert s["volatility"][1]["spread_atm"] is None and s["pcr"]["enabled"] is True
    # 精簡訂閱：期貨顯示只有台指期近月有量/深度，其餘只有成交價、未訂閱欄位為 None
    bs = {r["symbol"]: r for r in s["buysell"]}
    assert bs["FITXN12.TF"]["volume"] == 12345 and bs["FITXN12.TF"]["diff_size"] == 20
    assert bs["FITX12.TF"]["volume"] is None and bs["FITX12.TF"]["diff_size"] is None
    assert "name" not in bs["FITXN12.TF"] and "avg_bid" not in bs["FITXN12.TF"]
    sk = c.get("/api/volatility/skew", params={**day, "contract": "週三"}).json()
    assert sk["columns"] == ["time", "skew", "dskew15", "futures", "dfut15", "skew_norm", "dskew_norm15"] and len(sk["rows"]) == 3, sk
    assert sk["rows"][0][1] is not None and sk["rows"][0][2] is None  # 還沒有 15 分鐘前
    assert sk["rows"][0][5] is not None and set(sk["stats_norm"]["groups"]) == {"demand", "info", "other"}
    assert set(sk["stats"]["groups"]) == {"demand", "info", "other"}
    sp = c.get("/api/volatility/spread", params={**day, "contract": "週三"}).json()
    assert sp["columns"] == ["time", "spread_atm", "spread_abs", "futures"] and len(sp["rows"]) == 3, sp
    assert sp["rows"][0][2] == abs(sp["rows"][0][1]) and set(sp["stats"]["groups"]) == {"pos", "neg", "extreme", "middle"}
    pn = c.get("/api/research/pinning", params=day).json()
    assert pn["rows"] == 2 and pn["stats"]["dist"]["non_expiry"]["n"] == 2, pn  # 雙契約每分鐘各一筆
    assert pn["stats"]["dist"]["expiry"]["n"] == 0 and "0-25" in pn["stats"]["balance"]["expiry"]
    assert c.get("/api/research/pinning", params={"start": "2026-11-01T00:00:00", "end": "2026-12-07T10:00:00"}).status_code == 400
    pcr = c.get("/api/research/pcr", params=day).json()
    assert pcr["enabled"] is True and len(pcr["rows"]) == 3 and pcr["rows"][0][1] is None, pcr
    gp = c.get("/api/volatility/gap", params={"contract": "週三"}).json()
    assert len(gp["rows"]) == 11 and gp["rows"][5]["strike"] == 38900 and gp["rows"][5]["call_net"] is None, gp
    assert gp["rows"][5]["call_vol"] is not None and gp["rows"][5]["cp_diff"] is not None, gp["rows"][5]
    assert gp["rows"][5]["call_buy_vol"] is None and gp["balance"]["closest_strike"] is not None, gp  # 內外盤無值降級
    assert "adr" in s and s["quotes"]["tsmc_futures"] is None  # 日盤台積電期無假報價不假裝
    assert "prev" in s  # 漲跌基準（無昨收記錄時欄位為 None，前端顯示 --）
    ah = c.get("/api/adr/history").json()
    assert "rows" in ah  # ADR 折溢價歷史（無資料回空陣列）
    assert gp["index_candles"] and gp["strike_candles"]["38900C"] and "38900C" in gp["strike_profile"] and gp["balance_price"] is not None, gp
    rs = c.get("/api/research/status", params=day).json()
    assert rs["research_rows"] == 60 and rs["option_quote_rows"] == 30 * 22 and rs["skew_rows"] == 60, rs
    assert rs["fut_depth_rows"] == 60 and rs["call_bid_rows"] == 30 * 22, rs
    assert rs["spread_rows"] == 60 and rs["skew_norm_rows"] == 60 and rs["pc_vol_rows"] == 0, rs
    exp = c.get("/api/research/export", params=day)
    assert exp.status_code == 200 and exp.text.startswith("\ufeffts,contract,atm") and exp.text.count("\n") == 60, exp.text[:80]
    exp2 = c.get("/api/research/export", params={**day, "table": "option_quote"})
    assert exp2.text.count("\n") == 30 * 22 and "call_bid" in exp2.text.splitlines()[0]
    assert c.get("/api/research/export", params={**day, "table": "log"}).status_code == 422
    m = c.get("/api/weighted/macd", params=day).json()
    assert len(m["rows"]) == 1 and m["columns"][-1] == "signal"
    assert c.get("/api/log", params={"limit": 5}).status_code == 200
    # Log 預設過濾掛載洗版（DEBUG 與舊 INFO 掛載），all=1 才看全部；連線/錯誤保留
    store.log("options", "DEBUG", "掛載選擇權 週三 TX5N12：測試")
    store.log("options", "INFO", "掛載選擇權 週三 TX5N12：舊版測試")
    store.log("dde", "INFO", "重新連線成功，重新訂閱")
    msgs = [r[3] for r in c.get("/api/log", params={"limit": 50}).json()]
    assert not any("掛載選擇權" in m for m in msgs) and "重新連線成功，重新訂閱" in msgs, msgs
    msgs_all = [r[3] for r in c.get("/api/log", params={"limit": 50, "all": 1}).json()]
    assert sum("掛載選擇權" in m for m in msgs_all) >= 2, msgs_all
    for params in ({"start": "2026-12-07T11:00:00", "end": "2026-12-07T10:00:00"},  # 顛倒
                   {"start": "2026-12-01T00:00:00", "end": "2026-12-07T10:00:00"},  # 超過 3 天
                   {"start": "not-a-date"}, {**day, "block": "x"}):
        assert c.get("/api/volatility", params=params).status_code in (400, 422), params
    assert c.get("/api/log", params={"limit": 0}).status_code == 422

    # 3-2 設定寫入驗證：不合法一律拒絕，合法的存檔並在下一秒套用
    good = c.get("/api/config").json()
    bad_cases = [
        lambda x: x["weights"]["wed"]["am"].__setitem__(0, "60:"),
        lambda x: x["weights"]["fri"]["pm"].pop(),
        lambda x: x["options"].__setitem__("custom_atm", 38925),
        lambda x: x["options"].__setitem__("levels", 10),
        lambda x: x["options"]["wed"].__setitem__("month", "13"),
        lambda x: x["futures"].__setitem__("near", "1"),
        lambda x: x["options"].__setitem__("contract", "週四"),
        lambda x: x.__setitem__("paths", {"db": "C:/x.db"}),  # 不可從網頁改路徑
        lambda x: x["futures"].pop("far"),
    ]
    for i, mutate in enumerate(bad_cases):
        x = copy.deepcopy(good)
        mutate(x)
        assert c.put("/api/config", json=x).status_code == 422, i
    assert not Path(cfg["paths"]["settings"]).exists()
    new = copy.deepcopy(good)
    new["options"]["custom_atm"] = 39500
    assert c.put("/api/config", json=new).json()["options"]["custom_atm"] == 39500
    assert json.loads(Path(cfg["paths"]["settings"]).read_text(encoding="utf-8"))["options"]["custom_atm"] == 39500
    run(engine, at(MON, 10, 0, 30), 1)
    assert engine.legs["wed"]["opt_key"] == (38900, 39500) and cfg["paths"]["db"].endswith("c.db")

    # 價平在同一分鐘內換檔（38900 → 38950）：梯表與 IV 微笑只列最新 11 檔，不重複
    fake_quotes(38940, quotes)
    run(engine, at(MON, 10, 0, 40), 2)
    assert engine.legs["wed"]["opt_key"][0] == 38950
    for u in ("gap", "smile"):
        lr = c.get(f"/api/volatility/{u}", params={"contract": "週三"}).json()["rows"]
        assert [(x["offset"], x["strike"]) for x in lr] == [(i, 38950 + 50 * i) for i in range(-5, 6)], (u, lr)

    # 3-3 WebSocket：3 個客戶端同時連，各收 2 次；斷線後重連（1 小時穩定度要實跑）
    got = []

    def client():
        with c.websocket_connect("/ws") as ws:
            got.append([ws.receive_json()["time"] for _ in range(2)])

    ths = [threading.Thread(target=client) for _ in range(3)]
    [t.start() for t in ths]
    [t.join(10) for t in ths]
    assert len(got) == 3, got
    client()
    assert len(got) == 4

    # 3-4 只綁 localhost
    assert 'host="127.0.0.1"' in (Path(__file__).parent.parent / "api.py").read_text(encoding="utf-8")

    # port 已被占用時要在 DDE 訂閱前就擋下（防雙開消耗 XQ 訂閱數）
    import socket

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
        try:
            ensure_port_free(port)
            raise AssertionError("port 被占用應該要擋下")
        except SystemExit:
            pass
    ensure_port_free(port)  # 放開後可以通過

    # 遠端 host 綁不到（Tailscale 沒連上/IP 打錯）或設成對外開放，都退回本機、不擋收資料
    assert pick_host("127.0.0.1", port) == "127.0.0.1"
    assert pick_host("0.0.0.0", port) == "127.0.0.1"
    assert pick_host("100.255.255.1", port) == "127.0.0.1"  # 本機沒有這個 IP，綁不到
    store.db.close()  # Windows 不能刪除開著的檔案

print("PASS")
