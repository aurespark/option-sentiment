"""週六離線批次分析（不改即時系統）：quote_width 門檻、IV 左尾曲率、尾部恐懼 proxy、11 檔持有到結算勝率。

用法：
  python analyze_saturday.py data/export/research-2026-12-21.zip [更多 zip...] \
      --settlement 2026-12-23=39100 --every-minutes 30
  # 假日順延：推導到期日與實際結算日不同時人工對照，例如 TXYN12
  python analyze_saturday.py ... --expiry-shift 2026-12-25=2026-12-28 --settlement 2026-12-28=xxxxx

定義（2026-12-24/25/26 簡報定案，欄位已回程式確認）：
- 每分鐘中位數（option_quote 各檔 Bid/Ask），IV 以 calc.iv.implied_vol 反解
  （mid、期貨價為標的、利率固定 1.5%、星期×契約推到期，假日順延會錯、靠 --expiry-shift 人工核對）。
- quote_width = 所用腿最大 (Ask-Bid) / 價平跨式 mid（點/點，跨式>0 才算）；
  同契約別×距到期天數分箱，寬組（後 20%）不進主結果、只計數。
- left_curve = put_iv(-4) - 2*put_iv(-2) + put_iv(0)；right_curve 同理 Call 側；
  tail_asym = left_curve - right_curve；atm_iv = (call_iv(0)+put_iv(0))/2；
  iv_skew = put_iv(-2) - put_iv(0)（尾部恐懼 proxy，不是 Bollerslev & Todorov 的 Investor Fears，
  上下 5 檔算不了深價外尾部）；skew_term = iv_skew(遠 leg) - iv_skew(近 leg)。
- encompassing：後續 60 分期貨區間先用 atm_iv + skew_norm（research 點數版）迴歸，
  再加 left_curve / tail_asym 看 R2 增量；只是 atm_iv 影子就淘汰。至少 20 個交易日才談門檻。
- 勝率：11 檔 × 買/賣 × Call/Put 持有到結算，進場價 Bid/Ask 與 mid 兩種並排
  （均尚未定案用哪種，不寫死）；結算價由 --settlement 以到期日給入，沒給的到期日只列出不算。
  同日多時點是重疊樣本、不可當獨立樣本；至少 8-10 個結算日才談 offset 排名。
  未計手續費、保證金；賣方勝率高是保險費基準（Coval & Shumway 2001），看期望值與尾部。
"""
import argparse
import csv
import io
import math
import statistics
import sys
import zipfile
from bisect import bisect_left, bisect_right
from collections import defaultdict
from datetime import datetime, time, timedelta
from pathlib import Path

from calc.contract import expiry_datetime
from calc.iv import implied_vol

TS = "%Y-%m-%d %H:%M:%S"
TAIL_LEGS = (("call", 0), ("call", 2), ("call", 4), ("put", 0), ("put", -2), ("put", -4))


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _read_csv_text(text):
    return list(csv.DictReader(io.StringIO(text)))


def load(paths):
    """zip / 資料夾 / research.csv 路徑 -> (research rows, option_quote rows)。"""
    research, quotes = [], []
    for p in paths:
        p = Path(p)
        if p.suffix == ".zip":
            with zipfile.ZipFile(p) as z:
                for name in z.namelist():
                    base = Path(name).name
                    if base in ("research.csv", "option_quote.csv"):
                        rows = _read_csv_text(z.read(name).decode("utf-8-sig"))
                        (research if base == "research.csv" else quotes).extend(rows)
        elif p.is_dir():
            research += _read_csv_text((p / "research.csv").read_text(encoding="utf-8-sig"))
            quotes += _read_csv_text((p / "option_quote.csv").read_text(encoding="utf-8-sig"))
        else:  # research.csv，同資料夾找 option_quote.csv
            research += _read_csv_text(p.read_text(encoding="utf-8-sig"))
            oq = p.with_name("option_quote.csv")
            if oq.exists():
                quotes += _read_csv_text(oq.read_text(encoding="utf-8-sig"))
    return research, quotes


def _minute(ts):
    return datetime.strptime(ts, TS).replace(second=0)


def minute_features(research, quotes, expiry_shift=None):
    """-> (features list, futures minute series [(minute, price)], stats dict)

    feature: dict(minute, contract, expiry(date), dte, legs{offset:(strike,cb,ca,pb,pa)},
                  straddle, qw_tail, qw_all, atm_iv, left_curve, right_curve, tail_asym,
                  iv_skew, skew_norm, balance_price, futures)
    任一所需腿缺值/交叉報價（Ask<Bid）該指標為 None，不補值。
    """
    expiry_shift = expiry_shift or {}
    # research：每分鐘期貨（雙契約同值取中位數）、每契約 skew_norm/balance_price 中位數
    fut_by_min = defaultdict(list)
    res_by = defaultdict(lambda: {"skew_norm": [], "balance_price": []})
    for r in research:
        try:
            m = _minute(r["ts"])
        except (KeyError, ValueError):
            continue
        f = _num(r.get("futures"))
        if f:
            fut_by_min[m].append(f)
        contract = r.get("contract") or "週三"  # 舊單契約列 contract 可能為空
        for k in ("skew_norm", "balance_price"):
            v = _num(r.get(k))
            if v is not None:
                res_by[(m, contract)][k].append(v)
    fut_series = sorted((m, statistics.median(v)) for m, v in fut_by_min.items())

    # option_quote：每 (分鐘, 契約, offset) Bid/Ask 中位數、strike 取最後一筆
    legs_raw = defaultdict(lambda: {"cb": [], "ca": [], "pb": [], "pa": [], "strike": None})
    crossed = 0
    for r in quotes:
        try:
            m = _minute(r["ts"])
            offset = int(float(r["offset"]))
        except (KeyError, ValueError, TypeError):
            continue
        contract = r.get("contract") or "週三"
        g = legs_raw[(m, contract, offset)]
        for src, dst in (("call_bid", "cb"), ("call_ask", "ca"), ("put_bid", "pb"), ("put_ask", "pa")):
            v = _num(r.get(src))
            if v is not None:
                g[dst].append(v)
        if _num(r.get("strike")):
            g["strike"] = _num(r["strike"])
    by_mc = defaultdict(dict)
    for (m, contract, offset), g in legs_raw.items():
        if g["strike"] is None:
            continue
        leg = [g["strike"]]
        ok = True
        for k in ("cb", "ca", "pb", "pa"):
            leg.append(statistics.median(g[k]) if g[k] else None)
        if leg[1] is not None and leg[2] is not None and leg[2] < leg[1]:
            crossed += 1
            leg[1] = leg[2] = None
        if leg[3] is not None and leg[4] is not None and leg[4] < leg[3]:
            crossed += 1
            leg[3] = leg[4] = None
        by_mc[(m, contract)][offset] = tuple(leg)  # strike, cb, ca, pb, pa

    fut_map = dict(fut_series)
    features = []
    for (m, contract), legs in sorted(by_mc.items()):
        fut = fut_map.get(m)
        expiry_dt = expiry_datetime(m, contract)
        expiry = expiry_shift.get(expiry_dt.date(), expiry_dt.date())
        # IV 用實際到期日 13:30 算剩餘時間（順延修正後）
        t_years = max((datetime.combine(expiry, time(13, 30)) - m).total_seconds(), 3600) / (365 * 86400)

        def mid(side, offset):
            leg = legs.get(offset)
            if not leg:
                return None
            bid, ask = (leg[1], leg[2]) if side == "call" else (leg[3], leg[4])
            if bid is None or ask is None:
                return None
            v = (bid + ask) / 2
            return v if v > 0 else None

        def iv(side, offset):
            leg, p = legs.get(offset), mid(side, offset)
            if not leg or p is None or not fut:
                return None
            return implied_vol(p, fut, leg[0], t_years, call=(side == "call"))

        cm0, pm0 = mid("call", 0), mid("put", 0)
        straddle = cm0 + pm0 if cm0 and pm0 else None

        def width(leg_specs):
            if not straddle:
                return None
            ws = []
            for side, offset in leg_specs:
                leg = legs.get(offset)
                if not leg:
                    return None
                bid, ask = (leg[1], leg[2]) if side == "call" else (leg[3], leg[4])
                if bid is None or ask is None:
                    return None
                ws.append(ask - bid)
            return max(ws) / straddle

        all_specs = [(s, o) for o in range(-5, 6) for s in ("call", "put")]
        civ = {o: iv("call", o) for o in (0, 2, 4)}
        piv = {o: iv("put", o) for o in (0, -2, -4)}
        left = piv[-4] - 2 * piv[-2] + piv[0] if all(v is not None for v in piv.values()) else None
        right = civ[4] - 2 * civ[2] + civ[0] if all(v is not None for v in civ.values()) else None
        res = res_by.get((m, contract), {})
        features.append({
            "minute": m, "contract": contract, "expiry": expiry,
            "dte": (expiry - m.date()).days, "legs": legs, "futures": fut,
            "straddle": straddle, "qw_tail": width(TAIL_LEGS), "qw_all": width(all_specs),
            "atm_iv": (civ[0] + piv[0]) / 2 if civ[0] is not None and piv[0] is not None else None,
            "left_curve": left, "right_curve": right,
            "tail_asym": left - right if left is not None and right is not None else None,
            "iv_skew": piv[-2] - piv[0] if piv[-2] is not None and piv[0] is not None else None,
            "skew_norm": statistics.median(res["skew_norm"]) if res.get("skew_norm") else None,
            "balance_price": statistics.median(res["balance_price"]) if res.get("balance_price") else None,
        })
    return features, fut_series, {"crossed_legs": crossed}


def mark_wide(features, key="qw_tail"):
    """同契約別×距到期天數（上限 5）分箱，quote_width 後 20% 標 wide（不進主結果）。"""
    groups = defaultdict(list)
    for f in features:
        if f[key] is not None:
            groups[(f["contract"], min(f["dte"], 5))].append(f[key])
    allv = sorted(v for vs in groups.values() for v in vs)

    def pct80(vs):
        vs = sorted(vs)
        return vs[min(len(vs) - 1, int(0.8 * len(vs)))] if vs else None

    global_thr = pct80(allv)
    thr = {k: (pct80(vs) if len(vs) >= 20 else global_thr) for k, vs in groups.items()}
    for f in features:
        t = thr.get((f["contract"], min(f["dte"], 5)))
        f[key + "_wide"] = f[key] is None or (t is not None and f[key] > t)
    return sum(1 for f in features if f[key + "_wide"])


def outcomes(fut_series, minute, horizon=60):
    """後續 horizon 分：區間（點）、下行占比 RS-/(RS++RS-)、期貨變化。資料不足回 None。"""
    times = [m for m, _ in fut_series]
    lo = bisect_right(times, minute)
    hi = bisect_right(times, minute + timedelta(minutes=horizon))
    seg = fut_series[lo:hi]
    if len(seg) < 10:
        return None
    prices = [p for _, p in seg]
    rets = [math.log(b / a) for a, b in zip(prices, prices[1:]) if a > 0 and b > 0]
    rs_pos = sum(r * r for r in rets if r > 0)
    rs_neg = sum(r * r for r in rets if r < 0)
    return {
        "range": max(prices) - min(prices),
        "down_share": rs_neg / (rs_pos + rs_neg) if rs_pos + rs_neg > 0 else None,
        "change": prices[-1] - prices[0],
    }


def ols(xs, ys):
    """最小 OLS（標準函式庫）：xs 每列不含截距。回 (係數含截距, R2) 或 None。"""
    n = len(ys)
    if n < len(xs[0]) + 10:
        return None
    x = [[1.0] + list(row) for row in xs]
    k = len(x[0])
    # normal equations + Gauss 消去
    a = [[sum(x[i][p] * x[i][q] for i in range(n)) for q in range(k)] +
         [sum(x[i][p] * ys[i] for i in range(n))] for p in range(k)]
    for c in range(k):
        piv = max(range(c, k), key=lambda r: abs(a[r][c]))
        if abs(a[piv][c]) < 1e-12:
            return None
        a[c], a[piv] = a[piv], a[c]
        for r in range(k):
            if r != c:
                f = a[r][c] / a[c][c]
                a[r] = [v - f * w for v, w in zip(a[r], a[c])]
    coef = [a[i][k] / a[i][i] for i in range(k)]
    ybar = statistics.mean(ys)
    ss_tot = sum((y - ybar) ** 2 for y in ys)
    ss_res = sum((ys[i] - sum(c * v for c, v in zip(coef, x[i]))) ** 2 for i in range(n))
    return coef, (1 - ss_res / ss_tot if ss_tot > 0 else None)


def _quintile_table(rows, key, label):
    """rows: (feature, outcome)；依 key 五分位印後續區間/下行占比均值。"""
    data = sorted(((f[key], o) for f, o in rows if f[key] is not None and o), key=lambda x: x[0])
    if len(data) < 50:
        print(f"{label}：可用樣本 {len(data)} 太少（<50 分鐘），跳過")
        return
    print(f"{label}（n={len(data)} 分鐘，五分位由低到高）：")
    for q in range(5):
        seg = data[q * len(data) // 5:(q + 1) * len(data) // 5]
        rng = statistics.mean(o["range"] for _, o in seg)
        ds = [o["down_share"] for _, o in seg if o["down_share"] is not None]
        print(f"  Q{q + 1} {key} 中位 {statistics.median(v for v, _ in seg):+.4f}，"
              f"後續60分區間 {rng:.0f} 點，下行占比 {statistics.mean(ds):.2f}" if ds else
              f"  Q{q + 1} {key} 中位 {statistics.median(v for v, _ in seg):+.4f}，後續60分區間 {rng:.0f} 點")


def winrate(features, settlements, every_minutes=30, all_sessions=False):
    """回 (groups dict, expiries_seen set, skipped_wide int)。

    groups key: (basis, contract, dte_bucket, offset, direction)，
    direction ∈ 買Call/賣Call/買Put/賣Put；值 list of (pnl點, pnl/進場權利金)。
    """
    groups = defaultdict(list)
    expiries, skipped_wide = set(), 0
    for f in features:
        m = f["minute"]
        if all_sessions:
            anchor = m.replace(hour=15, minute=0) if m.hour >= 15 else (m - timedelta(days=1)).replace(hour=15, minute=0)
        else:
            if not (time(9, 0) <= m.time() < time(13, 30)):
                continue
            anchor = m.replace(hour=9, minute=0)
        if int((m - anchor).total_seconds() // 60) % every_minutes:
            continue
        expiries.add(f["expiry"])
        settle = settlements.get(f["expiry"])
        if settle is None:
            continue
        if f.get("qw_all_wide"):
            skipped_wide += 1
            continue
        dte_b = str(f["dte"]) if f["dte"] < 3 else "3+"
        for offset in range(-5, 6):
            leg = f["legs"].get(offset)
            if not leg:
                continue
            strike, cb, ca, pb, pa = leg
            for side, bid, ask, payoff in (
                    ("Call", cb, ca, max(settle - strike, 0)),
                    ("Put", pb, pa, max(strike - settle, 0))):
                if bid is None or ask is None:
                    continue
                for basis, buy_px, sell_px in (("bidask", ask, bid), ("mid", (bid + ask) / 2, (bid + ask) / 2)):
                    if buy_px > 0:
                        groups[(basis, f["contract"], dte_b, offset, f"買{side}")].append(
                            (payoff - buy_px, (payoff - buy_px) / buy_px))
                    if sell_px > 0:
                        groups[(basis, f["contract"], dte_b, offset, f"賣{side}")].append(
                            (sell_px - payoff, (sell_px - payoff) / sell_px))
    return groups, expiries, skipped_wide


def _summarize(vals):
    pnls = sorted(v[0] for v in vals)
    n = len(pnls)
    worst5 = pnls[:max(1, n // 20)]
    return (f"n={n} 勝率 {sum(p > 0 for p in pnls) / n:.1%} 期望值 {statistics.mean(pnls):+.1f}點 "
            f"期望/權利金 {statistics.mean(v[1] for v in vals):+.1%} "
            f"最大虧損 {pnls[0]:+.0f}點 最差5%均 {statistics.mean(worst5):+.0f}點")


def main(argv=None):
    ap = argparse.ArgumentParser(description="週六離線批次：quote_width / left_curve / 尾部恐懼 proxy / 11檔勝率")
    ap.add_argument("paths", nargs="+", help="research-YYYY-MM-DD.zip（可多個）或含兩份 CSV 的資料夾")
    ap.add_argument("--settlement", action="append", default=[], metavar="YYYY-MM-DD=價",
                    help="到期日結算指數，可重複；沒給的到期日不算勝率")
    ap.add_argument("--expiry-shift", action="append", default=[], metavar="推導日=實際日",
                    help="假日順延人工對照，可重複")
    ap.add_argument("--every-minutes", type=int, default=30, help="勝率進場取樣間隔（預設 30，待均定案）")
    ap.add_argument("--all-sessions", action="store_true", help="勝率進場含夜盤（預設只日盤 09:00-13:30）")
    ap.add_argument("--winrate-csv", help="勝率完整分組（basis×契約×距到期×offset×方向）寫到此 CSV")
    args = ap.parse_args(argv)

    settlements = {}
    for s in args.settlement:
        d, _, v = s.partition("=")
        settlements[datetime.strptime(d, "%Y-%m-%d").date()] = float(v)
    shift = {}
    for s in args.expiry_shift:
        a, _, b = s.partition("=")
        shift[datetime.strptime(a, "%Y-%m-%d").date()] = datetime.strptime(b, "%Y-%m-%d").date()

    research, quotes = load(args.paths)
    if not research or not quotes:
        sys.exit(f"資料不足：research {len(research)} 列、option_quote {len(quotes)} 列")
    features, fut_series, stats = minute_features(research, quotes, shift)
    days = sorted({f["minute"].date() for f in features})
    wide_tail = mark_wide(features, "qw_tail")
    wide_all = mark_wide(features, "qw_all")
    print(f"資料：research {len(research)} 列、option_quote {len(quotes)} 列，"
          f"{days[0]} ~ {days[-1]} 共 {len(days)} 個日曆日（夜盤跨日會多算），"
          f"分鐘×契約 {len(features)} 筆，交叉報價腿 {stats['crossed_legs']} 個剔除")
    print(f"quote_width 門檻：尾部腿寬組 {wide_tail} 筆、全部腿寬組 {wide_all} 筆不進主結果")
    if len(days) < 20:
        print("注意：未滿 20 個交易日，以下只驗管線與分布量級，不談門檻、不下結論。")

    gated = [f for f in features if not f["qw_tail_wide"]]
    rows = [(f, outcomes(fut_series, f["minute"])) for f in gated]
    rows = [(f, o) for f, o in rows if o]

    print("\n== IV 左尾曲率 encompassing（後續60分區間）==")
    base = [(f, o) for f, o in rows
            if f["atm_iv"] is not None and f["skew_norm"] is not None]
    for extra in ("left_curve", "tail_asym"):
        data = [(f, o) for f, o in base if f[extra] is not None]
        r_base = ols([[f["atm_iv"], f["skew_norm"]] for f, _ in data], [o["range"] for _, o in data])
        r_full = ols([[f["atm_iv"], f["skew_norm"], f[extra]] for f, _ in data], [o["range"] for _, o in data])
        if not r_base or not r_full:
            print(f"{extra}：可用樣本 {len(data)}，無法估計（太少或共線），跳過")
        else:
            print(f"{extra}（n={len(data)}）：R2 atm_iv+skew_norm {r_base[1]:.3f} → 加 {extra} {r_full[1]:.3f}，"
                  f"{extra} 係數 {r_full[0][3]:+.0f} 點/IV單位")
    _quintile_table(rows, "left_curve", "left_curve 分組")
    _quintile_table(rows, "iv_skew", "尾部恐懼 proxy iv_skew 分組（不是 Investor Fears）")

    print("\n== 雙契約 skew_term（遠 leg iv_skew - 近 leg）==")
    by_min = defaultdict(list)
    for f in gated:
        if f["iv_skew"] is not None:
            by_min[f["minute"]].append(f)
    term_rows = []
    for m, fs in by_min.items():
        if len(fs) == 2 and fs[0]["expiry"] != fs[1]["expiry"]:
            near, far = sorted(fs, key=lambda f: f["expiry"])
            o = outcomes(fut_series, m)
            if o:
                term_rows.append(({"skew_term": far["iv_skew"] - near["iv_skew"]}, o))
    _quintile_table(term_rows, "skew_term", "skew_term 分組")

    print(f"\n== 11 檔持有到結算勝率（每 {args.every_minutes} 分鐘一筆進場"
          f"{'，含夜盤' if args.all_sessions else '，只日盤'}；重疊樣本）==")
    groups, expiries, skipped = winrate(features, settlements, args.every_minutes, args.all_sessions)
    missing = sorted(e for e in expiries if e not in settlements)
    if missing:
        print("未給結算價、不算勝率的到期日：" + "、".join(str(e) for e in missing)
              + "（用 --settlement 到期日=結算指數 補）")
    print(f"報價寬（全部腿）剔除進場分鐘 {skipped} 個")
    if not groups:
        print("沒有可算的進場樣本（多半是還沒給結算價）。")
    else:
        for basis in ("bidask", "mid"):
            print(f"-- 進場價 {basis}（{'買Ask/賣Bid' if basis == 'bidask' else '中間價'}）--")
            for direction in ("買Call", "賣Call", "買Put", "賣Put"):
                vals = [v for k, vs in groups.items() if k[0] == basis and k[4] == direction for v in vs]
                if vals:
                    print(f"  {direction} 全部offset：{_summarize(vals)}")
            for contract in ("週三", "週五"):
                for dte_b in ("0", "1", "2", "3+"):
                    vals = [v for k, vs in groups.items()
                            if k[0] == basis and k[1] == contract and k[2] == dte_b for v in vs]
                    if vals:
                        print(f"  {contract} 距到期{dte_b}天：{_summarize(vals)}")
        settle_days = len([e for e in expiries if e in settlements])
        if settle_days < 8:
            print(f"注意：只有 {settle_days} 個結算日，未滿 8-10 個，不談 offset 排名；"
                  "賣方高勝率是保險費基準，看期望值與最大虧損。")
    if args.winrate_csv and groups:
        with open(args.winrate_csv, "w", newline="", encoding="utf-8-sig") as fh:
            w = csv.writer(fh)
            w.writerow(["basis", "contract", "dte_bucket", "offset", "direction", "n",
                        "win_rate", "expectancy_pts", "expectancy_over_premium", "max_loss", "worst5_mean"])
            for k in sorted(groups):
                vals = groups[k]
                pnls = sorted(v[0] for v in vals)
                w.writerow([*k, len(vals), round(sum(p > 0 for p in pnls) / len(pnls), 4),
                            round(statistics.mean(pnls), 2),
                            round(statistics.mean(v[1] for v in vals), 4),
                            pnls[0], round(statistics.mean(pnls[:max(1, len(pnls) // 20)]), 2)])
        print(f"完整分組已寫 {args.winrate_csv}")
    print("\n未驗證：假日順延靠人工 --expiry-shift；IV 利率固定 1.5%、期貨價當標的；"
          "未計手續費/保證金；樣本重疊、單週只看量級。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
