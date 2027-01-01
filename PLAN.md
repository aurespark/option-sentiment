# 整合系統 v6.1 → Python + Vue 轉移規劃（以測試為主軸）

> 來源：`整合系統v6.1.xlsm`（9 張工作表、16 個 VBA 模組約 9,000 行、437 個 DDE 連結，服務 `XQFAP|Quote`）
> 原則：每個階段都要先有能跑的測試，通過驗收標準才進下一階段。

---

## 1. 現況盤點

| 部分 | 現在做法 | 來源 |
|---|---|---|
| 報價 | 儲存格 DDE 公式 `=XQFAP\|Quote!'代號-欄位'`，價平變動時由 VBA 重寫公式 | Config!B2、Buy_Sell、Option_data、Weighted_stock、Dashboard |
| 主迴圈 | `Application.OnTime` 每 1 秒；波動每 10 秒彙整，權值股每 60 秒彙整 | `modTimer` |
| 排程 | 08:00 盤前、08:45 日盤波動開始、09:00 權值股開始、13:30 權值股停止、13:45 日盤波動停止、14:15 日盤 CSV、14:30 夜盤準備、15:00 夜盤波動開始、05:00 夜盤波動停止、05:30 夜盤 CSV | `modSchedule` / `modMain` |
| 價平判斷 | 週三/週五契約、09:00–13:45 指定日用現貨、09:00 前改用前一日下午權重、其他用現貨:期貨權重表 | `modOptionquotes` |
| 波動計算 | 兩組（判斷價平、自定價平）×11 檔；Call/Put 時間價值加總、價平檔、開盤基準、買賣價進退 | `modVolatility` |
| 指標 | 波動 10 秒平均（只取判斷價平）；權值股買賣淨力道 → 1 分 EMA/DIF/MACD/OSC/訊號 | `modDraw` |
| 外部資料 | 期交所十大權值股（WinHttp）、MoneyDJ ADR、Investing（已由 `investing_fetcher_playwright.py` 寫 JSON） | `modWeightedstock` / `modAdr` |
| 儲存 | 工作表（Volatility 3.2 萬列、Log 4,700 列）→ 收盤後匯出 UTF-8 CSV | `modCsvExport` |

DDE 欄位：`Bid`、`Ask`、`Price`、`TotalVolume`、`Volume`、`Name`、`NWTotalBidContract`、`NWTotalBidSize`、`NWTotalAskContract`、`NWTotalAskSize`、`NWTotalEachBidSize`、`NWTotalEachAskSize`。

---

## 2. 目標架構

```
XQ ──DDE advise──▶ [Python 單一程序, Windows]
                    ├ dde_client (thread)  → 即時報價表 dict[(symbol, field)] = (value, ts)
                    ├ engine: 每秒 tick     → calc/ 純函式
                    ├ scheduler: 時段表      → 開始/停止記錄、盤前重掛、CSV 匯出
                    ├ fetchers              → 期交所 / MoneyDJ / Investing(沿用現有腳本)
                    ├ SQLite (stdlib)       → tick、10s、1m、log
                    └ FastAPI + WebSocket   → 每秒推送快照
                              ▼
                    [Vue 3 + Vite + ECharts]
```

- 不拆微服務、不加 message queue：資料量是每秒幾百個值。
- `calc/` 只放純函式（輸入快照 → 輸出結果），不碰 DDE、DB、時間，才能單獨測試。時間一律由參數傳入（`now`），不在函式內呼叫 `datetime.now()`。

### DDE 策略

| 方案 | 做法 | 用途 |
|---|---|---|
| **A（主）** | ctypes 呼叫 DDEML：`DdeInitializeW` → `DdeConnect("XQFAP","Quote")` → 每個 item `XTYP_ADVSTART`，callback 收 `XTYP_ADVDATA`；獨立 thread + message loop；價平變動時 `ADVSTOP` 舊 item、訂新 item | 正式架構，脫離 Excel |
| **B（備）** | Excel 只保留 DDE 公式（不跑 VBA），Python 用 xlwings 每秒整塊讀取 | A 失敗時的保底 |

不用 pywin32 `dde`：advise 支援不完整，且綁 win32ui。

---

## 3. 模組對照

| VBA | Python |
|---|---|
| `modOptionquotes` | `calc/atm.py`（價平規則、權重表）、`calc/symbols.py`（`TX{週}N{月}{C/P}{履約價}.TF`） |
| `modVolatility` | `calc/volatility.py`（`calc_block()`、`opening_baseline()`） |
| `modBuySell` / `modDashboard` | `calc/buysell.py` + `subscriptions.py`（訂閱清單） |
| `modWeightedstock` | `fetchers/taifex.py` + `calc/weighted.py` |
| `modDraw` | `calc/aggregate.py`（10 秒平均、1 分 MACD/OSC） |
| `modTimer` / `modSchedule` / `modMain` | `engine.py` + 時段表 |
| `modAdr` | `fetchers/adr.py` + 現有 `investing_fetcher_playwright.py` |
| `modCsvExport` / `modLog` | SQLite → CSV 匯出函式；stdlib `logging` |
| Config 工作表 | `config.toml`（DDE 伺服器、近月/遠月、權重表） |

---

## 4. 階段與測試

### 階段 0：DDE PoC（1–2 天）— 決定走 A 或 B

| # | 測試 | 方法 | 驗收標準 |
|---|---|---|---|
| 0-1 | 連線 | XQ 開啟並登入，`DdeConnect("XQFAP","Quote")` | 回傳非 0 的 conversation handle |
| 0-2 | 單一 request | `XTYP_REQUEST` 取 `TSE.TW-Price` | 值與 XQ 畫面相同 |
| 0-3 | advise 5 個 item | `TSE.TW-Price`、`FITXN08.TF-Price`、`2330.TW-Price`、一組 Call/Put `Bid` | 盤中 1 分鐘內每個 item 都有收到更新 |
| 0-4 | 全量 437 個 item | 一次 advise 現有全部 item | 全部訂閱成功；記錄失敗清單 |
| 0-5 | 延遲 | 同時開 Excel 與 Python，對同一 item 記錄收到時間 | Python 不慢於 Excel 1 秒以上 |
| 0-6 | 換訂閱 | `ADVSTOP` 22 個舊履約價、`ADVSTART` 22 個新履約價 | 舊 item 不再更新、新 item 開始更新 |
| 0-7 | 斷線 | 盤中關掉 XQ 再開 | 偵測到斷線（`XTYP_DISCONNECT`）並自動重連、重新訂閱 |
| 0-8 | 穩定度 | 連跑一整個日盤（08:45–13:45） | 無當機、記憶體不持續增長 |
| 0-9 | 編碼 | 取 `Name` 欄位 | 中文正確（確認是 Big5 還是 Unicode） |
| 0-10 | 大小寫 | `2330.tw-Bid` 與 `2330.TW-Bid` | 確認 XQ 是否不分大小寫；程式內一律轉大寫 |

**出口**：0-1～0-8 全過 → 方案 A；0-4、0-7、0-8 任一失敗且無解 → 方案 B。

### 階段 1：算法移植 + 單元測試（pytest）

測試資料：從 Excel 盤中狀態抓「輸入快照 + Excel 算出的結果」當黃金樣本（golden test），存成 `tests/fixtures/*.json`。

| # | 被測函式 | 測試案例 | 驗收標準 |
|---|---|---|---|
| 1-1 | `parse_number()`（對應 `TryGetNumber`） | `"1,234.5"`、`"--"`、`"-"`、`""`、`"0"`、`None`、`"#N/A"` | `0` 為有效值；`--`、`-`、空值、錯誤值回傳「無效」 |
| 1-2 | `build_option_symbol()` | 週代號 `4`、月 `07`、C/P、履約價 | 與 Option_data 現有公式完全相同，如 `TX4N07C42450.TF` |
| 1-3 | `round_to_strike()` | 剛好在一半（如 42475）、步距 50 | 與 Excel `ROUND` 結果一致（注意 Python `round()` 是銀行家捨入） |
| 1-4 | `should_use_spot()` | 週三契約：週一/二/三 08:59、09:00、13:45、13:46；週五契約：週四/五 同上 | 只有指定日 09:00–13:45 為 True |
| 1-5 | `use_prev_afternoon_weight()` | 現貨日 08:50 且目前權重含現貨 / 不含現貨 | 前者 True，後者 False |
| 1-6 | `parse_weight()` | `"60:40"`、`"現貨"`、`"期貨"`、空值 | 回傳 (現貨權重, 期貨權重) |
| 1-7 | `target_price()` | 上述規則組合 + 現貨失效 | 與 Option_data!U1/U2 記錄的價格相同 |
| 1-8 | `call_vol()` / `put_vol()` | 價內、價平、價外各一 | 與 VBA 公式一致 |
| 1-9 | `calc_block()` | 11 檔完整、部分檔為 `--`、價平檔無效 | CallVol/PutVol/CPVol/ATM/有效檔數與 Volatility!B6:G7 相同（誤差 < 1e-9） |
| 1-10 | 進退強弱 | 首次（無上一秒快照）、有快照 | 首次為 0；之後與 Volatility!J6:L7 相同 |
| 1-11 | `opening_baseline()` | 當日首次、當日重啟（已有基準）、隔日 | 同日只鎖一次；重啟沿用；隔日重建 |
| 1-12 | **夜盤跨日** | 15:00、隔天 00:30、新的一天未鎖定 | 目前照 VBA 日曆日行為（**待討論**，見第 7 節） |
| 1-13 | `agg_10s()` | 一段 Volatility 歷史紀錄 | 與 Volatility!R:U 相同 |
| 1-14 | `macd_1m()` | 一段 Weighted_stock 每秒紀錄 | EMA/DIF/MACD/OSC/訊號與 Weighted_stock!K:Z 相同 |
| 1-15 | `parse_taifex_top10()` | 存一份期交所 HTML 當 fixture | 解析出 10 檔、去重、依市值占比排序 |

**出口**：全部通過，且 1-9、1-13、1-14 至少用 3 個不同交易日的樣本。

### 階段 2：Collector（DDE + engine + 排程 + SQLite）

| # | 測試 | 方法 | 驗收標準 |
|---|---|---|---|
| 2-1 | 時段表 | 以假時鐘把 `now` 推到各排程點 | 每個排程點觸發正確動作，且不重複觸發 |
| 2-2 | 程序中途啟動 | 10:30 才啟動 | 直接進入「日盤記錄中」狀態（對應 `StartVolatilityRecording` 的時段檢查） |
| 2-3 | tick 不重入 | 模擬單次 tick 執行超過 1 秒 | 不會同時跑兩個 tick（對應 `MainTimerTick` 防重入） |
| 2-4 | 價平變動重新訂閱 | 餵入現貨價跨過 25 點 | 只重訂一次，訂閱清單正確 |
| 2-5 | 寫入 | 跑 1 小時 | Volatility 每秒 2 列、權值股每秒 1 列，無漏秒（容許 XQ 無更新的秒數） |
| 2-6 | CSV 匯出 | 觸發 14:15 匯出 | 欄位、順序、時間格式與現在 CSV 相同，UTF-8 |
| 2-7 | 匯出失敗 | 匯出路徑設為唯讀 | 資料保留在 DB，不刪除（對應「匯出失敗時保留原始資料」） |
| 2-8 | 離線重播 | 用階段 0 錄下的原始 DDE 更新重播 | 結果與即時跑相同（可重現） |

### 階段 3：API（FastAPI + WebSocket）

| # | 測試 | 驗收標準 |
|---|---|---|
| 3-1 | REST：快照、歷史查詢（時間區間）、設定讀寫 | 回傳格式固定；不合法參數回 4xx |
| 3-2 | 設定寫入驗證 | 權重格式、履約價、月份不合法時拒絕（信任邊界，不可省略） |
| 3-3 | WebSocket 每秒推送 | 3 個客戶端同時連線，1 小時無斷線；斷線後可重連 |
| 3-4 | 只綁 localhost | 預設 `127.0.0.1`，避免實驗室網路其他人直接連入 |

### 階段 4：Vue 前端

頁面：Dashboard、選擇權 T 字報價（兩組 11 檔）、波動（摘要 + 10 秒走勢）、權值股（1 分 MACD）、ADR、設定、Log。

| # | 測試 | 驗收標準 |
|---|---|---|
| 4-1 | 元件測試（Vitest）：報價格式化、`--` 顯示、漲跌顏色 | 與 Excel 顯示規則相同 |
| 4-2 | 斷線狀態 | 後端停掉時畫面明確顯示「斷線」，不保留舊值當即時值 |
| 4-3 | 效能 | 每秒更新 1 小時，瀏覽器記憶體不持續增長、圖表不卡頓 |
| 4-4 | 無障礙 | 漲跌不只靠紅綠區分（加 ▲▼ 或正負號） |

### 階段 5：雙軌並行（1–2 週）

| # | 測試 | 驗收標準 |
|---|---|---|
| 5-1 | Excel v6.1 與 Python 同時跑 | 每日收盤後自動比對兩邊 CSV |
| 5-2 | 比對腳本 | 逐秒比對 Volatility 16 欄；差異 > 1e-6 的列輸出報告 |
| 5-3 | 停用 Excel 的條件 | 連續 5 個交易日（含夜盤）無不明差異 |

---

## 5. 風險

| 風險 | 影響 | 對策 |
|---|---|---|
| XQ 不接受非 Excel 的 DDE client，或限制訂閱數 | 方案 A 不可行 | 階段 0 先驗；失敗走方案 B |
| DDE callback 在 thread 內例外或阻塞 | 報價停住但程式看起來正常 | callback 只寫 dict；每個 item 記最後更新時間，超過 N 秒沒更新就在 UI 標警示 |
| 夜盤跨日的開盤基準 | 半夜基準被重設 | 暫維持 VBA 日曆日行為，**待討論**（第 7 節） |
| Python `round()` 與 Excel `ROUND` 不同 | 價平差一檔 | 測試 1-3；用 `Decimal` 的 `ROUND_HALF_UP` |
| 期交所 / MoneyDJ 網頁改版 | 權值股或 ADR 抓不到 | HTML fixture 測試 + 抓取失敗時沿用前一日資料並寫 log |
| 價平規則依權重表人工設定 | 設定錯誤無人察覺 | 設定寫入時驗證 + UI 顯示目前採用的模式（自動現貨 / 目前權重 / 前一日下午權重 / 備援價格） |

---

## 6. 進度與下一步（2026-12-10）

| 階段 | 程式 | 測試 | 狀態 |
|---|---|---|---|
| 0 | `dde.py`、`dde_poc.py`、`make_items.py` | `STAGE0.md` | 夜盤通過；0-5～0-8 待日盤 |
| 1 | `calc/` | `tests.test_calc` | 與 VBA golden 一致 |
| 2 | `engine.py`、`collector.py`、`store.py`、`fetchers/taifex.py` | `tests.test_engine` | 通過；日盤未實測 |
| 3 | `api.py` | `tests.test_api` | 通過；夜盤實測 OK |
| 4 | `web/` | `cd web; npm test` | 通過；用假報價驗畫面，1 小時效能未測 |
| 5 | `compare.py`；engine 05:35 / 14:20 自動比對 | `tests.test_compare` | 比對程式完成；雙軌並行待開始 |

全部測試：`python -m tests.test_calc`、`tests.test_make_items`、`tests.test_engine`、`tests.test_compare`，`.venv\Scripts\python -m tests.test_api`，`cd web; npm test`。

雙軌並行（5-1～5-3）怎麼跑：
1. Excel v6.1 的 Config!B2 改成 `@XQCTS|Quote!`（v6.1 原本是 XQFAP），和 Python 同時接同一個 XQ。
2. `.venv\Scripts\python api.py` 照常跑；每天 14:20、05:35 自動比對 `compare.excel_csv_dir`（本機路徑寫在 `config.local.toml`），結果在 Log 頁（module = compare）。不明差異明細在 `data/compare/*_diff.csv`。
3. 手動補比：`python compare.py --excel <Excel 的 CSV 資料夾> --python data/csv [--date yyyymmdd]`。
4. 連續 5 個交易日（含夜盤）每個檔案都是 `不明差異 0 列` → 停用 Excel。鄰秒相符、缺秒是兩邊取樣時間不同，不擋停用，但缺秒比例異常高要查。

## 7. 待討論

| # | 議題 | 目前做法 | 替代方案 | 位置 |
|---|---|---|---|---|
| D-1 | 開盤波動基準以日曆日或盤別判斷 | 維持 VBA 日曆日（2026-12-10 決定）：夜盤 15:00 沿用當天日盤基準；夜盤過 00:00 用當下值重鎖；新的一天鎖定前沿用前一天基準 | 以盤別判斷：日盤、夜盤各自在開盤鎖定，夜盤 15:00–05:00 算同一盤 | `calc/volatility.py` `apply_opening`；測試 1-11/1-12 |
| D-2 | 夜盤過午夜後的權重格 | 照 VBA：過 00:00 改用「隔天上午」那格（例：週四 01:00 用週四上午） | 夜盤整段用開盤那天下午的權重 | `calc/atm.py` `target_price` |
| D-3 | 權值股報價出現錯誤值 | 該檔以 0 計，其他照算（Excel 整列合計變錯誤、該秒紀錄空白） | 照 Excel：整秒紀錄作廢 | `calc/weighted.py` `stock_flow` |
| D-4 | 價平在分界附近來回跳 | 照 VBA：每秒重算，跨過分界就重掛並清掉進退快照（2026-12-10 夜盤實測 75 秒跳 5 次，目標價在 39118–39141 之間、分界 39125） | 加緩衝：超過分界一定點數或持續 N 秒才換價平 | `engine.py` `_volatility` |
| D-5 | 夜盤用哪個契約 | 照 config `options.contract`，日夜盤相同。實測週三契約 TX4N12 夜盤幾乎沒有掛單（Ask 全為 `--`），有效檔數掉到 0–1 | 夜盤自動改用流動性較好的契約 | `config.toml` |
