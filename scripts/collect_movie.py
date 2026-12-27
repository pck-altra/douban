"""采集一个公开电影详情页，或读取固定版本的一出好戏历史响应。"""

import argparse
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

import requests
from bs4 import BeautifulSoup

ARCHIVE = (
    "https://raw.githubusercontent.com/shichunlei/-Api/"
    "b6a0e73c381a82a4754ee19a3689fee80f385595/豆瓣电影.md"
)


def fetch(url):
    response = requests.get(
        url,
        headers={"User-Agent": "NewDoubanCourseSample/1.0"},
        timeout=(5, 20),
        allow_redirects=False,
    )
    if response.status_code != 200:
        raise ValueError(f"来源返回 HTTP {response.status_code}，已停止采集")
    return response.content.decode("utf-8-sig")


def parse_page(html, subject_id):
    page = BeautifulSoup(html, "html.parser")
    title = page.select_one('h1 [property="v:itemreviewed"]')
    summary = page.select_one('#link-report .all.hidden, [property="v:summary"]')
    year = page.select_one("h1 .year")
    if not (title and summary and year):
        raise ValueError("响应缺少详情页字段（可能为验证页或页面格式已变）")
    subject_url = f"https://movie.douban.com/subject/{subject_id}/"
    canonical = page.select_one('link[rel="canonical"]')
    if canonical and canonical.get("href", "").rstrip("/") != subject_url.rstrip("/"):
        raise ValueError("页面条目编号与请求不符")
    directors = []
    for link in page.select('#info a[rel="v:directedBy"]'):
        match = re.search(r"/(?:celebrity|personage)/(\d+)", link.get("href", ""))
        directors.append(
            {"id": match[1] if match else None, "name": link.get_text(strip=True)}
        )
    comments = []
    for row in page.select(
        "#hot-comments .comment-item, #comments-section .comment-item"
    ):
        author = row.select_one('.comment-info a[href*="/people/"]')
        user = (
            re.fullmatch(r"/people/([^/]+)/?", urlsplit(author["href"]).path)
            if author
            else None
        )
        body = row.select_one(".short")
        stars = row.select_one(".comment-info .rating")
        star = (
            re.search(r"\ballstar([1-5])0\b", " ".join(stars["class"]))
            if stars
            else None
        )
        stamp = row.select_one(".comment-time")
        comments.append(
            dict(
                id=row.get("data-cid"),
                author=user[1] if user else None,
                body=body.get_text(strip=True) if body else None,
                stars=int(star[1]) if star else None,
                created_at=stamp.get("title") if stamp else None,
            )
        )
    score = page.select_one('[property="v:average"]')
    return dict(
        id=subject_id,
        title=title.get_text(strip=True),
        year=year.get_text(strip=True),
        synopsis=summary.get_text(" ", strip=True),
        score=score.get_text(strip=True) if score else None,
        directors=directors,
        tags=[
            t.get_text(strip=True) for t in page.select('#info [property="v:genre"]')
        ],
        comments=comments,
    )


def parse_archive(markdown, subject_id):
    section = markdown.split('<h2 id="subject">', 1)[1].split("json 示例：", 1)[1]
    data, _ = json.JSONDecoder().raw_decode(section.lstrip())
    if data["id"] != subject_id:
        raise ValueError(f'历史条目编号为 {data["id"]}')
    return dict(
        id=data["id"],
        title=data["title"],
        year=data["year"],
        synopsis=data["summary"],
        score=data["rating"]["average"],
        directors=[{"id": d["id"], "name": d["name"]} for d in data["directors"]],
        tags=data["genres"],
        comments=[
            dict(
                id=c["id"],
                author=c["author"].get("uid"),
                body=c["content"],
                stars=c["rating"].get("value") or None,
                created_at=c.get("created_at"),
            )
            for c in data["popular_comments"]
            if c["subject_id"] == subject_id
        ],
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("subject_id")
    parser.add_argument("output", type=Path)
    parser.add_argument(
        "--archive", action="store_true", help="使用固定版本的公开历史响应（26985127）"
    )
    args = parser.parse_args()
    if not re.fullmatch(r"[0-9]+", args.subject_id):
        parser.error("条目编号须为数字")
    url = (
        ARCHIVE
        if args.archive
        else f"https://movie.douban.com/subject/{args.subject_id}/"
    )
    try:
        content = fetch(url)
        data = (parse_archive if args.archive else parse_page)(content, args.subject_id)
        data.update(source_url=url, fetched_at=datetime.now(timezone.utc).isoformat())
        args.output.write_text(
            json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        print(f'采集 {data["title"]}，原始短评 {len(data["comments"])} 条')
    except (requests.RequestException, ValueError, LookupError, OSError) as err:
        parser.exit(1, f"采集失败：{err}\n")


if __name__ == "__main__":
    main()
