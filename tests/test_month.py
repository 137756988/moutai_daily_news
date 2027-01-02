"""历史报价、月比较、发布后的本地工作台回归。"""
import datetime as dt
import io
import json
import re
import shutil
import sqlite3
import tempfile
import unittest
from contextlib import closing, redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from scripts import publish
from scripts.history import ROOT, DAY, close_data, load_month
from scripts.render_html import parse, render


DAY30 = dt.date(2026, 12, 30)
DAY31 = DAY30 + DAY
TEXT = (ROOT / "daily/2026-12-30.txt").read_text(encoding="utf-8").rstrip()
GROUPS = parse(TEXT)[1]
SOURCE = json.loads((ROOT / "data/history.json").read_text(encoding="utf-8"))


class MonthlyTests(unittest.TestCase):
    def test_all_public_references_and_daily_closes(self):
        self.assertEqual(len(SOURCE["symbols"]), 6)
        self.assertEqual(len(SOURCE["prices"]), 12)
        self.assertTrue(set(SOURCE["symbols"]) <= SOURCE["sources"].keys())
        first = dt.date(2026, 11, 27)
        last = dt.date.fromisoformat(SOURCE["as_of"])
        self.assertEqual(SOURCE["dates"], [str(first + i*DAY) for i in range((last-first).days + 1)])
        self.assertEqual(set(SOURCE["dates"]), set(SOURCE["articles"]))
        self.assertEqual(set(SOURCE["closes"]), {str(d) for d in
                         (DAY31-i*DAY for i in range(1,39)) if d.weekday()<5})
        for day, values in SOURCE["closes"].items():
            self.assertEqual((len(values), len(SOURCE["rates"][day])), (6,6))
            self.assertTrue(all(n>0 for n in values))
        self.assertTrue(all(len(p)==len(SOURCE["dates"]) and min(p)>0 for p in SOURCE["prices"].values()))

    def test_rolling_basis_and_ex_date(self):
        points, daily, events, peers = load_month(DAY30, GROUPS, parse)
        self.assertEqual(len(points), 22)
        self.assertEqual(points[0], (dt.date(2026,11,30), 1465.50, 6668.31))
        self.assertEqual(points[-1], (dt.date(2026,12,29), 1532, 7181.15))
        self.assertEqual(peers['山西汾酒'][-1],155)
        self.assertEqual(len(peers),4)
        self.assertEqual(events[0]['date'],'2026-12-18')
        self.assertEqual(len(daily),31)
        end = SOURCE["dates"].index(str(DAY30)) + 1
        self.assertEqual([daily[d]['精品茅台'] for d in daily], SOURCE["prices"]["精品茅台"][end-31:end])
        page = render(TEXT)
        for value in ("+4.54%", "+7.69%", "12/18 贵州茅台除息 25.60 元/股", "月度酒价", "较30天前"):
            self.assertIn(value, page)
        self.assertEqual(page.count('class="plot long"'), 13)
        self.assertEqual(page.count('class="m-pct '), 12)
        self.assertEqual(page.count('class="source"'), 15)
        self.assertNotRegex(page, "合计|总价")
        for series in page.split('id="month-product-')[1:]:
            block = series.split('</svg>')[0]
            self.assertEqual(block.count('data-readout='), 31)

    def test_new_year_prices_without_a_daily_issue(self):
        page = render((ROOT / "daily/2027-01-02.txt").read_text(encoding="utf-8"))
        pos = SOURCE["dates"].index("2027-01-01")
        self.assertIn("/2027-01-01/", SOURCE["articles"]["2027-01-01"])
        for name, prices in SOURCE["prices"].items():
            # 周图和月图都要有实价，缺价时也会有日期刻度。
            label = f'data-readout="01/01　{name} {prices[pos]:,} 元 / 瓶'
            self.assertEqual(page.count(label), 2, name)
        self.assertEqual(page.count('data-readout="01/01　飞天茅台 1,758 元 / 瓶　当日 +2 元"'), 2)
        self.assertEqual(page.count('data-readout="01/02　飞天茅台 1,761 元 / 瓶　当日 +3 元"'), 2)

    def test_sunday_baseline_is_previous_friday(self):
        day = DAY30 - DAY
        groups = parse((ROOT / f"daily/{day}.txt").read_text())[1]
        quotes, wine, _, _ = load_month(day, groups, parse)
        self.assertEqual(quoted := quotes[0][0], dt.date(2026,11,27))
        self.assertEqual(min(wine), quoted+2*DAY)
        self.assertNotIn(DAY30,wine)

    def test_missing_day_and_missing_baseline(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'data').mkdir()
            source = json.loads(json.dumps(SOURCE))
            del source["closes"]["2026-12-15"]
            source["prices"]["飞天茅台"][source["dates"].index("2026-12-13")] = None
            path = root / "data/history.json"
            path.write_text(json.dumps(source))
            points, wine, _, _ = load_month(DAY30, GROUPS, parse, root=root)
            self.assertIn((dt.date(2026,12,15),None,None),points)
            self.assertNotIn(dt.date(2026,12,13),wine)
            del source["closes"]["2026-11-30"]
            path.write_text(json.dumps(source))
            self.assertEqual(load_month(DAY30,GROUPS,parse,root=root)[0], [])

    def test_explicit_peer_price_and_no_invention(self):
        items = [body for body, _ in GROUPS[0]]
        self.assertNotIn("山西汾酒", close_data(DAY30,items)[2])
        items[-1] = items[-1].replace("「山西汾酒」涨", "「山西汾酒」报155.00元，涨")
        self.assertEqual(close_data(DAY30,items)[2]["山西汾酒"],155.0)

    def test_local_refresh_and_public_article_unchanged(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(publish,"ROOT",Path(temp)):
            root = Path(temp)
            (root/"daily").mkdir()
            for day in (DAY30,DAY30-DAY,DAY30-2*DAY):
                shutil.copy(ROOT/f"daily/{day}.txt",root/"daily")
            shutil.copytree(ROOT/"data",root/"data")
            draft = root/f"daily/{DAY30}.txt"
            before = draft.read_bytes()
            with redirect_stdout(io.StringIO()):
                publish.refresh_local()
                publish.refresh_local()
            self.assertEqual(before,draft.read_bytes())
            with closing(sqlite3.connect(root/"local/jiuxun.sqlite3")) as db:
                self.assertEqual(db.execute("SELECT COUNT(*) FROM stories").fetchone()[0],45)
                self.assertEqual(db.execute("SELECT COUNT(*) FROM wine_prices").fetchone()[0],len(SOURCE["dates"])*12)
                self.assertEqual(db.execute("SELECT COUNT(*) FROM stock_quotes").fetchone()[0],len(SOURCE["closes"])*6)
            desk = root/"local/desk.html"
            self.assertIn("舆情与行业工作台",desk.read_text(encoding="utf8"))
            previous = desk.read_bytes()
            with patch("scripts.archive.rebuild",side_effect=OSError("offline")), redirect_stderr(io.StringIO()) as log:
                publish.refresh_local()
            self.assertIn("不要重发",log.getvalue())
            self.assertEqual(previous,desk.read_bytes())
