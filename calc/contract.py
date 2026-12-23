"""選擇權契約自動推導（週三、週五兩契約同時收集）。

每個 leg 各自用「最近一個未結算的同星期到期日」：結算日當天 13:45 前用當天
契約，13:45 起該 leg 滾到下一個同星期契約（週三 leg→下週三、週五 leg→下週五），
另一 leg 不受影響。代碼依到期日是當月第幾個週三/週五：
週三 1/2/O(第3週月契約)/4/5，週五 U/V/X/Y/Z。

shortcut: 假日順延未處理——到期日遇假日時實際結算順延到次一交易日，
這裡仍照星期推導，會錯一天（例 2027-01-01 週五是假日）；要修需接期交所交易日曆。
時間一律由參數傳入，不呼叫 datetime.now()。
"""
from datetime import datetime, time, timedelta

ROLL_TIME = time(13, 45)  # 結算日這時間起該 leg 滾下一個契約（日盤收盤）
WED_CODES = {1: "1", 2: "2", 3: "O", 4: "4", 5: "5"}
FRI_CODES = {1: "U", 2: "V", 3: "X", 4: "Y", 5: "Z"}
LEGS = ("wed", "fri")
LEG_WEEKDAY = {"wed": 2, "fri": 4}
LEG_CONTRACT = {"wed": "週三", "fri": "週五"}


def _nth_weekday(d):
    return (d.day - 1) // 7 + 1


def contract_for_expiry(d):
    """到期日 d（週三或週五）→ {contract, month, code, expiry}。"""
    if d.weekday() == 2:
        contract, code = "週三", WED_CODES[_nth_weekday(d)]
    elif d.weekday() == 4:
        contract, code = "週五", FRI_CODES[_nth_weekday(d)]
    else:
        raise ValueError(f"{d} 不是週三/週五到期日")
    return {"contract": contract, "month": f"{d.month:02d}", "code": code, "expiry": d.isoformat()}


def leg_contract(leg, now):
    """某 leg（wed/fri）當下該收的契約：最近一個未結算的同星期到期日。"""
    weekday = LEG_WEEKDAY[leg]
    d = now.date() + timedelta(days=(weekday - now.weekday()) % 7)
    if datetime.combine(d, ROLL_TIME) <= now:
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
    """到期時刻（結算日 13:30）。contract=None 用最近到期的契約；
    給契約文字（週三/週五）則算該 leg 的到期日。"""
    if contract is None:
        d = datetime.fromisoformat(current_contract(now)["expiry"]).date()
    else:
        leg = "fri" if contract == "週五" else "wed"
        d = datetime.fromisoformat(leg_contract(leg, now)["expiry"]).date()
        # 結算日 13:30–13:45 之間 leg 還沒滾，但到期時刻已過：往前推回今天
        if now.weekday() == LEG_WEEKDAY[leg] and now.time() >= time(13, 30):
            d = now.date()
    return datetime.combine(d, time(13, 30))


def is_expiry_day(contract, d):
    """d 是否為該契約的到期日（星期 proxy，假日順延會錯位，見模組 shortcut）。"""
    return (contract == "週三" and d.weekday() == 2) or (contract == "週五" and d.weekday() == 4)
