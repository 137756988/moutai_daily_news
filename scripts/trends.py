"""离线渲染周走势图和逐款价差。折线仅连接相邻有效点，所有比较均保留自己的基期。"""
import datetime as dt
import math
from html import escape as esc


def change(value):
    if value is None:
        return '<span class="missing">—</span>'
    css = "rise" if value > 0 else "fall" if value < 0 else "flat"
    return f'<b class="{css}">{value:+} 元</b>' if value else '<b class="flat">持平</b>'


def segments(values, coords):
    """按缺失位置切开，避免折线或底色越过缺数的日期。"""
    result = [[]]
    for i, value in enumerate(values):
        if value is None:
            if result[-1]:
                result.append([])
        else:
            result[-1].append(coords(i, value))
    return [run for run in result if run]


def path(points):
    return "M" + " L".join(f"{x:.2f},{y:.2f}" for x, y in points)


def spark(values):
    series = [n for n in values if n is not None]
    if len(series) < 2:
        return ""
    lo, hi = min(series), max(series)
    runs = segments(values, lambda i, v: (3 + i * 86 / (len(values)-1),
                                         15 if hi == lo else 26 - 22 * (v-lo) / (hi-lo)))
    lines = "".join(f'<path d="{path(run)}"/>' for run in runs if len(run) > 1)
    dots = "".join(f'<circle cx="{x:.2f}" cy="{y:.2f}" r="2.5"/>' for run in runs for x, y in run[-1:])
    return f'<svg class="spark" viewBox="0 0 92 30" aria-hidden="true">{lines}{dots}</svg>'


def distribution(changes):
    """同一比较基期的涨跌分布。缺任一项时不显示分布。"""
    if not changes or None in changes:
        return ""
    up = sum(x > 0 for x in changes)
    down = sum(x < 0 for x in changes)
    flat = len(changes) - up - down
    segments_html = "".join(f'<i class="{cls}" style="flex:{n}"></i>'
                            for cls, n in [("rise", up), ("fall", down), ("flat", flat)] if n)
    return f'<span class="strip" aria-hidden="true">{segments_html}</span>'


def axis(series, percent):
    numbers = [v for line in series for v in line if v is not None]
    lo, hi = min(numbers), max(numbers)
    if hi == lo:
        step = 0.5 if percent else 1
        return [lo + k*step for k in (-2, -1, 0, 1, 2)]
    raw = (hi-lo)/4
    power = 10 ** math.floor(math.log10(raw))
    step = next(x*power for x in (1, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10)
                if x*power >= raw and (percent or (x*power) % 1 == 0))
    start, end = math.floor(lo/step), math.ceil(hi/step)
    return [i*step for i in range(start, end+1)]


def plot(key, dates, series, captions, percent=False):
    """SVG 按可用宽度缩放。日期、刻度和标记由 HTML 定位，窄屏也保持正体。"""
    ticks = axis(series, percent)
    low, high = ticks[0], ticks[-1]
    width, height = 480, 150

    def x(i):
        return i * width / (len(dates)-1)

    def y(v):
        return (high-v) * height / (high-low)

    labels, lines, marks = [], [], []
    # 0.15、0.25 等步长必须保留两位，不将相邻轴标四舍五入成同一刻度。
    precision = len(f"{ticks[1] - ticks[0]:.8f}".rstrip("0").split(".")[1])
    for value in ticks:
        label = f"{value:.{precision}f}%" if percent else f"{value:,.0f}"
        zero = " zero" if percent and not value else ""
        labels.append(f'<span class="gridline{zero}" style="top:{y(value)/height:.3%}"><span>{label}</span></span>')
    for j, values in enumerate(series):
        for run in segments(values, lambda i, v: (x(i), y(v))):
            if len(run) < 2:
                continue
            trace = path(run)
            if j == 0:
                lines.append(f'<path fill="url(#wash-{key})" d="{trace} V{height} H{run[0][0]:.2f} Z"/>')
            lines.append(f'<path class="line l{j}" d="{trace}"/>')
        for i, value in enumerate(values):
            if value is not None:
                marks.append(f'<i class="dot l{j}" style="left:{x(i)/width:.3%};top:{y(value)/height:.3%}"></i>')
    for i, (date, caption) in enumerate(zip(dates, captions)):
        labels.append(f'<span class="tick" style="left:{x(i)/width:.3%}" data-readout="{esc(caption)}" '
                      f'title="{esc(caption)}">{date:%m/%d}</span>')
    # 同一日期的全部序列共用一个选点位置。即使禁用脚本，轴和图例仍可读。
    return (
        f'<div class="plot" data-label="{"收盘" if percent else "终端价"}">'
        f'{"".join(labels)}<svg viewBox="0 0 {width} {height}" preserveAspectRatio="none" aria-hidden="true">'
        f'<defs><linearGradient id="wash-{key}" x2="0" y2="1">'
        '<stop stop-color="currentColor" stop-opacity=".17"/>'
        '<stop offset="1" stop-color="currentColor" stop-opacity=".01"/></linearGradient></defs>'
        f'{"".join(lines)}</svg>{"".join(marks)}<span class="hair"></span></div>'
        f'<div class="readout">{esc(captions[-1])}</div>')


def heading(key, title):
    return f'<h2><svg class="icon" aria-hidden="true"><use href="#i-{key}"/></svg>{title}</h2>'


def equity_chart(equities):
    dates, moutai, index = zip(*equities)
    period = len(dates)-1
    series = [[100*(v/values[0]-1) for v in values] for values in (moutai, index)]
    legend = []
    for i, label in enumerate(("贵州茅台", "中证白酒指数")):
        pct = series[i][-1]
        css = "rise" if pct > 0 else "fall" if pct < 0 else "flat"
        legend.append(f'<span><i class="swatch l{i}"></i>{label}<b class="{css}">{pct:+.2f}%</b></span>')
    captions = [f"{date:%m/%d}　茅台 {p:,.2f} 元　指数 {q:,.2f} 点" for date, p, q in equities]
    return (
        '<section class="panel trace equity-line"><div class="panel-title">'
        + heading("stocks", "股价与指数")
        + f'<span class="period">近 {period} 个交易日 · 以 {dates[0]:%m/%d} 收盘为基准</span></div>'
        + f'<div class="legend">{"".join(legend)}</div>'
        + plot("stock", dates, series, captions, True) + '</section>')


def price_chart(dates, rows):
    options, plots = [], []
    for i, (name, prices, daily) in enumerate(rows):
        week = prices[-1]-prices[0] if prices[0] is not None else None
        options.append(f'<option value="{i}">{esc(name)}</option>')
        captions = []
        for k, (date, price) in enumerate(zip(dates, prices)):
            note = "缺少报价" if price is None else f"{price:,} 元 / 瓶"
            if price is not None and k and prices[k-1] is not None:
                delta = price - prices[k-1]
                note += f"　当日 {delta:+} 元" if delta else "　当日持平"
            captions.append(f"{date:%m/%d}　{name} {note}")
        plots.append(
            f'<div class="product-view" id="product-{i}"' + (' hidden' if i else '') + '>'
            f'<div class="legend"><span class="price-key">{esc(name)}</span>'
            f'<span>较昨日{change(daily)}</span><span>较上周同日{change(week)}</span></div>'
            + plot(f"p{i}", dates, [prices], captions) + '</div>')
    return (
        '<section class="panel trace price-line" id="by-product"><div class="panel-title">'
        + heading("prices", "一周酒价")
        + '<div class="picker js"><select aria-label="查看单品一周价格走势" id="bottle">'
        + "".join(options) + '</select><svg class="icon" aria-hidden="true"><use href="#i-arrow"/></svg></div></div>'
        + "".join(plots) + '</section>')


def split_bar(label, changes):
    strip = distribution(changes)
    if not strip:
        return f'<div class="bread"><span>{label}</span>数据不足</div>'
    tags = "".join(f'<b class="{cls}">{sum(test(x) for x in changes)}<small>{tag}</small></b>'
                   for cls, tag, test in (("rise", "涨", lambda x: x > 0),
                                          ("fall", "跌", lambda x: x < 0), ("flat", "平", lambda x: x == 0)))
    return f'<div class="bread"><span>{label}</span>{strip}<div>{tags}</div></div>'


def cell(date, value, movement):
    if value is None:
        return '<td class="missing">—</td>'
    label = "缺前日价" if movement is None else f"{movement:+} 元" if movement else "持平"
    color = "missing" if movement is None else "rise" if movement > 0 else "fall" if movement < 0 else "flat"
    level = min(3, (abs(movement or 0)+2)//3)
    title = f"{date:%m/%d}　{value:,} 元　{label}"
    diff = "—" if movement is None else f"{movement:+}" if movement else "0"
    return (f'<td class="heat {color} tone{level}" title="{title}"><span class="diff">{diff}</span>'
            f'<span class="actual">{value}</span></td>')


def matrix(dates, rows):
    weekly = [values[-1]-values[0] if values[0] is not None else None for _, values, _ in rows]
    daily = [d for _, _, d in rows]
    breadth = split_bar("较昨日", daily) + split_bar("较上周同日", weekly)
    takeaway = ""
    if None not in weekly:
        higher = sum(d > 0 for d in daily)
        below = sum(d > 0 and w < 0 for d, w in zip(daily, weekly))
        if below:
            takeaway = (f'<p class="takeaway">今日上涨的 {higher} 款酒中，'
                        f'<strong>{below} 款</strong>仍低于上周同日。</p>')
        elif higher:
            takeaway = f'<p class="takeaway">今日上涨的 {higher} 款酒均已达到或超过上周同日价格。</p>'
    header = "".join(f'<th scope="col">{d:%m/%d}</th>' for d in dates[1:])
    body = []
    for i, (name, values, delta) in enumerate(rows):
        day_moves = [b-a if a is not None and b is not None else None for a, b in zip(values, values[1:])]
        day_moves[-1] = delta  # 定稿明确的日变动不依赖昨日是否已在本地存档
        days = "".join(cell(d, p, move) for d, p, move in zip(dates[1:], values[1:], day_moves))
        body.append(
            f'<tr><th scope="row"><a href="#by-product" data-index="{i}">{esc(name)}'
            '<svg class="icon" aria-hidden="true"><use href="#i-arrow"/></svg></a></th>'
            f'<td class="now">{values[-1]:,}</td>{days}'
            f'<td class="mini">{spark(values)}</td><td class="week-net">{change(weekly[i])}</td></tr>')
    return (
        '<section class="panel matrix" id="matrix"><div class="panel-title">'
        + heading("chart", "12 款单品周对比") + takeaway
        + '<div class="modes js" role="group" aria-label="切换单品表格数值">'
        '<button aria-pressed="true">日涨跌</button><button aria-pressed="false">终端价</button></div></div>'
        f'<div class="breadth-pair">{breadth}</div><div class="tablebox">'
        '<table aria-label="十二款单品七天价格与日变动，单位元每瓶"><thead><tr>'
        f'<th scope="col">单品</th><th scope="col">今日价</th>{header}'
        f'<th scope="col" class="mini">走势</th><th scope="col">周涨跌</th></tr></thead>'
        f'<tbody>{"".join(body)}</tbody></table></div>'
        f'<div class="matrix-foot"><p>单位为元 / 瓶。周涨跌对比 {dates[0]:%m/%d} 与 {dates[-1]:%m/%d} 的终端均价。'
        '底色越深，单日变动越大。<span class="hint">选单品名可查看折线。</span></p>'
        '<details><summary>数据来源与口径</summary>'
        '<p>酒价取自新浪财经「酒价内参」，按自然日记录。股价取贵州茅台收盘价和中证白酒指数收盘点位，'
        '折线标注相对基准日的收盘价变动，未作复权。缺少相邻报价时折线断开，缺少基期时周涨跌留空。'
        '<a href="https://github.com/137756988/moutai_daily_news/blob/main/data/history.json" target="_blank" rel="noopener noreferrer">早期数据及来源</a> · '
        '<a href="https://github.com/137756988/moutai_daily_news/tree/main/daily" target="_blank" rel="noopener noreferrer">逐日存档</a></p>'
        '</details></div></section>')


def weekly(day, prices, equities, wines):
    plots, table = [], ""
    if len(equities) >= 2:
        plots.append(equity_chart(equities))
    if day in wines and len(wines) >= 2 and prices:
        dates = [day - dt.timedelta(days=i) for i in range(7, -1, -1)]
        # 默认显示飞天，其余保留稿件分档顺序。
        rows = [(name, [wines.get(d, {}).get(name) for d in dates], delta)
                for _, name, _, delta in sorted(prices, key=lambda p: p[1] != "飞天茅台")]
        plots.append(price_chart(dates, rows))
        table = matrix(dates, rows)
    if not plots:
        return ""
    return f'<div id="trends"><div class="traces">{"".join(plots)}</div>{table}</div>'
