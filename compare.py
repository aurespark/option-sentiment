"""階段 5：比對 Excel v6.1 與 Python 匯出的 CSV（雙軌並行）。

python compare.py --excel "D:\\...\\整合系統\\CSV" --python data/csv            # 兩邊都有的檔案全部比
python compare.py --excel ... --python data/csv --date 20261210                 # 只比某一天

差異分三類：
  鄰秒相符：跟另一邊 ±1 秒的紀錄相同，是兩個程式在同一秒內取樣時間不同造成的
  缺秒：只有一邊有這一秒（Excel OnTime 偶爾會跳秒）
  不明差異：以上皆非，要查。5-3 的停用 Excel 條件是連續 5 個交易日不明差異為 0。
"""
import argparse
import csv
from datetime import datetime, timedelta
from pathlib import Path

TOL = 1e-6
SKIP = {"序號", "秒Key"}  # 兩邊各自編號，不比
TIME_FORMATS = ("%Y/%m/%d %H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y/%m/%d %H:%M")


def parse_time(s):
    for f in TIME_FORMATS:
        try:
            return datetime.strptime(s.strip(), f)
        except ValueError:
            pass
    raise ValueError(f"看不懂的時間格式：{s!r}")


def read(path):
    """回傳 (欄位, {key: row})。key = (時間, 區塊) 或 (時間,)；同一個 key 重複時取最後一筆。"""
    with open(path, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.reader(f))
    header = [h.strip() for h in rows[0]]
    keys = [k for k in ("時間", "區塊") if k in header]
    out = {}
    for r in rows[1:]:
        if not r or not r[0].strip():
            continue
        rec = dict(zip(header, r))
        rec["時間"] = parse_time(rec["時間"])
        out[tuple(rec[k] for k in keys)] = rec
    return header, out


def same(a, b):
    a, b = (a or "").strip(), (b or "").strip()
    if a == b:
        return True
    try:
        return abs(float(a) - float(b)) <= TOL
    except ValueError:
        return False


def compare_file(excel, python, out=None):
    eh, e = read(excel)
    ph, p = read(python)
    cols = [c for c in eh if c in ph and c not in SKIP and c not in ("時間", "區塊")]
    bad = lambda x, y: [c for c in cols if not same(x.get(c), y.get(c))]
    shift = lambda k, s: (k[0] + timedelta(seconds=s), *k[1:])

    diffs, neighbor = [], 0
    for k in sorted(e.keys() & p.keys()):
        cs = bad(e[k], p[k])
        if not cs:
            continue
        # 真的時間錯位是雙向的：Excel[t]=Python[t±1] 且 Python[t]=Excel[t∓1]；只看單向的話，平盤時一邊的異常值會被蓋掉
        if any(shift(k, s) in p and shift(k, -s) in e and not bad(e[k], p[shift(k, s)]) and not bad(e[shift(k, -s)], p[k])
               for s in (-1, 1)):
            neighbor += 1
            continue
        diffs += [(k[0].strftime("%Y/%m/%d %H:%M:%S"), *k[1:], c, e[k][c], p[k][c]) for c in cs]

    s = {
        "file": Path(python).name,
        "common": len(e.keys() & p.keys()),
        "only_excel": len(e.keys() - p.keys()),
        "only_python": len(p.keys() - e.keys()),
        "neighbor": neighbor,
        "unexplained": len({d[:-3] for d in diffs}),
        "header_diff": sorted((set(eh) ^ set(ph)) - SKIP),
    }
    if out and diffs:
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        with open(out, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow([*(["時間", "區塊"] if len(diffs[0]) == 5 else ["時間"]), "欄位", "Excel", "Python"])
            w.writerows(diffs)
    return s


def summary(s):
    text = (f"{s['file']}：共同 {s['common']} 列，不明差異 {s['unexplained']} 列，鄰秒相符 {s['neighbor']} 列，"
            f"缺秒 Excel 獨有 {s['only_excel']} / Python 獨有 {s['only_python']}")
    if s["header_diff"]:
        text += f"，欄位不一致 {s['header_diff']}"
    return text


def ok(s):
    return s["unexplained"] == 0 and not s["header_diff"]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--excel", required=True, help="Excel 匯出 CSV 的資料夾")
    ap.add_argument("--python", default="data/csv", help="Python 匯出 CSV 的資料夾")
    ap.add_argument("--date", help="yyyymmdd，只比這一天")
    ap.add_argument("--out", default="data/compare", help="不明差異明細輸出資料夾")
    a = ap.parse_args()
    names = sorted(f.name for f in Path(a.python).glob("*.csv") if (Path(a.excel) / f.name).exists()
                   and (not a.date or f"_{a.date}_" in f.name))
    if not names:
        raise SystemExit("兩邊沒有同名的 CSV")
    for n in names:
        s = compare_file(Path(a.excel) / n, Path(a.python) / n, Path(a.out) / n.replace(".csv", "_diff.csv"))
        print(("OK  " if ok(s) else "NG  ") + summary(s))


if __name__ == "__main__":
    main()
