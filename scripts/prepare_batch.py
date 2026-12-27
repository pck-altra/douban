"""从固定版本的 Top250 历史数据选取 19 部电影，复用单片清洗逻辑。"""

import argparse
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from clean_movie import clean, text
from collect_movie import fetch

SOURCE = (
    "https://raw.githubusercontent.com/iphysresearch/TOP250movie_douban/"
    "0c6734620ce3d06cddd46de5d48ffb7f79fb62ae/douban_movie/data/"
)
CATALOG = "movie_item.json"
COMMENTS = "movie_comment20.json"


def rows(filename, archive_dir):
    contents = (
        (archive_dir / filename).read_text(encoding="utf-8")
        if archive_dir
        else fetch(SOURCE + filename)
    )
    return (json.loads(line) for line in contents.splitlines() if line.strip())


def select_comments(records, catalog):
    # 文件顺序固定。每片保留最先满足条件的三个不同作者，并保留无星级短评。
    chosen = {}
    for row in records:
        subject = row["movie_id"][0].removeprefix("cbtn-")
        if subject not in catalog:
            continue
        reviews = chosen.setdefault(subject, [])
        if len(reviews) == 3:
            continue
        author = re.fullmatch(
            r"/people/([^/]+)/?", urlsplit(row.get("people_url", "")).path
        )
        body = text(" ".join(row["content"]))
        if not author or not row["comment_id"] or not 0 < len(body) <= 75:
            continue
        cid = str(row["comment_id"])
        if any(r["author"] == author[1] or r["id"] == cid for r in reviews):
            continue
        star = re.search(r"\ballstar([1-5])0\b", row["star"])
        reviews.append(
            dict(
                id=cid,
                author=author[1],
                body=body,
                stars=int(star[1]) if star else None,
                created_at=next(iter(row["time"]), None),
            )
        )
    return [(sid, reviews) for sid, reviews in chosen.items() if len(reviews) == 3][:19]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument(
        "--archive-dir", type=Path, help="从本地读取同版本的两个 JSON Lines 文件"
    )
    args = parser.parse_args()
    catalog = {
        row["movie_id"][0].removeprefix("电影-"): row
        for row in rows(CATALOG, args.archive_dir)
    }
    selection = select_comments(rows(COMMENTS, args.archive_dir), catalog)
    if len(selection) != 19:
        raise ValueError("归档中缺少满足条件的 19 部影片")
    fetched_at = datetime.now(timezone.utc).isoformat()
    batch = []
    for subject, reviews in selection:
        m = catalog[subject]
        data = clean(
            dict(
                id=subject,
                title=m["movie_title"][0],
                year=m["release_date"][0],
                synopsis=" ".join(m["intro"]),
                score=m["rating_num"][0],
                directors=[dict(id=None, name=name) for name in m["directedBy"]],
                tags=m["genre"],
                comments=reviews,
                fetched_at=fetched_at,
                source_url=SOURCE + CATALOG,
            )
        )
        data["comments_source_url"] = SOURCE + COMMENTS
        batch.append(data)
    args.output.mkdir(exist_ok=True, parents=True)
    for data in batch:
        path = args.output / (data["source_subject_id"] + ".json")
        path.write_text(
            json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    print(
        f'清洗 {len(batch)} 部电影，共 {sum(len(m["reviews"]) for m in batch)} 条短评'
    )


if __name__ == "__main__":
    main()
