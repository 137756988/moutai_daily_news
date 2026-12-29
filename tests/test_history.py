"""离线趋势按实际收盘日、成稿日分别取数。"""
import datetime as dt
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path

from scripts.history import DAY, ROOT, close_data, load_week
from scripts.render_html import parse

DAY29 = dt.date(2026, 12, 29)
TEXT = (ROOT / "daily/2026-12-29.txt").read_text(encoding="utf-8")
GROUPS = parse(TEXT)[1]
ITEMS = [body for body, _ in GROUPS[0]]


class HistoryTests(unittest.TestCase):
    def test_week_with_sourced_baselines(self):
        stocks, wines = load_week(DAY29, GROUPS, parse)
        self.assertEqual([d.day for d, _, _ in stocks], [21, 22, 23, 24, 25, 28])
        self.assertEqual(stocks[0][1:], (1500.93, 7111.92))
        self.assertEqual(stocks[-1][1:], (1528.00, 7133.71))
        self.assertEqual(list(wines), [DAY29 - i * DAY for i in range(7, -1, -1)])
        self.assertEqual([row["飞天茅台"] for row in wines.values()],
                         [1755, 1753, 1755, 1753, 1754, 1753, 1752, 1755])
        base = wines[DAY29 - 7 * DAY]
        changes = {n: v - base[n] for n, v in wines[DAY29].items()}
        self.assertEqual(changes["洋河梦之蓝M6+"], -15)
        self.assertEqual(sum(n > 0 for n in changes.values()), 2)
        self.assertEqual(sum(n < 0 for n in changes.values()), 9)
        data = json.loads((ROOT / "data/history.json").read_text(encoding="utf-8"))
        self.assertEqual(sorted(data["articles"]), data["dates"])
        self.assertEqual(set(data["products"]), set(base))

    def test_current_is_authoritative(self):
        # 本地已有完整的同日归档，仍不能补上被本期成稿撤回的报价。
        for old, new, stock_ok, price_ok in [
                ("七涨四跌一平", "七涨五跌", True, False),
                ("12月28日收盘", "12月27日收盘", False, True),
                ("报1528.00元", "成交额", False, True)]:
            with self.subTest(old=old):
                groups = parse(TEXT.replace(old, new))[1]
                stocks, wines = load_week(DAY29, groups, parse)
                self.assertEqual((bool(stocks), bool(wines)), (stock_ok, price_ok))

    def test_close_must_be_consistent_and_before_issue(self):
        for bad_date in ("12月30日", "12月29日", "12月27日", "12月32日", ""):
            with self.subTest(date=bad_date):
                lines = [line.replace("12月28日", bad_date) for line in ITEMS]
                self.assertEqual(close_data(DAY29, lines), (None, {}, {}))
        mixed = [ITEMS[0].replace("12月28日", "12月25日"), *ITEMS[1:]]
        self.assertEqual(close_data(DAY29, mixed), (None, {}, {}))
        cross_year = dt.date(2027, 1, 1)
        self.assertIsNone(close_data(cross_year, ITEMS)[0])
        explicit = [line.replace("12月28日", "2026年12月31日") for line in ITEMS]
        self.assertEqual(close_data(cross_year, explicit)[0], cross_year - DAY)
        dup = [*ITEMS[:2], ITEMS[2] + "贵州茅台报1000元。"]
        self.assertNotIn("贵州茅台", close_data(DAY29, dup)[2])

    def test_missing_archive_and_misdated_files(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            daily = root / "daily"
            daily.mkdir()
            for date, text in [(22, "缺失"), (23, TEXT), (24, TEXT.replace("29日", "24日")),
                               (25, TEXT.replace("12-29", "12-25")), (30, TEXT)]:
                (daily / f"2026-12-{date}.txt").write_text(text, encoding="utf-8")
            stocks, wines = load_week(DAY29, GROUPS, parse, root=root)
            self.assertEqual(stocks, [(DAY29 - DAY, 1528.00, 7133.71)])
            self.assertEqual(list(wines), [DAY29])

    def test_daily_change_conflicts_with_history(self):
        bad = parse(TEXT.replace("飞天茅台涨3元", "飞天茅台涨4元"))[1]
        message = io.StringIO()
        with redirect_stderr(message):
            stocks, wines = load_week(DAY29, bad, parse)
        self.assertEqual(len(stocks), 6)
        self.assertEqual(wines, {})
        self.assertIn("飞天茅台", message.getvalue())

    def test_current_close_cannot_go_backwards_or_change(self):
        # 28 日的档案里已有 25 日的收盘价。
        for target in ("12月24日", "12月25日"):
            bad = parse(TEXT.replace("12月28日收盘", target + "收盘"))[1]
            message = io.StringIO()
            with redirect_stderr(message):
                stocks, wines = load_week(DAY29, bad, parse)
            self.assertEqual(stocks, [])
            self.assertEqual(len(wines), 8)
            self.assertIn("股价", message.getvalue())

    def test_repeat_closes_and_gaps(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            daily = root / "daily"
            daily.mkdir()
            # 周六、周一均复盘周五。缺周四收盘、周日酒价，不能跨过去连线。
            monday = (ROOT / "daily/2026-12-28.txt").read_text(encoding="utf-8")
            for issue, close in [(24, 23), (26, 25), (28, 25)]:
                text = (monday.replace("12月28日", f"12月{issue}日").replace("12-28", f"12-{issue}")
                        .replace("12月25日收盘", f"12月{close}日收盘"))
                (daily / f"2026-12-{issue}.txt").write_text(text, encoding="utf-8")
            stocks, wines = load_week(DAY29, GROUPS, parse, root=root)
            self.assertEqual([d.day for d, _, _ in stocks], [25, 28])
            self.assertEqual([d.day for d in wines], [24, 26, 28, 29])
            (daily / "2026-12-28.txt").write_text(monday.replace("1531.49", "1531.48"), encoding="utf-8")
            self.assertEqual([d.day for d, _, _ in load_week(DAY29, GROUPS, parse, root=root)[0]], [28])
