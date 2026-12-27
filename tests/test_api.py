import json
import os
import secrets
import unittest
from collections import Counter
from contextlib import closing
from pathlib import Path

import psycopg2

from app import app


class ApiTest(unittest.TestCase):
    def setUp(self):
        self.client = app.test_client()

    def test_accounts(self):
        username = "test-" + secrets.token_hex(12)
        account = dict(
            username=username.upper(), nickname="测试用户", password="test-password"
        )
        headers = {"X-CSRF-Token": self.client.get("/auth/session").json["csrf_token"]}

        def post(route, **changes):
            return self.client.post(
                "/auth/" + route, json={**account, **changes}, headers=headers
            )

        try:
            self.assertEqual(
                self.client.post("/auth/register", json=account).status_code, 403
            )
            registered = post("register")
            self.assertEqual(registered.status_code, 201)
            self.assertEqual(registered.json["username"], username)
            self.assertEqual(post("register", username=username).status_code, 409)
            self.assertEqual(
                post("register", username="sample:reserved").status_code, 422
            )
            self.assertEqual(post("login", password="wrong").status_code, 401)
            login = post("login")
            self.assertEqual(login.status_code, 200)
            self.assertEqual(
                self.client.get("/auth/session").json["user_id"], registered.json["id"]
            )
            headers["X-CSRF-Token"] = login.json["csrf_token"]
            self.assertEqual(post("logout").status_code, 204)
            self.assertIsNone(self.client.get("/auth/session").json["user_id"])
        finally:
            conn = psycopg2.connect(dbname=os.getenv("PGDATABASE", "new_douban"))
            try:
                with conn, conn.cursor() as cur:
                    cur.execute("DELETE FROM app_user WHERE username=%s", (username,))
            finally:
                conn.close()

    def test_sample_movies(self):
        samples = {
            d["source_subject_id"]: d
            for d in (
                json.loads(p.read_text())
                for p in (Path(__file__).resolve().parents[1] / "data").glob("*.json")
            )
        }
        # Seed files cover sample accounts; the running course database also accepts member activity.
        with closing(
            psycopg2.connect(dbname=os.getenv("PGDATABASE", "new_douban"))
        ) as conn, conn.cursor() as cur:
            cur.execute(
                """SELECT r.movie_id,r.stars FROM rating r JOIN app_user u ON u.id=r.user_id
                           WHERE u.account_kind='member'"""
            )
            member_stars = Counter(cur.fetchall())
            cur.execute("SELECT id FROM app_user WHERE account_kind='sample'")
            sample_ids = {row[0] for row in cur}
        items = []
        for page in (1, 2):
            response = self.client.get("/movies", query_string={"page": page})
            self.assertEqual(response.json["total"], 20)
            items.extend(response.json["items"])
        self.assertEqual({m["source_subject_id"] for m in items}, set(samples))
        for m in items:
            expected = samples[m["source_subject_id"]]
            d = self.client.get("/movies/" + str(m["id"])).json
            self.assertEqual(d["title"], expected["title"])
            self.assertEqual(set(d["tags"]), set(expected["tags"]))
            self.assertEqual(d["directors"], [r["name"] for r in expected["directors"]])
            self.assertCountEqual(
                [r["body"] for r in d["reviews"] if r["user_id"] in sample_ids],
                [r["body"] for r in expected["reviews"]],
            )
            for star in range(1, 6):
                self.assertEqual(
                    d[f"star_{star}_count"],
                    sum(r["stars"] == star for r in expected["reviews"])
                    + member_stars[m["id"], star],
                )
        for q, tag in [
            ("shawshank", ""),
            ("", "剧情"),
            ("肖申克", "剧情"),
            ("肖申克", "喜剧"),
            ("%", ""),
        ]:
            found = self.client.get(
                "/movies", query_string=dict(q=q, tag=tag, page_size=100)
            ).json
            self.assertEqual(
                {r["source_subject_id"] for r in found["items"]},
                {
                    k
                    for k, m in samples.items()
                    if q in m["title"].lower() and (not tag or tag in m["tags"])
                },
            )
        self.assertEqual(self.client.get("/movies?page=0").status_code, 422)
        self.assertEqual(self.client.get("/movies/0").status_code, 404)
