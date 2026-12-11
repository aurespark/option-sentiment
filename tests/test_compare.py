"""python -m tests.test_compare（在專案根目錄執行）。階段 5-2 比對腳本。"""
import copy
import csv
import tempfile
from pathlib import Path

from compare import compare_file, ok
from engine import Engine
from store import VOL_HEADER, WEIGHTED_HEADER, Store
from tests.test_engine import CFG, MON, TOP, at, fake_quotes, run


def write(path, header, rows):
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        csv.writer(f).writerows([header, *rows])


def vol_row(t, block, call="514.98", put="830.6", atm="38900"):
    return [t, "週三", block, atm, call, put, "-315.62", "79.43", "122.57", "523", "822.5", "1", "-2", "3", "11", "11"]


with tempfile.TemporaryDirectory() as tmp:
    ex, py = Path(tmp) / "excel.csv", Path(tmp) / "python.csv"
    base = [vol_row(f"2026/12/07 10:00:{s:02d}", b) for s in range(10) for b in ("判斷價平", "自定價平")]

    # 完全相同；Python 寫 38900.0、Excel 寫 38900 也算相同；誤差 1e-9 不算差異
    write(ex, VOL_HEADER, base)
    py_rows = [r[:3] + ["38900.0", str(float(r[4]) + 1e-9)] + r[5:] for r in base]
    write(py, VOL_HEADER, py_rows)
    s = compare_file(ex, py)
    assert ok(s) and s["common"] == 20 and s["unexplained"] == s["neighbor"] == s["only_excel"] == 0, s

    # 不明差異：輸出明細，一列一個欄位
    py_rows[4][4] = "515.00"
    write(py, VOL_HEADER, py_rows)
    out = Path(tmp) / "diff.csv"
    s = compare_file(ex, py, out)
    assert not ok(s) and s["unexplained"] == 1, s
    detail = list(csv.reader(out.read_text(encoding="utf-8-sig").splitlines()))
    assert detail == [["時間", "區塊", "欄位", "Excel", "Python"], ["2026/12/07 10:00:02", "判斷價平", "Call波動", "514.98", "515.00"]]

    # 鄰秒相符：Excel 在 10:00:05 的值等於 Python 10:00:04 的值 → 取樣時間差，不算不明
    e_rows = copy.deepcopy(base)
    py_rows = copy.deepcopy(base)
    for r in py_rows:
        if r[0].endswith(":04"):
            r[4] = "600"
    for r in e_rows:
        if r[0].endswith(":05"):
            r[4] = "600"
    write(ex, VOL_HEADER, e_rows)
    write(py, VOL_HEADER, py_rows)
    s = compare_file(ex, py)
    assert s["unexplained"] == 0 and s["neighbor"] == 4, s  # :04、:05 各兩個區塊

    # 缺秒、空白、#N/A、欄位不一致
    write(ex, VOL_HEADER, base[:-2] + [vol_row("2026/12/07 10:00:12", "判斷價平", call="")])
    write(py, VOL_HEADER, base + [vol_row("2026-12-07 10:00:12", "判斷價平", call="")])
    s = compare_file(ex, py)
    assert s["only_python"] == 2 and s["only_excel"] == 0 and s["unexplained"] == 0, s
    write(ex, VOL_HEADER, [vol_row("2026/12/07 10:00:00", "判斷價平", call="#N/A")])
    write(py, VOL_HEADER[:-1], [vol_row("2026/12/07 10:00:00", "判斷價平", call="")[:-1]])
    s = compare_file(ex, py)
    assert s["unexplained"] == 1 and s["header_diff"] == ["Put有效檔數"], s

    # 權值股：序號、秒Key 不比；key 只有時間
    w = [["2026/12/07 09:00:01", "1", "5000", "20", "2000000", "2000000", "0", "2000000", "20261207090001"]]
    write(ex, WEIGHTED_HEADER, w)
    write(py, WEIGHTED_HEADER, [["2026/12/07 09:00:01", "7", *w[0][2:-1], "x"]])
    assert ok(compare_file(ex, py))

    # 5-1 自動比對：engine 14:20 比對當天 CSV，結果寫進 log
    excel_dir = Path(tmp) / "excel_csv"
    cfg = {**CFG, "paths": {"db": ":memory:", "csv_dir": str(Path(tmp) / "csv")}, "compare": {"excel_csv_dir": str(excel_dir)}}
    e = Engine(cfg, Store(":memory:"), fake_quotes(38880), lambda s: None, fetch_top=lambda: TOP)
    run(e, at(MON, 10), 5)
    e.task_export_day(at(MON, 14, 15))
    excel_dir.mkdir()
    (excel_dir / "Volatility_20261207_Day.csv").write_bytes((Path(tmp) / "csv" / "Volatility_20261207_Day.csv").read_bytes())
    e.task_compare_day(at(MON, 14, 20))
    logs = e.store.db.execute("SELECT level, message FROM log WHERE module='compare'").fetchall()
    assert ("INFO", "Volatility_20261207_Day.csv：共同 10 列，不明差異 0 列，鄰秒相符 0 列，缺秒 Excel 獨有 0 / Python 獨有 0") in logs, logs
    assert any(l == "WARNING" and "Weighted_stock_20261207_Day.csv" in m for l, m in logs), logs  # Excel 少一個檔

print("PASS")


# config.local.toml 覆蓋 config.toml，沒有它時維持預設
from collector import load_config
with tempfile.TemporaryDirectory() as d:
    base = Path(d) / "config.toml"
    base.write_text('[compare]\nexcel_csv_dir = ""\n[paths]\nsettings = "' + (Path(d) / "s.json").as_posix() + '"\n', encoding="utf-8")
    assert load_config(base)["compare"]["excel_csv_dir"] == ""
    (Path(d) / "config.local.toml").write_text("[compare]\nexcel_csv_dir = 'X:/csv'\n", encoding="utf-8")
    assert load_config(base)["compare"]["excel_csv_dir"] == "X:/csv"
print("PASS config.local")
