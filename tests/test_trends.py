"""周走势图不改变定稿，验证日期基准、显示精度、缺口和单品切换数据。"""
import datetime as dt
import html
import re
import unittest
from pathlib import Path

from scripts.render_html import render
from scripts.trends import axis, plot, spark, weekly

ROOT = Path(__file__).resolve().parents[1]
DAY = dt.date(2026, 12, 29)


class TrendTests(unittest.TestCase):
    def test_published_issue(self):
        text = (ROOT / "daily/2026-12-29.txt").read_text(encoding="utf-8").rstrip()
        page = render(text)
        original = re.search('<textarea readonly id="original">(.*?)</textarea>', page, re.S)[1]
        self.assertEqual(html.unescape(original), text)
        self.assertEqual(page.count('class="source"'), 15)
        self.assertNotRegex(page, "合计|总价|日均总额")
        self.assertIn("近 5 个交易日 · 以 12/21 收盘为基准", page)
        for change in ("+1.80%", "+0.31%", "-0.23%", "-0.64%"):
            self.assertIn(change, page)
        for panel in ("week", "month"):
            view = page.split(f'class="range-view" id="{panel}"')[1].split('class="range-view"', 1)[0]
            self.assertEqual(view.count('class="product-view"'), 12)
        self.assertEqual(page.count('class="plot"'), 13)
        self.assertEqual(page.count('class="heat '), 7 * 12)
        self.assertIn("12/22　飞天茅台 1,755 元", page)
        self.assertIn("12/28　飞天茅台 1,752 元", page)
        self.assertIn("12/29　飞天茅台 1,755 元", page)
        self.assertIn('<b class="fall">-15 元</b>', page)
        self.assertIn("今日上涨的 7 款酒中，<strong>4 款</strong>仍低于上周同日", page)
        self.assertNotRegex(page, r'<(?:script|iframe|link)\b[^>]* (?:src|href)=')
        self.assertNotRegex(page, r'<img\b[^>]* (?:src|srcset)=(?!"data:image/webp;base64,)')
        ids = re.findall(r' id="([^"]+)"', page)
        self.assertEqual(len(ids), len(set(ids)))

    def test_gaps_are_not_flat_or_joined(self):
        self.assertNotIn("<path", spark([31, None, 30]))
        self.assertEqual(spark([31, 32, None, 33, 30]).count("<path"), 2)
        wines = {DAY: {"飞天茅台": 5}, DAY - dt.timedelta(days=2): {"飞天茅台": 3}}
        page = weekly(DAY, [("高端", "飞天茅台", 5, 1)], [], wines)
        self.assertIn("数据不足", page)
        self.assertIn("缺少报价", page)
        self.assertIn('较上周同日<span class="missing">—</span>', page)
        self.assertNotIn('class="line l0"', page)
        self.assertNotIn('class="takeaway"', page)
        self.assertNotIn('class="equity-line"', page)
        self.assertEqual(weekly(DAY, [], [], {}), "")
        self.assertEqual(weekly(DAY, [], [(DAY, 1, 2)], {}), "")

    def test_scales(self):
        for data in [[0, 0], [-1.5, 0.01], [0, 0.72], [0, 0.01]]:
            ticks = axis([data], True)
            self.assertLessEqual(min(ticks), min(data))
            self.assertGreaterEqual(max(ticks), max(data))
            self.assertGreater(max(ticks), min(ticks))
        page = plot('test', (DAY, DAY), [[0, 0.94]], ['a', 'b'], True)
        self.assertIn("0.25%", page)
        for data in [[1300, 1300], [100, 101], [100, 116], [1000, 999]]:
            self.assertTrue(all(t == int(t) for t in axis([data], False)))
