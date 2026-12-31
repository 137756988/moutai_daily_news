"""把已核验的五板块成稿排成单文件 HTML。只读本地模板，图表缺数时保留原文。"""
import argparse
import base64
import datetime as dt
import re
from html import escape as esc
from pathlib import Path
from string import Template
from urllib.parse import urlsplit

if __package__:
    from .history import close_data, load_week, load_month
    from .metrics import price_rows
    from .trends import distribution, spark, trends
else:
    from history import close_data, load_week, load_month
    from metrics import price_rows
    from trends import distribution, spark, trends

TEMPLATE = Path(__file__).resolve().parents[1] / "template"
LEGACY_SECTION_TITLES = {1: {"今日酒价"}}
SECTIONS = (
    ("stocks", "股价及市场行情", "股市", "行情"),
    ("prices", "终端酒价", "酒价", "酒价"),
    ("risks", "舆情与风险信号", "舆情与风险", "舆情"),
    ("news", "相关新闻", "新闻", "新闻"),
    ("peers", "竞对与行业", "竞对与行业", "竞对"),
)


def icon(key):
    return f'<svg class="icon" aria-hidden="true"><use href="#i-{key}"/></svg>'


def parse(draft):
    """仅接受固定层次和独立的原始链接行，遇到未消费的内容立即报错。"""
    groups = []
    summary = []
    lines = [s.strip() for s in draft.splitlines() if s.strip()]
    start = 1
    if start < len(lines) and lines[start].startswith("📢 声明："):
        start += 1
    if start < len(lines) and re.fullmatch(r"【[^【】]+】", lines[start]):
        start += 1
    for line in lines[start:-1]:
        heading = re.fullmatch(r"(?:━━━ )?[一二三四五]、\S+\s+(.+?)(?: ━━━)?", line)
        if heading:
            if len(groups) >= 5 or (heading[1] != SECTIONS[len(groups)][1]
                                    and heading[1] not in LEGACY_SECTION_TITLES.get(len(groups), ())):
                raise ValueError("网页板块标题与成稿不一致")
            groups.append([])
        elif not groups:
            _, sep, thought = line.partition("方面，")
            if not sep or not thought:
                raise ValueError("无法提取研判")
            summary.append(thought)
        elif re.match(r"^[123]\.\s+", line):
            groups[-1].append((line.split(maxsplit=1)[1], ""))
        elif re.fullmatch(r"https?://[^\s<>]+", line) and groups[-1] and not groups[-1][-1][1]:
            url = urlsplit(line)
            if not url.hostname or url.username is not None or "\\" in line:
                raise ValueError("原始链接格式错误")
            groups[-1][-1] = (groups[-1][-1][0], line)
        else:
            raise ValueError("未识别的成稿行，请检查编号和独立网址行")
    if len(summary) != 5 or len(groups) != 5 or any(len(g) != 3 for g in groups):
        raise ValueError("网页需要五行研判、五个板块，每栏三条")
    for group in groups:
        for body, url in group:
            if not url and not any(reason in body for reason in ("当日无更新", "抓取异常")):
                raise ValueError("每条事实须在下一行附上原始网址，只有明确的缺项说明可省略")
    sources, stamp = lines[-1].split(" | ⏰ 数据截至 ")
    return summary, groups, sources.split("来源：", 1)[1], stamp


def sign(n):
    return "rise" if n > 0 else "fall" if n < 0 else "flat"


def quote_tiles(stocks, prices, quotes, close_date, equities):
    tiles = []
    for index, name, unit in [(1, "贵州茅台", "元"), (2, "中证白酒指数", "点")]:
        if name not in quotes:
            continue
        rate = stocks[name]
        graph = spark([point[index] for point in equities])
        tiles.append((f"{name} · {close_date}", f"{quotes[name]:,.2f}", unit,
                      f"{rate:+.2f}%" if rate else "持平", sign(rate), graph))
    if prices:
        up = sum(d > 0 for *_, d in prices)
        down = sum(d < 0 for *_, d in prices)
        counts = "".join(f'<span class="{cls}">{n}<small>{tag}</small></span>'
                         for n, cls, tag in [(up, "rise", "涨"), (down, "fall", "跌"),
                                              (12-up-down, "flat", "平")])
        tiles.append(("12 款单品涨跌 · 较昨日", counts, "", "", "breadth",
                      distribution([d for *_, d in prices])))
    if not tiles:
        return ""
    chunks = []
    for label, value, unit, delta, cls, graph in tiles:
        move = f'<span class="move {cls}">{delta}</span>' if delta else ""
        chunks.append(f'<div><dt>{label}</dt><dd class="{"counts" if not unit else ""}">'
                      f'{value}<small>{unit}</small>{move}{graph}</dd></div>')
    return f'<dl class="stats s{len(tiles)}">{"".join(chunks)}</dl>'


def chart_rows(rows, stock=False):
    maxval = max([abs(row[-1]) for row in rows] + [0.01])
    rendered = []
    for label, value, change in rows:
        width = abs(change) * 50 / maxval
        fmt = f"{change:+.2f}%" if stock else f"{change:+}"
        if not change:
            fmt = "持平"
        amount = "" if stock else f'<span class="amount">{value:,}</span>'
        rendered.append(f'<div class="bar-row {sign(change)}" role="listitem">'
                        f'<span class="product">{esc(label)}</span>{amount}'
                        f'<span class="bar" aria-hidden="true"><i style="width:{width:.3f}%"></i></span>'
                        f'<strong>{fmt}</strong></div>')
    return "".join(rendered)


def charts(stocks, prices, close_date, price_time):
    figures = []
    if prices:
        rows = [(name, price, delta) for _, name, price, delta in prices]
        ref = f"{price_time} 更新" if price_time else "较昨日"
        figures.append(("wine", "酒价", "终端均价", "元 / 瓶", ref, chart_rows(rows)))
    if stocks and close_date:
        rows = [(name, 0, rate) for name, rate in stocks.items()]
        figures.append(("equity", "股价", "收盘涨跌幅", "%", close_date, chart_rows(rows, True)))
    if not figures:
        return ""
    tabs = ""
    if len(figures) > 1:
        tabs = '<div class="switch js" role="group" aria-label="切换图表">' + "".join(
            f'<button aria-controls="fig-{key}" aria-pressed="{str(i == 0).lower()}">{name}</button>'
            for i, (key, name, *_) in enumerate(figures)) + "</div>"
    parts = [f'<aside class="panel charts"><div class="panel-title"><h2>{icon("chart")}市场速览</h2>{tabs}</div>']
    for key, name, label, unit, ref, rows in figures:
        parts.append(f'<figure class="{key}" id="fig-{key}"><figcaption>{label}（{unit}）'
                     f'<span>{esc(ref)}</span></figcaption><div class="rows" role="list" '
                     f'aria-label="{label}">{rows}</div></figure>')
    return "".join(parts) + "</aside>"


def article(index, body, url):
    link = ""
    if url:
        u = esc(url)
        link = (f'<a class="source" href="{u}" target="_blank" rel="noopener noreferrer">'
                f'{icon("out")}<span>{u}</span></a>')
    return f'<li><span class="number">{index:02}</span><div><p>{esc(body)}</p>{link}</div></li>'


def render(draft):
    thoughts, groups, sources, stamp = parse(draft)
    day = dt.date.fromisoformat(stamp[:10])
    weekday = "一二三四五六日"[day.weekday()]
    prices = price_rows([item[0] for item in groups[1]])
    stock_text = [item[0] for item in groups[0]]
    close, stocks, quotes = close_data(day, stock_text)
    close_date = ""
    if close:
        year = f"{close.year}年" if close.year != day.year else ""
        close_date = f"{year}{close.month}月{close.day}日收盘"
    equities, wines = load_week(day, groups, parse)
    dashboard = trends(day, prices, (equities, wines), load_month(day, groups, parse))
    # 汉字与十进制数字都属于单词字符，允许二者紧邻。
    when = re.search(r"(?<!\d)(?:[01]\d|2[0-3]):[0-5]\d(?!\d)", groups[1][0][0])
    menu, highlights, articles = [], [], []
    for n, ((key, title, tag, nav), thought, group) in enumerate(zip(SECTIONS, thoughts, groups), 1):
        menu.append(f'<a href="#{key}">{nav}</a>')
        highlights.append(f'<a class="thought" href="#{key}"><span class="topic">{icon(key)}{tag}</span>'
                          f'<span class="idea">{esc(thought)}</span>{icon("arrow")}</a>')
        parts = "".join(article(idx, *entry) for idx, entry in enumerate(group, 1))
        articles.append(f'<section class="section" id="{key}" aria-labelledby="h-{key}">'
                        f'<h2 id="h-{key}"><span class="sect-no">0{n}</span>{title}</h2><ol>{parts}</ol></section>')
    notice = next((line.strip() for line in draft.splitlines() if line.strip().startswith("📢 声明：")), "")
    return Template((TEMPLATE / "brief.html").read_text(encoding="utf-8")).substitute(
        iso=day.isoformat(), date=day.strftime("%Y年%m月%d日"), weekday=weekday, clock=stamp[-5:],
        disclaimer=f'<p class="disclaimer">{esc(notice)}</p>' if notice else "",
        nav="".join(menu), cover=base64.b64encode((TEMPLATE / "cover.webp").read_bytes()).decode("ascii"),
        stats=quote_tiles(stocks, prices, quotes, close_date, equities), summary="".join(highlights),
        week=dashboard, week_nav='<a href="#trends">趋势</a>' if dashboard else "",
        trends_css=(TEMPLATE / "trends.css").read_text(encoding="utf-8"),
        trends_js=(TEMPLATE / "trends.js").read_text(encoding="utf-8"),
        charts=charts(stocks, prices, close_date, when[0] if when else ""),
        sections="".join(articles), sources=esc(sources), raw=esc(draft.rstrip("\n")),
        count=sum(bool(link) for group in groups for _, link in group))


def main():
    if __package__:
        from .publish import validate
    else:
        from publish import validate
    cli = argparse.ArgumentParser(description="从本地历史或当日成稿生成独立 HTML，不提交、不推送。")
    cli.add_argument("draft", type=Path)
    cli.add_argument("-o", "--output", type=Path)
    args = cli.parse_args()
    target = args.output or args.draft.with_suffix(".html")
    if target.suffix.lower() != ".html" or target.resolve() == args.draft.resolve():
        cli.error("输出须为独立的 .html 文件")
    draft = args.draft.read_text(encoding="utf-8-sig").strip("\n")
    try:
        day = dt.date.fromisoformat(draft.split("数据截至 ")[-1][:10])
        validate(draft, day)
        target.write_text(render(draft), encoding="utf-8")
    except ValueError as exc:
        cli.error(str(exc))
    print(target)


if __name__ == "__main__":
    main()
