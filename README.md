# 新豆瓣 · 电影评分与兴趣社区

基于 Flask 与 PostgreSQL 的本地课程项目。游客可检索 20 部电影并浏览榜单与片单。注册后可管理观看记录、评分和短评，创建片单、点赞和关注影友。

[项目完成报告](docs/项目完成报告.md) · [数据库设计与 ER 图](docs/数据库设计文档.md) · [测试用例与结果](docs/测试用例与结果.md) · [AI 使用日志](docs/AI使用日志.md)

## 首次运行

启动 PostgreSQL 服务，使用有建库及启用 pg_trgm 权限的本地账号。进入仓库根目录。以下命令在 macOS 或 Linux 终端执行。

在当前目录执行以下命令。需要 Python 3.9 及以上、PostgreSQL 和 pg_trgm，数据库连接沿用 libpq 的 PGDATABASE、PGHOST、PGPORT、PGUSER 等环境变量。

打开 [本地网页](http://127.0.0.1:5058/) 前，先完成下面的初始化。

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
export PGDATABASE=new_douban
createdb "$PGDATABASE"
psql -X -v ON_ERROR_STOP=1 -f schema.sql
python scripts/import_movie.py data/*.json
python -m flask --app app run --host 127.0.0.1 --port 5058
```

建库和执行 schema.sql 只需在首次初始化时进行。已建好表时，从导入命令开始。可在 psql 中查询样本：

```sql
SELECT m.title, m.source_score_10, s.avg_stars, s.rating_count, s.star_4_count
FROM movie m JOIN v_movie_rating_stats s ON s.movie_id = m.id
WHERE m.source_subject_id = '26985127';
```

## 批量样本与实测

本机 PostgreSQL 14.20 的数据库为 `new_douban`，端口 5432。实测先导入原有《一出好戏》，随后连续两次将 `data/*.json` 交给导入脚本。

| 阶段 | 影片 | 短评 | 评分 |
|---|---:|---:|---:|
| 原有样本 | 1 | 1 | 1 |
| 首次批量导入后 | 20 | 58 | 56 |
| 重复批量导入后 | 20 | 58 | 56 |

新增的 19 部影片各有 3 条短评，其中 2 条没有公开星级。每部影片的短评数、评分人数均与清洗文件吻合，第二次新增 0 行，13 张表与评分统计视图的记录逐字段一致。下面的查询可复核三项总数：

```sql
SELECT (SELECT count(*) FROM movie) AS movies,
       (SELECT count(*) FROM review) AS reviews,
       (SELECT count(*) FROM rating) AS ratings;
```

新增样本取自固定提交的历史数据。准备脚本按条目编号关联电影和短评，按归档顺序选取 19 部满足条件的影片，每部取前三条长度不超过 75 个字符、作者各异且有来源编号的短评，再调用现有单片清洗函数。归档只提供导演姓名，按影片署名位置复用导演记录。每个清洗文件同时记录影片和短评的来源地址。[Top250 样本来源](https://github.com/iphysresearch/TOP250movie_douban/tree/0c6734620ce3d06cddd46de5d48ffb7f79fb62ae/douban_movie/data)

随附的 20 个 JSON 可直接离线导入。如需从固定归档重新清洗新增的 19 部影片，运行：

```sh
python scripts/prepare_batch.py data
```

## 采集与清洗

项目已直接从[豆瓣电影 Top 250 首页](https://movie.douban.com/top250)采集到 9 部匹配影片的十分制参考分，按条目编号合并。其余 11 部参考分及 58 条短评来自下文的历史归档。score_source_url 记录榜单地址，archive_fetched_at 保留原归档读取时间，fetched_at 对应最新参考分抓取时间。榜单会变化，重新抓取的匹配数量和分数可能不同。随附样本可完全离线导入。

自选刷新步骤：

```sh
python scripts/refresh_scores.py data
python scripts/import_movie.py data/*.json
```


采集器每次请求一部影片的公开详情页，提取页面内已经展示的导演、类型、简介、总评和短评。遇到重定向、限流或缺少必需字段时退出。实时采集命令如下，条目编号可替换：

```sh
python scripts/collect_movie.py 26985127 raw.json
python scripts/clean_movie.py raw.json cleaned.json
python scripts/import_movie.py cleaned.json
```

本次访问豆瓣实时条目时收到了验证页重定向。随附的《一出好戏》取自已公开的豆瓣电影详情历史响应。文件中的 7.3 分属于该响应，fetched_at 是本项目读取归档的时刻。下面的命令可从同一版本重新采集。采集时间会随重新请求而变动。[历史响应原文](https://github.com/shichunlei/-Api/blob/b6a0e73c381a82a4754ee19a3689fee80f385595/%E8%B1%86%E7%93%A3%E7%94%B5%E5%BD%B1.md#subject)

```sh
python scripts/collect_movie.py 26985127 raw.json --archive
python scripts/clean_movie.py raw.json cleaned.json
```

清洗会规范空白和年份、去重标签及短评、把作者标识转换为稳定的匿名样本用户名。丢失来源编号、作者或正文的短评会被跳过；无可见星级的短评仍可入库。缺少发表时间时以采集时间代替。清洗后的 JSON 保留来源地址，离线导入只需该文件。

## 重复导入的行为与实测

脚本用于初始化样本。按条目编号、导演来源编号、标签名、样本用户名和短评编号复用实体，并按关联表的联合主键去重。缺少来源编号的导演，在同一影片的署名位置核对名字后复用。首次导入后保留原电影资料、短评和个人评分。带有更新榜单时间的记录可刷新豆瓣参考分及抓取时间，新出现的关联和样本短评可补入。每部影片单独提交事务，署名冲突或短评编号指向不同影片、作者时整片回滚。

此前在 PostgreSQL 14.20 的独立测试实例中连续导入《一出好戏》单片文件两次。首次新增电影、导演、署名各 1 行，标签和影片标签关联各 2 行，匿名用户、短评和评分各 1 行，共 10 行。第二次新增 0 行。逐字段比较两次导入后的 13 张业务表及统计视图，结果一致。本站均分 4.0，评分人数 1，四星人数 1。再将同一短评编号用于另一部影片时导入失败，数据库内容与失败前一致。

## Flask JSON 接口

在项目目录安装 requirements.txt 的依赖，设置 PGDATABASE=new_douban 后运行：

```sh
python -m unittest discover -s tests -v
```

上述测试可在服务停止时运行。数据库使用本机 PostgreSQL 连接配置。可用 FLASK_SECRET_KEY 设置持久的随机签名密钥；默认生成的密钥在进程重启后失效。集成测试针对随附的 20 部样本，账号测试会创建并清理专用临时用户。

| 方法和路径 | 请求与返回 |
|---|---|
| GET /auth/session | 返回当前 user_id（游客为 null）与 csrf_token。客户端保留会话 Cookie，后续 POST 在 X-CSRF-Token 请求头传令牌。 |
| POST /auth/register | JSON 字段 username、nickname、password。成功返回 201，重名返回 409。 |
| POST /auth/login | JSON 字段 username、password。成功后使用响应中的新 CSRF 令牌。凭据错误返回 401。 |
| POST /auth/logout | 清除当前会话，返回 204。 |
| GET /movies | q 按片名作大小写不敏感的字面子串搜索，tag 按标签名精确匹配，可组合。page 从 1 开始，page_size 默认 10，最大 100。返回 total、items 和分页信息。 |
| GET /movies/{id} | 使用列表中的数据库 id。返回基本资料、署名顺序、标签、两种评分、本站星级分布及含作者和点赞数的短评。不存在返回 404。 |

### 本人的电影记录

以下写接口使用登录后的 Cookie 和 X-CSRF-Token，路径中的 id 为电影列表返回的数据库主键。

| 路径 | 方法与请求体 |
|---|---|
| /me/marks/{id} | PUT 提交 status（wish、watching 或 watched），再次 PUT 切换状态；DELETE 清除。 |
| /me/ratings/{id} | POST 提交 stars（1～5 的 JSON 整数）；PATCH 改分；DELETE 删分。POST 同时传入 body 时，评分与短评在同一事务创建。 |
| /me/reviews/{id} | POST 提交非空 body；PATCH 修改正文；DELETE 删除自己的短评。 |

重复创建评分或短评返回 409，非法字段值返回 422。修改或删除本人尚未创建的记录返回 404。可通过 GET /movies/{id} 核对提交后的统计和短评。

## 第一版网页与社区功能

本地开发入口为 http://127.0.0.1:5058/ 。已有 new_douban 数据库和 20 部样本时，在本目录运行：

```sh
PGDATABASE=new_douban python -m flask --app app run --host 127.0.0.1 --port 5058
```

打开“登录 / 注册”后可注册并直接登录。在电影详情中保存或删除观看状态、评分和短评。先在“片单”创建列表，再到影片详情填写推荐语并加入片单。“社区”提供关注、取消关注、粉丝与关注动态。“我的”汇总该账号的评价、标记和片单。页底“接口调试记录”按时间倒序显示当前页面发出的 HTTP 方法、路径、状态码及请求和响应摘要，自动隐藏密码和 CSRF 令牌。

| 功能 | HTTP 接口 |
|---|---|
| 标签、高分榜、个人记录 | GET /tags、/rankings、/me |
| 公开片单、创建片单 | GET、POST /collections |
| 片单详情、删除片单 | GET、DELETE /collections/{id} |
| 加入影片或更新推荐语、移出影片 | PUT、DELETE /collections/{id}/items/{movie_id} |
| 点赞与取消 | PUT、DELETE /reviews/{id}/like |
| 影友名录、个人片单 | GET /users、/users/{id}/collections |
| 关注与取消 | PUT、DELETE /me/following/{user_id} |
| 关注、粉丝、动态 | GET /users/{id}/following、/users/{id}/followers、/me/feed |

调试两人互动时可用普通窗口和无痕窗口分别登录不同账号。评分统计来自 PostgreSQL 视图。点赞、关注和片单条目使用已有的唯一约束；片单内容变更会检查所有者。
