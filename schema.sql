-- 新豆瓣：在空数据库上执行 psql -X -v ON_ERROR_STOP=1 -d new_douban -f schema.sql
BEGIN;

CREATE EXTENSION IF NOT EXISTS pg_trgm;

CREATE TABLE app_user (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    username text NOT NULL UNIQUE CHECK (
        username <> '' AND username = lower(username)
        AND username !~ '^[[:space:]]|[[:space:]]$'
    ),
    nickname text NOT NULL CHECK (nickname ~ '[^[:space:]]'),
    account_kind text NOT NULL DEFAULT 'member' CHECK (account_kind IN ('member', 'sample')),
    password_hash text,
    created_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT user_password_policy CHECK (
        (account_kind = 'member' AND password_hash IS NOT NULL AND password_hash ~ '[^[:space:]]')
        OR (account_kind = 'sample' AND password_hash IS NULL)
    ),
    -- 采集脚本使用 sample: 前缀，与注册用户名隔离。
    CONSTRAINT user_sample_namespace CHECK (
        (account_kind = 'sample') = starts_with(username, 'sample:')
    )
);

CREATE TABLE movie (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    source_subject_id text NOT NULL UNIQUE CHECK (source_subject_id ~ '[^[:space:]]'),
    title text NOT NULL CHECK (title ~ '[^[:space:]]'),
    release_year smallint NOT NULL CHECK (release_year > 0),
    synopsis text NOT NULL CHECK (synopsis ~ '[^[:space:]]'),
    source_score_10 numeric(3,1) CHECK (source_score_10 BETWEEN 0 AND 10),
    fetched_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE director (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name text NOT NULL CHECK (name ~ '[^[:space:]]'),
    source_person_id text UNIQUE CHECK (source_person_id ~ '[^[:space:]]')
);

CREATE TABLE movie_director (
    movie_id bigint NOT NULL REFERENCES movie,
    director_id bigint NOT NULL REFERENCES director,
    credit_order smallint NOT NULL CHECK (credit_order > 0),
    PRIMARY KEY (movie_id, director_id),
    UNIQUE (movie_id, credit_order)
);

CREATE TABLE tag (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name text NOT NULL UNIQUE CHECK (name <> '' AND name !~ '^[[:space:]]|[[:space:]]$')
);

CREATE TABLE movie_tag (
    movie_id bigint NOT NULL REFERENCES movie,
    tag_id bigint NOT NULL REFERENCES tag,
    PRIMARY KEY (movie_id, tag_id)
);

CREATE TABLE watch_mark (
    user_id bigint NOT NULL REFERENCES app_user,
    movie_id bigint NOT NULL REFERENCES movie,
    status text NOT NULL CHECK (status IN ('wish', 'watching', 'watched')),
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id, movie_id)
);

CREATE TABLE rating (
    user_id bigint NOT NULL REFERENCES app_user,
    movie_id bigint NOT NULL REFERENCES movie,
    stars smallint NOT NULL CHECK (stars BETWEEN 1 AND 5),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id, movie_id)
);

CREATE TABLE review (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id bigint NOT NULL REFERENCES app_user,
    movie_id bigint NOT NULL REFERENCES movie,
    body text NOT NULL CHECK (body ~ '[^[:space:]]'),
    source_review_id text UNIQUE CHECK (source_review_id ~ '[^[:space:]]'),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (user_id, movie_id)
);

-- 点赞接口写入时校验短评作者与当前用户不同。
CREATE TABLE review_like (
    user_id bigint NOT NULL REFERENCES app_user,
    review_id bigint NOT NULL REFERENCES review ON DELETE CASCADE,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id, review_id)
);

CREATE TABLE collection (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    owner_id bigint NOT NULL REFERENCES app_user,
    name text NOT NULL CHECK (name ~ '[^[:space:]]'),
    description text NOT NULL DEFAULT '',
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE collection_item (
    collection_id bigint NOT NULL REFERENCES collection ON DELETE CASCADE,
    movie_id bigint NOT NULL REFERENCES movie,
    note text NOT NULL DEFAULT '',
    added_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (collection_id, movie_id)
);

CREATE TABLE follow (
    follower_id bigint NOT NULL REFERENCES app_user,
    followee_id bigint NOT NULL REFERENCES app_user,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (follower_id, followee_id),
    CHECK (follower_id <> followee_id)
);

-- 只在业务值改变时刷新编辑时间，发表时间仍用于关注动态排序。
CREATE FUNCTION set_updated_at() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    NEW.updated_at := statement_timestamp();
    RETURN NEW;
END;
$$;

CREATE TRIGGER watch_mark_updated_at BEFORE UPDATE OF status ON watch_mark
FOR EACH ROW WHEN (OLD.status IS DISTINCT FROM NEW.status) EXECUTE FUNCTION set_updated_at();

CREATE TRIGGER rating_updated_at BEFORE UPDATE OF stars ON rating
FOR EACH ROW WHEN (OLD.stars IS DISTINCT FROM NEW.stars) EXECUTE FUNCTION set_updated_at();

CREATE TRIGGER review_updated_at BEFORE UPDATE OF body ON review
FOR EACH ROW WHEN (OLD.body IS DISTINCT FROM NEW.body) EXECUTE FUNCTION set_updated_at();

-- 目录搜索与标签反查。
CREATE INDEX movie_title_trgm_idx ON movie USING gin (title gin_trgm_ops);
CREATE INDEX movie_tag_by_tag_idx ON movie_tag (tag_id, movie_id);

-- 详情页统计、短评分页、点赞计数。
CREATE INDEX rating_movie_stars_idx ON rating (movie_id, stars);
CREATE INDEX review_movie_recent_idx ON review (movie_id, created_at DESC, id DESC);
CREATE INDEX review_like_by_review_idx ON review_like (review_id);

-- 个人片单、粉丝列表与按发表时间合并的关注动态。
CREATE INDEX collection_owner_recent_idx ON collection (owner_id, created_at DESC);
CREATE INDEX follow_by_followee_idx ON follow (followee_id, follower_id);
CREATE INDEX rating_user_recent_idx ON rating (user_id, created_at DESC);
CREATE INDEX review_user_recent_idx ON review (user_id, created_at DESC);

-- 本站五星评分仅来自 rating。豆瓣参考分保留在 movie.source_score_10。
CREATE VIEW v_movie_rating_stats AS
SELECT m.id AS movie_id,
       s.avg_stars,
       COALESCE(s.rating_count, 0) AS rating_count,
       COALESCE(s.star_1_count, 0) AS star_1_count,
       COALESCE(s.star_2_count, 0) AS star_2_count,
       COALESCE(s.star_3_count, 0) AS star_3_count,
       COALESCE(s.star_4_count, 0) AS star_4_count,
       COALESCE(s.star_5_count, 0) AS star_5_count
FROM movie AS m
LEFT JOIN (
    SELECT movie_id,
           avg(stars) AS avg_stars,
           count(*) AS rating_count,
           count(*) FILTER (WHERE stars = 1) AS star_1_count,
           count(*) FILTER (WHERE stars = 2) AS star_2_count,
           count(*) FILTER (WHERE stars = 3) AS star_3_count,
           count(*) FILTER (WHERE stars = 4) AS star_4_count,
           count(*) FILTER (WHERE stars = 5) AS star_5_count
    FROM rating
    GROUP BY movie_id
) AS s ON s.movie_id = m.id;

COMMIT;
