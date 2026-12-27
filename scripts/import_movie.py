"""逐片事务导入一个或多个清洗后的 JSON，连接使用 libpq 的 PG* 环境变量。"""

import argparse
import json
import re
from collections import Counter
from pathlib import Path

import psycopg2


def get_id(cur, counts, table, insert, values, lookup, key):
    """INSERT ... DO NOTHING RETURNING id；冲突时按业务唯一键复用主键。"""
    cur.execute(insert, values)
    row = cur.fetchone()
    if row:
        counts[table] += 1
    else:
        cur.execute(lookup, (key,))
        row = cur.fetchone()
        if not row:
            raise ValueError(f"{table} 的已有记录与样本身份不匹配")
    return row[0]


def import_directors(cur, counts, mid, directors):
    for position, d in enumerate(directors, 1):
        pid, name = d["source_person_id"], d["name"]
        cur.execute(
            """SELECT d.source_person_id, d.name FROM movie_director md
                       JOIN director d ON d.id = md.director_id
                       WHERE md.movie_id = %s AND md.credit_order = %s""",
            (mid, position),
        )
        existing = cur.fetchone()
        if existing:
            if existing[0] != pid or (pid is None and existing[1] != name):
                raise ValueError(f"导演署名位置 {position} 与已入库数据冲突")
            continue
        did = get_id(
            cur,
            counts,
            "director",
            """INSERT INTO director(source_person_id, name) VALUES (%s, %s)
                        ON CONFLICT (source_person_id) DO NOTHING RETURNING id""",
            (pid, name),
            "SELECT id FROM director WHERE source_person_id = %s",
            pid,
        )
        cur.execute(
            "INSERT INTO movie_director(movie_id, director_id, credit_order) VALUES (%s, %s, %s)",
            (mid, did, position),
        )
        counts["movie_director"] += 1


def import_reviews(cur, counts, mid, reviews):
    for r in reviews:
        username = r["username"]
        if not re.fullmatch(r"sample:[0-9a-f]{64}", username):
            raise ValueError("只允许导入清洗生成的匿名样本账号")
        uid = get_id(
            cur,
            counts,
            "app_user",
            """INSERT INTO app_user(username, nickname, account_kind) VALUES (%s, %s, 'sample')
                        ON CONFLICT (username) DO NOTHING RETURNING id""",
            (username, "影友-" + username[7:15]),
            "SELECT id FROM app_user WHERE username = %s AND account_kind = 'sample'",
            username,
        )
        stamp = r["created_at"]
        cur.execute(
            """INSERT INTO review(user_id, movie_id, source_review_id, body, created_at, updated_at)
                       VALUES (%s, %s, %s, %s, %s, %s)
                       ON CONFLICT (source_review_id) DO NOTHING""",
            (uid, mid, r["source_review_id"], r["body"], stamp, stamp),
        )
        if cur.rowcount:
            counts["review"] += 1
        else:
            cur.execute(
                "SELECT user_id, movie_id FROM review WHERE source_review_id = %s",
                (r["source_review_id"],),
            )
            if cur.fetchone() != (uid, mid):
                raise ValueError("短评来源编号与已有作者或影片冲突")
        if r["stars"] is not None:
            cur.execute(
                """INSERT INTO rating(user_id, movie_id, stars, created_at, updated_at)
                           VALUES (%s, %s, %s, %s, %s) ON CONFLICT (user_id, movie_id) DO NOTHING""",
                (uid, mid, r["stars"], stamp, stamp),
            )
            counts["rating"] += cur.rowcount


def import_movie(cur, d):
    counts = Counter()
    mid = get_id(
        cur,
        counts,
        "movie",
        """INSERT INTO movie(source_subject_id, title, release_year, synopsis, source_score_10, fetched_at)
                    VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT (source_subject_id) DO NOTHING RETURNING id""",
        (
            d["source_subject_id"],
            d["title"],
            d["release_year"],
            d["synopsis"],
            d["source_score_10"],
            d["fetched_at"],
        ),
        "SELECT id FROM movie WHERE source_subject_id = %s FOR UPDATE",
        d["source_subject_id"],
    )
    # 仅接受更新的榜单快照，重放旧样本不会覆盖新参考分。
    if d.get("score_source_url") and d["source_score_10"] is not None:
        cur.execute(
            """UPDATE movie SET source_score_10=%s, fetched_at=%s
                       WHERE id=%s AND fetched_at < %s""",
            (d["source_score_10"], d["fetched_at"], mid, d["fetched_at"]),
        )
    import_directors(cur, counts, mid, d["directors"])
    for name in sorted(d["tags"]):
        tid = get_id(
            cur,
            counts,
            "tag",
            "INSERT INTO tag(name) VALUES (%s) ON CONFLICT (name) DO NOTHING RETURNING id",
            (name,),
            "SELECT id FROM tag WHERE name = %s",
            name,
        )
        cur.execute(
            "INSERT INTO movie_tag(movie_id, tag_id) VALUES (%s, %s) ON CONFLICT DO NOTHING",
            (mid, tid),
        )
        counts["movie_tag"] += cur.rowcount
    import_reviews(cur, counts, mid, d["reviews"])
    return counts


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inputs", type=Path, nargs="+", help="一个或多个单片 JSON 文件")
    args = parser.parse_args()
    total = Counter()
    current = None
    try:
        conn = psycopg2.connect("")
        try:
            for current in args.inputs:
                data = json.loads(current.read_text(encoding="utf-8"))
                with conn, conn.cursor() as cur:
                    counts = import_movie(cur, data)
                total.update(counts)
                print(
                    f'{data["title"]}：新增 {sum(counts.values())} 行。', dict(+counts)
                )
        finally:
            conn.close()
    except (psycopg2.Error, ValueError, KeyError, OSError) as err:
        parser.exit(1, f'导入失败（{current or "数据库连接"}）：{err}\n')
    if len(args.inputs) > 1:
        print(
            f"处理 {len(args.inputs)} 个文件，合计新增 {sum(total.values())} 行。",
            dict(+total),
        )
