"""在事务中直接检查数据库约束。所有测试写入在结束时回滚。"""

import json
import os
import unittest
from pathlib import Path
from uuid import uuid4

import psycopg2
from psycopg2 import errors
from scripts.import_movie import import_movie


class DatabaseTest(unittest.TestCase):
    def setUp(self):
        conn = psycopg2.connect(dbname=os.getenv("PGDATABASE", "new_douban"))
        self.addCleanup(conn.close)
        self.addCleanup(conn.rollback)
        self.cur = conn.cursor()

    def test_repeat_import(self):
        files = sorted((Path(__file__).resolve().parents[1] / "data").glob("*.json"))
        self.assertEqual(len(files), 20)
        for path in files:
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(sum(import_movie(self.cur, data).values()), 0, path.name)

    def test_constraints_and_cascades(self):
        cur = self.cur
        cur.execute(
            "SELECT id FROM app_user WHERE account_kind='sample' ORDER BY id LIMIT 2"
        )
        a, b = [row[0] for row in cur.fetchall()]
        cur.execute(
            """INSERT INTO movie(source_subject_id,title,release_year,synopsis)
                       VALUES (%s,'约束测试',2020,'测试') RETURNING id""",
            (str(uuid4()),),
        )
        mid = cur.fetchone()[0]
        cur.execute(
            "SELECT avg_stars,rating_count FROM v_movie_rating_stats WHERE movie_id=%s",
            (mid,),
        )
        self.assertEqual(cur.fetchone(), (None, 0))
        cur.execute(
            "INSERT INTO review(user_id,movie_id,body) VALUES (%s,%s,'测试') RETURNING id",
            (a, mid),
        )
        rid = cur.fetchone()[0]
        statements = [
            ("INSERT INTO rating(user_id,movie_id,stars) VALUES (%s,%s,5)", (a, mid)),
            ("INSERT INTO review_like(user_id,review_id) VALUES (%s,%s)", (b, rid)),
            ("INSERT INTO follow(follower_id,followee_id) VALUES (%s,%s)", (a, b)),
        ]
        for sql, args in statements:
            cur.execute(sql + " ON CONFLICT DO NOTHING", args)
            self.reject(sql, args, errors.UniqueViolation)
        for stars in (0, 6):
            self.reject(
                "INSERT INTO rating(user_id,movie_id,stars) VALUES (%s,%s,%s)",
                (b, mid, stars),
                errors.CheckViolation,
            )
        self.reject(statements[-1][0], (a, a), errors.CheckViolation)
        cur.execute("DELETE FROM review WHERE id=%s", (rid,))
        cur.execute("SELECT count(*) FROM review_like WHERE review_id=%s", (rid,))
        self.assertEqual(cur.fetchone()[0], 0)
        cur.execute(
            "SELECT rating_count FROM v_movie_rating_stats WHERE movie_id=%s", (mid,)
        )
        self.assertEqual(cur.fetchone()[0], 1)

    def reject(self, sql, args, error):
        self.cur.execute("SAVEPOINT invalid_input")
        with self.assertRaises(error):
            self.cur.execute(sql, args)
        self.cur.execute("ROLLBACK TO SAVEPOINT invalid_input")
