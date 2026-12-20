"""離線訓練 HMM+LCS，產出 data/model.json（collector 只推論）。

用法：python train_hmm_lcs.py research.csv [research2.csv ...]
需要 hmmlearn、scikit-learn（離線環境安裝，不進 collector requirements）。
Emo 先用 spread_atm 代替（單契約版）；雙契約 Emo 上線後換欄位重訓。
滾動重訓：每日 zip 累積後重跑本腳本，新模型先影子比對 OOS 再切換。
"""
import csv
import json
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np
from hmmlearn.hmm import GaussianHMM

from calc.model import HORIZONS, minute_features


def load_minutes(paths):
    by_minute = defaultdict(list)
    for path in paths:
        for row in csv.DictReader(open(path, encoding="utf-8-sig")):
            by_minute[row["ts"][:16]].append(row)
    rows = []
    for minute in sorted(by_minute):
        rs = by_minute[minute]
        def avg(key):
            vals = [float(r[key]) for r in rs if r.get(key) not in ("", None)]
            return sum(vals) / len(vals) if vals else None
        rows.append((avg("futures"), avg("weighted_buy"), avg("weighted_sell"), avg("spread_atm")))
    return rows


def main():
    rows = load_minutes(sys.argv[1:])
    feats, fut = [], []
    for i in range(61, len(rows)):
        f = minute_features(rows[:i + 1])
        if f and f["emo_score"] is not None and rows[i][0]:
            feats.append([f["ret_std_3m"], f["buy_pressure_trend_60m"], f["emo_score"]])
            fut.append(rows[i][0])
    X = np.array(feats)
    if len(X) < 500:
        sys.exit(f"樣本不足：{len(X)} 分鐘，至少需要 500")
    median, q1, q3 = np.median(X, axis=0), np.percentile(X, 25, axis=0), np.percentile(X, 75, axis=0)
    iqr = np.where(q3 - q1 == 0, 1.0, q3 - q1)
    Xs = (X - median) / iqr
    hmm = GaussianHMM(n_components=3, covariance_type="diag", n_iter=1000, random_state=42).fit(Xs)
    order = np.argsort(hmm.means_[:, 1])  # 以買賣壓趨勢排序：下跌/盤整/上漲
    remap = {old: new for new, old in enumerate(order)}
    regimes = np.array([remap[s] for s in hmm.predict(Xs)])
    # LCS 規則：每 horizon、每 regime，特徵三分位區間組合中勝率高的當規則（簡化版，論文 GA 版待移植）
    rules = {}
    fut = np.array(fut)
    for h in HORIZONS:
        y = np.sign(fut[h:] - fut[:-h])
        rules[str(h)] = []
        bins = [np.percentile(Xs[:, j], [33, 67]) for j in range(3)]
        idx = np.stack([np.digitize(Xs[:, j], bins[j]) for j in range(3)], axis=1)
        for regime in range(3):
            for b0 in range(3):
                for b1 in range(3):
                    for b2 in range(3):
                        mask = (regimes[:-h] == regime) & (idx[:-h, 0] == b0) & (idx[:-h, 1] == b1) & (idx[:-h, 2] == b2)
                        if mask.sum() < 30:
                            continue
                        win = y[mask].mean()
                        if abs(win) < 0.15:
                            continue
                        cond = [[float([-9, bins[j][0], bins[j][1]][b]), float([bins[j][0], bins[j][1], 9][b])]
                                for j, b in enumerate((b0, b1, b2))]
                        rules[str(h)].append({"regime": regime, "cond": cond,
                                              "action": "up" if win > 0 else "down",
                                              "strength": round(abs(float(win)), 3)})
    model = {"version": "hmm-lcs-v1", "trained_until": "see-data", "oos_accuracy": None,
             "scaler": {k: [float(median[i]), float(iqr[i])] for i, k in
                        enumerate(("ret_std_3m", "buy_pressure_trend_60m", "emo_score"))},
             "hmm": {"startprob": [float(hmm.startprob_[o]) for o in order],
                     "transmat": [[float(hmm.transmat_[a][b]) for b in order] for a in order],
                     "means": [[float(v) for v in hmm.means_[o]] for o in order],
                     "vars": [[float(v) for v in hmm.covars_[o]] for o in order]},
             "lcs_rules": rules}
    Path("data/model.json").write_text(json.dumps(model, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"完成：{len(X)} 分鐘，規則數 " + ", ".join(f"{h}分:{len(rules[str(h)])}" for h in HORIZONS))


if __name__ == "__main__":
    main()
