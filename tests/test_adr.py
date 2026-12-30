"""python -m tests.test_adr（不需網路）。ADR 換算公式、Yahoo/Investing 解析、抓取失敗沿用前值。"""
from fetchers.adr import AdrFetcher, choose_ref, convert, parse_price

# 基準選擇（均定案）：09:00–13:30 用現貨；無現貨或非該時段用台積電期貨
assert choose_ref(2140, 2153, True) == (2140, "現貨")
assert choose_ref(None, 2153, True) == (2153, "期貨")
assert choose_ref(2140, 2153, False) == (2153, "期貨")
assert choose_ref(2140, None, False) == (2140, "現貨")  # 期貨無值退回殘值
assert choose_ref(None, None, False) == (None, None)

# 公式（均定案）：換算價=ADR×匯率÷5；折溢價=(換算−2330)/2330；推估=溢價×權重×指數
r = convert(348.11, 33.043, 2120, 37870.34, 0.44)  # 2026-12-24 實際值：溢價 8.52%
assert abs(r["adr_twd"] - 2300.52) < 0.1, r
assert abs(r["adr_premium"] - 0.0852) < 0.001, r
assert abs(r["adr_index_points"] - 0.0852 * 0.44 * 37870.34) < 5, r
assert abs(r["fx_sensitivity_twd"] - r["adr_twd"] * 0.01) < 1e-9  # 匯率 1% → 換算價 1%
assert r["fx_sensitivity_points"] > 0
# 無值降級：缺 ADR/匯率/2330/指數不假裝
# 溢價變化：基準 8.51% → 目前 7.15%，增量點數為負（方向訊號，不看絕對溢價）
r2 = convert(343.76, 33.04, 2120, 37870.34, base_premium=0.0851)
assert abs(r2["adr_premium"] - 0.0715) < 0.001, r2
assert abs(r2["adr_premium_change"] - (0.0715 - 0.0851)) < 0.001, r2
assert r2["adr_delta_points"] < 0 and abs(r2["adr_delta_points"] - (-226)) < 30, r2
assert convert(343.76, 33.04, 2120, 37870)["adr_delta_points"] is None  # 無基準不假裝
assert convert(None, 33.0, 2120, 37870)["adr_twd"] is None
assert convert(348.11, None, 2120, 37870)["adr_premium"] is None
assert convert(348.11, 33.043, None, 37870)["adr_twd"] is not None
assert convert(348.11, 33.043, None, 37870)["adr_premium"] is None
assert convert(348.11, 33.043, 2120, None)["adr_index_points"] is None

# Investing 頁面解析（fixture 片段；改版解析不到回 None）
assert parse_price('<span data-test="instrument-price-last">348.11</span>') == 348.11
assert parse_price('{"price":"33.043"}') == 33.043
assert parse_price('<html>改版了</html>') is None and parse_price("") is None
# Yahoo chart JSON：取最後一筆 close（含盤前），無 close 退回 regularMarketPrice
assert parse_price('{"chart":{"result":[{"meta":{"regularMarketPrice":342.59},'
                   '"indicators":{"quote":[{"close":[342.59,null,349.76]}]}}]}}') == 349.76
assert parse_price('{"chart":{"result":[{"meta":{"regularMarketPrice":33.079},'
                   '"indicators":{"quote":[{"close":[null]}]}}]}}') == 33.079

# 抓取：成功更新、失敗沿用前值並 log、匯率抓不到用 config 預設
logs = []
pages = {"adr": '<span data-test="instrument-price-last">350.00</span>',
         "fx": '<span data-test="instrument-price-last">33.10</span>'}
cfg = {"adr": {"enabled": True, "interval_seconds": 60, "usd_twd": 33.04,
               "url": "adr", "fx_url": "fx"}}
f = AdrFetcher(cfg, lambda m, lv, msg: logs.append((m, lv, msg)), fetch=lambda u: pages[u])
assert f.poll_once() == {"adr_usd": 350.0, "usd_twd": 33.10, "ts": f.get()["ts"]}
pages["adr"] = "<html>改版</html>"
assert f.poll_once()["adr_usd"] == 350.0 and logs and logs[-1][1] == "WARNING"  # 沿用前值
pages["adr"] = '<span data-test="instrument-price-last">351.00</span>'
pages["fx"] = "<html>改版</html>"
v = f.poll_once()
assert v["adr_usd"] == 351.0 and v["usd_twd"] == 33.04  # 匯率用預設值
# 關閉時不抓
f2 = AdrFetcher({"adr": {"enabled": False}}, lambda *a: None, fetch=lambda u: 1 / 0)
assert f2.poll_once()["adr_usd"] is None
print("PASS")
