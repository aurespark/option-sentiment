"""HMM 市場狀態 + LCS 方向預測推論（論文模型即時版）。

訓練在離線做（train_hmm_lcs.py），產出 data/model.json；這裡只推論、不訓練。
特徵（1 分鐘）：Ret_std_3m、Buy_pressure_trend_60m、Emo_score，Robust 標準化後進 HMM。
模型檔不存在時回傳 untrained，前端顯示待訓練，不假裝有預測。
"""
import json
import math
from pathlib import Path

REGIMES = ("下跌", "盤整", "上漲")
HORIZONS = (1, 3, 5, 10)


def minute_features(rows):
    """rows: [(futures, weighted_buy, weighted_sell, emo)] 每分鐘一筆（舊到新）。
    回傳最新一筆特徵 dict，不足 61 筆回 None。emo 可為 None（單契約版用 spread_atm 代替時由呼叫端填）。"""
    if len(rows) < 61:
        return None
    fut = [r[0] for r in rows]
    if any(v is None or v <= 0 for v in fut[-4:]):
        return None
    rets = [math.log(fut[i] / fut[i - 1]) for i in range(len(fut) - 3, len(fut))]
    mean = sum(rets) / len(rets)
    ret_std_3m = math.sqrt(sum((x - mean) ** 2 for x in rets) / max(len(rets) - 1, 1))
    bp = []
    for _, buy, sell, _ in rows[-60:]:
        if buy is None or sell is None or buy + sell <= 0:
            bp.append(0.0)
        else:
            bp.append((buy - sell) / (buy + sell))
    # EMA 趨勢（論文 BuyPressureTrend，alpha 對應 60 分鐘）
    alpha = 2 / 61
    trend = bp[0]
    for v in bp[1:]:
        trend = alpha * v + (1 - alpha) * trend
    emo = rows[-1][3]
    return {"ret_std_3m": ret_std_3m, "buy_pressure_trend_60m": trend,
            "emo_score": emo, "ret_ma_3m": mean}


def _gauss(x, mean, var):
    return math.exp(-0.5 * sum((x[i] - mean[i]) ** 2 / var[i] for i in range(len(x)))) / \
        math.sqrt(math.prod(2 * math.pi * v for v in var))


def hmm_posterior(model, x):
    """單步後驗：prior（上一狀態分布或初始）× 轉移 × 觀測似然，歸一化。"""
    prior = model.get("prior") or model["startprob"]
    trans, means, vars_ = model["transmat"], model["means"], model["vars"]
    post = []
    for j in range(len(means)):
        p = sum(prior[i] * trans[i][j] for i in range(len(means)))
        post.append(p * _gauss(x, means[j], vars_[j]))
    total = sum(post)
    return [p / total for p in post] if total > 0 else list(prior)


def lcs_predict(model, regime, x):
    """規則投票：條件為各特徵區間 [lo, hi]，符合才投票，強度加權。
    回傳 {horizon: {direction, confidence, rules}}。"""
    out = {}
    for h in HORIZONS:
        votes = {"up": 0.0, "down": 0.0}
        matched = 0
        for rule in model.get("lcs_rules", {}).get(str(h), []):
            if rule.get("regime") is not None and rule["regime"] != regime:
                continue
            if all(lo <= x[i] <= hi for i, (lo, hi) in enumerate(rule["cond"])):
                votes[rule["action"]] += rule.get("strength", 1.0)
                matched += 1
        total = votes["up"] + votes["down"]
        if total <= 0:
            out[h] = {"direction": "flat", "confidence": 0.0, "rules": 0}
        else:
            direction = "up" if votes["up"] >= votes["down"] else "down"
            margin = abs(votes["up"] - votes["down"]) / total
            out[h] = {"direction": direction if margin >= 0.15 else "flat",
                      "confidence": round(margin, 3), "rules": matched}
    return out


def load_model(path):
    p = Path(path)
    if not p.exists():
        return None
    return json.loads(p.read_text(encoding="utf-8"))


def infer(model, feats):
    """feats: minute_features 結果。回傳前端呈現 dict。"""
    if model is None:
        return {"status": "untrained", "note": "模型尚未訓練，離線訓練後放入 data/model.json"}
    if feats is None or feats["emo_score"] is None:
        return {"status": "insufficient_data", "note": "特徵不足（需 61 分鐘資料與 Emo）"}
    scaler = model["scaler"]  # {feature: [median, iqr]}
    x = []
    for key in ("ret_std_3m", "buy_pressure_trend_60m", "emo_score"):
        median, iqr = scaler[key]
        x.append((feats[key] - median) / iqr if iqr else 0.0)
    post = hmm_posterior(model["hmm"], x)
    regime = max(range(len(post)), key=lambda i: post[i])
    return {"status": "ok", "regime": REGIMES[regime], "regime_index": regime,
            "probabilities": [round(p, 3) for p in post],
            "transition_next": [round(v, 3) for v in model["hmm"]["transmat"][regime]],
            "lcs": lcs_predict(model, regime, x),
            "features": feats, "model_version": model.get("version"),
            "trained_until": model.get("trained_until"), "oos_accuracy": model.get("oos_accuracy")}
