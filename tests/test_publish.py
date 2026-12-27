"""在临时目录中验证本地发布，不连接远端。"""
import datetime as dt
import itertools
import io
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
        for name in ("scripts/publish.py", "README.md", "template/layout.txt"):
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
        readme = (root / "README.md").read_text(encoding="utf-8")
        self.assertIn("<!-- DRAFT:START -->\n```text\n" + self.draft + "```\n<!-- DRAFT:END -->", readme)

    def test_rejects_before_writing(self):
        weekday = self.today.weekday()
        bad = {
            "旧稿": make_draft(self.today - dt.timedelta(days=1)),
            "星期不符": self.draft.replace(f"周{WEEK[weekday]}", f"周{WEEK[(weekday+1)%7]}"),
            "缺一行研判": re.sub(r"📈 股市方面，.*\n", "", self.draft),
            "缺末条": re.sub(r"3\. 📱 .*\n", "", self.draft),
            "截止日期错误": self.draft.replace(str(self.today), "2001-01-01"),
            "缺第三板块": re.sub(r"━━━ 三、.*?(?=━━━ 四、)", "", self.draft, flags=re.S),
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

    @patch.object(publisher.time, "sleep")
    def test_public_verification(self, sleep):
        expected = self.draft.encode()
        filename = f"{self.today}.txt"

        def response(body):
            result = io.BytesIO(body)
            result.status = 200
            return result

        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            with patch.object(publisher, "urlopen", side_effect=[response(expected), response(expected)]) as get:
                publisher.verify_public(filename, expected)
                self.assertEqual([call.args[0] for call in get.call_args_list],
                                 [base + filename for base in publisher.ENDPOINTS])
            with patch.object(publisher, "urlopen", side_effect=[OSError("offline"), response(expected), response(expected)]):
                publisher.verify_public(filename, expected)
                sleep.assert_called_once_with(3)
            with patch.object(publisher, "urlopen", side_effect=[OSError(), OSError(), response(expected)]):
                publisher.verify_public(filename, expected)
            with patch.object(publisher, "urlopen", side_effect=OSError("offline")):
                with self.assertRaises(SystemExit):
                    publisher.verify_public(filename, expected)
            for error in (response(expected[:-5]), response(expected + b"stale")):
                with patch.object(publisher, "urlopen", side_effect=[error, response(expected)]) as get:
                    with self.assertRaises(SystemExit):
                        publisher.verify_public(filename, expected)
                    self.assertEqual(get.call_count, 2)


if __name__ == "__main__":
    unittest.main()
