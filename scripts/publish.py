#!/usr/bin/env python3
"""发布北京时间当日酒讯，按日生成纯文本，并核对公开入口。"""
import argparse
import datetime
import re
import subprocess
import sys
import time
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parent.parent
README = ROOT / "README.md"
DAILY = ROOT / "daily"
START = "<!-- DRAFT:START -->"
END = "<!-- DRAFT:END -->"
TITLE_RE = re.compile(r"📡 今日酒讯 \| 🗓️ (\d{4})年(\d{2})月(\d{2})日（周([一二三四五六日])）")
WEEKDAYS = "一二三四五六日"
BEIJING = datetime.timezone(datetime.timedelta(hours=8))
ENDPOINTS = (
    "https://raw.githubusercontent.com/137756988/moutai_daily_news/main/daily/",
    "https://cdn.jsdelivr.net/gh/137756988/moutai_daily_news@main/daily/",
)


def fail(msg: str) -> None:
    print(f"[publish] 失败：{msg}", file=sys.stderr)
    sys.exit(1)


def validate(draft: str, today: datetime.date) -> None:
    lines = draft.splitlines()
    if not lines:
        fail("成稿为空")
    m = TITLE_RE.fullmatch(lines[0])
    if not m:
        fail("首行应为「📡 今日酒讯 | 🗓️ YYYY年MM月DD日（周X）」")
    try:
        date = datetime.date(*map(int, m.groups()[:3]))
    except ValueError:
        fail("标题日期无效")
    if date != today:
        fail(f"标题日期 {date} 与北京时间今天 {today} 不符")
    if WEEKDAYS[date.weekday()] != m[4]:
        fail(f"星期不符：{date} 是周{WEEKDAYS[date.weekday()]}")
    if any(s in draft for s in ("```", START, END, "<原始URL>", "HH:MM", "<第1行：", "暂无今日成稿")):
        fail("成稿含占位文字、代码围栏或 README 控制标记")

    template = (ROOT / "template/layout.txt").read_text(encoding="utf-8").splitlines()
    headings = [line for line in template if line.startswith("━━━")]
    positions = [i for i, line in enumerate(lines) if line.startswith("━━━")]
    if len(headings) != 5 or [lines[i] for i in positions] != headings:
        fail("五个板块的标题或顺序与 template/layout.txt 不符")
    summary = [line for line in lines[1:positions[0]] if line.strip()]
    prefixes = [line.split("<", 1)[0] for line in template if "<第" in line]
    if (len(summary) != 6 or summary[0] != "【🧭 今日AI研判】" or len(prefixes) != 5
            or any(not line.startswith(prefix) or not line[len(prefix):].strip()
                   for prefix, line in zip(prefixes, summary[1:]))):
        fail("请按模板保留今日AI研判标题及五行研判")
    for start, end in zip(positions, positions[1:] + [len(lines) - 1]):
        numbers = [match[1] for line in lines[start + 1:end]
                   if (match := re.match(r"^(\d+)\.\s+\S", line))]
        if numbers != ["1", "2", "3"]:
            fail(f"{lines[start]} 应有 1. 2. 3. 三条完整条目")
    if not re.fullmatch(rf"📌 来源：\S.* \| ⏰ 数据截至 {date} (?:[01]\d|2[0-3]):[0-5]\d", lines[-1]):
        fail("末行须有来源和当日截止时间，格式见 template/layout.txt")


def replace_readme(draft: str, now: datetime.datetime) -> None:
    text = README.read_text(encoding="utf-8")
    if text.count(START) != 1 or text.count(END) != 1 or text.index(START) > text.index(END):
        fail("README 的 DRAFT 标记缺失、重复或顺序错误")
    before, rest = text.split(START)
    after = rest.split(END)[1]
    before = re.sub(r"最后更新：.*", f"最后更新：{now:%Y-%m-%d %H:%M}（北京时间）", before, count=1)
    block = f"{START}\n```text\n{draft}\n```\n{END}"
    README.write_text(before + block + after, encoding="utf-8")


def read_public(url: str, limit: int) -> bytes:
    """推送后可能短暂出现 404、网关错误或连接超时，只对这些情况重试一次。"""
    for attempt in range(2):
        try:
            with urlopen(url, timeout=10) as response:
                if response.status != 200:
                    raise HTTPException(f"HTTP {response.status}")
                return response.read(limit)
        except (OSError, HTTPException) as exc:
            if attempt or (isinstance(exc, HTTPError) and exc.code < 500 and exc.code != 404):
                raise
            print(f"[publish] {url} 暂时无法读取，3 秒后重试：{exc}", file=sys.stderr)
            time.sleep(3)


def verify_public(filename: str, expected: bytes) -> None:
    """这里只验证发布机到公开入口。大圆侧需独立试读。"""
    matched = 0
    mismatch = False
    for base in ENDPOINTS:
        url = base + filename
        try:
            if read_public(url, len(expected) + 1) != expected:
                mismatch = True
                print(f"[publish] {url} 返回内容与本地不一致", file=sys.stderr)
            else:
                matched += 1
                print(f"[publish] 公开内容一致 {url}")
        except (OSError, HTTPException) as exc:
            print(f"[publish] {url} 无法核对：{exc}", file=sys.stderr)
    if mismatch or not matched:
        fail("内容不一致或两个入口均不可用，请勿转发。用 --verify-only 复查，已推送的内容不会回滚。")
    if matched < len(ENDPOINTS):
        print("[publish] 警告：仅一个入口核对通过，请使用上方内容一致的地址。", file=sys.stderr)


def git(*args: str) -> str:
    return subprocess.check_output(["git", "-C", str(ROOT), *args], text=True).strip()


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("draft", help="成稿纯文本文件")
    flags = ap.add_mutually_exclusive_group()
    flags.add_argument("--no-push", action="store_true", help="只提交不推送")
    flags.add_argument("--no-commit", action="store_true", help="只改文件不提交")
    flags.add_argument("--verify-only", action="store_true", help="只比较成稿与公开入口，不写入或提交")
    args = ap.parse_args()

    draft_path = Path(args.draft).expanduser()
    if not draft_path.is_file():
        fail(f"找不到成稿文件：{draft_path}")
    draft = draft_path.read_text(encoding="utf-8-sig").strip("\n")
    now = datetime.datetime.now(BEIJING)
    date = now.date()
    validate(draft, date)
    payload = (draft + "\n").encode("utf-8")
    txt = DAILY / f"{date}.txt"
    if args.verify_only:
        verify_public(txt.name, payload)
        return

    if not args.no_commit and git("branch", "--show-current") != "main":
        fail("请在 main 分支发布")
    replace_readme(draft, now)
    DAILY.mkdir(exist_ok=True)
    outputs = [txt, DAILY / "latest.md", DAILY / f"{date}.md"]
    for path in outputs:
        path.write_bytes(payload)
    print(f"[publish] 已写入 daily/{txt.name}、README 与 Markdown 归档")
    if args.no_commit:
        return

    paths = [str(path.relative_to(ROOT)) for path in [README, *outputs]]
    git("add", "--", *paths)
    if git("diff", "--cached", "--name-only", "--", *paths):
        print(git("commit", "--only", "-m", f"brief: {date} 今日酒讯成稿", "--", *paths))
    else:
        print("[publish] 内容无变化，无需提交")
    if not args.no_push:
        git("push", "origin", "main")
        print("[publish] 已推送 origin/main")
        verify_public(txt.name, payload)


if __name__ == "__main__":
    main()
