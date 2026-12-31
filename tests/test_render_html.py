"""独立网页应完整保留本期原文、数据和可核对的原始地址。"""
import base64
import html
import io
import json
import re
import unittest
from pathlib import Path
from unittest.mock import patch
from contextlib import redirect_stdout, redirect_stderr

from scripts import publish
from scripts.render_html import render

SAMPLE = Path(__file__).resolve().parents[1] / "daily/2026-12-28.txt"


class HtmlTests(unittest.TestCase):
    def setUp(self):
        self.text = SAMPLE.read_text(encoding="utf-8").rstrip("\n")

    def test_article_and_charts(self):
        output = render(self.text)
        self.assertEqual(output, render(self.text))
        self.assertEqual(output.count('class="bar-row '), 18)
        self.assertEqual(output.count('<section class="section"'), 5)
        self.assertIn("12月25日收盘", output)
        self.assertIn("09:18 更新", output)
        self.assertIn('<dl class="stats s3">', output)
        self.assertEqual(output.count('<dt>'), 3)
        self.assertIn('4<small>涨</small>', output)
        self.assertIn('8<small>跌</small>', output)
        self.assertNotRegex(output, r"合计|总价|各一瓶|10,?419|下跌26元|-26 元")
        raw = re.search(r'<textarea readonly id="original">(.*?)</textarea>', output, re.S)[1]
        self.assertEqual(html.unescape(raw), self.text)
        links = re.findall(r'<a class="source" href="([^"]+)"[^>]*>.*?<span>(.*?)</span></a>', output)
        self.assertEqual([(html.unescape(a), html.unescape(b)) for a, b in links],
                         [(u, u) for u in self.text.splitlines() if u.startswith("http")])
        self.assertNotRegex(output, r'<(?:script|iframe)\b[^>]* src=')

    def test_cover_embedded_once_for_offline_reading(self):
        output = render(self.text)
        self.assertEqual(output.count("<img "), 1)
        match = re.search(r'<img [^>]*src="data:image/webp;base64,([^"]+)"', output)
        self.assertIsNotNone(match)
        image = base64.b64decode(match[1], validate=True)
        self.assertEqual(image[8:12], b"WEBP")
        self.assertEqual(image, (SAMPLE.parents[1] / "template/cover.webp").read_bytes())
        # The GitHub contents API used by verify_public returns inline data up to 1 MiB.
        self.assertLess(len(output.encode()), 1024 * 1024)

    def test_disclaimer_shown_only_when_present(self):
        notice = "📢 声明：本内参内容由AI自动采集网络公开信息总结生成，仅供参考。"
        self.assertNotIn('class="disclaimer"', render(self.text))
        new = (self.text.replace("【🧭 今日AI研判】", "【🧭 i茅台研判】")
               .replace("二、💰 今日酒价", "二、💰 终端酒价")
               .replace("\n\n【🧭 i茅台研判】", "\n" + notice + "\n\n【🧭 i茅台研判】", 1))
        out = render(new)
        self.assertIn('<p class="disclaimer">' + notice + "</p>", out)
        self.assertEqual(out.count('class="source"'), 15)
        self.assertEqual(out.count('class="bar-row '), 18)

    def test_missing_or_conflicting_data(self):
        broken = self.text.replace('四涨八跌', '三涨九跌').replace('12月25日收盘，', '12月24日收盘，', 1)
        result = render(broken)
        self.assertNotIn('<figure', result)
        self.assertNotIn('<dl class="stats', result)
        self.assertEqual(result.count('class="source"'), 15)
        self.assertIn("三涨九跌", result)

    def test_escape_and_missing_link(self):
        trap = '</textarea><script>alert(1)</script>'
        self.assertNotIn(trap, render(self.text.replace("股市方面，", "股市方面，" + trap)))
        missing = re.sub(r'^https://.*$', '', self.text, count=1, flags=re.M)
        with self.assertRaisesRegex(ValueError, "原始网址"):
            render(missing)
        fallback = re.sub(r'^1\. .*$', '1. 当日无更新，抓取异常，未能核实。', missing, count=1, flags=re.M)
        self.assertEqual(render(fallback).count('class="source"'), 14)

    @patch.object(publish.time, "sleep")
    def test_remote_pages_must_both_match(self, sleep):
        message = "brief: 2026-12-28 今日酒讯成稿\n\n" + self.text
        page = render(self.text).encode()
        data = {"encoding": "base64", "content": base64.b64encode(page).decode()}
        stale = dict(data, content="b2xk")
        for second in [data, stale]:
            def fetch(url, timeout):
                content = ([{"commit": {"message": message}}] if "commits?" in url
                           else second if "latest.html" in url else data)
                return io.BytesIO(json.dumps(content).encode())
            with patch.object(publish, "urlopen", side_effect=fetch) as get, \
                    redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                args = (SAMPLE.name, (self.text + "\n").encode(), page)
                if second is data:
                    publish.verify_public(*args)
                    self.assertEqual(get.call_count, 3)
                else:
                    with self.assertRaises(SystemExit):
                        publish.verify_public(*args)
