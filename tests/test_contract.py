"""python -m tests.test_contract（不需要 XQ）。雙契約自動換約推導。"""
from datetime import datetime

from calc.contract import (current_contract, expiry_datetime, in_session, is_expiry_day,
                           is_trading_day, leg_contract, resolve_contracts)

# 2026-12-23 週三結算：13:44 wed leg 還用當天 code 4；13:45 起 wed 滾 12/30 code 5
# fri 名目到期 12/25 休市，順延 12/28 結算，code 仍 Y
assert leg_contract("wed", datetime(2026, 12, 23, 13, 44)) == {
    "contract": "週三", "month": "12", "code": "4", "expiry": "2026-12-23"}
assert leg_contract("wed", datetime(2026, 12, 23, 13, 45)) == {
    "contract": "週三", "month": "12", "code": "5", "expiry": "2026-12-30"}
assert leg_contract("fri", datetime(2026, 12, 23, 13, 45)) == {
    "contract": "週五", "month": "12", "code": "Y", "expiry": "2026-12-28"}
# 假日順延：12/25 休市、12/26-27 週末，fri leg 仍 Y；12/28 結算日 13:44 仍 Y，
# 13:45 起滾下一個週五（名目 2027-01-01 休市，順延 01-04 結算，code U）
for t in (datetime(2026, 12, 25, 10), datetime(2026, 12, 26, 10),
          datetime(2026, 12, 27, 10), datetime(2026, 12, 28, 13, 44)):
    assert leg_contract("fri", t)["code"] == "Y", t
assert leg_contract("fri", datetime(2026, 12, 28, 13, 45)) == {
    "contract": "週五", "month": "01", "code": "U", "expiry": "2027-01-04"}
assert leg_contract("wed", datetime(2026, 12, 25, 13, 45))["expiry"] == "2026-12-30"
# 2027-01-01 週五休市：當天 fri 仍 U（順延 01-04）；01-04 13:45 後滾 01-08 code V；wed 01-06 code 1
assert leg_contract("fri", datetime(2027, 1, 1, 10))["expiry"] == "2027-01-04"
assert leg_contract("fri", datetime(2027, 1, 4, 13, 45))["expiry"] == "2027-01-08"
assert leg_contract("wed", datetime(2027, 1, 1, 13, 45)) == {
    "contract": "週三", "month": "01", "code": "1", "expiry": "2027-01-06"}
# 第3個週三月契約 code O（2026-12-16）；週五第5週 code Z（2027-01-29）
assert leg_contract("wed", datetime(2026, 12, 16, 10))["code"] == "O"
assert leg_contract("fri", datetime(2027, 1, 27, 10)) == {
    "contract": "週五", "month": "01", "code": "Z", "expiry": "2027-01-29"}
# 非到期日：週一兩 leg 分別指向本週三/本週五；主要契約 = 最近到期
assert current_contract(datetime(2026, 12, 21, 10))["expiry"] == "2026-12-23"
assert current_contract(datetime(2026, 12, 24, 10))["expiry"] == "2026-12-28"

# 交易日/時段：12/25 休市不收日盤與當晚夜盤，但 12/24 夜盤延續到 12/25 清晨照收
from datetime import date
assert not is_trading_day(date(2026, 12, 25)) and is_trading_day(date(2026, 12, 28))
assert in_session(datetime(2026, 12, 25, 2))       # 12/24 夜盤尾段
assert not in_session(datetime(2026, 12, 25, 10))  # 休市日盤
assert not in_session(datetime(2026, 12, 25, 16))  # 休市當晚無夜盤
assert in_session(datetime(2026, 12, 28, 10))
assert is_expiry_day("週五", date(2026, 12, 28)) and not is_expiry_day("週五", date(2026, 12, 25))
assert is_expiry_day("週三", date(2026, 12, 23))

# resolve：auto 預設開兩 leg 自動；關掉兩 leg 照手動 month/code
opts = {"contract": "週三", "wed": {"month": "12", "code": "4"}, "fri": {"month": "12", "code": "X"}}
r = resolve_contracts(opts, datetime(2026, 12, 23, 20))
assert (r["wed"]["code"], r["wed"]["expiry"], r["fri"]["code"], r["fri"]["auto"]) == ("5", "2026-12-30", "Y", True), r
r = resolve_contracts({**opts, "auto": False}, datetime(2026, 12, 23, 20))
assert (r["wed"]["code"], r["fri"]["code"], r["fri"]["auto"]) == ("4", "X", False), r

# 到期時刻與 leg 推導一致
assert expiry_datetime(datetime(2026, 12, 23, 20), "週五") == datetime(2026, 12, 28, 13, 30)
assert expiry_datetime(datetime(2026, 12, 23, 10), "週三") == datetime(2026, 12, 23, 13, 30)

print("PASS")
