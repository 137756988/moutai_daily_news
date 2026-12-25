#!/usr/bin/env python3
"""发布当日「今日酒讯」成稿到 GitHub 仓库。

用法：
    python3 scripts/publish.py <成稿文件> [--no-push] [--date YYYY-MM-DD]

动作：
1. 校验成稿首行标题格式与日期（📡 今日酒讯 | 🗓️ YYYY年MM月DD日（周X））；
2. 替换 README 顶部 <!-- DRAFT:START --> ... <!-- DRAFT:END --> 之间的代码块；
3. 写入 daily/latest.md 与 daily/YYYY-MM-DD.md；
4. git add + commit + push（--no-push 时只提交不推送）。
"""
import argparse
import datetime
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
README = ROOT / "README.md"
DAILY = ROOT / "daily"
START = "<!-- DRAFT:START -->"
END = "<!-- DRAFT:END -->"
TITLE_RE = re.compile(r"^📡 今日酒讯 \| 🗓️ (\d{4})年(\d{2})月(\d{2})日（周([一二三四五六日])）$")
WEEKDAYS = "一二三四五六日"


def fail(msg: str) -> None:
    print(f"[publish] 失败：{msg}", file=sys.stderr)
    sys.exit(1)


def validate(draft: str) -> tuple[str, str]:
    lines = draft.splitlines()
    if not lines:
        fail("成稿为空")
    title = lines[0].strip()
    m = TITLE_RE.match(title)
    if not m:
        fail(f"标题格式不符：{title!r}（应为「📡 今日酒讯 | 🗓️ YYYY年MM月DD日（周X）」）")
    y, mo, d, wd = int(m.group(1)), int(m.group(2)), int(m.group(3)), m.group(4)
    date = datetime.date(y, mo, d)
    actual_wd = WEEKDAYS[date.weekday()]
    if actual_wd != wd:
        fail(f"星期不符：{date} 是周{actual_wd}，标题写的是周{wd}")
    if "```" in draft:
        fail("成稿内不能包含 ``` 代码围栏")
    return date.isoformat(), title


def replace_readme(draft: str, date: str, now: str) -> None:
    text = README.read_text(encoding="utf-8")
    if START not in text or END not in text:
        fail("README 缺少 DRAFT 标记")
    pattern = re.compile(re.escape(START) + r".*?" + re.escape(END), re.S)
    block = f"{START}\n```text\n{draft.rstrip()}\n```\n{END}"
    text = pattern.sub(lambda _: block, text, count=1)
    text = re.sub(r"最后更新：.*", f"最后更新：{now}", text, count=1)
    README.write_text(text, encoding="utf-8")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("draft", help="成稿纯文本文件")
    ap.add_argument("--no-push", action="store_true", help="只提交不推送")
    ap.add_argument("--no-commit", action="store_true", help="只改文件不提交")
    args = ap.parse_args()

    draft_path = Path(args.draft).expanduser()
    if not draft_path.is_file():
        fail(f"找不到成稿文件：{draft_path}")
    draft = draft_path.read_text(encoding="utf-8").strip()
    date, title = validate(draft)

    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    replace_readme(draft, date, now)
    DAILY.mkdir(exist_ok=True)
    (DAILY / "latest.md").write_text(draft + "\n", encoding="utf-8")
    (DAILY / f"{date}.md").write_text(draft + "\n", encoding="utf-8")
    print(f"[publish] 已写入 README 今日成稿区 / daily/latest.md / daily/{date}.md")

    if args.no_commit:
        return
    subprocess.run(["git", "-C", str(ROOT), "add", "README.md", "daily"], check=True)
    r = subprocess.run(
        ["git", "-C", str(ROOT), "diff", "--cached", "--quiet"],
        check=False,
    )
    if r.returncode == 0:
        print("[publish] 内容无变化，无需提交")
        return
    subprocess.run(
        ["git", "-C", str(ROOT), "commit", "-m", f"brief: {date} 今日酒讯成稿"],
        check=True,
    )
    if not args.no_push:
        subprocess.run(["git", "-C", str(ROOT), "push", "origin", "main"], check=True)
        print("[publish] 已推送 origin/main")
    else:
        print("[publish] 已提交（未推送）")


if __name__ == "__main__":
    main()
