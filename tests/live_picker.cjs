const { chromium } = require("playwright");
(async () => {
  const b = await chromium.launch({
    executablePath: process.env.CHROME_BIN || undefined,
  });
  try {
    const p = await b.newPage({ viewport: { width: 390, height: 844 } });
    p.setDefaultTimeout(5000);
    const click = (name) =>
      p.getByRole("button", { name, exact: true }).click();
    const fill = (s, v) => p.getByPlaceholder(s, { exact: true }).fill(v);
    const wait = (s) => p.getByText(s, { exact: true }).first().waitFor();
    const url = process.env.TEST_BASE_URL;
    if (!url || !/^http:\/\/127[.]0[.]0[.]1:[0-9]+$/.test(url))
      throw Error("请设置独立测试库对应的 TEST_BASE_URL");
    await p.goto(url);
    await wait("共 20 部");
    await click("登录 / 注册");
    await fill("用户名", "flow" + Date.now());
    await fill("密码", "local-flow-123");
    await fill("注册昵称", "课程验收");
    await click("注册并登录");
    await wait("课程验收");
    await click("片单");
    const listName = "周末影院" + Date.now();
    await fill("片单名称", listName);
    await click("创建片单");
    await click("选电影加入片单");
    await fill("选填推荐语", "周末重看");
    await fill("搜索片名", "一出好戏");
    await click("搜索");
    await wait("共 1 部");
    await click("一出好戏");
    await wait("周末重看");
    await p.reload();
    await wait("课程验收");
    await click("片单");
    await click(listName);
    await wait("周末重看");
    await click("一出好戏");
    await p.getByLabel("评分", { exact: true }).selectOption("5");
    await click("保存评分");
    await wait("本站 4.5 / 5 · 2 人");
    await click("删除评分");
    await wait("本站 4.0 / 5 · 1 人");
    await click("课程验收");
    await click("退出登录");
    await wait("登录 / 注册");
    console.log(
      "PASS Chrome 390px live signup, picker note, reload, rating +/- and logout",
    );
  } finally {
    await b.close();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
