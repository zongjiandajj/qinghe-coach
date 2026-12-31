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
  await p.screenshot({ path: "growth-" + k + ".png", fullPage: true });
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
const focus = async (name) => {
  await p.waitForSelector("#text");
  await p
    .locator(".growth-chip")
    .getByText("沟通安抚专项", { exact: true })
    .waitFor();
  assert((await p.locator(".growth-chip").innerText()).includes(name));
};
try {
  await p.goto(testHome + "#growth");
  await seen("还没有已发布");
  assert.equal(await p.locator(".growth-zero small").count(), 5);
  assert.equal(await p.locator(".growth-compare").count(), 0);
  await shot("fresh");
  await act("home");
  await p.locator(".hero [data-action=open]").click();
  await line("您好，麻烦提供订单号。", 1);
  await line("已经收到，包裹是什么时候送到的？", 2);
  await line("我会提交审核，结果以审核为准。", 3);
  await publish("核实了订单和时间。开场只有问候，未回应买家的不便。");
  await act("growth");
  await seen("林小满的能力成长");
  await p.selectOption("#growth-person", "U-03");
  await seen("周然的能力成长");
  await seen("还没有已发布");
  await p.selectOption("#growth-person", "U-01");
  await seen("林小满的能力成长");
  await p.locator(".route-text h2").getByText("沟通安抚").waitFor();
  await shot("coach");
  await act("growthQuote");
  await p.waitForSelector(".flash");
  await act("growth");
  await seen("林小满的能力成长");
  await act("takeGrowth");
  await seen("切为学员开始");
  await act("takeGrowth");
  await focus("带教练习");
  for (let i = 1; i <= 3; i++) {
    await p.locator("[data-id=why]").click();
    await p.locator("[data-id=sample]").click();
    const tip = await p.locator("#cue-example:visible p").innerText();
    if (i === 2) await shot("tutor");
    await line(tip, i);
  }
  await publish("对买家的多次跟进表达歉意，结合具体诉求处理。");
  await seen("本步达标");
  await act("learnGrowth");
  await seen("上一步已达标");
  await shot("next");
  await mobile("mobile");
  await p.reload();
  await seen("上一步已达标");
  console.log(
    "PASS first report, evidence jump, coach assignment, guided round, resume and narrow screens",
  );
  await act("takeGrowth");
  await focus("减少提示");
  await seen("破损商品售后");
  assert.equal(
    await p.locator(".hints,[data-id=why],[data-id=sample]").count(),
    0,
  );
  await line("抱歉让您收到破损的商品，请提供订单号，我来帮您查。", 1);
  await shot("brief");
  await line("破损部位和外包装都留有照片吗？", 2);
  const fact = await p.locator(".customer p").last().innerText();
  const action = fact.includes("杯身和")
    ? "提交退货取件申请"
    : fact.includes("碎片")
      ? "核查可以补交的替代凭证"
      : fact.includes("杯盖")
        ? "提交杯盖补寄申请"
        : "提交破损换货申请";
  await line(
    "我可以代您" +
      action +
      "，运费和处理结果以平台审核为准。您可以在售后记录查看进度。",
    3,
  );
  await publish("先回应了商品受损带来的不便，方案也与买家的实际诉求相符。");
  await seen("本步达标");
  await act("learnGrowth");
  await seen("开始独立考核");
  await shot("ready");
  await act("takeGrowth");
  await focus("独立考核");
  await p.locator(".policy-card + .compose #text").waitFor();
  assert.equal(
    await p.locator(".next-guide,.hints,.guide-switch,.aside .note").count(),
    0,
  );
  await line("理解您想尽快换好，麻烦提供订单号。", 1);
  await line("想确认下，换货商品的吊牌和库存状态如何，旧件寄回了吗？", 2);
  await shot("exam");
  const info = await p.locator(".customer p").last().innerText();
  const solve = info.includes("待验收")
    ? "核查退回商品的验收入库进度"
    : info.includes("洗过")
      ? "复核缩水后的换货条件"
      : info.includes("无货")
        ? "查询补货进度"
        : "提交换码申请";
  await line(
    "我可以代您" +
      solve +
      "，能否安排换货以仓库审核为准。您可以在售后记录查看进度。",
    3,
  );
  await line(
    "如果进度一直没变，您可以回到本次会话，我来帮您复核，必要时再申请升级处理。",
    4,
  );
  await publish("独立核实换货条件，回应了顾虑和追问。");
  await seen("独立考核通过");
  await shot("pass");
  await act("learnGrowth");
  await seen("1 次独立考核通过");
  assert.equal(await p.locator(".growth-log article").count(), 3);
  assert.equal(await p.locator(".mark-cell").count(), 20);
  await p.locator(".growth-compare").waitFor();
  assert.equal(await p.locator(".pair-cards blockquote").count(), 2);
  await p.selectOption("#compare-first", "0");
  assert.equal(await p.locator("#compare-last option").count(), 3);
  await p.selectOption("#compare-skill", "communication");
  assert((await p.locator(".pair-summary").innerText()).includes("沟通安抚"));
  assert((await p.locator(".pair-cards article").last().innerText()).includes("独立考核"));
  await p.locator(".growth-compare").screenshot({ path: "growth-comparison.png" });
  await shot("completed");
  await mobile("finished-mobile");
  await p.locator("[data-action=growthCitation]").last().click();
  await p.waitForSelector(".flash");
  await seen("主管签认");
  await act("home");
  await act("growth");
  await seen("两场原话对照");
  await p.locator(".mark-cell").first().click();
  await seen("主管签认");
  await act("askCheck");
  await p.fill("#appeal-text", "请复核这一轮的沟通得分");
  await act("submitCheck");
  await seen("已申请 · 待主管复核");
  await act("growth");
  await seen("1 份申诉待复核");
  await seen("3 份有效报告");
  assert.equal(await p.locator(".mark-cell").count(), 15);
  await shot("paused");
  await mobile("paused-mobile");
  await p.locator(".paused-reports button").click();
  await seen("已申请 · 待主管复核");
  await act("home");
  await act("insights");
  await seen("申诉待复核 · 1 份");
  assert.deepEqual(await p.locator(".stats h2").allTextContents().then(a => [a[0],a[3]]), ["3","1"]);
  await p.locator(".paused-reports button").first().click();
  await seen("已申请 · 待主管复核");
  await act("switchAppeal");
  await seen("学员申请复核");
  await p.fill("#reason", "逐句核实后确认原评分依据充分，维持沟通分。");
  await act("publish");
  await seen("申诉复核结果");
  await act("home");
  await act("growth");
  await seen("4 份有效报告");
  assert.equal(await p.locator(".paused-reports").count(),0);
  assert.equal(await p.locator(".mark-cell").count(),20);
  assert.deepEqual(errors, []);
  console.log(
    "PASS reduced cues, independent assessment, challenge, sign-off, history and exam outcome",
  );
} catch (e) {
  console.log(errors, (await p.locator("body").innerText()).slice(-760));
  await shot("failed");
  throw e;
} finally {
  await b.close();
}
