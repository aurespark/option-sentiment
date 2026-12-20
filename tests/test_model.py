"""python -m tests.test_model（不需要 XQ）。"""
from calc.model import hmm_posterior, infer, lcs_predict, minute_features

rows = [(39000 + i, 60.0, 40.0, 10.0) for i in range(70)]
f = minute_features(rows)
assert f and f["buy_pressure_trend_60m"] > 0 and f["emo_score"] == 10.0
assert minute_features(rows[:30]) is None

model = {"version": "test", "trained_until": "2026-12-20", "oos_accuracy": 0.6,
         "scaler": {"ret_std_3m": [0.0, 1.0], "buy_pressure_trend_60m": [0.0, 1.0], "emo_score": [0.0, 10.0]},
         "hmm": {"startprob": [0.33, 0.34, 0.33],
                 "transmat": [[0.8, 0.15, 0.05], [0.1, 0.8, 0.1], [0.05, 0.15, 0.8]],
                 "means": [[0, -1, -1], [0, 0, 0], [0, 1, 1]],
                 "vars": [[1, 1, 1]] * 3},
         "lcs_rules": {"1": [{"regime": 2, "cond": [[-9, 9], [0, 9], [0, 9]], "action": "up", "strength": 2.0}],
                       "3": [], "5": [], "10": []}}
post = hmm_posterior(model["hmm"], [0, 1, 1])
assert post[2] == max(post)
assert lcs_predict(model, 2, [0, 0.5, 0.5])[1]["direction"] == "up"
r = infer(model, f)
assert r["status"] == "ok" and r["regime"] in ("下跌", "盤整", "上漲")
assert infer(None, f)["status"] == "untrained"
print("PASS")
