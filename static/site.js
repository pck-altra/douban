const $ = (id) => document.getElementById(id);
const view = $("view"),
  notice = $("notice");
let user,
  token,
  page = 1,
  keyword = "",
  genre = "";
function el(tag, text, cls) {
  const node = document.createElement(tag);
  if (text != null) node.textContent = text;
  if (cls) node.className = cls;
  return node;
}
function group(cls, ...children) {
  const node = el("div", null, cls);
  node.append(...children);
  return node;
}
function input(label, type = "text") {
  const n = el(type === "textarea" ? "textarea" : "input");
  if (n.tagName === "INPUT") n.type = type;
  n.placeholder = label;
  n.setAttribute("aria-label", label);
  return n;
}
function select(label, options) {
  const n = el("select");
  n.setAttribute("aria-label", label);
  for (const [value, text] of options) n.add(new Option(text, value));
  return n;
}
async function run(fn) {
  notice.textContent = "";
  try {
    await fn();
  } catch (err) {
    notice.textContent = err.message;
    window.scrollTo(0, 0);
  }
}
function button(label, fn) {
  const b = el("button", label);
  b.onclick = () => run(fn);
  return b;
}
function start(title) {
  view.replaceChildren(el("h1", title));
}
async function api(path, method = "GET", data) {
  const res = await fetch(path, {
    method,
    headers: {
      "X-CSRF-Token": token || "",
      "Content-Type": "application/json",
    },
    body: data === undefined ? undefined : JSON.stringify(data),
  });
  const json =
    res.status === 204
      ? null
      : await res.json().catch(() => ({ error: "服务暂时不可用" }));
  const redact = (key, value) =>
    ["password", "csrf_token", "password_hash"].includes(key) ? "••••" : value;
  const payload = JSON.stringify({ request: data, response: json }, redact, 2);
  $("log").textContent = (
    method +
    " " +
    path +
    " → " +
    res.status +
    "\n" +
    payload.slice(0, 4000) +
    "\n\n" +
    $("log").textContent
  ).slice(0, 18000);
  if (!res.ok) throw Error(json?.error || "请求失败");
  return json;
}
async function sessionInfo() {
  const s = await api("/auth/session");
  user = s.user_id;
  token = s.csrf_token;
  $("account").textContent = user
    ? s.nickname || "账号 #" + user
    : "登录 / 注册";
}
function auth() {
  start(user ? "当前账号 #" + user : "登录或注册");
  if (user) {
    view.append(
      button("退出登录", async () => {
        await api("/auth/logout", "POST");
        $("log").textContent = "";
        await sessionInfo();
        await catalog();
      }),
    );
    return;
  }
  const name = input("用户名"),
    pwd = input("密码", "password"),
    nick = input("注册昵称");
  async function submit(register) {
    const data = {
      username: name.value,
      password: pwd.value,
      nickname: nick.value,
    };
    if (register) await api("/auth/register", "POST", data);
    await api("/auth/login", "POST", data);
    await sessionInfo();
    await catalog();
  }
  view.append(
    group(
      "row",
      name,
      pwd,
      nick,
      button("登录", () => submit(false)),
      button("注册并登录", () => submit(true)),
    ),
  );
}
function movieLink(m) {
  return button(m.title, () => movie(m.id));
}
function cards(items, movieButton = movieLink) {
  const grid = group("grid");
  for (const m of items)
    grid.append(
      group(
        "card",
        movieButton(m),
        el(
          "p",
          m.release_year +
            " · " +
            (m.avg_stars
              ? Number(m.avg_stars).toFixed(1) + " 星"
              : "暂无评分") +
            " · " +
            m.rating_count +
            " 人",
          "muted",
        ),
      ),
    );
  return grid;
}
async function catalog(collection = null) {
  const tags = await api("/tags"),
    res = await api(
      "/movies?" + new URLSearchParams({ q: keyword, tag: genre, page }),
    );
  start(collection ? "选电影加入《" + collection.name + "》" : "电影目录");
  const q = input("搜索片名");
  q.value = keyword;
  const note = input("选填推荐语");
  if (collection) {
    note.value = collection.draft || "";
    note.oninput = () => {
      collection.draft = note.value;
    };
  }
  function pickMovie(m) {
    const included = collection.items.some((item) => item.id === m.id);
    const pick = button(
      included ? m.title + "（已加入）" : m.title,
      async () => {
        pick.disabled = true;
        try {
          await api(
            "/collections/" + collection.id + "/items/" + m.id,
            "PUT",
            note.value.trim() ? { note: note.value } : {},
          );
          await collectionPage(collection.id);
          notice.textContent = "已加入《" + collection.name + "》：" + m.title;
        } finally {
          pick.disabled = false;
        }
      },
    );
    pick.disabled = included;
    return pick;
  }
  if (collection)
    view.append(
      group(
        "row",
        note,
        button("返回片单", () => collectionPage(collection.id)),
      ),
    );
  const t = select("电影类型", [
    ["", "全部类型"],
    ...tags.items.map((x) => [x.name, x.name]),
  ]);
  t.value = genre;
  async function search() {
    keyword = q.value;
    genre = t.value;
    page = 1;
    await catalog(collection);
  }
  q.onkeydown = (e) => {
    if (e.key === "Enter") run(search);
  };
  t.onchange = () => run(search);
  view.append(
    group("row", q, t, button("搜索", search)),
    el("small", "共 " + res.total + " 部"),
    cards(res.items, collection ? pickMovie : movieLink),
  );
  if (page > 1)
    view.append(
      button("上一页", () => {
        page--;
        return catalog(collection);
      }),
    );
  if (page * res.page_size < res.total)
    view.append(
      button("下一页", () => {
        page++;
        return catalog(collection);
      }),
    );
}
const states = [
  ["wish", "想看"],
  ["watching", "在看"],
  ["watched", "看过"],
];
async function movie(id) {
  const d = await api("/movies/" + id),
    me = user ? await api("/me") : null;
  start(d.title);
  view.append(button("返回电影目录", catalog));
  view.append(
    el(
      "p",
      [d.release_year, d.directors.join(" / "), d.tags.join(" · ")].join(
        " ｜ ",
      ),
      "muted",
    ),
    el("p", d.synopsis),
    group(
      "card",
      el(
        "strong",
        "本站 " +
          (d.avg_stars ? Number(d.avg_stars).toFixed(1) + " / 5" : "暂无评分") +
          " · " +
          d.rating_count +
          " 人",
      ),
      el("p", "豆瓣参考分 " + (d.source_score_10 ?? "暂无") + " / 10"),
      el(
        "small",
        [1, 2, 3, 4, 5]
          .map((i) => i + "星 " + d["star_" + i + "_count"] + " 人")
          .join(" ｜ "),
      ),
    ),
  );
  const refresh = async (path, method, data) => {
    await api(path, method, data);
    await movie(id);
  };
  if (me) {
    view.append(el("h2", "我的记录"));
    for (const [kind, label, key, control] of [
      ["marks", "观看状态", "status", select("观看状态", states)],
      [
        "ratings",
        "评分",
        "stars",
        select(
          "评分",
          [1, 2, 3, 4, 5].map((i) => [i, i + " 星"]),
        ),
      ],
      ["reviews", "短评", "body", input("写短评", "textarea")],
    ]) {
      const old = me[kind].find((x) => x.id === id),
        path = "/me/" + kind + "/" + id;
      if (old) control.value = old[key];
      const row = group(
        "row",
        el("span", label),
        control,
        button("保存" + label, () =>
          refresh(path, kind === "marks" ? "PUT" : old ? "PATCH" : "POST", {
            [key]: kind === "ratings" ? Number(control.value) : control.value,
          }),
        ),
      );
      if (old)
        row.append(button("删除" + label, () => refresh(path, "DELETE")));
      view.append(row);
    }
    if (me.collections.length) {
      const list = select(
          "我的片单",
          me.collections.map((c) => [c.id, c.name]),
        ),
        note = input("推荐语");
      view.append(
        group(
          "row",
          list,
          note,
          button("加入片单", async () => {
            await api(
              "/collections/" + list.value + "/items/" + id,
              "PUT",
              note.value.trim() ? { note: note.value } : {},
            );
            await collectionPage(list.value);
          }),
        ),
      );
    }
  } else view.append(button("登录后评价", auth));
  view.append(el("h2", "短评 · " + d.reviews.length));
  for (const r of d.reviews) {
    const card = group(
      "card",
      el("strong", r.nickname),
      el("p", r.body),
      el("small", "有用 " + r.like_count),
    );
    if (user && user !== r.user_id)
      card.append(
        button(r.liked ? "取消点赞" : "有用", () =>
          refresh("/reviews/" + r.id + "/like", r.liked ? "DELETE" : "PUT"),
        ),
      );
    view.append(card);
  }
}
async function lists() {
  const res = await api("/collections");
  start("公开片单");
  if (user) {
    const name = input("片单名称"),
      desc = input("片单简介");
    view.append(
      group(
        "row",
        name,
        desc,
        button("创建片单", async () => {
          const c = await api("/collections", "POST", {
            name: name.value,
            description: desc.value,
          });
          await collectionPage(c.id);
        }),
      ),
    );
  }
  if (!res.items.length) view.append(el("p", "暂无公开片单。"));
  for (const c of res.items)
    view.append(
      group(
        "card",
        button(c.name, () => collectionPage(c.id)),
        el("small", " · " + c.nickname),
        el("p", c.description),
      ),
    );
}
async function collectionPage(id) {
  const c = await api("/collections/" + id);
  start(c.name);
  view.append(el("p", c.description));
  for (const m of c.items) {
    const row = group("card", movieLink(m), el("p", m.note));
    if (user === c.owner_id)
      row.append(
        button("移出片单", async () => {
          await api("/collections/" + id + "/items/" + m.id, "DELETE");
          await collectionPage(id);
        }),
      );
    view.append(row);
  }
  if (user === c.owner_id)
    view.append(
      button("选电影加入片单", () => {
        page = 1;
        keyword = "";
        genre = "";
        return catalog(c);
      }),
      button("删除片单", async () => {
        if (confirm("删除整个片单？")) {
          await api("/collections/" + id, "DELETE");
          await lists();
        }
      }),
    );
}
async function mine() {
  if (!user) return auth();
  const me = await api("/me");
  start("我的记录");
  for (const [key, title] of [
    ["marks", "观看状态"],
    ["ratings", "我的评分"],
    ["reviews", "我的短评"],
    ["collections", "我的片单"],
  ]) {
    view.append(el("h2", title));
    if (!me[key].length) view.append(el("small", "暂无记录"));
    for (const r of me[key])
      view.append(
        key === "collections"
          ? button(r.name, () => collectionPage(r.id))
          : group(
              "row",
              movieLink(r),
              el(
                "span",
                Object.fromEntries(states)[r.status] ??
                  r.body ??
                  r.stars + " 星",
              ),
            ),
      );
  }
}
async function community() {
  const people = await api("/users");
  start("影友与动态");
  if (user) {
    for (const [key, label] of [
      ["following", "我的关注"],
      ["followers", "我的粉丝"],
    ]) {
      const r = await api("/users/" + user + "/" + key);
      view.append(
        el(
          "p",
          label + "：" + (r.items.map((x) => x.nickname).join("、") || "暂无"),
        ),
      );
    }
    const feed = await api("/me/feed");
    view.append(el("h2", "关注动态"));
    if (!feed.items.length) view.append(el("p", "暂无动态"));
    for (const e of feed.items)
      view.append(
        group(
          "card",
          el("strong", e.nickname),
          movieLink({ id: e.movie_id, title: e.title }),
          el("p", e.content + (e.kind === "rating" ? " 星" : "")),
          el("small", new Date(e.created_at).toLocaleString()),
        ),
      );
  }
  view.append(el("h2", "影友"));
  const grid = group("grid");
  view.append(grid);
  for (const p of people.items) {
    const row = group("card", el("span", p.nickname + " "));
    grid.append(row);
    if (user && user !== p.id)
      row.append(
        button(p.following ? "取消关注" : "关注", async () => {
          await api("/me/following/" + p.id, p.following ? "DELETE" : "PUT");
          await community();
        }),
      );
  }
}
for (const [label, fn] of [
  ["电影", catalog],
  [
    "高分榜",
    async () => {
      const r = await api("/rankings");
      start("高分榜");
      view.append(cards(r.items));
    },
  ],
  ["片单", lists],
  ["社区", community],
  ["我的", mine],
])
  $("nav").append(button(label, fn));
$("account").onclick = () => run(auth);
run(async () => {
  await sessionInfo();
  await catalog();
});
