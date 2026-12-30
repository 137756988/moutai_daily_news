"""用临时目录离线测试分析库，避免改动本机快照。"""
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from scripts.archive import ROOT, rebuild


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.daily = self.root / "daily"
        self.daily.mkdir()
        self.copy = self.daily / "2026-12-29.txt"
        self.copy.write_bytes((ROOT / "daily" / self.copy.name).read_bytes())
        (self.daily / "check-2026-12-27.txt").write_text("不属于成稿", encoding="utf-8")
        self.output = self.root / "local/jiuxun.sqlite3"

    def history(self):
        path = self.root / "data/history.json"
        path.parent.mkdir()
        path.write_bytes((ROOT / "data/history.json").read_bytes())
        return json.loads(path.read_text(encoding="utf-8"))

    def connect(self):
        db = sqlite3.connect(self.output.as_uri() + "?mode=ro", uri=True)
        self.addCleanup(db.close)
        return db.execute

    def test_rebuild_seed_and_draft(self):
        data = self.history()
        self.assertEqual(rebuild(self.root), self.output)
        rebuild(self.root)
        query = self.connect()
        for table, n in [("stock_quotes", len(data["closes"]) * len(data["symbols"])),
                         ("wine_prices", len(data["dates"]) * len(data["prices"])),
                         ("stories", 15)]:
            self.assertEqual(query("SELECT count(*) FROM " + table).fetchone()[0], n)
        self.assertEqual(query("SELECT close,pct FROM stock_quotes WHERE day='2026-12-29' "
                               "AND symbol='中证白酒指数'").fetchone(), (7181.15, 0.66))
        self.assertEqual(query("SELECT price,change_1d,change_7d,change_30d,source FROM wine_changes "
                               "WHERE day='2026-12-30' AND product='飞天茅台'").fetchone(),
                         (1755, 0, 2, 3, data["articles"].get("2026-12-30") or data["products"]["飞天茅台"]))
        self.assertEqual(query("PRAGMA integrity_check").fetchall(), [("ok",)])

    def test_no_seed_missing_values_and_repeated_sources(self):
        # 两天引用相同来源及同一收盘，跨日统计按网址去重，日统计分日计入。
        text = self.copy.read_text(encoding="utf-8")
        duplicate = text.replace("12月29日（周二）", "12月30日（周三）").replace("12-29 ", "12-30 ")
        (self.daily / "2026-12-30.txt").write_text(duplicate, encoding="utf-8")
        rebuild(self.root, self.output)
        query = self.connect()
        self.assertEqual(query("SELECT count(*) FROM stock_quotes").fetchone()[0], 6)
        self.assertEqual(query("SELECT close,pct FROM stock_quotes WHERE symbol='五粮液'").fetchone(),
                         (None, -0.94))
        self.assertEqual(query("SELECT change_1d,change_7d,change_30d FROM wine_changes "
                               "WHERE day='2026-12-29' AND product='飞天茅台'").fetchone(),
                         (None, None, None))
        self.assertFalse(query("SELECT * FROM tagged_stories WHERE section IN ('stocks','prices')").fetchall())
        self.assertEqual(query("SELECT source_count FROM daily_topics "
                               "WHERE kind='topic' AND tag='溯源'").fetchall(), [(1,), (1,)])
        self.assertEqual(query("SELECT source_count,first_day,last_day FROM topic_totals "
                               "WHERE kind='topic' AND tag='溯源'").fetchone(),
                         (1, "2026-12-29", "2026-12-30"))
        self.assertTrue(query("SELECT url FROM tagged_stories WHERE kind='company' AND tag='五粮液' "
                              "AND section='peers'").fetchone()[0].startswith("https://"))

    def test_gap_report_is_not_a_story_hit(self):
        lines = self.copy.read_text(encoding="utf-8").splitlines()
        i = next(i for i, s in enumerate(lines) if s.startswith("1. 据人民网"))
        lines[i:i + 2] = ["1. 抓取异常，茅台溯源报道链接已失效。"]
        self.copy.write_text("\n".join(lines), encoding="utf-8")
        rebuild(self.root)
        query = self.connect()
        self.assertEqual(query("SELECT count(*) FROM stories WHERE url IS NULL").fetchone(), (1,))
        self.assertFalse(query("SELECT * FROM story_tags WHERE section='news' AND position=1").fetchall())

    def test_invalid_issue_or_conflict_does_not_replace_last_good_file(self):
        self.history()
        rebuild(self.root)
        backup = self.output.read_bytes()
        text = self.copy.read_text(encoding="utf-8")
        for before, after in [("2026-12-29", "2026-12-30"), ("报1528.00元", "报1529.00元"),
                              ("至1755元", "至1756元")]:
            with self.subTest(before=before):
                self.copy.write_text(text.replace(before, after), encoding="utf-8")
                with self.assertRaises(ValueError):
                    rebuild(self.root)
                self.assertEqual(self.output.read_bytes(), backup)
                self.assertEqual(list(self.output.parent.iterdir()), [self.output])

    def test_unrelated_files_and_symlinks_are_preserved(self):
        other = self.root / "other.sqlite3"
        with closing(sqlite3.connect(other)) as db:
            db.execute("CREATE TABLE other(x)")
        before = other.read_bytes()
        link = self.root / "link.sqlite3"
        link.symlink_to(other)
        for output in [self.copy, other, link]:
            with self.assertRaises(ValueError):
                rebuild(self.root, output)
        self.assertTrue(link.is_symlink())
        self.assertEqual(other.read_bytes(), before)
        self.assertEqual(self.copy.read_bytes(), (ROOT / "daily" / self.copy.name).read_bytes())
