"""从本地 SQLite 归档生成单文件舆情工作台。仅访问当前快照，不启动服务。"""
import argparse
import json
import sqlite3
import tempfile
from contextlib import closing
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
DATABASE = ROOT / "local/jiuxun.sqlite3"
TEMPLATE = ROOT / "template/desk.html"


def valid_source(url):
    if not url or "\\" in url or any(c.isspace() or ord(c) < 32 for c in url):
        return False
    try:
        parts = urlsplit(url)
        return (parts.scheme in {"https", "http"} and parts.hostname
                and parts.username is None and parts.port != 0)
    except ValueError:
        return False


def stories(database):
    sql = """
        SELECT s.day, s.section, s.position, s.body, s.url, t.kind, t.tag
        FROM stories AS s LEFT JOIN story_tags AS t USING (day, section, position)
        WHERE s.section IN ('risks', 'news', 'peers')
        ORDER BY s.day DESC, CASE s.section WHEN 'risks' THEN 1 WHEN 'news' THEN 2 ELSE 3 END,
                 s.position, t.kind, t.tag
    """
    reports = {}
    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        for day, section, pos, body, url, kind, tag in db.execute(sql):
            if not valid_source(url) or not body or not body.strip():
                continue
            if date.fromisoformat(day).isoformat() != day:
                raise ValueError(f"无效归档日期 {day}")
            key = day, section, pos
            if key not in reports:
                reports[key] = dict(day=day, section=section, body=body, url=url, company=[], topic=[])
            if kind in ("company", "topic") and tag and tag not in reports[key][kind]:
                reports[key][kind].append(tag)
    return list(reports.values())


def build(database: Path = DATABASE, output=None) -> Path:
    """仅嵌入所需报道和标签，原子替换工作台，失败时保留旧版。"""
    database = Path(database)
    target = Path(output) if output is not None else database.with_name("desk.html")
    if target.suffix.lower() != ".html" or target.resolve() in {TEMPLATE.resolve(), database.resolve()}:
        raise ValueError("工作台输出须为独立的 HTML 文件")
    payload = json.dumps(stories(database), ensure_ascii=False, separators=(",", ":"))
    # JSON 放在非执行 script 中，不能由标题、标签或 URL 提前关闭标签。
    page = TEMPLATE.read_text(encoding="utf-8").replace("<!--REPORTS-->", payload.replace("<", "\\u003c"))
    if (target.parent.parent / 'daily/latest.html').is_file():
        page = page.replace("<!--MARKET-->", '<a class="market" href="../daily/latest.html#trends">股价与酒价走势 ↗</a>')
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as tmp:
        staging = Path(tmp.name)
        try:
            tmp.write(page.encode("utf-8"))
            tmp.close()
            staging.replace(target)
        finally:
            staging.unlink(missing_ok=True)
    return target


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--database", type=Path, default=DATABASE)
    cli.add_argument("-o", "--output", type=Path)
    args = cli.parse_args()
    print(build(args.database, args.output))
