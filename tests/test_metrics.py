import re
import unittest
from pathlib import Path

from scripts.metrics import price_rows, stock_rows


REPORT = Path(__file__).resolve().parents[1] / "daily/2026-12-28.txt"
ITEMS = re.findall(r"^[1-3]\. (.*)", REPORT.read_text(encoding="utf-8"), re.M)
PRICES = ITEMS[3:6]


class MetricsTest(unittest.TestCase):
    def test_daily_report(self):
        rows = price_rows(PRICES)
        self.assertEqual([r[0] for r in rows], ["高端"] * 5 + ["次高端"] * 4 + ["中端"] * 3)
        self.assertEqual([r[2] for r in rows], [2381, 1752, 861, 820, 782, 680, 657, 615, 591, 503, 403, 374])
        self.assertEqual([r[3] for r in rows], [-2, -1, -6, 2, -3, 1, -8, -8, 3, -2, 1, -3])
        self.assertEqual(stock_rows(ITEMS[:3]), [
            ("贵州茅台", 0.31), ("中证白酒指数", 0.32), ("泸州老窖", 2.37),
            ("山西汾酒", 1.25), ("五粮液", -0.09), ("洋河股份", -1.04),
        ])

    def test_template(self):
        first = PRICES[0].split("高端5款中")[1].replace("跌6元至861元", " 861元（-6）")
        first = first.replace("涨2元至820元", " 820元（+2）")
        second = PRICES[1].replace("涨3元至591元", "持平于591元").replace("跌3元至374元", " 374元（持平）")
        rows = price_rows([first, second])
        self.assertEqual(rows[2:4], [("高端", "国窖1573", 861, -6), ("高端", "五粮液1618", 820, 2)])
        self.assertEqual(rows[8], ("次高端", "洋河梦之蓝M6+", 591, 0))
        self.assertEqual(rows[-1], ("中端", "青花汾20", 374, 0))

    def test_incomplete_or_conflicting(self):
        for old, new in [("10419", "10420"), ("下跌26", "上涨26"), ("四涨八跌", "五涨七跌"),
                         ("跌1元至1752元", "1752元"), ("飞天茅台", "精品茅台")]:
            with self.subTest(new=new):
                self.assertEqual(price_rows([PRICES[0].replace(old, new), PRICES[1],
                                             "i茅台官方价，飞天茅台跌1元至1752元"]), [])

    def test_stock_context(self):
        self.assertEqual(stock_rows([
            "贵州茅台成交额涨5%，五粮液本周涨1%，中证白酒指数比贵州茅台涨0.2%。",
            "山西汾酒收跌1.2%，泸州老窖报100元，跌幅0.35％，洋河股份涨1%，洋河股份跌1%。",
        ]), [("山西汾酒", -1.2), ("泸州老窖", -0.35)])
