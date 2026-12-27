const { chromium } = require("playwright");
const fs = require("fs");
const assert = require("node:assert/strict");
(async () => {
  const browser = await chromium.launch({
    executablePath: process.env.CHROME_BIN || undefined,
  });
  try {
    const p = await browser.newPage();
    p.setDefaultTimeout(5000);
    const c = {
      id: 18,
      owner_id: 7,
      name: "选片测试",
      description: "",
      items: [],
    };
    const m = {
      id: 22,
      title: "测试影片",
      release_year: 2020,
      rating_count: 0,
    };
    const requests = [];
    let failNextAdd = true;
    await p.route("http://picker.test/**", async (route) => {
      const req = route.request(),
        u = new URL(req.url()),
        path = u.pathname;
      if (path === "/")
        return route.fulfill({
          contentType: "text/html; charset=utf-8",
          body: fs.readFileSync("templates/index.html"),
        });
      if (path === "/static/site.js")
        return route.fulfill({
          contentType: "application/javascript",
          body: fs.readFileSync("static/site.js"),
        });
      if (path === "/static/site.css") return route.fulfill({ body: "" });
      requests.push([req.method(), path]);
      if (req.method() === "PUT" && path === "/collections/18/items/22") {
        if (failNextAdd) {
          failNextAdd = false;
          return route.fulfill({
            status: 503,
            json: { error: "暂时无法保存" },
          });
        }
        assert.deepEqual(req.postDataJSON(), { note: "值得重看" });
        c.items.push(m);
        return route.fulfill({ status: 204 });
      }
      const result = {
        "/auth/session": { user_id: 7, csrf_token: "test" },
        "/tags": { items: [] },
        "/movies": {
          items:
            u.searchParams.get("page") === "2"
              ? [m]
              : [{ ...m, id: 21, title: "测试首页" }],
          total: 11,
          page_size: 10,
        },
        "/collections": { items: [c] },
        "/collections/18": c,
        "/movies/22": { ...m, tags: [], directors: [], reviews: [] },
        "/me": { marks: [], ratings: [], reviews: [], collections: [] },
      }[path];
      return route.fulfill({ json: result ?? {} });
    });
    const click = (name) =>
      p.getByRole("button", { name, exact: true }).click();
    await p.goto("http://picker.test/");
    await click("片单");
    await click("选片测试");
    await click("选电影加入片单");
    await p.getByPlaceholder("选填推荐语").fill("值得重看");
    await p.getByPlaceholder("搜索片名").fill("测试");
    await click("搜索");
    await click("下一页");
    await p.getByRole("button", { name: m.title, exact: true }).waitFor();
    await click(m.title);
    await p.getByText("暂时无法保存", { exact: true }).waitFor();
    assert.equal(c.items.length, 0);
    await click(m.title);
    await p.getByText("已加入《选片测试》：测试影片").waitFor();
    assert.deepEqual(
      requests.filter(([method]) => method === "PUT"),
      Array(2).fill(["PUT", "/collections/18/items/22"]),
    );
    assert.equal(
      requests.filter(([, path]) => path === "/movies/22").length,
      0,
    );
    await click("选电影加入片单");
    await click("下一页");
    assert.ok(
      await p.getByRole("button", { name: "测试影片（已加入）" }).isDisabled(),
    );
    await click("电影");
    await click(m.title);
    await p.getByRole("heading", { name: m.title, exact: true }).waitFor();
    console.log(
      "PASS: selected collection, pagination, failed save + retry, duplicate prevention, catalog detail.",
    );
  } finally {
    await browser.close();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
