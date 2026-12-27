import os
import secrets

import psycopg2
from flask import Flask, abort, g, request, session
from psycopg2.extras import RealDictCursor
from werkzeug.exceptions import HTTPException
from werkzeug.security import check_password_hash, generate_password_hash

app = Flask(__name__)
app.config.update(
    SECRET_KEY=os.getenv("FLASK_SECRET_KEY") or secrets.token_hex(32),
    SESSION_COOKIE_SAMESITE="Lax",
    MAX_CONTENT_LENGTH=16384,
)


def db():
    if "db" not in g:
        g.db = psycopg2.connect(
            dbname=os.getenv("PGDATABASE", "new_douban"), cursor_factory=RealDictCursor
        )
    return g.db


@app.teardown_appcontext
def close_db(error):
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


@app.errorhandler(HTTPException)
def http_error(error):
    response = error.get_response()
    response.data = app.json.dumps({"error": error.description})
    response.content_type = "application/json"
    return response


@app.before_request
def csrf():
    protected = request.path.startswith("/me/") or request.path == "/me"
    if (
        request.method in ("PUT", "DELETE", "PATCH")
        or request.path == "/collections"
        and request.method == "POST"
    ):
        protected = True
    if protected and "user_id" not in session:
        abort(401, "请先登录")
    if request.method in ("POST", "PUT", "PATCH", "DELETE"):
        token = request.headers.get("X-CSRF-Token", "")
        if (
            not token.isascii()
            or not token
            or not secrets.compare_digest(token, session.get("csrf", ""))
        ):
            abort(403, "CSRF 令牌无效")


@app.get("/auth/session")
def auth_session():
    if "csrf" not in session:
        session["csrf"] = secrets.token_urlsafe(32)
    uid = session.get("user_id")
    profile = (
        rows(
            "SELECT nickname FROM app_user WHERE id=%s AND account_kind='member'",
            (uid,),
        )
        if uid
        else []
    )
    if not profile:
        session.pop("user_id", None)
    return {
        "user_id": session.get("user_id"),
        "nickname": profile[0]["nickname"] if profile else None,
        "csrf_token": session["csrf"],
    }


def credentials(*fields):
    data = request.get_json()
    if not isinstance(data, dict):
        abort(422, "请求体须为 JSON 对象")
    values = []
    for key in fields:
        value = data.get(key)
        if not isinstance(value, str) or not value.strip() or "\x00" in value:
            abort(422, f"{key} 无效")
        values.append(value if key == "password" else value.strip())
    values[0] = values[0].lower()
    return values


@app.post("/auth/register")
def register():
    username, password, nickname = credentials("username", "password", "nickname")
    if username.startswith("sample:"):
        abort(422, "该前缀为样本账号保留")
    with db() as conn, conn.cursor() as cur:
        cur.execute(
            """INSERT INTO app_user(username,password_hash,nickname) VALUES (%s,%s,%s)
                       ON CONFLICT (username) DO NOTHING RETURNING id,username,nickname""",
            (username, generate_password_hash(password), nickname),
        )
        user = cur.fetchone()
        if not user:
            abort(409, "用户名已存在")
    return user, 201


@app.post("/auth/login")
def login():
    username, password = credentials("username", "password")
    with db().cursor() as cur:
        cur.execute(
            "SELECT id,password_hash FROM app_user WHERE username=%s AND account_kind='member'",
            (username,),
        )
        user = cur.fetchone()
    if not user or not check_password_hash(user["password_hash"], password):
        abort(401, "用户名或密码错误")
    session.clear()
    session["user_id"] = user["id"]
    return auth_session()


@app.post("/auth/logout")
def logout():
    session.clear()
    return "", 204


@app.get("/movies")
def movies():
    try:
        page = int(request.args.get("page", 1))
        size = int(request.args.get("page_size", 10))
        if not 1 <= page <= 2147483647 or not 1 <= size <= 100:
            raise ValueError
    except ValueError:
        abort(422, "分页参数无效")
    filters, params = [], []
    q = request.args.get("q", "").strip()
    tag = request.args.get("tag", "").strip()
    if "\x00" in q or "\x00" in tag:
        abort(422, "搜索参数无效")
    if q:
        filters.append("m.title ILIKE %s ESCAPE '!'")
        params.append(
            "%" + q.replace("!", "!!").replace("%", "!%").replace("_", "!_") + "%"
        )
    if tag:
        filters.append(
            """EXISTS (SELECT FROM movie_tag mt JOIN tag t ON t.id=mt.tag_id
                                   WHERE mt.movie_id=m.id AND t.name=%s)"""
        )
        params.append(tag)
    where = " WHERE " + " AND ".join(filters) if filters else ""
    with db().cursor() as cur:
        cur.execute("SELECT count(*) AS total FROM movie m" + where, params)
        total = cur.fetchone()["total"]
        cur.execute(
            """SELECT m.id,m.source_subject_id,m.title,m.release_year,s.avg_stars,s.rating_count
                       FROM movie m JOIN v_movie_rating_stats s ON s.movie_id=m.id"""
            + where
            + " ORDER BY m.id LIMIT %s OFFSET %s",
            [*params, size, (page - 1) * size],
        )
        return dict(items=cur.fetchall(), total=total, page=page, page_size=size)


@app.get("/movies/<int:movie_id>")
def detail(movie_id):
    with db().cursor() as cur:
        cur.execute(
            """SELECT m.*, s.avg_stars,s.rating_count,s.star_1_count,s.star_2_count,
                       s.star_3_count,s.star_4_count,s.star_5_count FROM movie m
                       JOIN v_movie_rating_stats s ON s.movie_id=m.id WHERE m.id=%s""",
            (movie_id,),
        )
        movie = cur.fetchone()
        if movie is None:
            abort(404, "影片不存在")
        cur.execute(
            """SELECT d.name FROM movie_director md JOIN director d ON d.id=md.director_id
                       WHERE md.movie_id=%s ORDER BY md.credit_order""",
            (movie_id,),
        )
        movie["directors"] = [r["name"] for r in cur]
        cur.execute(
            """SELECT t.name FROM movie_tag mt JOIN tag t ON t.id=mt.tag_id
                       WHERE mt.movie_id=%s ORDER BY t.name""",
            (movie_id,),
        )
        movie["tags"] = [r["name"] for r in cur]
        cur.execute(
            """SELECT r.id,r.user_id,u.nickname,r.body,r.created_at,
                       EXISTS(SELECT FROM review_like WHERE review_id=r.id AND user_id=%s) AS liked,
                       (SELECT count(*) FROM review_like l WHERE l.review_id=r.id) AS like_count
                       FROM review r JOIN app_user u ON u.id=r.user_id WHERE r.movie_id=%s
                       ORDER BY r.created_at DESC,r.id DESC""",
            (session.get("user_id"), movie_id),
        )
        movie["reviews"] = cur.fetchall()
        return movie


def review_text(value):
    if not isinstance(value, str) or not value.strip() or chr(0) in value:
        abort(422, "短评正文不能为空或含空字符")
    return value.strip()


def save_record(cur, table, column, key, value, method):
    # table 和 column 仅由下方三个固定路由指定。key 来自会话和 URL。
    if method == "DELETE":
        cur.execute(f"DELETE FROM {table} WHERE user_id=%s AND movie_id=%s", key)
        if not cur.rowcount:
            abort(404, "本人记录不存在")
        return "", 204
    if method == "PATCH":
        cur.execute(
            f"UPDATE {table} SET {column}=%s WHERE user_id=%s AND movie_id=%s RETURNING *",
            (value, *key),
        )
        record = cur.fetchone()
        if not record:
            abort(404, "本人记录不存在")
        return record, 200
    conflict = (
        "DO UPDATE SET status=EXCLUDED.status" if method == "PUT" else "DO NOTHING"
    )
    cur.execute(
        f"""INSERT INTO {table}(user_id,movie_id,{column}) VALUES (%s,%s,%s)
                    ON CONFLICT (user_id,movie_id) {conflict} RETURNING *""",
        (*key, value),
    )
    record = cur.fetchone()
    if not record:
        abort(409, "已有记录，请使用 PATCH 修改")
    return record, 200 if method == "PUT" else 201


@app.route(
    "/me/marks/<int:movie_id>", methods=["PUT", "DELETE"], defaults={"kind": "mark"}
)
@app.route(
    "/me/ratings/<int:movie_id>",
    methods=["POST", "PATCH", "DELETE"],
    defaults={"kind": "rating"},
)
@app.route(
    "/me/reviews/<int:movie_id>",
    methods=["POST", "PATCH", "DELETE"],
    defaults={"kind": "review"},
)
def movie_record(movie_id, kind):
    table, column = {
        "mark": ("watch_mark", "status"),
        "rating": ("rating", "stars"),
        "review": ("review", "body"),
    }[kind]
    key = (session["user_id"], movie_id)
    value = body = None
    if request.method != "DELETE":
        data = request.get_json()
        if not isinstance(data, dict):
            abort(422, "请求体须为 JSON 对象")
        value = data.get(column)
        if kind == "mark" and value not in ("wish", "watching", "watched"):
            abort(422, "观看状态无效")
        if kind == "rating":
            if type(value) is not int or not 1 <= value <= 5:
                abort(422, "星级须为 1 至 5 的整数")
            if request.method == "POST" and "body" in data:
                body = review_text(data["body"])
        if kind == "review":
            value = review_text(value)
    with db() as conn, conn.cursor() as cur:
        cur.execute("SELECT id FROM movie WHERE id=%s FOR KEY SHARE", (movie_id,))
        if not cur.fetchone():
            abort(404, "影片不存在")
        result, status = save_record(cur, table, column, key, value, request.method)
        if body is not None:
            result["review"], _ = save_record(cur, "review", "body", key, body, "POST")
    return result, status


@app.get("/")
def homepage():
    from flask import render_template

    return render_template("index.html")


def rows(query, args=()):
    with db().cursor() as cur:
        cur.execute(query, args)
        return cur.fetchall()


def member():
    if "user_id" not in session:
        abort(401, "请先登录")
    return session["user_id"]


def string_field(key, required=False):
    data = request.get_json()
    value = data.get(key, "") if isinstance(data, dict) else None
    if (
        not isinstance(value, str)
        or chr(0) in value
        or (required and not value.strip())
    ):
        abort(422, f"{key} 无效")
    return value.strip()


@app.get("/rankings")
def rankings():
    return dict(
        items=rows(
            """SELECT m.id,m.title,m.release_year,s.avg_stars,s.rating_count FROM movie m
        JOIN v_movie_rating_stats s ON m.id=s.movie_id WHERE s.rating_count>0
        ORDER BY s.avg_stars DESC,s.rating_count DESC,m.id"""
        )
    )


@app.get("/tags")
def tags():
    return dict(items=rows("SELECT name FROM tag ORDER BY name"))


@app.get("/me")
def personal():
    uid = member()
    result = {}
    for key, table, column in [
        ("marks", "watch_mark", "status"),
        ("ratings", "rating", "stars"),
        ("reviews", "review", "body"),
    ]:
        result[key] = rows(
            f"""SELECT m.id,m.title,r.{column} FROM {table} r JOIN movie m ON m.id=r.movie_id
                              WHERE r.user_id=%s ORDER BY r.updated_at DESC,m.id""",
            (uid,),
        )
    result["collections"] = rows(
        "SELECT * FROM collection WHERE owner_id=%s ORDER BY id DESC", (uid,)
    )
    return result


@app.route("/collections", methods=["GET", "POST"])
def collections():
    if request.method == "GET":
        return dict(
            items=rows(
                "SELECT c.*,u.nickname FROM collection c JOIN app_user u ON u.id=c.owner_id ORDER BY c.id DESC"
            )
        )
    uid = member()
    with db() as conn, conn.cursor() as cur:
        cur.execute(
            "INSERT INTO collection(owner_id,name,description) VALUES (%s,%s,%s) RETURNING *",
            (uid, string_field("name", True), string_field("description")),
        )
        return cur.fetchone(), 201


@app.get("/users/<int:uid>/collections")
def user_collections(uid):
    return dict(
        items=rows(
            "SELECT * FROM collection WHERE owner_id=%s ORDER BY id DESC", (uid,)
        )
    )


@app.route("/collections/<int:cid>", methods=["GET", "DELETE"])
@app.route("/collections/<int:cid>/items/<int:mid>", methods=["PUT", "DELETE"])
def collection_detail(cid, mid=None):
    writing = request.method != "GET"
    uid = member() if writing else None
    with db() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT * FROM collection WHERE id=%s" + (" FOR UPDATE" if writing else ""),
            (cid,),
        )
        collection = cur.fetchone()
        if not collection:
            abort(404, "片单不存在")
        if not writing:
            collection["items"] = rows(
                """SELECT m.id,m.title,i.note FROM collection_item i JOIN movie m ON m.id=i.movie_id
                                         WHERE i.collection_id=%s ORDER BY i.added_at,m.id""",
                (cid,),
            )
            return collection
        if collection["owner_id"] != uid:
            abort(403, "仅片单创建者可操作")
        if mid is None:
            cur.execute("DELETE FROM collection WHERE id=%s", (cid,))
        elif request.method == "DELETE":
            cur.execute(
                "DELETE FROM collection_item WHERE collection_id=%s AND movie_id=%s",
                (cid, mid),
            )
        else:
            note = string_field("note")
            cur.execute(
                """INSERT INTO collection_item(collection_id,movie_id,note)
                           SELECT %s,id,%s FROM movie WHERE id=%s ON CONFLICT(collection_id,movie_id)
                           DO UPDATE SET note=CASE WHEN %s THEN excluded.note ELSE collection_item.note END""",
                (cid, note, mid, "note" in request.get_json()),
            )
            if not cur.rowcount:
                abort(404, "电影不存在")
        return "", 204


@app.route("/reviews/<int:rid>/like", methods=["PUT", "DELETE"])
def like(rid):
    uid = member()
    with db() as conn, conn.cursor() as cur:
        cur.execute("SELECT user_id FROM review WHERE id=%s FOR KEY SHARE", (rid,))
        review = cur.fetchone()
        if not review:
            abort(404, "短评不存在")
        if uid == review["user_id"]:
            abort(422, "只能给其他用户的短评点赞")
        if request.method == "PUT":
            cur.execute(
                "INSERT INTO review_like(user_id,review_id) VALUES (%s,%s) ON CONFLICT DO NOTHING",
                (uid, rid),
            )
        else:
            cur.execute(
                "DELETE FROM review_like WHERE user_id=%s AND review_id=%s", (uid, rid)
            )
        return "", 204


@app.get("/users")
def users():
    return dict(
        items=rows(
            """SELECT u.id,u.nickname,EXISTS(SELECT FROM follow f WHERE f.follower_id=%s
        AND f.followee_id=u.id) AS following FROM app_user u ORDER BY u.id""",
            (session.get("user_id"),),
        )
    )


@app.route("/me/following/<int:uid>", methods=["PUT", "DELETE"])
def follow_user(uid):
    me = member()
    if uid == me:
        abort(422, "不能关注自己")
    with db() as conn, conn.cursor() as cur:
        if not rows("SELECT id FROM app_user WHERE id=%s FOR KEY SHARE", (uid,)):
            abort(404, "用户不存在")
        if request.method == "PUT":
            cur.execute(
                "INSERT INTO follow(follower_id,followee_id) VALUES (%s,%s) ON CONFLICT DO NOTHING",
                (me, uid),
            )
        else:
            cur.execute(
                "DELETE FROM follow WHERE follower_id=%s AND followee_id=%s", (me, uid)
            )
        return "", 204


@app.get("/users/<int:uid>/following")
@app.get("/users/<int:uid>/followers")
def connections(uid):
    a, b = (
        ("follower_id", "followee_id")
        if request.path.endswith("/following")
        else ("followee_id", "follower_id")
    )
    return dict(
        items=rows(
            f"SELECT u.id,u.nickname FROM follow f JOIN app_user u ON u.id=f.{b} WHERE f.{a}=%s ORDER BY u.id",
            (uid,),
        )
    )


@app.get("/me/feed")
def feed():
    return dict(
        items=rows(
            """SELECT e.*,u.nickname,m.title FROM (
        SELECT user_id,movie_id,created_at,'rating' AS kind,stars::text AS content FROM rating
        UNION ALL SELECT user_id,movie_id,created_at,'review',body FROM review) e
        JOIN follow f ON f.followee_id=e.user_id JOIN app_user u ON u.id=e.user_id JOIN movie m ON m.id=e.movie_id
        WHERE f.follower_id=%s ORDER BY e.created_at DESC,e.user_id,e.movie_id,e.kind""",
            (member(),),
        )
    )
