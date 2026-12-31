import { testHome } from "./home.mjs";
// Local browser walkthrough. Test identity only, no external requests.
import { createRequire } from "node:module";
import assert from "node:assert/strict";
const { chromium } = createRequire(import.meta.url)("playwright");
const b = await chromium.launch({ headless: true, channel: "chrome" });
const p = await b.newPage({ viewport: { width: 1360, height: 980 } });
const errors = [];
p.setDefaultTimeout(9000);
p.on("pageerror", (e) => errors.push(String(e)));
p.on("response", (r) => {
  if (!r.ok() && r.status() >= 400) errors.push(r.status() + " " + r.url());
});
const seen = (t) => p.getByText(t, { exact: false }).first().waitFor();
const act = async (k) =>
  p
    .locator('[data-action="' + k + '"]')
    .first()
    .click();
const shot = async (k) => {
  await p.waitForTimeout(220);
  await p.screenshot({ path: "class-" + k + ".png", fullPage: k !== "coaching" });
};
const mobile = async (name) => {
  for (const width of [390, 320]) {
    await p.setViewportSize({ width, height: 850 });
    await p.waitForTimeout(160);
    assert.equal(
      await p.evaluate(() => document.documentElement.scrollWidth - innerWidth),
      0,
    );
    if (name === "coaching") {
      assert.equal(await p.locator("dialog").evaluate((d) => d.scrollWidth - d.clientWidth), 0);
    }
    if (width === 390) await shot(name);
  }
  await p.setViewportSize({ width: 1360, height: 980 });
};
try {
  await p.goto(testHome + "#showcase");
  await seen("春季客服新人班");
  assert.equal(await p.locator("article.classRow").count(), 4);
  assert.doesNotMatch(
    await p.locator(".classSheet").innerText(),
    /undefined|NaN/,
  );
  assert.equal(
    await p
      .locator(".classHeader")
      .evaluate(
        (el) => getComputedStyle(el).gridTemplateColumns.split(" ").length,
      ),
    5,
  );
  await shot("dashboard");
  await mobile("mobile");
  const focusSkill = p.locator('[data-action="classSkill"][data-id="resolution"]');
  assert.match(await focusSkill.innerText(), /问题解决 · 1 份/);
  await focusSkill.click();
  const skill = p.locator("dialog .skillCase");
  assert.equal(await skill.count(), 1);
  assert.match(await skill.innerText(), /周然[\s\S]*0 \/ 20[\s\S]*第 3 轮/);
  await mobile("coaching");
  await act("skillReport");
  await p.locator("#grade-resolution:focus").waitFor();
  assert.match(await p.locator("#grade-resolution").innerText(), /0 \/ 20/);
  await p.locator('.report-links [data-action="cohorts"]').click();
  await seen("春季客服新人班");
  const dl = p.waitForEvent("download");
  await act("classExport");
  assert.match((await dl).suggestedFilename(), /班级成绩/);
  await p
    .locator(".classRow")
    .filter({ hasText: "周然" })
    .getByText("补考", { exact: true })
    .click();
  await seen("已派发新任务");
  assert.equal(await p.locator('[data-action="classSkill"]').count(), 0);
  await seen("暂未发现低于 15 分的维度");
  await p
    .locator(".classRow")
    .filter({ hasText: "周然" })
    .getByText("详情 →")
    .click();
  await seen("第 2 次");
  await act("close");
  await p
    .locator("article.classRow")
    .filter({ hasText: "周然" })
    .getByText("详情 →")
    .click();
  await act("classSwitch");
  await seen("我的进度");
  await p
    .locator("article.classRow .course")
    .last()
    .locator("button.score")
    .click();
  await seen("考核可查店铺政策");
  await p.locator(".policy-card + .compose #text").waitFor();
  await p.locator("#policy-entry [data-article]").click();
  assert.ok((await p.locator(".kb-article p").first().innerText()).length > 4);
  assert.equal(await p.locator(".next-guide,.guide-switch").count(), 0);
  await mobile("exam-policy");
  assert.equal(await p.locator(".hints").count(), 0);
  await p.goto(testHome + "#showcase");
  await p.reload();
  await seen("春季客服新人班");
  await act("classNew");
  await p.fill("#className", "售后服务二班");
  await p.fill("#newNames", "明月，松风");
  await p.check('[name=trainee][value="U-01"]');
  await act("classCreate");
  await seen("已为 3 名学员派发 6 项必修任务");
  await p
    .locator("article.classRow")
    .filter({ hasText: "明月" })
    .getByText("详情 →")
    .click();
  await act("classSwitch");
  await seen("我的进度");
  assert.equal(await p.locator("article.classRow").count(), 1);
  await seen("未解锁");
  await act("open");
  await p.waitForSelector("#text");
  await shot("practice");
  assert.deepEqual(errors, []);
  console.log(
    "PASS 主管成绩、低分定位、移动布局、导出、补考历史、批量派题、学员隔离与开练",
  );
} finally {
  await b.close();
}
