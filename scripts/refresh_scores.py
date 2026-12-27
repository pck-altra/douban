"""从豆瓣公开榜单首页更新匹配样本的十分制参考分，保留历史资料出处。"""

import argparse
import json
import re
from datetime import datetime, timezone
from pathlib import Path

from bs4 import BeautifulSoup
from collect_movie import fetch

URL = "https://movie.douban.com/top250"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    page = BeautifulSoup(fetch(URL), "html.parser")
    stamp = datetime.now(timezone.utc).isoformat()
    updates = {}
    for item in page.select("ol.grid_view .item"):
        link = item.select_one(".hd a[href]")
        score = item.select_one(".rating_num")
        if not link or not score:
            continue
        match = re.fullmatch(
            r"https://movie.douban.com/subject/([0-9]+)/", link["href"]
        )
        value = score.get_text(strip=True)
        if not match or not re.fullmatch(r"[0-9]\.\d|10\.0", value):
            continue
        path = args.directory / (match[1] + ".json")
        if not path.exists():
            continue
        movie = json.loads(path.read_text(encoding="utf-8"))
        if movie["source_subject_id"] != match[1]:
            raise ValueError(f"条目编号不匹配：{path}")
        movie.setdefault("archive_fetched_at", movie["fetched_at"])
        movie.update(source_score_10=value, score_source_url=URL, fetched_at=stamp)
        updates[path] = movie
    if not updates:
        parser.error("未找到可匹配的公开评分，请检查页面格式及样本目录")
    for path, movie in updates.items():
        temp = path.with_suffix(".json.tmp")
        temp.write_text(
            json.dumps(movie, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        temp.replace(path)
        print(movie["title"], movie["source_score_10"])


if __name__ == "__main__":
    main()
