"""選擇權契約自動推導（週三、週五兩契約同時收集）與交易日曆。

每個 leg 各自用「最近一個未結算的同星期到期日」：結算日當天 13:45 前用當天
契約，13:45 起該 leg 滾到下一個同星期契約（週三 leg→下週三、週五 leg→下週五），
另一 leg 不受影響。代碼依名目到期日是當月第幾個週三/週五：
週三 1/2/O(第3週月契約)/4/5，週五 U/V/X/Y/Z。
名目到期日遇休市（假日/週末）實際結算順延到次一交易日，代碼不變
（例 2026-12-25 週五休市，TXYN12 順延 12-28 結算，12-28 13:45 前不換約）。

shortcut: 休市日是寫死的平日表（2026、2027），來源證交所市場開休市日期
（期交所交易日同證交所；2027-02-02/03 僅交割不交易一併列入），
每年年底要依新公告補下一年度；颱風等臨時休市不在表內，需人工用手動契約覆寫。
時間一律由參數傳入，不呼叫 datetime.now()。
"""
from datetime import date, datetime, time, timedelta

ROLL_TIME = time(13, 45)  # 結算日這時間起該 leg 滾下一個契約（日盤收盤）
WED_CODES = {1: "1", 2: "2", 3: "O", 4: "4", 5: "5"}
FRI_CODES = {1: "U", 2: "V", 3: "X", 4: "Y", 5: "Z"}
LEGS = ("wed", "fri")
LEG_WEEKDAY = {"wed": 2, "fri": 4}
LEG_CONTRACT = {"wed": "週三", "fri": "週五"}

# 平日休市日（週末不列，is_trading_day 另判）。每年更新，見模組 shortcut。
HOLIDAYS = frozenset(date.fromisoformat(d) for d in """
2026-01-01 2026-02-12 2026-02-13 2026-02-16 2026-02-17 2026-02-18 2026-02-19
2026-02-20 2026-02-27 2026-04-03 2026-04-06 2026-05-01 2026-06-19 2026-09-25
2026-09-28 2026-10-09 2026-10-26 2026-12-25
2027-01-01 2027-02-02 2027-02-03 2027-02-04 2027-02-05 2027-02-08 2027-02-09
2027-02-10 2027-03-01 2027-04-05 2027-04-06 2027-04-30 2027-06-09 2027-09-15
2027-09-28 2027-10-11 2027-10-25 2027-12-24 2027-12-31
""".split())


def is_trading_day(d):
    return d.weekday() < 5 and d not in HOLIDAYS


def next_trading_day(d):
    """d 本身是交易日就回 d，否則順延到次一交易日（結算日順延規則）。"""
    while not is_trading_day(d):
        d += timedelta(days=1)
    return d


def in_session(now):
    """now 是否在交易時段（日盤 08:45–13:45 或夜盤 15:00–隔日 05:00）。
    夜盤屬前一交易日：假日前一晚照開到假日清晨 05:00，假日當晚不開。"""
    t = now.time()
    if time(8, 45) <= t <= time(13, 45):
        return is_trading_day(now.date())
    if t >= time(15):
        return is_trading_day(now.date())
    if t <= time(5):
        return is_trading_day(now.date() - timedelta(days=1))
    return False


def _nth_weekday(d):
    return (d.day - 1) // 7 + 1


def contract_for_expiry(d):
    """名目到期日 d（週三或週五）→ {contract, month, code, expiry}。
    expiry 是順延後的實際結算日；month/code 依名目日期（代碼不因順延改變）。"""
    if d.weekday() == 2:
        contract, code = "週三", WED_CODES[_nth_weekday(d)]
    elif d.weekday() == 4:
        contract, code = "週五", FRI_CODES[_nth_weekday(d)]
    else:
        raise ValueError(f"{d} 不是週三/週五到期日")
    return {"contract": contract, "month": f"{d.month:02d}", "code": code,
            "expiry": next_trading_day(d).isoformat()}


def leg_contract(leg, now):
    """某 leg（wed/fri）當下該收的契約：最近一個未結算的同星期契約。
    從上一個名目到期日往後找，第一個實際結算時刻（順延結算日 13:45）還沒到的。"""
    weekday = LEG_WEEKDAY[leg]
    d = now.date() + timedelta(days=(weekday - now.weekday()) % 7 - 7)
    while datetime.combine(next_trading_day(d), ROLL_TIME) <= now:
        d += timedelta(days=7)
    return contract_for_expiry(d)


def current_contract(now):
    """最近到期的那個契約（兩 leg 中 expiry 較早者），當主要契約用。"""
    return min((leg_contract(leg, now) for leg in LEGS), key=lambda c: c["expiry"])


def resolve_contracts(options, now):
    """options 設定 + 時間 → {wed: info, fri: info}。auto 開（預設）兩 leg
    各自自動推導；關掉照舊用手動 month/code（兩 leg 都照手動值）。"""
    auto = bool(options.get("auto", True))
    out = {}
    for leg in LEGS:
        info = leg_contract(leg, now)
        if not auto:
            manual = options[leg]
            info = {**info, "month": manual["month"], "code": manual["code"]}
        out[leg] = {**info, "auto": auto}
    return out


def resolve_contract(options, now):
    """主要契約（最近到期）一筆，給只需要一個契約的呼叫端。"""
    infos = resolve_contracts(options, now)
    return min(infos.values(), key=lambda c: c["expiry"])


def expiry_datetime(now, contract=None):
    """到期時刻（實際結算日 13:30，含假日順延）。contract=None 用最近到期的契約；
    給契約文字（週三/週五）則算該 leg 的到期日。"""
    if contract is None:
        info = current_contract(now)
    else:
        info = leg_contract("fri" if contract == "週五" else "wed", now)
    return datetime.combine(date.fromisoformat(info["expiry"]), time(13, 30))


def is_expiry_day(contract, d):
    """d 是否為該契約的實際結算日（含假日順延：名目週三/週五順延到 d）。"""
    weekday = 4 if contract == "週五" else 2
    return any((d - timedelta(days=i)).weekday() == weekday
               and next_trading_day(d - timedelta(days=i)) == d
               for i in range(11))  # 春節長假順延最多約 10 天


def settlement_tail(now, expiry):
    """結算日尾盤 13:00–13:45（expiry 為實際結算日 iso 字串，含假日順延）。
    2026-12-29 均定案：此時段 Call 內外盤可能含 ETF 轉倉雜訊，訊號降權、Put 優先。"""
    return expiry == now.date().isoformat() and time(13) <= now.time() < ROLL_TIME
