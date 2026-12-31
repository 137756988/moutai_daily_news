#!/usr/bin/env python3
"""发布北京时间当日酒讯，同一份定稿生成纯文本和独立网页，并核对公开入口。"""
import argparse
import base64
import datetime
import json
import re
import sqlite3
import subprocess
import sys
import time
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import urlopen

if __package__:
    from .render_html import render
else:
    from render_html import render

ROOT = Path(__file__).resolve().parent.parent
README = ROOT / "README.md"
DAILY = ROOT / "daily"
START = "<!-- DRAFT:START -->"
END = "<!-- DRAFT:END -->"
NAME = "i茅台内参"
LEGACY_NAMES = ("今日酒讯",)
RENAMED = datetime.date(2026, 12, 31)
SUMMARY_HEAD = "【🧭 i茅台研判】"
DISCLAIMER = "📢 声明：本内参内容由AI自动采集网络公开信息总结生成，仅供参考，不构成投资建议，请以官方发布为准。"
TITLE_RE = re.compile(rf"📡 {NAME} \| 🗓 (\d{{4}})年(\d{{2}})月(\d{{2}})日（周([一二三四五六日])）")
WEEKDAYS = "一二三四五六日"
BEIJING = datetime.timezone(datetime.timedelta(hours=8))
API = "https://api.github.com/repos/137756988/moutai_daily_news"
COMMITS = f"{API}/commits"


def fail(msg: str) -> None:
    print(f"[publish] 失败：{msg}", file=sys.stderr)
    sys.exit(1)


def validation_lines(text: str) -> list[str]:
    # 仅在校验副本中兼容 emoji 显示差异和旧版标题分隔线，发布仍使用原文。
    return [re.sub(r"^━━━ ([一二三四五]、.+) ━━━$", r"\1", line)
            for line in text.replace("\ufe0f", "").splitlines()]


def validate(draft: str, today: datetime.date) -> None:
    lines = validation_lines(draft)
    if not lines:
        fail("成稿为空")
    m = TITLE_RE.fullmatch(lines[0])
    if not m:
        fail(f"首行应为「📡 {NAME} | 🗓️ YYYY年MM月DD日（周X）」")
    try:
        date = datetime.date(*map(int, m.groups()[:3]))
    except ValueError:
        fail("标题日期无效")
    if date != today:
        fail(f"标题日期 {date} 与北京时间今天 {today} 不符")
    if WEEKDAYS[date.weekday()] != m[4]:
        fail(f"星期不符：{date} 是周{WEEKDAYS[date.weekday()]}")
    if len(lines) < 2 or lines[1] != DISCLAIMER:
        fail(f"标题下一行应为声明：「{DISCLAIMER}」")
    if any(s in draft for s in ("```", START, END, "<原始URL>", "HH:MM", "<第1行：", "暂无今日成稿")):
        fail("成稿含占位文字、代码围栏或 README 控制标记")

    template = validation_lines((ROOT / "template/layout.txt").read_text(encoding="utf-8"))
    heading = re.compile(r"^[一二三四五]、")
    headings = [line for line in template if heading.match(line)]
    positions = [i for i, line in enumerate(lines) if heading.match(line) or line.startswith("━━━")]
    if len(headings) != 5 or [lines[i] for i in positions] != headings:
        fail("五个板块的标题或顺序与 template/layout.txt 不符")
    summary = [line for line in lines[2:positions[0]] if line.strip()]
    prefixes = [line.split("<", 1)[0] for line in template if "<第" in line]
    if (len(summary) != 6 or summary[0] != SUMMARY_HEAD or len(prefixes) != 5
            or any(not line.startswith(prefix) or not line[len(prefix):].strip()
                   for prefix, line in zip(prefixes, summary[1:]))):
        fail("请按模板保留i茅台研判标题及五行研判")
    # 只检查酒价研判和正文，避免将其他新闻的原始统计或网址误判为酒价合计。
    for line in [summary[2], *lines[positions[1]+1:positions[2]]]:
        compact = "".join(line.split())
        if not compact.startswith(("https://", "http://")) and re.search(
                r"合计|总计|总价|总额|加总|各(?:取|买)?[一1]瓶|(?:[款档]|单品|高端|中端)共(?:上?涨|下?跌|计)\d+元", compact):
            fail("酒价只列单品价格和涨跌分布，请删除整体或分档合计")
    urls = [line.strip() for line in lines if line.strip().startswith(("http://", "https://"))]
    if len(urls) != len(set(urls)):
        fail("正文中有重复来源链接")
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


def verify_public(filename: str, expected: bytes, webpage: bytes = None) -> None:
    """按大圆实际读取的路径和字段回读。GitHub 会省略提交消息最后的换行。"""
    url = f"{COMMITS}?path=daily/{filename}&per_page=1"
    for attempt in range(3):
        try:
            with urlopen(url, timeout=12) as response:
                data = json.load(response)
            if not isinstance(data, list) or len(data) != 1:
                raise ValueError("未找到该文件的唯一最新提交")
            message = data[0]["commit"]["message"]
            if not isinstance(message, str):
                raise ValueError("未取得提交说明")
            subject, separator, body = message.partition("\n\n")
            if re.fullmatch(r"\d{4}-\d{2}-\d{2}\.txt", filename):
                date = datetime.date.fromisoformat(filename[:-4])
                names = (NAME,) if date >= RENAMED else (NAME, *LEGACY_NAMES)
                if subject not in {f"brief: {date} {name}成稿" for name in names}:
                    raise ValueError("最新提交标题与该期成稿不符")
            if not subject or not separator or (body.rstrip("\n") + "\n").encode("utf-8") != expected:
                raise ValueError("最新提交正文与本地文件不一致")
            if webpage is not None:
                for name in (Path(filename).with_suffix(".html").name, "latest.html"):
                    with urlopen(f"{API}/contents/daily/{name}?ref=main", timeout=15) as response:
                        file = json.load(response)
                    if file["encoding"] != "base64" or base64.b64decode(file["content"]) != webpage:
                        raise ValueError(f"{name} 与本地网页不一致")
                print("[publish] 已回读并核对当期 HTML 和 latest.html")
            print(f"[publish] GitHub API 正文已核对 {url}")
            return
        except (OSError, HTTPException, KeyError, TypeError, ValueError) as exc:
            if attempt == 2 or (isinstance(exc, HTTPError) and exc.code in (401, 403, 429)):
                fail(f"公开入口未通过核对：{exc}。请勿转发，用 --verify-only 复查。已推送的内容不会回滚。")
            print(f"[publish] 公开入口暂未就绪，稍后重试：{exc}", file=sys.stderr)
            time.sleep(3 * (attempt + 1))


def git(*args: str) -> str:
    return subprocess.check_output(["git", "-C", str(ROOT), *args], text=True).strip()


def commit_files(paths: list[str], subject: str, payload: bytes) -> None:
    # 大圆能读取 GitHub 提交列表中的明文。由同一份字节内容生成文件和提交正文。
    git("add", "--", *paths)
    if not git("diff", "--cached", "--name-only", "--", *paths):
        print("[publish] 内容无变化，无需提交")
        return
    subprocess.run(
        ["git", "-C", str(ROOT), "commit", "--only", "--cleanup=verbatim", "-F", "-", "--", *paths],
        input=(subject + "\n\n").encode("utf-8") + payload, check=True,
    )


def refresh_local() -> None:
    """公开成稿已回读通过后单独更新本地分析文件。失败不重发已公开的正文。"""
    try:
        if __package__:
            from .archive import rebuild
            from .desk import build
        else:
            from archive import rebuild
            from desk import build
        database = rebuild(root=ROOT)
        workspace = build(database)
        print(f"[publish] 本地分析库和工作台已更新 {database.name}、{workspace.name}")
    except (OSError, sqlite3.Error, ValueError, KeyError, IndexError, TypeError, ImportError) as exc:
        print(f"[publish] 远端酒讯已发布，本地分析文件未全部更新，请单独检查，不要重发。{exc}",
              file=sys.stderr)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("draft", help="成稿纯文本文件")
    ap.add_argument("--html-only", action="store_true", help="仅从已存档的今日纯文本补齐网页，不改变纯文本提交")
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
    if args.html_only and (not txt.is_file() or txt.read_bytes() != payload):
        fail("补网页时请使用与已存档的今日 txt 完全一致的原文")
    try:
        webpage = render(draft).encode("utf-8")
    except ValueError as exc:
        fail(f"生成 HTML 失败：{exc}")
    if args.verify_only:
        verify_public(txt.name, payload, webpage)
        return

    if not args.no_commit and git("branch", "--show-current") != "main":
        fail("请在 main 分支发布")
    DAILY.mkdir(exist_ok=True)
    documents = []
    if not args.html_only:
        replace_readme(draft, now)
        documents = [txt, DAILY / "latest.md", DAILY / f"{date}.md"]
        for path in documents:
            path.write_bytes(payload)
        documents.append(README)
    for path in (DAILY / f"{date}.html", DAILY / "latest.html"):
        path.write_bytes(webpage)
        documents.append(path)
    paths = [str(path.relative_to(ROOT)) for path in documents]
    print("[publish] 已写入 " + "、".join(paths))
    if args.no_commit:
        return

    if args.html_only:
        commit_files(paths, f"web: {date} {NAME}网页版", b"")
    else:
        commit_files(paths, f"brief: {date} {NAME}成稿", payload)
    if not args.no_push:
        git("push", "origin", "main")
        print("[publish] 已推送 origin/main")
        verify_public(txt.name, payload, webpage)
        refresh_local()


if __name__ == "__main__":
    main()
