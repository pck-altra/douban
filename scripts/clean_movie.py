"""清洗单片数据，去重并将公开作者标识匿名化。"""

import argparse
import hashlib
import json
import re
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo


def text(value):
    return " ".join(str(value).split()) if value is not None else ""


def clean(raw):
    subject = text(raw["id"])
    year = re.fullmatch(r"\(?([0-9]{4})\)?", text(raw["year"]))
    title, synopsis = text(raw["title"]), text(raw["synopsis"])
    tags = list(dict.fromkeys(t for v in raw["tags"] if (t := text(v))))
    if not (
        subject.isascii() and subject.isdigit() and title and synopsis and year and tags
    ):
        raise ValueError("条目编号、片名、简介、发行年份或类型缺失或无效")
    fetched = datetime.fromisoformat(raw["fetched_at"])
    if fetched.tzinfo is None:
        raise ValueError("采集时间须含时区")
    score = Decimal(text(raw["score"])) if text(raw["score"]) else None
    if score is not None and (
        not score.is_finite() or not 0 <= score <= 10 or score != round(score, 1)
    ):
        raise ValueError("参考分须为 0～10，最多一位小数")
    directors, known_ids = [], set()
    for d in raw["directors"]:
        pid, name = text(d["id"]), text(d["name"])
        if not name:
            raise ValueError("导演署名为空")
        if pid and pid in known_ids:
            continue
        known_ids.add(pid)
        directors.append(dict(source_person_id=pid or None, name=name))
    if not directors:
        raise ValueError("缺少导演署名")
    reviews, seen_ids, authors = [], set(), set()
    for c in raw["comments"]:
        cid, author, body = text(c["id"]), text(c["author"]), text(c["body"])
        if not all((cid, author, body)) or cid in seen_ids or author in authors:
            continue
        star = text(c["stars"])
        if star and star not in ("1", "2", "3", "4", "5"):
            raise ValueError(f"短评 {cid} 星级无效")
        stamp = datetime.fromisoformat(c["created_at"]) if c["created_at"] else fetched
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=ZoneInfo("Asia/Shanghai"))
        username = "sample:" + hashlib.sha256(author.encode()).hexdigest()
        reviews.append(
            dict(
                source_review_id=cid,
                username=username,
                body=body,
                stars=int(star) if star else None,
                created_at=stamp.isoformat(),
            )
        )
        seen_ids.add(cid)
        authors.add(author)
    return dict(
        source_subject_id=subject,
        title=title,
        synopsis=synopsis,
        release_year=int(year[1]),
        source_score_10=str(score) if score is not None else None,
        directors=directors,
        tags=tags,
        reviews=reviews,
        fetched_at=fetched.isoformat(),
        source_url=raw["source_url"],
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    raw = json.loads(args.input.read_text(encoding="utf-8"))
    result = clean(raw)
    args.output.write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(
        f'保留 {len(result["reviews"])} 条短评，跳过 {len(raw["comments"]) - len(result["reviews"])} 条'
    )
