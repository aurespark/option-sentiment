"""python -m tests.test_contract（不需要 XQ）。雙契約自動換約推導。"""
from datetime import datetime

from calc.contract import current_contract, expiry_datetime, leg_contract, resolve_contracts

# 2026-12-23 週三結算：13:44 wed leg 還用當天 code 4；13:45 起 wed 滾 12/30 code 5，fri 不受影響仍 12/25 Y
assert leg_contract("wed", datetime(2026, 12, 23, 13, 44)) == {
    "contract": "週三", "month": "12", "code": "4", "expiry": "2026-12-23"}
assert leg_contract("wed", datetime(2026, 12, 23, 13, 45)) == {
    "contract": "週三", "month": "12", "code": "5", "expiry": "2026-12-30"}
assert leg_contract("fri", datetime(2026, 12, 23, 13, 45)) == {
    "contract": "週五", "month": "12", "code": "Y", "expiry": "2026-12-25"}
# 12/25 週五結算後 fri 滾 2027-01-01 第1週 code U 月份 01（假日順延未處理，見 shortcut）；wed 仍 12/30
assert leg_contract("fri", datetime(2026, 12, 25, 13, 44))["code"] == "Y"
assert leg_contract("fri", datetime(2026, 12, 25, 13, 45)) == {
    "contract": "週五", "month": "01", "code": "U", "expiry": "2027-01-01"}
assert leg_contract("wed", datetime(2026, 12, 25, 13, 45))["expiry"] == "2026-12-30"
# 跨年：2027-01-01 13:45 後 fri 滾 01-08 code V；wed 01-06 code 1
assert leg_contract("fri", datetime(2027, 1, 1, 13, 45))["expiry"] == "2027-01-08"
assert leg_contract("wed", datetime(2027, 1, 1, 13, 45)) == {
    "contract": "週三", "month": "01", "code": "1", "expiry": "2027-01-06"}
# 第3個週三月契約 code O（2026-12-16）；週五第5週 code Z（2027-01-29）
assert leg_contract("wed", datetime(2026, 12, 16, 10))["code"] == "O"
assert leg_contract("fri", datetime(2027, 1, 27, 10)) == {
    "contract": "週五", "month": "01", "code": "Z", "expiry": "2027-01-29"}
# 非到期日：週一兩 leg 分別指向本週三/本週五；主要契約 = 最近到期
assert current_contract(datetime(2026, 12, 21, 10))["expiry"] == "2026-12-23"
assert current_contract(datetime(2026, 12, 24, 10))["expiry"] == "2026-12-25"

# resolve：auto 預設開兩 leg 自動；關掉兩 leg 照手動 month/code
opts = {"contract": "週三", "wed": {"month": "12", "code": "4"}, "fri": {"month": "12", "code": "X"}}
r = resolve_contracts(opts, datetime(2026, 12, 23, 20))
assert (r["wed"]["code"], r["wed"]["expiry"], r["fri"]["code"], r["fri"]["auto"]) == ("5", "2026-12-30", "Y", True), r
r = resolve_contracts({**opts, "auto": False}, datetime(2026, 12, 23, 20))
assert (r["wed"]["code"], r["fri"]["code"], r["fri"]["auto"]) == ("4", "X", False), r

# 到期時刻與 leg 推導一致
assert expiry_datetime(datetime(2026, 12, 23, 20), "週五") == datetime(2026, 12, 25, 13, 30)
assert expiry_datetime(datetime(2026, 12, 23, 10), "週三") == datetime(2026, 12, 23, 13, 30)

print("PASS")
