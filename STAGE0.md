# 階段 0：盤中實測步驟

前置：XQ 開啟並登入；在這個資料夾開終端機。每項把終端輸出與產生的 `dde_log_*.csv` 留著，結果填在最後的表。

> 先跑一次 `powershell -ExecutionPolicy Bypass -File selftest_excel.ps1`，看到 `PASS` 代表腳本本身沒問題（不需要 XQ）。

## 券商 DDE 服務名稱

中信版 XQ 是 `XQCTS`（腳本預設值）。v6.1 原本用 `XQFAP`；換回其他券商時加 `--service 名稱`。

## 準備 item 清單

`items_v6.1.txt` 是 v6.1 的 436 個 item（07 月週選、08/09 月期貨，已過期），只當底稿。用 `make_items.py` 換成當期：

```
python make_items.py --fut-month 12 --fut-next 01 --opt-month 12 --wed-code 4 --fri-code X
```

- XQ 開著時會自動取 `TSE.TW-Price` 當價平；沒開就加 `--atm 加權指數`。
- 輸出 `items_current.txt`：股票/指數原樣、期貨換月、週三/週五週選各 11 檔 × C/P × Bid/Price/Ask。
- 期貨近月 12（12/16 結算）、遠月 01；週三取 12/23 到期的 `4`、週五取 12/18 到期的 `X`。
- **週代號已在 XQ 確認（2026-12-10）**，用 `-Name` 欄位查：`TX4N12`=12W4、`TXON12`=12 月月選、`TXVN12`=12F2、`TXXN12`=12F3。
  週三 1/2/4/5（月選週用 `O`），週五 U/V/X/Y/Z 依序對第 1–5 週（沒有 W）。不存在的代號或履約價，request 會回 `None`。
  確認方法：`python dde_poc.py --request TX4N12C38900.TF-Name`
- 十大權值股沿用 v6.1 的清單，沒有重新抓期交所。

## 測試

| # | 指令 | 看什麼 |
|---|---|---|
| 0-1 連線、0-2 request | `python dde_poc.py --request TSE.TW-Price 2330.TW-Price` | 出現「已連線 XQCTS\|Quote」，值與 XQ 畫面相同 |
| 0-3 advise 5 個 | `python dde_poc.py --duration 60 TSE.TW-Price 2330.TW-Price FITXN12.TF-Price TX4N12C45000.TF-Bid TX4N12P45000.TF-Bid` | 「advise 5/5 成功」，60 秒內每個都有更新 |
| 0-4 全量 | `python dde_poc.py --items-file items_current.txt --duration 300` | advise 成功數；結束時列出的「沒有收到更新的 item」 |
| 0-5 延遲 | 0-3 同時開著 v6.1 Excel，挑一個跳動快的 item 用手機錄影兩個畫面 | Python CSV 的時間不晚於 Excel 1 秒以上 |
| 0-6 換訂閱 | `python dde_poc.py --duration 90 --swap-after 30 --swap-file 新履約價.txt <舊履約價items...>` | 「退訂 N/N」；30 秒後 CSV 只出現新 item |
| 0-7 斷線 | 跑 0-3（`--duration 300`），中途關掉 XQ，1 分鐘後再開 | 出現「斷線，嘗試重連...」，XQ 回來後「advise ... 成功」且繼續有更新 |
| 0-8 穩定度 | `python dde_poc.py --items-file items_current.txt --duration 0`（08:45 開，13:45 後 Ctrl+C） | 沒當掉；工作管理員看 python 記憶體不持續上升 |
| 0-9 編碼 | `python dde_poc.py --request FITXN12.TF-Name 2330.TW-Name` | 中文名稱正確（終端亂碼時看 CSV 或 `chcp 65001` 後再跑） |
| 0-10 大小寫 | `python dde_poc.py --request 2330.TW-Bid 2330.tw-Bid` | 兩者是否都有值且相同 |

注意：advise 只在值**變動時**才推送，訂閱當下不會送目前值。0-4 結束時「沒有收到更新」的 item 可能只是沒成交，用 `--request` 再確認是否有值。

## 結果

| # | 結果 | 備註 |
|---|---|---|
| 0-1 | 通過（2026-12-10 夜盤）| 連上 XQCTS\|Quote。**必須用 ANSI 版 DDEML**：W 版 API advise 會回報成功，卻收不到任何資料，request 則回 NOTPROCESSED |
| 0-2 | 通過 | TSE.TW-Price=38880.12、2330=2110、FITXN12=39115，與 Excel 同時取的值相同 |
| 0-3 | 通過（夜盤只驗期貨）| FITXN12 Price/Bid/Ask 15 秒 237 筆；TSE 夜盤不動屬正常。日盤再跑一次 |
| 0-4 | 夜盤通過 | advise 436/436；60 秒 23,110 筆（約 385 筆/秒）。沒更新的 24 個都是日盤商品（2330、FITX12/01 不含 N），日盤再驗 |
| 0-5 | | |
| 0-6 | | |
| 0-7 | | |
| 0-8 | | |
| 0-9 | 通過 | `台股指數126`、`台積電`、`台指選12W4 C 38900` 正確（cp950） |
| 0-10 | 通過 | `2330.tw-Bid` 與 `2330.TW-Bid` 同值，XQ 不分大小寫 |

**決定**：0-1～0-8 全過 → 方案 A（Python 直接接 DDE）；0-4、0-7、0-8 任一失敗且無解 → 方案 B（Excel 當 DDE 橋）。
