"""python -m tests.test_make_items（在專案根目錄執行，不需要 XQ）"""
from make_items import convert, option_items, round_to_strike

# Excel ROUND 是四捨五入：剛好一半要進位
assert round_to_strike(45025, 50) == 45050
assert round_to_strike(45024.99, 50) == 45000
assert round_to_strike(45125, 50) == 45150  # Python round() 會得到 45100

opts = option_items("4", "12", 45000, 50, 11)
assert len(opts) == 11 * 2 * 3
assert opts[0] == "TX4N12C44750.TF-Bid" and opts[-1] == "TX4N12P45250.TF-Ask"

out = convert(
    ["2330.TW-Price", "2330.tw-Bid", "FITXN08.TF-Price", "FITX09.TF-Name", "FICDFN08.TF-Price", "TX4N07C42450.TF-Bid"],
    "12", "01",
)
assert out == ["2330.TW-Price", "2330.tw-Bid", "FITXN12.TF-Price", "FITX01.TF-Name", "FICDFN12.TF-Price"], out

try:
    convert(["FITX10.TF-Price"], "12", "01")
    raise AssertionError("未知月份應該報錯")
except ValueError:
    pass

print("PASS")
