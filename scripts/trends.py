"""离线渲染周、月走势图和逐款价差。折线仅连接相邻有效点，所有比较均保留自己的基期。"""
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


def plot(key, dates, series, captions, percent=False, events=()):
    """SVG 按可用宽度缩放。日期、刻度和标记由 HTML 定位，窄屏也保持正体。"""
    ticks = axis(series, percent)
    low, high = ticks[0], ticks[-1]
    width, height = 480, 150

    def x(i):
        return i * width / (len(dates)-1)

    def y(v):
        return (high-v) * height / (high-low)

    labels, lines, marks = [], [], []
    long = key.startswith("month-")
    # 长区间仅显示均匀抽取的日期标签。所有交易日/自然日都可通过交互选取。
    shown = {round((len(dates)-1) * i/5) for i in range(6)} if long else set(range(len(dates)))
    for event in events:
        event_day = dt.date.fromisoformat(event["date"])
        if event_day in dates:
            at = dates.index(event_day)
            marks.append(f'<span class="event" style="left:{x(at)/width:.3%}" '
                         f'title="{esc(event["description"])}"></span>')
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
            if value is not None and (not long or i in shown or
                                      i and values[i-1] is None or i+1 < len(values) and values[i+1] is None):
                marks.append(f'<i class="dot l{j}" style="left:{x(i)/width:.3%};top:{y(value)/height:.3%}"></i>')
    for i, (date, caption) in enumerate(zip(dates, captions)):
        show = "" if i in shown else " minor"
        labels.append(f'<span class="tick{show}" style="left:{x(i)/width:.3%}" data-readout="{esc(caption)}" '
                      f'title="{esc(caption)}">{date:%m/%d}</span>')
    # 同一日期的全部序列共用一个选点位置。即使禁用脚本，轴和图例仍可读。
    return (
        f'<div class="plot{" long" if long else ""}" data-label="{"收盘" if percent else "终端价"}">'
        f'{"".join(labels)}<svg viewBox="0 0 {width} {height}" preserveAspectRatio="none" aria-hidden="true">'
        f'<defs><linearGradient id="wash-{key}" x2="0" y2="1">'
        '<stop stop-color="currentColor" stop-opacity=".17"/>'
        '<stop offset="1" stop-color="currentColor" stop-opacity=".01"/></linearGradient></defs>'
        f'{"".join(lines)}</svg>{"".join(marks)}<span class="hair"></span></div>'
        f'<div class="readout">{esc(captions[-1])}</div>')


def heading(key, title):
    return f'<h2><svg class="icon" aria-hidden="true"><use href="#i-{key}"/></svg>{title}</h2>'


def equity_chart(equities, month=False, events=()):
    dates, moutai, index = zip(*equities)
    period = len(dates)-1
    series = [[100*(v/values[0]-1) if v is not None else None for v in values] for values in (moutai, index)]
    legend = []
    for i, label in enumerate(("贵州茅台", "中证白酒指数")):
        pct = series[i][-1]
        css = "rise" if pct > 0 else "fall" if pct < 0 else "flat"
        legend.append(f'<span><i class="swatch l{i}"></i>{label}<b class="{css}">{pct:+.2f}%</b></span>')
    captions = [f"{date:%m/%d}　茅台 {p:,.2f} 元　指数 {q:,.2f} 点" if p is not None
                else f"{date:%m/%d}　未取得收盘数据" for date, p, q in equities]
    subtitle = (f"{dates[0]:%m/%d} — {dates[-1]:%m/%d} · 未复权" if month else
                f"近 {period} 个交易日 · 以 {dates[0]:%m/%d} 收盘为基准")
    note = ""
    if month:
        notes = []
        for event in events:
            if event["type"] == "cash_dividend" and event["source"].startswith("https://"):
                notes.append(f'<a href="{esc(event["source"])}" target="_blank" rel="noopener noreferrer">'
                             f'{event["date"][5:].replace("-", "/")} {esc(event["name"])}除息 '
                             f'{event["cash_per_share"]:.2f} 元/股</a>，图中未计现金红利。')
        note = '<div class="plot-note">' + (" ".join(notes) or '按基准日收盘价计算相对变动。') + '</div>'
    return (
        '<section class="panel trace equity-line"><div class="panel-title">'
        + heading("stocks", "股价与指数")
        + f'<span class="period">{subtitle}</span></div>'
        + f'<div class="legend">{"".join(legend)}</div>'
        + plot("month-stock" if month else "stock", dates, series, captions, True, events) + note + '</section>')


def price_chart(dates, rows, month=False):
    prefix = "month-" if month else ""
    label = "较30天前" if month else "较上周同日"
    title = "月度酒价" if month else "一周酒价"
    options, plots = [], []
    for i, (name, prices, daily) in enumerate(rows):
        difference = prices[-1]-prices[0] if prices[0] is not None else None
        options.append(f'<option value="{i}">{esc(name)}</option>')
        captions = []
        for k, (date, price) in enumerate(zip(dates, prices)):
            note = "缺少报价" if price is None else f"{price:,} 元 / 瓶"
            if price is not None and k and prices[k-1] is not None:
                delta = price - prices[k-1]
                note += f"　当日 {delta:+} 元" if delta else "　当日持平"
            captions.append(f"{date:%m/%d}　{name} {note}")
        note = ""
        if month:
            valid = [(v, d) for v, d in zip(prices, dates) if v is not None]
            high, low = max(valid, key=lambda p: p[0]), min(valid)
            note = (f'<div class="plot-note">区间低点 <b>{low[0]:,}</b> 元（{low[1]:%m/%d}）'
                    f'　高点 <b>{high[0]:,}</b> 元（{high[1]:%m/%d}）</div>')
        plots.append(
            f'<div class="product-view" id="{prefix}product-{i}"' + (' hidden' if i else '') + '>'
            f'<div class="legend"><span class="price-key">{esc(name)}</span>'
            f'<span>较昨日{change(daily)}</span><span>{label}{change(difference)}</span></div>'
            + plot(f"{prefix}p{i}", dates, [prices], captions) + note + '</div>')
    return (
        f'<section class="panel trace price-line" id="{prefix}by-product"><div class="panel-title">'
        + heading("prices", title)
        + f'<div class="picker js"><select aria-label="查看单品{title}走势" id="{prefix}bottle">'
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
        '<a href="https://github.com/137756988/moutai_daily_news/blob/main/data/history.json" target="_blank" rel="noopener noreferrer">历史数据及来源</a> · '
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
    return f'<div class="range-view" id="week"><div class="traces">{"".join(plots)}</div>{table}</div>'


def _net(values, before):
    return values[-1] - values[-1-before] if values[-1-before] is not None else None


def _month_table(dates, rows):
    """各单品自行比较，按月变动比例绘制同尺度、以 0 为中心的条形图。"""
    weeks = [_net(v, 7) for _, v, _ in rows]
    months = [_net(v, 30) for _, v, _ in rows]
    rates = [100*d/v[0] if d is not None else None for d, (_, v, _) in zip(months, rows)]
    scale = max([abs(v) for v in rates if v is not None] + [0.01])
    content = []
    for i, (name, values, _) in enumerate(rows):
        known = [p for p in values if p is not None]
        base = f"{values[0]:,}" if values[0] is not None else "—"
        cls, rate = "flat", rates[i]
        label = "—"
        if rate is not None:
            cls = "rise" if rate > 0 else "fall" if rate < 0 else "flat"
            label = f"{rate:+.2f}%" if rate else "持平"
        content.append(
            f'<div class="month-row" role="row"><a role="rowheader" href="#month-by-product" data-index="{i}">'
            f'{esc(name)}<svg class="icon" aria-hidden="true"><use href="#i-arrow"/></svg></a>'
            f'<span role="cell" class="m-base">{base}</span>'
            f'<b role="cell" class="m-now">{values[-1]:,}</b>'
            f'<span role="cell" class="m-range">{min(known):,} – {max(known):,}</span>'
            f'<span role="cell" class="m-spark">{spark(values)}</span>'
            f'<span role="cell" class="m-week">{change(weeks[i])}</span>'
            f'<span role="cell" class="m-net">{change(months[i])}</span>'
            f'<span role="cell" class="m-pct {cls}"><span class="bar" aria-hidden="true">'
            f'<i style="width:{abs(rate or 0)*50/scale:.2f}%"></i></span><b>{label}</b></span></div>')
    heads = ("单品", f"{dates[0]:%m/%d} 价格", "今日价", "区间最低 – 最高", "30 天走势", "周涨跌", "月涨跌", "月变动幅度")
    head = "".join(f'<span role="columnheader">{h}</span>' for h in heads)
    note = ""
    if None not in months:
        top, bottom = months.index(max(months)), months.index(min(months))
        if months[top] > 0 and months[bottom] < 0:
            note = (f'<p class="takeaway">{esc(rows[top][0])}每瓶涨 {months[top]} 元，'
                    f'{esc(rows[bottom][0])}每瓶跌 {-months[bottom]} 元。</p>')
    complete = all(None not in values for _, values, _ in rows)
    caption = "区间最低、最高仅取已有报价，缺失日断线。" if not complete else "各款走势单独缩放，右侧涨跌幅使用同一刻度。"
    return (
        '<section class="panel matrix month-table"><div class="panel-title">'
        + heading("chart", "12 款单品月对比") + note + '</div>'
        + '<div class="breadth-pair">' + split_bar("较上周同日", weeks) + split_bar("较30天前", months) + '</div>'
        + f'<div role="table" aria-label="近30天单品对比，元每瓶"><div class="month-row column-labels" role="row">{head}</div>'
        + "".join(content) + '</div><div class="matrix-foot">'
        + f'<p>单位为元 / 瓶。月涨跌对比 {dates[0]:%m/%d} 与 {dates[-1]:%m/%d}。{caption}'
        '<span class="hint">选单品名可查看每日价格。</span></p>'
        '<details><summary>数据来源与口径</summary><p>酒价取新浪财经「酒价内参」终端零售均价。'
        '股价和指数取截至本期上一交易日的收盘值，相对 30 天前的收盘值计算变化率，基准日休市时回溯至此前最近收盘。'
        '无基准价则不计算涨跌，空白不作持平。'
        '<a href="https://github.com/137756988/moutai_daily_news/blob/main/data/history.json" target="_blank" rel="noopener noreferrer">历史数据与出处</a> · '
        '<a href="https://github.com/137756988/moutai_daily_news/tree/main/daily" target="_blank" rel="noopener noreferrer">逐日存档</a></p></details></div></section>')


def _peer_table(equities, peers):
    if not peers or len(equities) < 2:
        return ""
    dates, moutai, index = zip(*equities)
    entries = []
    for name, values in {"贵州茅台": moutai, "中证白酒指数": index, **peers}.items():
        rate = (values[-1]/values[0]-1)*100
        style = "rise" if rate > 0 else "fall" if rate < 0 else "flat"
        unit = "点" if name == "中证白酒指数" else "元"
        entries.append(f'<li><div><b>{esc(name)}</b><strong class="{style}">{rate:+.2f}%</strong></div>'
                       f'<div><span>{values[0]:,.2f} → {values[-1]:,.2f} {unit}</span>{spark(values)}</div></li>')
    return (f'<details class="peer-table panel"><summary>酒企与指数月度对比'
            f'<span>{dates[0]:%m/%d} — {dates[-1]:%m/%d} · 未复权</span></summary>'
            f'<ul>{"".join(entries)}</ul><p>仅列两个端点均有明确收盘值的标的。区间变化未计现金分红，'
            '各条折线按自身高低点缩放。</p></details>')


def monthly(day, prices, equities, wines, events, peers):
    parts, table = [], ""
    if len(equities) >= 2:
        parts.append(equity_chart(equities, True, events))
    if day in wines and len(wines) >= 2 and prices:
        dates = [day - dt.timedelta(days=i) for i in range(30, -1, -1)]
        rows = [(name, [wines.get(d, {}).get(name) for d in dates], delta)
                for _, name, _, delta in sorted(prices, key=lambda p: p[1] != "飞天茅台")]
        parts.append(price_chart(dates, rows, True))
        table = _month_table(dates, rows)
    if not parts:
        return ""
    return f'<div class="range-view" id="month"><div class="traces">{"".join(parts)}</div>{_peer_table(equities, peers)}{table}</div>'


def trends(day, prices, week, month):
    blocks = []
    for key, label, body in [('week', '近一周', weekly(day, prices, *week)),
                             ('month', '近30天', monthly(day, prices, *month))]:
        if body:
            blocks.append((key, label, body))
    if not blocks:
        return ""
    buttons = "".join(f'<button aria-controls="{key}" aria-pressed="{str(key=="month").lower()}">{label}</button>'
                      for key, label, _ in blocks)
    controls = f'<div class="ranges js" role="group" aria-label="趋势时段">{buttons}</div>' if len(blocks) > 1 else ""
    return ('<div id="trends"><div class="trend-head"><h2>市场走势</h2>' + controls
            + '</div>' + "".join(b[2] for b in blocks) + '</div>')
