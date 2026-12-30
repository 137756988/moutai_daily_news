"""工作台只消费本地舆情、新闻和行业入选条目。"""
import json
import re
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from scripts.desk import build


class DeskTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.db = self.root / "酒讯 ? #.sqlite3"
        with closing(sqlite3.connect(self.db)) as db:
            db.executescript("""
                CREATE TABLE stories(day, section, position, body, url);
                CREATE TABLE story_tags(day, section, position, kind, tag);
            """)

    def read(self, path):
        text = path.read_text(encoding="utf-8")
        data = re.search(r'<script id="data" type="application/json">(.*?)</script>', text, re.S)[1]
        return json.loads(data), text

    def test_snapshot(self):
        url = "https://example.org/story?a=5&x=b"
        with closing(sqlite3.connect(self.db)) as db, db:
            db.executemany("INSERT INTO stories VALUES (?,?,?,?,?)", [
                ("2026-12-29", "stocks", 1, "行情", url),
                ("2026-12-29", "prices", 2, "酒价", url),
                ("2026-12-29", "peers", 1, "同一来源，保留选稿", url),
                ("2026-12-29", "news", 2, "未命中标签", url),
                ("2026-12-29", "news", 3, "无有效链接", None),
                ("2026-12-27", "risks", 1, "渠道", url),
            ])
            db.executemany("INSERT INTO story_tags VALUES (?,?,?,?,?)", [
                ("2026-12-27", "risks", 1, "topic", "渠道"),
                ("2026-12-27", "risks", 1, "company", "茅台"),
                ("2026-12-27", "risks", 1, "company", "茅台"),
            ])
        before = self.db.read_bytes()
        out = build(self.db)
        self.assertEqual(out, self.root / "desk.html")
        data, page = self.read(out)
        self.assertEqual([s["section"] for s in data], ["news", "peers", "risks"])
        self.assertEqual(data[0]["topic"], [])
        self.assertEqual(data[2]["company"], ["茅台"])
        self.assertEqual(data[2]["topic"], ["渠道"])
        self.assertEqual(data[2]["url"], url)
        self.assertEqual(build(self.db, self.root / "reports" / "index.html").read_text(), page)
        self.assertEqual(self.db.read_bytes(), before)

    def test_escaped_payload_and_sources(self):
        trap = "</script><img src=x onerror=alert(1)>"
        with closing(sqlite3.connect(self.db)) as db, db:
            for i, link in enumerate(["javascript:alert(1)", "https://test@host/", "https://x:bad/",
                                      "http://[", "file:///local-only.html", "https://example.com/a"]):
                db.execute("INSERT INTO stories VALUES (?,?,?,?,?)", ("2026-12-30", "news", i, trap, link))
        data, page = self.read(build(self.db))
        self.assertEqual(len(data), 1)
        self.assertEqual(data[0]["body"], trap)
        self.assertNotIn(trap, page)
        self.assertNotRegex(page, r'<(?:script|img|iframe|link)\b[^>]* (?:src|href)=')

    def test_empty_and_unavailable(self):
        out = build(self.db)
        self.assertEqual(self.read(out)[0], [])
        with self.assertRaises(ValueError):
            build(self.db, self.db)
        previous = out.read_bytes()
        self.db.unlink()
        with self.assertRaises(sqlite3.OperationalError):
            build(self.db)
        self.assertFalse(self.db.exists())
        self.assertEqual(out.read_bytes(), previous)
