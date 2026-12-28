"""从今日酒讯的板块正文提取图表数值。只接受明确标注的价格、变动和日涨跌幅。"""

import re
import unicodedata


_TIERS = {
    "高端": ("精品茅台", "飞天茅台", "国窖1573", "五粮液1618", "五粮液普五八代"),
    "次高端": ("茅台1935", "青花郎", "习酒君品", "洋河梦之蓝M6+"),
    "中端": ("古井贡古20", "水晶剑南春", "青花汾20"),
}


def _compact(text):
    return "".join(unicodedata.normalize("NFKC", text).split()).replace("−", "-")


def _delta(sign, value):
    return -value if sign in ("跌", "-") else value


_PRICE = (
    r"[」”]?"
    r"(?:终端价)?(?:较昨日)?"
    r"(?:[上下]?([涨跌])([0-9]+)元至([0-9]+)元|持平于([0-9]+)元|"
    r"([0-9]+)元\((持平|[+-][0-9]+)元?\))"
)
_TOTAL = re.compile(
    r"(?:合计|总价|总额)(?:为|达|报|:)?([0-9,]+)元"
    r"(?:[,;(]?(?:较昨日|比昨日|较前日|较昨天|较上一日|与昨日相比,?)?(?:[上下]?([涨跌+-])([0-9]+)元|(持平)))?"
)


def price_rows(items: list[str]) -> list[tuple[str, str, int, int]]:
    """按固定档位排序。第三条是官方价对照，不用于补齐缺失报价。"""
    text = "。".join(map(_compact, items[:2]))
    rows = []
    for tier, names in _TIERS.items():
        for name in names:
            quotes = list(re.finditer(re.escape(name) + _PRICE, text))
            if len(quotes) != 1:
                return []
            sign, amount, end, flat, price, change = quotes[0].groups()
            if amount:
                delta = _delta(sign, int(amount))
            else:
                delta = 0 if flat or change == "持平" else int(change)
            value = int(end or flat or price)
            if value <= 0 or value - delta <= 0:
                return []
            rows.append((tier, name, value, delta))

    for total, sign, amount, flat in _TOTAL.findall(text):
        if total.replace(",", "") != str(sum(row[2] for row in rows)):
            return []
        if sign or flat:
            stated = 0 if flat else _delta(sign, int(amount))
            if stated != sum(row[3] for row in rows):
                return []
    count = r"([一二三四五六七八九十零0-9]+)"
    counts = re.search(rf"{count}涨{count}跌(?:{count}平)?", text)
    if counts:
        numerals = "零 一 二 三 四 五 六 七 八 九 十 十一 十二".split()
        up = sum(row[3] > 0 for row in rows)
        down = sum(row[3] < 0 for row in rows)
        for label, actual in zip(counts.groups(), (up, down, len(rows) - up - down)):
            if label and label not in (str(actual), numerals[actual]):
                return []
    return rows


# 主体与百分比之间仅允许收盘报价和绝对变动，避免误取成交额、对比差值等。
_NUMBER = r"[0-9]+(?:\.[0-9]+)?"
_STOCK = re.compile(
    r"(?:^|[,;。:、])(?:其中)?[「“]?"
    r"(贵州茅台|中证白酒指数|泸州老窖|山西汾酒|五粮液|洋河股份|古井贡酒|今世缘|舍得酒业|水井坊)"
    r"[」”]?(?:\([0-9]{6}\))?(?:收盘)?"
    rf"(?:(?:价为|报|收于|收报){_NUMBER}[元点],?)?"
    rf"(?:(?:较(?:[0-9]+月[0-9]+日|上一交易日|前一交易日|昨日))?[上下]?[涨跌]{_NUMBER}[元点],)?"
    rf"(?:日?[上下收]?([涨跌])幅?(?:为)?|(?:日?涨跌幅)?([+-]))({_NUMBER})%"
)


def stock_rows(items: list[str]) -> list[tuple[str, float]]:
    """返回百分号前的有符号数值。同一主体有冲突时省略。"""
    rates = {}
    for item in items:
        for name, direction, sign, number in _STOCK.findall(_compact(item)):
            rates.setdefault(name, set()).add(_delta(direction or sign, float(number)))
    return [(name, next(iter(values))) for name, values in rates.items() if len(values) == 1]
