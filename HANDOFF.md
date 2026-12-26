# 交接文件

> 寫於 2026-12-11，交給 Lotus 接手。
> 這份文件只寫你接手第一天需要知道的事。完整規劃與測試表在 `PLAN.md`，DDE 實測步驟在 `STAGE0.md`。

## 1. 這是什麼

這個專案要把實驗室的 Excel/VBA 選擇權情緒系統（`整合系統v6.1.xlsm`）換成 Python 加 Vue。
- 報價從中信 XQ 透過 DDE 收進來，每秒計算台指選擇權波動、價平、權值股買賣力道，寫進 SQLite。
- 網頁即時顯示這些結果，收盤後匯出 CSV，再和 Excel 的結果逐秒比對。

```
XQ（中信 XQCTS）──DDE──▶ api.py（單一 Python 程序，只綁 127.0.0.1）
                          ├ collector 執行緒：dde.py → engine.py（每秒 tick）→ calc/ 純函式 → store.py（SQLite）
                          └ FastAPI + WebSocket（每秒推快照）──▶ web/（Vue 3 + ECharts + Master UI）
```

GitHub：https://github.com/aurespark/option-sentiment （公開 repo）

## 2. 第一次在新電腦跑起來

需要 Windows（DDE 只能在 Windows 用），並且 XQ 要已開啟、已登入。

```powershell
cd D:\05_Research\option-sentiment-system
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
cd web; npm ci; npm run build; cd ..
.venv\Scripts\python api.py          # 開 http://127.0.0.1:8000/
```

- 平常直接雙擊 `start.bat`：
  - 它會先跑 `xq_start.py`：XQ 沒開就自動開啟並登入，然後等 DDE 讀得到加權指數才啟動 api.py。
  - 帳密放在使用者環境變數 `CTS_USER` / `CTS_PWD`，不進 repo。
  - XQ 執行檔路徑在 `config.toml` 的 `[xq] exe`。
- 用 `--db data/trial.db` 可以改寫到試跑 DB，不影響正式資料；`--port` 可以改 port。
- 本機才有的設定寫在 `config.local.toml`，這個檔不進 git，格式同 `config.toml`。目前只放 Excel CSV 的資料夾：
  ```toml
  [compare]
  excel_csv_dir = 'D:/.../整合系統/CSV'
  ```
- 網頁上改的設定存在 `data/settings.json`，下一秒就套用。設定的覆蓋順序是：`config.toml` → `config.local.toml` → `settings.json`。
- 前端開發時用 `cd web; npm run dev`，Vite 會把 API 轉到 :8000。

## 3. ⚠️ 最重要：怎麼停止程式

**不要強制結束 api.py**，包括工作管理員結束工作、`taskkill /F`，以及關掉 Claude 的終端機分頁。

原因是程式被強制結束時，XQ 那邊的 DDE 訂閱不會釋放。XQ 的總訂閱數疑似有上限，殘留的訂閱累積到上限後，XQ 會拒絕**所有** DDE 請求：Excel 和 Python 都拿不到值，但 XQ 畫面看起來完全正常。要恢復只能重開 XQ。2026-12-10 夜盤這樣發生過兩次。

正確的停法，三種都會先斷開 DDE：
1. 在你自己開的 PowerShell 視窗按 Ctrl+C。
2. 網頁「設定」頁最下面，按「停止收資料」。
3. 執行指令：
   ```powershell
   Invoke-RestMethod -Method Put http://127.0.0.1:8000/api/shutdown
   ```

停止成功時，log 最後一行是「已斷開 DDE（XQ 端訂閱一併結束）」。

另外，Claude 的終端機分頁送不到 Ctrl+C，關掉分頁就等於強制結束。長時間跑的 DDE 程式要放在一般的 PowerShell 視窗。

### 早上排程重啟（中信自動登出主方案）

中信 XQ 每天早上自動登出。主方案是 Windows 工作排程每天 07:30 跑 `morning_restart.py`：正常停 collector（PUT shutdown，不強制結束）→ 重新登入 XQ 並等 DDE → 背景啟動 api.py → 確認 snapshot 起來。collector 偵測長時間無資料自動重新登入是備援，兩者並存。

- 腳本有護欄：只在交易日 05:10–08:30 執行，休市日（calc/contract.py 休市表）與時段外直接結束不重啟。
- 前提：電腦開著、已登入 Windows（排程以你的帳號跑、需要桌面工作階段才能操作 XQ 登入視窗；鎖定畫面可能讓自動登入按不到，未實機驗證）、`CTS_USER` / `CTS_PWD` 環境變數已設定。
- 註冊排程：在**一般 PowerShell**（不需系統管理員，建立自己的排程不用提權）貼上，路徑若不同先改成你的專案路徑：

  ```powershell
  schtasks /Create /TN "option-sentiment-morning-restart" /SC WEEKLY /D MON,TUE,WED,THU,FRI /ST 07:30 /TR "\"D:\05_Research\option-sentiment-system\.venv\Scripts\python.exe\" \"D:\05_Research\option-sentiment-system\morning_restart.py\"" /F
  ```

- 移除排程：`schtasks /Delete /TN "option-sentiment-morning-restart" /F`；立刻手動觸發一次：`schtasks /Run /TN "option-sentiment-morning-restart"`（時段外會被護欄擋下、只寫 log）。
- 手動測試（空檔時段做，會真的停掉再重啟）：

  ```powershell
  cd D:\05_Research\option-sentiment-system
  .venv\Scripts\python morning_restart.py --force
  ```

- 成功看 `data/morning_restart.log` 最後一行「重啟完成，snapshot 正常。」；api.py 本身的輸出在 `data/api.log`。失敗 exit code 非 0、log 會寫卡在哪一步。

### 雙契約同時收集與自動換約（2026-12-23）

週三、週五兩契約同時訂閱、同時算、同時存（`calc/contract.py` 推導）：每個 leg 用最近一個未結算的同星期到期日，結算日 13:45 後該 leg 自動滾下一個同星期契約，另一 leg 不受影響，換約寫 log（module=contract）。代碼依當月第幾個週三/週五（週三 1/2/O/4/5、週五 U/V/X/Y/Z）。設定 `[options] auto` 預設開；關掉用手動 month/code（設定頁可切）。**假日順延已處理**（2026-12-26）：calc/contract.py 內建 2026、2027 平日休市表（證交所開休市日期，期交所交易日同證交所），名目到期日遇休市順延次一交易日結算、代碼不變（例 TXYN12 2026-12-25→12-28）；休市日不收資料、不觸發 stall watchdog/自動重新登入，假日前一晚夜盤到清晨照收、05:40 匯出照跑。休市表每年年底要補下一年度，颱風臨時休市不在表內。

資料：research 每秒 2 列、option_quote 22 列、volatility 4 列，contract 欄分契約（每日 zip 欄位不變、列數翻倍，離線分析要先依 contract 分組）；vol_strike 新增 contract 欄（舊列 NULL）。每 leg 各有判斷價平（權重表分週三/週五），自定價平共用一個設定值。訂閱總數判斷=自定 440、自定不同 572（含 PCR 雙契約 88）。

## 4. 交接當下的狀態

- **XQ 的 DDE 處於卡住狀態**。12-10 22:16 之後 XQ 拒絕所有訂閱，原因就是第 3 節的殘留訂閱。12-11 確認 :8000 已經沒有程式在跑。
  **接手第一件事**：
  1. 重開 XQ。
  2. 在一般 PowerShell 用新版啟動 api.py。
  3. 看網頁有沒有出現報價。
- **正式資料庫**是 `data/collector.db`。12-10 22:05–22:15 的資料誤寫在 `data/trial.db`。
- **程式碼**都已推上 GitHub，只有一個 commit。這個 repo 的 git 作者設成 GitHub 的匿名 noreply 信箱，因為帳號開了 email 隱私保護，用學校信箱推送會被拒絕。

## 5. 各階段進度

| 階段 | 內容 | 狀態 |
|---|---|---|
| 0 | DDE PoC（`dde.py`、`dde_poc.py`、`make_items.py`） | 夜盤通過。0-5～0-8（延遲、換訂閱、斷線、整個日盤的穩定度）**還沒在日盤測** |
| 1 | `calc/` 算法移植 | 與 VBA golden 樣本一致 |
| 2 | collector（`engine.py`、`collector.py`、`store.py`、`fetchers/`） | 測試通過；**日盤沒實測過** |
| 3 | API（`api.py`） | 測試通過；夜盤實測正常 |
| 4 | 前端（`web/`） | 測試通過；1 小時效能**沒測** |
| 5 | 雙軌比對（`compare.py`，每天 05:35、14:20 自動跑） | 程式完成；**雙軌並行還沒開始** |

12-10 新增的功能，PLAN.md 還沒寫到：
- **判斷價平上下 5 檔逐檔波動**：存在 `vol_strike` 表。API 是 `/api/volatility/strikes`，前端有「上下 5 檔」頁和總覽中間的蝴蝶圖。
- **力道相等的平衡價**：`calc/volatility.py` 的 `balance()`，兩種定義並排顯示。
  - 中位數平衡價：價平加上各檔「C−P 波動」的中位數。
  - 最小差：C、P 波動最接近的那一檔。
  - API 是 `/api/volatility/balance`。這是使用者的研究假設：平衡價可能是期貨下一個會到的位置。
- **`market` 表**：每秒存現貨、期貨、目標價，用來驗證上面的假設。
- **自定價平**可以在總覽頁直接填，等同 Excel 的 Dashboard!K7。
- **停止程式**的 API 和按鈕，見第 3 節。
- **介面改用 Master UI**（ui.master.co 的 `@master/ui`，預編譯接法）。

## 6. 待辦（依優先順序）

1. 恢復 DDE（第 4 節），用一個日盤跑完階段 0 的 0-5～0-8 和階段 2 的實測，步驟在 `STAGE0.md`。
2. 開始雙軌並行：
   - Excel v6.1 的 Config!B2 改成 `@XQCTS|Quote!`，和 Python 同時跑。
   - 連續 5 個交易日（含夜盤），每天的比對結果都是「不明差異 0 列」，才能停用 Excel。
   - 比對結果在網頁 Log 頁（module = compare），差異明細在 `data/compare/`。
3. 平衡價命中率統計：用 `vol_strike` 和 `market` 的資料，算期貨在 N 分鐘內到達平衡履約價的比例。需要先累積幾天資料。
4. 前端還沒驗證的部分：1 小時效能（記憶體不持續增長）、「上下 5 檔」與「走勢」兩頁換成 Master UI 後的畫面。
5. 待討論的 D-1～D-5，見 `PLAN.md` 第 7 節，要等使用者決定。D-5 最急：週三契約夜盤幾乎沒有掛單，有效檔數會掉到 0–1。
6. repo 沒有 README 和 LICENSE。沒有授權條款時，別人在法律上不能使用這份程式碼，要不要加由使用者決定。

## 7. 測試

```powershell
.venv\Scripts\python -m tests.test_calc
.venv\Scripts\python -m tests.test_make_items
.venv\Scripts\python -m tests.test_engine
.venv\Scripts\python -m tests.test_compare
.venv\Scripts\python -m tests.test_api
.venv\Scripts\python -m tests.test_xq_start
.venv\Scripts\python -m tests.test_iv
.venv\Scripts\python -m tests.test_morning_restart
.venv\Scripts\python -m tests.test_contract
cd web; npm test
```

都是 assert 腳本，印出 `PASS` 就是通過。不需要 XQ。

## 8. 容易踩的坑

- **DDE 只能用 ANSI 版 DDEML**。用 W 版 API 時，advise 會回報成功，但收不到任何資料。
- **服務名稱是 `XQCTS`**（中信版 XQ），v6.1 原本是 `XQFAP`。使用者用的是中信 XQ，不要改用券商 API。
- **advise 只在值變動時才推送**，訂閱當下不會送出目前值。沒成交的 item 看起來就像沒有資料。
- **四捨五入到履約價**要用 `calc/common.py` 的 `round_to_strike()`，它等同 Excel 的 ROUND。Python 內建的 `round()` 是銀行家捨入，剛好在一半時會差一檔。
- **時間一律從參數傳入**：`calc/` 的函式不呼叫 `datetime.now()`，所以測試可以用假時鐘。
- **Master UI 的樣式放在 CSS `@layer` 裡**，`web/src/style.css` 中沒有分層的規則會蓋掉它。例如之前寫了 `button { color: inherit }`，結果按鈕字色就看不到了。
- **Master UI 的 `navbar` 在窄螢幕會藏起頁籤**（它預期另外放選單按鈕）。我們在 900px 以下強制顯示頁籤，讓它們左右滑動。
- **`/api/shutdown` 刻意只接受 PUT**。跨站網頁送 PUT 一定要先過 CORS 預檢，而本服務沒開 CORS，所以別的網站沒辦法把它關掉。不要改成 POST 或 GET。

## 9. 使用者的習慣

- **對話一律用繁體中文。**
- **程式風格照 ponytail**（github.com/DietrichGebert/ponytail）：
  - 改程式前先讀它會動到的程式碼。
  - 做最小但完整的修改。
  - 有分支、解析、金額這類邏輯，要附一個小測試。
  - 刻意的捷徑加 `shortcut:` 註解，說明什麼時候要回頭處理。
  - 每次回覆都要說明跳過了什麼、沒驗證什麼、有哪些風險。
- **使用者說「Master UI」**，指的是 https://ui.master.co（`@master/ui`），不是 skill 或其他設計規範。
- **會影響資料或對外的動作**（推送、改 repo 公開或私人、刪資料）要先問。上一次使用者選擇公開 repo。
