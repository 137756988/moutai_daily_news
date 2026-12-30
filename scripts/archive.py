"""将行情和逐日原稿重建为本地分析快照。按 URL 去重的命中数只反映已收录的报道。

词表匹配限正文，不分析正负情绪。一条报道可命中多类，同一事件的不同网址仍分别计数。
stories.day 是酒讯刊发日期，stock_quotes.day 是实际收盘日，wine_prices.day 是酒价日期。
"""
import argparse
import datetime as dt
import json
import math
import os
import re
import sqlite3
import tempfile
import unicodedata
from contextlib import closing
from pathlib import Path

if __package__:
    from .history import close_data
    from .metrics import price_rows, stock_rows
    from .render_html import SECTIONS, parse
else:
    from history import close_data
    from metrics import price_rows, stock_rows
    from render_html import SECTIONS, parse

ROOT = Path(__file__).resolve().parents[1]
APP_ID = int.from_bytes(b"JXDB", "big")
WORDS = {
    "topic": {
        "渠道": ("渠道", "经销商", "代售", "动销", "批发", "烟酒店", "配购", "佣金"),
        "库存": ("库存", "去库", "存销比", "压货", "周转天数"),
        "侵权": ("侵权", "假冒", "假酒", "制假", "售假", "打假", "商标纠纷"),
        "溯源": ("溯源", "追溯", "防伪", "鉴真", "一物一码", "查验", "进货凭证"),
        "监管": ("监管", "执法", "处罚", "被罚", "查封", "没收", "抽检", "停产停业"),
        "电商": ("电商", "直播", "天猫", "京东", "抖音", "旗舰店", "商城", "即时零售"),
        "会员与应用": ("会员", "App", "小程序", "i茅台", "小茅运"),
        "价盘": ("倒挂", "价格", "报价", "溢价", "低价", "涨价", "降价", "售价", "促销价", "批价", "价盘"),
        "环保": ("排污", "环保", "废水", "污水", "污染"),
        "产品发布": ("新品", "发售", "开售", "首发", "生肖", "联名"),
    },
    "company": {
        "茅台": ("茅台", "小茅运", "龙茅"), "今世缘": ("今世缘",), "五粮液": ("五粮液", "普五八代"),
        "泸州老窖": ("泸州老窖", "国窖1573"), "洋河": ("洋河", "梦之蓝"),
        "山西汾酒": ("汾酒", "青花汾"), "郎酒": ("郎酒", "青花郎"),
        "习酒": ("习酒",), "剑南春": ("剑南春",), "古井贡酒": ("古井贡",),
        "珍酒": ("珍酒",), "宝丰": ("宝丰",), "东方甄选": ("东方甄选",),
    },
}

SCHEMA = """
PRAGMA foreign_keys=ON;
PRAGMA user_version=1;
CREATE TABLE stock_quotes(
    day TEXT NOT NULL, symbol TEXT NOT NULL,
    close REAL CHECK(close>0), pct REAL, source TEXT NOT NULL,
    CHECK(close IS NOT NULL OR pct IS NOT NULL), PRIMARY KEY(day,symbol)
);
CREATE INDEX stock_by_symbol ON stock_quotes(symbol,day);
CREATE TABLE wine_prices(
    day TEXT NOT NULL, product TEXT NOT NULL, price INTEGER NOT NULL CHECK(price>0),
    source TEXT NOT NULL, PRIMARY KEY(day,product)
);
CREATE INDEX wine_by_product ON wine_prices(product,day);
CREATE VIEW wine_changes AS
    SELECT w.*, w.price-d.price AS change_1d, w.price-b.price AS change_7d,
           w.price-m.price AS change_30d
    FROM wine_prices w
    LEFT JOIN wine_prices d ON w.product=d.product AND d.day=date(w.day,'-1 day')
    LEFT JOIN wine_prices b ON w.product=b.product AND b.day=date(w.day,'-7 days')
    LEFT JOIN wine_prices m ON w.product=m.product AND m.day=date(w.day,'-30 days');
CREATE TABLE stories(
    day TEXT NOT NULL, section TEXT NOT NULL, position INTEGER NOT NULL,
    body TEXT NOT NULL, url TEXT, PRIMARY KEY(day,section,position)
);
CREATE TABLE story_tags(
    day TEXT NOT NULL, section TEXT NOT NULL, position INTEGER NOT NULL,
    kind TEXT NOT NULL, tag TEXT NOT NULL,
    PRIMARY KEY(day,section,position,kind,tag),
    FOREIGN KEY(day,section,position) REFERENCES stories(day,section,position)
);
CREATE VIEW tagged_stories AS
    SELECT s.*,t.kind,t.tag FROM stories s JOIN story_tags t USING(day,section,position);
CREATE VIEW daily_topics AS
    SELECT day,kind,tag,count(DISTINCT url) AS source_count
    FROM tagged_stories GROUP BY day,kind,tag;
CREATE VIEW topic_totals AS
    SELECT kind,tag,count(DISTINCT url) AS source_count,min(day) AS first_day,max(day) AS last_day
    FROM tagged_stories GROUP BY kind,tag;
"""


def _quote(db, day, symbol, close, pct, source):
    """未复权收盘和数据源公布的日涨跌幅分开记录。相同收盘日只保留一次。"""
    if close is None and pct is None:
        return
    if (not source or dt.date.fromisoformat(day).weekday() >= 5
            or (close is not None and (not math.isfinite(close) or close <= 0))
            or (pct is not None and not math.isfinite(pct))):
        raise ValueError(f"{day} {symbol} 报价、交易日或出处无效")
    old = db.execute("SELECT close,pct FROM stock_quotes WHERE day=? AND symbol=?",
                     (day, symbol)).fetchone()
    if old:
        if any(a is not None and b is not None and a != b for a, b in zip(old, (close, pct))):
            raise ValueError(f"{day} {symbol} 的收盘记录不一致")
        db.execute("UPDATE stock_quotes SET close=coalesce(close,?),pct=coalesce(pct,?) "
                   "WHERE day=? AND symbol=?", (close, pct, day, symbol))
    else:
        db.execute("INSERT INTO stock_quotes VALUES (?,?,?,?,?)", (day, symbol, close, pct, source))


def _price(db, day, name, price, source):
    if not source or type(price) is not int or price <= 0:
        raise ValueError(f"{day} {name} 报价或出处无效")
    old = db.execute("SELECT price FROM wine_prices WHERE day=? AND product=?", (day, name)).fetchone()
    if not old:
        db.execute("INSERT INTO wine_prices VALUES (?,?,?,?)", (day, name, price, source))
    elif price != old[0]:
        raise ValueError(f"{day} {name} 的终端价不一致")


def _history(db, path):
    data = json.loads(path.read_text(encoding="utf-8"))
    symbols = data.get("symbols", ["贵州茅台", "中证白酒指数"])
    for day, quotes in data["closes"].items():
        rates = data.get("rates", {}).get(day, [None] * len(symbols))
        if len(quotes) != len(symbols) or len(rates) != len(symbols):
            raise ValueError(f"{day} 行情列数与标的数不符")
        for name, close, pct in zip(symbols, quotes, rates):
            _quote(db, day, name, close, pct, data["sources"][name])
    for name, prices in data["prices"].items():
        if len(prices) != len(data["dates"]):
            raise ValueError(f"{name} 报价数与日期数不符")
        for day, price in zip(data["dates"], prices):
            if price is not None:
                source = data.get("articles", {}).get(day) or data["products"][name]
                _price(db, dt.date.fromisoformat(day).isoformat(), name, price, source)


def _issue(db, path):
    day = dt.date.fromisoformat(path.stem)
    draft = path.read_text(encoding="utf-8-sig")
    _, groups, _, stamp = parse(draft)
    if f"{day:%Y年%m月%d日}" not in draft.partition("\n")[0] or not stamp.startswith(f"{day} "):
        raise ValueError(f"{path.name} 日期与定稿不符")
    for (section, *_), group in zip(SECTIONS, groups):
        for position, (body, url) in enumerate(group, 1):
            key = (path.stem, section, position)
            db.execute("INSERT INTO stories VALUES (?,?,?,?,?)", (*key, body, url or None))
            if url and section in ("risks", "news", "peers"):
                text = "".join(body.casefold().split())
                for kind, tags in WORDS.items():
                    for name, terms in tags.items():
                        if any(term.casefold() in text for term in terms):
                            db.execute("INSERT INTO story_tags VALUES (?,?,?,?,?)", (*key, kind, name))

    close, rates, quotes = close_data(day, [body for body, _ in groups[0]])
    if close:
        sources = {name: url for body, url in groups[0] if url for name, _ in stock_rows([body])}
        for name, rate in rates.items():
            _quote(db, str(close), name, quotes.get(name), rate, sources.get(name))
    for _, name, price, _ in price_rows([body for body, _ in groups[1]]):
        source = next((url for body, url in groups[1][:2]
                       if url and name in "".join(unicodedata.normalize("NFKC", body).split())), None)
        _price(db, path.stem, name, price, source)


def _identity(path):
    if path.is_symlink() or any(Path(str(path) + ext).exists() for ext in ("-wal", "-shm", "-journal")):
        raise ValueError(f"目标是链接或存在活动日志，保留原文件 {path}")
    if not path.exists():
        return None
    with path.open("rb") as f:
        header = f.read(72)
        if not header.startswith(b"SQLite format 3\0") or header[68:72] != APP_ID.to_bytes(4, "big"):
            raise ValueError(f"拒绝覆盖非酒讯分析库 {path}")
        state = os.fstat(f.fileno())
    return state.st_dev, state.st_ino, state.st_mtime_ns, state.st_size


def rebuild(root=ROOT, output=None):
    """在目标目录内创建新库，通过完整性校验后替换。失败时不改已有快照。"""
    root = Path(root)
    target = Path(output) if output is not None else root / "local/jiuxun.sqlite3"
    original = _identity(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=target.parent, prefix=".jiuxun-", delete=False) as file:
        temp = Path(file.name)
    try:
        with closing(sqlite3.connect(temp)) as db:
            db.executescript(f"PRAGMA application_id={APP_ID};\n" + SCHEMA)
            with db:
                history = root / "data/history.json"
                if history.is_file():
                    _history(db, history)
                for path in sorted((root / "daily").glob("*.txt")):
                    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", path.stem):
                        _issue(db, path)
                if db.total_changes == 0:
                    raise ValueError("找不到可入库的行情或逐日成稿")
            if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)] or db.execute(
                    "PRAGMA foreign_key_check").fetchone():
                raise ValueError("本地分析库未通过完整性检查")
        if original != _identity(target):
            raise ValueError("重建期间目标文件发生变化，保留原文件")
        os.replace(temp, target)
    finally:
        temp.unlink(missing_ok=True)
    return target


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="本地分析库路径，默认 local/jiuxun.sqlite3")
    args = parser.parse_args()
    try:
        print(rebuild(output=args.output))
    except (OSError, sqlite3.Error, ValueError, KeyError, IndexError, TypeError) as exc:
        parser.error(str(exc))
