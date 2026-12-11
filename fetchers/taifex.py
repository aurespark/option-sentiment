"""期交所臺股期貨標的成分股市值占比（對應 modWeightedstock 的抓取與解析）。"""
import html
import re
import urllib.request

URL = "https://www.taifex.com.tw/cht/9/futuresQADetail"
# 排名 證券代號 名稱 市值占比；頁面每列有左右兩檔
ROW_RE = re.compile(r"(\d{1,4})\s+(\d{4})\s*([^0-9%\s]+)\s*([0-9]+(?:\.[0-9]+)?)%?")


def fetch_html(timeout=15):
    req = urllib.request.Request(URL, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        if r.status != 200:
            raise OSError(f"期交所回應 {r.status}")
        return r.read().decode("utf-8", errors="replace")


def parse_top(page, n=10):
    """回傳市值占比前 n 名 [(代號, 名稱, 占比)]，占比為小數（44.0187% → 0.440187）。"""
    found = {}
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", page, re.S | re.I):
        text = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", tr)))
        for _, code, name, pct in ROW_RE.findall(text):
            found.setdefault(code, (code, name, float(pct) / 100))
    return sorted(found.values(), key=lambda x: -x[2])[:n]
