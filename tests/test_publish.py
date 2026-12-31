"""在临时目录中验证本地发布，不连接远端。"""
import datetime as dt
import io
import itertools
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from scripts import publish as publisher

ROOT = Path(__file__).resolve().parents[1]
BEIJING = dt.timezone(dt.timedelta(hours=8))
WEEK = "一二三四五六日"


def make_draft(day):
    text = (ROOT / "template/layout.txt").read_text(encoding="utf-8")
    text = text.replace("YYYY年MM月DD日（周X）", f"{day:%Y年%m月%d日}（周{WEEK[day.weekday()]}）")
    text = re.sub(r"<第([1-5])行：[^>]+>", r"第\1项研判，保留原文。", text)
    entries, links = itertools.count(1), itertools.count(1)
    text = re.sub("……", lambda _: f"第{next(entries)}条内容。", text)
    text = re.sub("<原始URL>", lambda _: f"https://example.org/{next(links)}?a=1&b=2", text)
    text = text.replace("媒体A、媒体B、媒体C", "example.org")
    return text.replace("YYYY-MM-DD HH:MM", f"{day} 00:00").rstrip() + "\n"


class PublishTests(unittest.TestCase):
    def setUp(self):
        self.today = dt.datetime.now(BEIJING).date()
        self.draft = make_draft(self.today)

    def publish(self, text):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        for name in ("scripts/history.py", "scripts/trends.py", "template/trends.css", "template/trends.js",
                     "scripts/publish.py", "scripts/render_html.py", "scripts/metrics.py",
                     "README.md", "template/layout.txt", "template/brief.html", "template/cover.webp"):
            (root / name).parent.mkdir(exist_ok=True)
            shutil.copyfile(ROOT / name, root / name)
        (root / "draft.txt").write_text(text, encoding="utf-8")
        result = subprocess.run(
            [sys.executable, "scripts/publish.py", "draft.txt", "--no-commit"],
            cwd=root, capture_output=True, text=True, timeout=10,
        )
        return root, result

    def test_preserves_text(self):
        root, result = self.publish(self.draft)
        self.assertEqual(result.returncode, 0, result.stderr)
        for name in (f"{self.today}.txt", f"{self.today}.md", "latest.md"):
            self.assertEqual((root / "daily" / name).read_bytes(), self.draft.encode())
        page = (root / "daily/latest.html").read_bytes()
        self.assertEqual((root / "daily" / f"{self.today}.html").read_bytes(), page)
        self.assertEqual(page.count(b'class="source"'), 15)
        self.assertEqual(page.count(b'data:image/webp;base64,'), 1)
        self.assertEqual(self.draft.splitlines()[1], "📢 声明：本内参内容由AI自动采集网络公开信息总结生成，仅供参考。")
        self.assertIn(b"example.org/1?a=1&amp;b=2", page)
        readme = (root / "README.md").read_text(encoding="utf-8")
        self.assertIn("<!-- DRAFT:START -->\n```text\n" + self.draft + "```\n<!-- DRAFT:END -->", readme)

    def test_backfill_preserves_draft(self):
        root, result = self.publish(self.draft)
        self.assertEqual(result.returncode, 0, result.stderr)
        date_file = root / "daily" / f"{self.today}.html"
        backup = date_file.read_bytes()
        date_file.unlink()
        (root / "README.md").write_text("untouched")
        cmd = [sys.executable, "scripts/publish.py", "draft.txt", "--html-only", "--no-commit"]
        subprocess.run(cmd, cwd=root, capture_output=True, check=True)
        self.assertEqual(date_file.read_bytes(), backup)
        self.assertEqual((root / "README.md").read_text(), "untouched")
        (root / "draft.txt").write_text(self.draft.replace("保留原文", "有变动"))
        self.assertNotEqual(subprocess.run(cmd, cwd=root, capture_output=True).returncode, 0)
        self.assertEqual((root / "daily" / f"{self.today}.txt").read_bytes(), self.draft.encode())

    def test_plain_and_legacy_headings_preserve_original(self):
        plain = self.draft.replace("\ufe0f", "")
        legacy = re.sub(r"^([一二三四五]、.+)$", r"━━━ \1 ━━━", self.draft, flags=re.M)
        for draft in (plain, legacy):
            with self.subTest(header=draft.splitlines()[9]):
                root, result = self.publish(draft)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual((root / "daily/latest.md").read_bytes(), draft.encode())

    def test_rejects_before_writing(self):
        weekday = self.today.weekday()
        bad = {
            "研判含分档总价": self.draft.replace("终端酒价方面，", "终端酒价方面，高端总价跌5元。"),
            "正文含合计": self.draft.replace("第4条内容。", "12款单品合计10000元。"),
            "正文含合计变动": self.draft.replace("第5条内容。", "次高端4款共跌12元。"),
            "缺声明": re.sub(r"^📢 声明：.*\n", "", self.draft, count=1, flags=re.M),
            "改写声明": self.draft.replace("仅供参考。", "仅供参考，附加文字。"),
            "旧稿": make_draft(self.today - dt.timedelta(days=1)),
            "星期不符": self.draft.replace(f"周{WEEK[weekday]}", f"周{WEEK[(weekday+1)%7]}"),
            "缺一行研判": re.sub(r"📈 股市方面，.*\n", "", self.draft),
            "缺末条": re.sub(r"3\. 📱 .*\n", "", self.draft),
            "截止日期错误": self.draft.replace(str(self.today), "2001-01-01"),
            "缺第三板块": re.sub(r"三、.*?(?=四、)", "", self.draft, flags=re.S),
            "板块错序": self.draft.replace("一、📈", "二、📈"),
            "链接重复": self.draft.replace("example.org/2?", "example.org/1?"),
            "末行截断": self.draft.rstrip()[:-3],
            "链接占位": re.sub(r"https://\S+", "<原始URL>", self.draft, count=1),
        }
        for case, draft in bad.items():
            with self.subTest(case=case):
                root, result = self.publish(draft)
                self.assertNotEqual(result.returncode, 0)
                self.assertNotIn("Traceback", result.stderr)
                self.assertEqual((root / "README.md").read_bytes(), (ROOT / "README.md").read_bytes())
                self.assertFalse(list((root / "daily").glob("*")))

    def test_commit_contains_exact_body(self):
        root, _ = self.publish(self.draft)
        subprocess.run(["git", "init", "-q", "-b", "main"], cwd=root, check=True)
        with patch.object(publisher, "ROOT", root):
            publisher.git("config", "user.name", "Test")
            publisher.git("config", "user.email", "test@example.org")
            publisher.git("add", "draft.txt")
            path = f"daily/{self.today}.txt"
            publisher.commit_files([path], "brief: 测试", self.draft.encode())
            self.assertEqual(publisher.git("log", "-1", "--format=%B"), "brief: 测试\n\n" + self.draft.rstrip())
            self.assertEqual(publisher.git("diff", "--cached", "--name-only"), "draft.txt")

    @patch.object(publisher.time, "sleep")
    def test_public_verification(self, sleep):
        expected = self.draft.encode()
        filename = f"{self.today}.txt"
        message = f"brief: {self.today} i茅台内参成稿\n\n" + self.draft.rstrip()

        def response(msg):
            return io.BytesIO(json.dumps([{"commit": {"message": msg}}]).encode())

        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            with patch.object(publisher, "urlopen", side_effect=[OSError("offline"), io.BytesIO(b"[]"), response(message)]) as get:
                publisher.verify_public(filename, expected)
                self.assertEqual(get.call_count, 3)
                self.assertEqual(get.call_args.args[0], publisher.COMMITS + f"?path=daily/{filename}&per_page=1")
                self.assertEqual(sleep.call_count, 2)
            for invalid in (message[:-5], message + " stale", "标题", "错误" + message, None):
                with patch.object(publisher, "urlopen", side_effect=lambda *a, **kw: response(invalid)):
                    with self.assertRaises(SystemExit):
                        publisher.verify_public(filename, expected)
            with patch.object(publisher, "urlopen", side_effect=OSError("offline")):
                with self.assertRaises(SystemExit):
                    publisher.verify_public(filename, expected)


if __name__ == "__main__":
    unittest.main()
