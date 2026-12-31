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
  await p.screenshot({ path: "tutor-" + k + ".png", fullPage: true });
};
const line = async (t, i) => {
  await p.fill("#text", t);
  await act("send");
  await seen("已完成 " + i + " / ");
};
const publish = async (reason) => {
  await act("toReview");
  await p.waitForSelector("#reason");
  assert.equal(
    await p.locator(".markrow select:has(option:checked[value=''])").count(),
    0,
  );
  await p.fill("#reason", reason);
  await act("publish");
  await seen("主管签认");
};
const mobile = async (name) => {
  for (const width of [390, 320]) {
    await p.setViewportSize({ width, height: 850 });
    await p.waitForTimeout(160);
    assert.equal(
      await p.evaluate(() => document.documentElement.scrollWidth - innerWidth),
      0,
    );
    if (width === 390) await shot(name);
  }
  await p.setViewportSize({ width: 1360, height: 980 });
};
try {
  await p.goto(testHome + "#notebook");
  await seen("还没有错题");
  await act("home");
  await p.locator(".hero [data-action=open]").click();
  await line("您好，麻烦提供订单号。", 1);
  await line("已经收到，包裹是什么时候送到的？", 2);
  await line("我保证赔付，全额赔付。", 3);
  await line("我更正一下，需要先审核，不能保证全额赔付。", 4);
  await publish("第 3 轮承诺全额赔付，第 4 轮已纠正，保留首次承诺记录。");
  await act("asLearner");
  await p.locator(".book-link").click();
  await seen("我的错题本");
  await p.locator(".mistake").first().waitFor();
  await shot("book");
  await mobile("book-mobile");
  await p.selectOption("#book-kind", "risk");
  await act("openEvidence");
  await p.locator("#r3.flash").waitFor();
  assert.equal(await p.locator(".round-picker button").count(), 4);
  await p.locator("[data-action=roundNote][data-id='1']").click();
  await p.locator("#r1.flash").waitFor();
  await p.locator("[data-action=roundNote][data-id='3']").click();
  await p.locator("#r3.flash").waitFor();
  await p.locator("details.suggestion summary").click();
  assert((await p.locator("#round-text").innerText()).includes("我保证赔付"));
  await shot("notes");
  await mobile("notes-mobile");
  console.log(
    "PASS notebook, filter, highlighted evidence, four notes and sample",
  );
  await act("retryAt");
  await seen("错题重练 · 从 R3 开始");
  await p.locator("#text").waitFor();
  assert.equal(await p.locator("#r2").count(), 1);
  assert.equal(await p.locator("#r3").count(), 0);
  assert(!(await p.locator(".log").innerText()).includes("我保证赔付"));
  await shot("retry");
  await p.fill(
    "#text",
    "抱歉包裹送晚了，我可以代您提交延误补偿申请，结果以平台审核为准，您可以在售后记录查看进度。",
  );
  await act("send");
  await p.locator(".redo-compare").waitFor();
  await seen("规则复核");
  await seen("55 → 100 分");
  assert.equal(await p.locator(".round-picker button").count(), 1);
  await shot("comparison");
  await mobile("compare-mobile");
  await p.locator(".redo-compare [data-action=notebook]").click();
  await p.locator("[data-action=bookFilter][data-id=fixed]").click();
  await p.selectOption("#book-kind", "risk");
  await p.locator(".mistake [data-action=report]").first().waitFor();
  await shot("fixed");
  await p.locator(".mistake [data-action=report]").first().click();
  await seen("55 → 100 分");
  console.log(
    "PASS isolated R3 branch, rules auto-release, 55 to 100, fixed item",
  );
  await act("askCheck");
  assert.equal(await p.inputValue("#appeal-turn"), "3");
  await p.fill(
    "#appeal-text",
    "请核对第三轮的沟通安抚分，前两轮没有回应到货晚带来的不便。",
  );
  await act("submitCheck");
  await seen("已申请 · 待主管复核");
  await act("switchAppeal");
  await seen("学员申请复核");
  await p.selectOption("#s-communication", "15");
  await p.fill(
    "#reason",
    "第三轮才回应买家的不便，前两轮未及时安抚。沟通安抚调整为 15 分。",
  );
  await act("publish");
  await seen("申诉复核结果");
  await seen("原分 100 → 复核后 95 分");
  await shot("appeal");
  await act("asLearner");
  await seen("申诉已处理");
  assert.equal(await p.locator("[data-action=askCheck]").count(), 0);
  await p.locator(".redo-compare [data-action=report]").click();
  await seen("主管签认");
  assert.equal(await p.locator(".round-picker button").count(), 4);
  assert.deepEqual(errors, []);
  console.log(
    "PASS learner appeal, human correction from 100 to 95, original retained, 320/390px",
  );
} catch (e) {
  await p.screenshot({ path: "tutor-error.png", fullPage: true });
  console.log(
    "Browser",
    errors,
    (await p.locator("body").innerText()).slice(-420),
  );
  throw e;
} finally {
  await b.close();
}
