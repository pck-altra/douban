import os
import secrets
import unittest

import psycopg2
from app import app


class RecordTest(unittest.TestCase):
    def account(self):
        client = app.test_client()
        headers = {"X-CSRF-Token": client.get("/auth/session").json["csrf_token"]}
        username = "test-" + secrets.token_hex(12)
        data = dict(username=username, password="record-test", nickname="记录测试")
        registered = client.post("/auth/register", json=data, headers=headers)
        self.assertEqual(registered.status_code, 201)
        uid = registered.json["id"]
        self.addCleanup(self.remove_account, uid)
        headers["X-CSRF-Token"] = client.post(
            "/auth/login", json=data, headers=headers
        ).json["csrf_token"]
        return client, headers, uid

    def remove_account(self, uid):
        conn = psycopg2.connect(dbname=os.getenv("PGDATABASE", "new_douban"))
        try:
            with conn, conn.cursor() as cur:
                for table in ("review", "rating", "watch_mark"):
                    cur.execute(f"DELETE FROM {table} WHERE user_id=%s", (uid,))
                cur.execute("DELETE FROM app_user WHERE id=%s", (uid,))
        finally:
            conn.close()

    def test_movie_records(self):
        a, headers, uid = self.account()
        b, other, _ = self.account()
        mid = a.get("/movies?q=一出好戏").json["items"][0]["id"]
        detail = f"/movies/{mid}"
        marks, ratings, reviews = [
            f"/me/{kind}/{mid}" for kind in ("marks", "ratings", "reviews")
        ]
        original = a.get(detail).json
        bins = [original[f"star_{i}_count"] for i in range(1, 6)]

        def check_stats(extra=None):
            d = a.get(detail).json
            expected = bins.copy()
            if extra:
                expected[extra - 1] += 1
            self.assertEqual([d[f"star_{i}_count"] for i in range(1, 6)], expected)
            self.assertEqual(d["rating_count"], sum(expected))
            self.assertAlmostEqual(
                float(d["avg_stars"]),
                sum(i * n for i, n in enumerate(expected, 1)) / sum(expected),
            )

        self.assertEqual(
            app.test_client().post(ratings, json={"stars": 5}).status_code, 401
        )
        self.assertEqual(a.put(marks, json={"status": "wish"}).status_code, 403)
        for state in ("wish", "watching", "watched"):
            self.assertEqual(
                a.put(marks, json={"status": state}, headers=headers).json["status"],
                state,
            )
        self.assertEqual(b.delete(marks, headers=other).status_code, 404)
        self.assertEqual(a.delete(marks, headers=headers).status_code, 204)
        for bad in (0, 6, True, "4", 3.5, None):
            self.assertEqual(
                a.post(ratings, json={"stars": bad}, headers=headers).status_code, 422
            )
        self.assertEqual(
            a.post(reviews, json={"body": "旧短评"}, headers=headers).status_code, 201
        )
        self.assertEqual(
            a.post(
                ratings, json={"stars": 5, "body": "重复短评"}, headers=headers
            ).status_code,
            409,
        )
        check_stats()
        self.assertEqual(
            a.post(ratings, json={"stars": 5}, headers=headers).status_code, 201
        )
        self.assertEqual(
            a.post(ratings, json={"stars": 1}, headers=headers).status_code, 409
        )
        self.assertEqual(
            a.patch(ratings, json={"stars": 0}, headers=headers).status_code, 422
        )
        for path, data in ((ratings, {"stars": 1}), (reviews, {"body": "他人修改"})):
            self.assertEqual(b.patch(path, json=data, headers=other).status_code, 404)
            self.assertEqual(b.delete(path, headers=other).status_code, 404)
        check_stats(5)
        self.assertEqual(
            a.patch(ratings, json={"stars": 2}, headers=headers).status_code, 200
        )
        check_stats(2)
        self.assertEqual(
            a.patch(reviews, json={"body": "新短评"}, headers=headers).status_code, 200
        )
        self.assertEqual(
            [r["body"] for r in a.get(detail).json["reviews"] if r["user_id"] == uid],
            ["新短评"],
        )
        self.assertEqual(a.delete(reviews, headers=headers).status_code, 204)
        check_stats(2)
        self.assertEqual(a.delete(ratings, headers=headers).status_code, 204)
        check_stats()
        self.assertEqual(a.get(detail).json, original)
