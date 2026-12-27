import unittest
from app import app, db
import test_records


class CommunityTest(unittest.TestCase):
    account = test_records.RecordTest.account
    remove_account = test_records.RecordTest.remove_account

    def test_community(self):
        a, ah, aid = self.account()
        b, bh, bid = self.account()

        def cleanup():
            with app.app_context(), db() as conn, conn.cursor() as cur:
                cur.execute("DELETE FROM follow WHERE follower_id=%s", (bid,))
                cur.execute("DELETE FROM collection WHERE owner_id=%s", (aid,))

        self.addCleanup(cleanup)
        mid = a.get("/rankings").json["items"][0]["id"]
        self.assertEqual(a.get("/").status_code, 200)
        cid = a.post(
            "/collections", headers=ah, json=dict(name="测试片单", description="简介")
        ).json["id"]
        path = f"/collections/{cid}"
        item = f"{path}/items/{mid}"
        self.assertEqual(
            b.put(item, headers=bh, json=dict(note="越权")).status_code, 403
        )
        self.assertEqual(
            a.put(item, headers=ah, json=dict(note="推荐语")).status_code, 204
        )
        self.assertEqual(a.put(item, headers=ah, json={}).status_code, 204)
        self.assertEqual(len(b.get(path).json["items"]), 1)
        self.assertEqual(b.get(path).json["items"][0]["note"], "推荐语")
        self.assertEqual(a.delete(item, headers=ah).status_code, 204)
        self.assertEqual(a.delete(path, headers=ah).status_code, 204)
        follow = f"/me/following/{aid}"
        self.assertEqual(a.put(follow, headers=ah).status_code, 422)
        for _ in range(2):
            self.assertEqual(b.put(follow, headers=bh).status_code, 204)
        self.assertEqual(
            [x["id"] for x in a.get(f"/users/{aid}/followers").json["items"]], [bid]
        )
        r = a.post(
            f"/me/ratings/{mid}", headers=ah, json=dict(stars=4, body="社区测试")
        )
        self.assertEqual(r.status_code, 201)
        like = "/reviews/%s/like" % r.json["review"]["id"]
        self.assertEqual(a.put(like, headers=ah).status_code, 422)
        for _ in range(2):
            self.assertEqual(b.put(like, headers=bh).status_code, 204)
        review = next(
            x for x in b.get(f"/movies/{mid}").json["reviews"] if x["user_id"] == aid
        )
        self.assertTrue(review["liked"])
        self.assertEqual(review["like_count"], 1)
        self.assertEqual(b.delete(like, headers=bh).status_code, 204)
        self.assertCountEqual(
            [x["kind"] for x in b.get("/me/feed").json["items"]], ["rating", "review"]
        )
        self.assertEqual(b.delete(follow, headers=bh).status_code, 204)
        self.assertEqual(b.get("/me/feed").json["items"], [])
