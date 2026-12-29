"""从本期定稿和此前的逐日原稿生成周线。早于首份归档的报价见 data/history.json。"""
import datetime as dt
import json
import math
import re
import sys
from pathlib import Path

if __package__:
    from .metrics import price_rows, stock_rows
else:
    from metrics import price_rows, stock_rows

ROOT = Path(__file__).resolve().parents[1]
DAY = dt.timedelta(days=1)
WEEK = 7 * DAY
_ASSETS = (("贵州茅台", "元"), ("中证白酒指数", "点"))
_CLOSE = re.compile(r"(?<!\d)(?:(\d{4})年)?(\d{1,2})月(\d{1,2})日[）)]?[，,]?收盘")


def close_data(day, items):
    """从同一收盘日的三条正文取日期、日涨跌幅和收盘价。跨年须显式写年份。"""
    lines = ["".join(item.split()) for item in items]
    dates = [_CLOSE.findall(line) for line in lines]
    if len(lines) != 3 or any(len(found) != 1 or found != dates[0] for found in dates):
        return None, {}, {}
    year, month, date = dates[0][0]
    try:
        close = dt.date(int(year or day.year), int(month), int(date))
    except ValueError:
        return None, {}, {}
    if close >= day or close.weekday() >= 5:
        return None, {}, {}

    rates = dict(stock_rows(items))
    quotes = {}
    for i, (name, unit) in enumerate(_ASSETS):
        pattern = name + r"」?(?:[（(]\d{6}[)）])?(?:收盘)?(?:报|价为|收于|收报)(\d+(?:\.\d+)?)" + unit
        values = {float(n) for line in lines for n in re.findall(pattern, line)}
        if name in rates and re.search(pattern, lines[i]) and len(values) == 1:
            value = values.pop()
            if value > 0 and math.isfinite(value):
                quotes[name] = value
    return close, rates, quotes


def _archive(root, issue, parse):
    """归档文件名、题头和截稿日期须相同。缺稿不使用 latest 或相邻日代替。"""
    path = root / "daily" / f"{issue}.txt"
    try:
        draft = path.read_text(encoding="utf-8-sig")
        if f"{issue:%Y年%m月%d日}" not in draft.partition("\n")[0]:
            return None
        _, groups, _, stamp = parse(draft)
        if stamp.startswith(f"{issue} "):
            return groups
    except (OSError, ValueError, IndexError):
        return None


def _seed(root, names):
    path = root / "data/history.json"
    if not path.is_file():
        return {}, {}
    data = json.loads(path.read_text(encoding="utf-8"))
    closes = {}
    for date, pair in data["closes"].items():
        if len(pair) == 2 and all(isinstance(v, (int, float)) and math.isfinite(v) and v > 0 for v in pair):
            closes[dt.date.fromisoformat(date)] = tuple(pair)
    wines = {}
    for i, date in enumerate(data["dates"]):
        row = {n: values[i] for n, values in data["prices"].items() if i < len(values)}
        if row.keys() == names and all(type(v) is int and v > 0 for v in row.values()):
            wines[dt.date.fromisoformat(date)] = row
    return closes, wines


def _snapshot(day, groups):
    close, _, quotes = close_data(day, [body for body, _ in groups[0]])
    pair = tuple(quotes[name] for name, _ in _ASSETS) if len(quotes) == 2 else ()
    return close, pair, price_rows([body for body, _ in groups[1]])


def _wine_week(day, recent, entries):
    """仅比对已确认的相邻两天。报价与明示日变动矛盾时，不生成整组对比图。"""
    for issue, rows in sorted(entries.items()):
        previous = recent.get(issue - DAY)
        if previous:
            mismatch = [name for _, name, price, delta in rows if price - previous[name] != delta]
            if mismatch:
                print(f"[history] {issue} 的{'、'.join(mismatch)}报价与前一日价格和标注涨跌不符，"
                      "已停用酒价周趋势，请核对来源。", file=sys.stderr)
                return {}
        recent[issue] = {name: price for _, name, price, _ in rows}
    return {d: recent[d] for d in sorted(recent) if day - WEEK <= d <= day}


def load_week(day, groups, parse, *, root=ROOT):
    """股价取最近五个交易区间及基准，酒价取含上周同日在内的八个自然日。"""
    close, pair, today = _snapshot(day, groups)
    if not pair and not today:
        return [], {}
    closes, wines = _seed(root, {name for _, name, _, _ in today})
    entries = {day: today}
    conflict = False
    # 周末和假期会重复报道同一次收盘。仅在最近一期的收盘日之前寻找历史点。
    issues = {day - i * DAY for i in range(1, 8)}
    if pair:
        issues.update(close - i * DAY for i in range(7))
    for issue in sorted(issues):
        archive = _archive(root, issue, parse)
        if not archive:
            continue
        previous, values, prices = _snapshot(issue, archive)
        if pair and values:
            if previous > close or (previous == close and values != pair):
                conflict = True  # 历史稿已有更晚的收盘日，或同日与本期相冲突
            elif previous in closes and closes[previous] != values:
                closes[previous] = None  # 同日有冲突，断开此处的曲线
            else:
                closes[previous] = values
        if prices and issue >= day - WEEK:
            entries[issue] = prices

    equities = []
    if conflict:
        print(f"[history] {close} 收盘日或报价与归档冲突，已停用股价周趋势，请核对来源。", file=sys.stderr)
    elif pair:
        equities.append((close, *pair))
        # 不推断休市日。若缺失工作日行情，只保留缺口之后连续的收盘点。
        cursor = close - DAY
        while cursor >= close - WEEK:
            if cursor.weekday() < 5:
                if not closes.get(cursor):
                    break
                equities.append((cursor, *closes[cursor]))
            cursor -= DAY
        equities.reverse()

    return equities, _wine_week(day, wines, entries) if today else {}
