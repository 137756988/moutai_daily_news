"""从本期定稿和此前的逐日原稿生成周、月趋势。历史报价及出处见 data/history.json。"""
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
MONTH = 30 * DAY
_ASSETS = (("贵州茅台", "元"), ("中证白酒指数", "点"))
_PRIMARY = {name for name, _ in _ASSETS}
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
    # 重点酒企允许仅有日涨跌幅。必须明确写收盘价，不能根据百分比反推。
    for name in sorted(rates.keys() - _PRIMARY):
        matches = re.findall(re.escape(name) + r"」?(?:[（(]\d{6}[)）])?(?:收盘)?(?:报|价为|收于|收报)(\d+(?:\.\d+)?)元", lines[2])
        if len(matches) == 1 and 0 < float(matches[0]) < math.inf:
            quotes[name] = float(matches[0])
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
        return {}, {}, [], {}
    data = json.loads(path.read_text(encoding="utf-8"))
    closes, peers = {}, {}
    for date, pair in data["closes"].items():
        if len(pair) >= 2 and all(isinstance(v, (int, float)) and math.isfinite(v) and v > 0 for v in pair[:2]):
            closes[dt.date.fromisoformat(date)] = tuple(pair[:2])
        for name, value in zip(data.get("symbols", [])[2:], pair[2:]):
            if isinstance(value, (int, float)) and 0 < value < math.inf:
                peers.setdefault(name, {})[dt.date.fromisoformat(date)] = value
    wines = {}
    for i, date in enumerate(data["dates"]):
        row = {n: values[i] for n, values in data["prices"].items() if i < len(values)}
        if row.keys() == names and all(type(v) is int and v > 0 for v in row.values()):
            wines[dt.date.fromisoformat(date)] = row
    return closes, wines, data.get("events", []), peers


def _snapshot(day, groups):
    close, _, quotes = close_data(day, [body for body, _ in groups[0]])
    pair = tuple(quotes[name] for name, _ in _ASSETS) if all(n in quotes for n, _ in _ASSETS) else ()
    return close, pair, price_rows([body for body, _ in groups[1]]), {
        name: value for name, value in quotes.items() if name not in _PRIMARY
    }


def _add_peers(peers, date, values):
    for name, price in values.items():
        series = peers.setdefault(name, {})
        series[date] = price if series.get(date, price) == price else None


def _wine_series(day, recent, entries, span):
    """仅比对已确认的相邻两天。报价与明示日变动矛盾时，不生成整组对比图。"""
    for issue, rows in sorted(entries.items()):
        same = recent.get(issue)
        if same and any(same[name] != price for _, name, price, _ in rows):
            print(f"[history] {issue} 酒价与已核验历史报价冲突，暂停对应趋势。", file=sys.stderr)
            return {}
        previous = recent.get(issue - DAY)
        if previous:
            mismatch = [name for _, name, price, delta in rows if price - previous[name] != delta]
            if mismatch:
                print(f"[history] {issue} 的{'、'.join(mismatch)}报价与前一日价格和标注涨跌不符，"
                      "已停用酒价趋势，请核对来源。", file=sys.stderr)
                return {}
        recent[issue] = {name: price for _, name, price, _ in rows}
    return {d: recent[d] for d in sorted(recent) if day - span <= d <= day}


def _history(day, groups, parse, span, root):
    """始终以定稿确认的当天酒价和上一收盘日为终点，历史不能填补本期缺项。"""
    close, pair, today, current_peers = _snapshot(day, groups)
    if not pair and not today:
        return [], {}, [], {}
    closes, wines, events, peers = _seed(root, {name for _, name, _, _ in today})
    _add_peers(peers, close, current_peers)
    entries = {day: today}
    conflict = bool(pair and close in closes and closes[close] != pair)
    start = day - span
    # 只有从次日复盘可确认的非交易日才跳过，未知工作日保留断点。
    closed = set()
    first = (min(start, close) - WEEK) if pair else start
    issue = first
    while issue < day:
        archive = _archive(root, issue, parse)
        if archive:
            previous, values, prices, other = _snapshot(issue, archive)
            _add_peers(peers, previous, other)
            if pair and values:
                if previous > close or (previous == close and values != pair):
                    conflict = True
                elif previous in closes and closes[previous] != values:
                    closes[previous] = None
                else:
                    closes[previous] = values
                if previous < issue - DAY:
                    closed.add(issue - DAY)
            if prices and issue >= start:
                entries[issue] = prices
        issue += DAY

    equities = []
    if conflict:
        print(f"[history] {close} 收盘日或报价与归档冲突，已停用股价趋势，请核对来源。", file=sys.stderr)
    elif pair:
        equities.append((close, *pair))
        # 月图以本期日期减 30 天为基准。遇周末或已知休市，回溯到最近收盘。
        base = start if span == MONTH else first
        while span == MONTH and base > first and (base.weekday() >= 5 or base in closed and base not in closes):
            base -= DAY
        cursor = close - DAY
        while cursor >= base and (span == MONTH or len(equities) < 6):
            if cursor.weekday() < 5 and (cursor not in closed or cursor in closes):
                if not closes.get(cursor) and span == WEEK:
                    break
                equities.append((cursor, *(closes.get(cursor) or (None, None))))
            cursor -= DAY
        equities.reverse()
        if span == MONTH and (equities[0][0] != base or equities[0][1] is None):
            equities = []
    notes = [e for e in events if equities and equities[0][0].isoformat() < e["date"] <= close.isoformat()]
    compared = {}
    if span == MONTH and equities:
        for name, quotes in peers.items():
            series = [quotes.get(d) for d, _, _ in equities]
            if series[0] is not None and series[-1] is not None:
                compared[name] = series
    return equities, _wine_series(day, wines, entries, span) if today else {}, notes, compared


def load_week(day, groups, parse, *, root=ROOT):
    """最近五个交易区间和七个自然日，均包含基准点。"""
    return _history(day, groups, parse, WEEK, root)[:2]


def load_month(day, groups, parse, *, root=ROOT):
    """返回近 30 天的收盘、酒价、区间内的分红注释及可比较的同业股价。"""
    return _history(day, groups, parse, MONTH, root)
