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
  await p.screenshot({ path: "monitor-" + k + ".png", fullPage: true });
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
  await p.goto(
    (process.env.MONITOR_URL || testHome) + "#incidents",
  );
  await seen("异常分布");
  await seen("重试成功");
  assert.equal(await p.locator(".opRows button").count(), 4);
  assert.doesNotMatch(await p.locator(".ops").innerText(), /undefined|NaN/);
  assert.equal(await p.locator(".opQueue").count(), 0);
  await shot("incidents");
  await mobile("mobile");
  await act("opRates");
  await p.fill("#opRate0", "1");
  await p.fill("#opRate1", "2");
  await act("opEstimate");
  await seen("0.001392");
  await p.locator('.opWhy[data-id="TIMEOUT"]').click();
  assert.equal(await p.locator(".opRows button").count(), 1);
  await act("opTrace");
  await seen("TIMEOUT");
  await seen("生成开场");
  await shot("trace");
  const dl = p.waitForEvent("download");
  await act("opExport");
  const download = await dl;
  const { readFileSync } = await import("node:fs");
  const raw = readFileSync(await download.path(), "utf8");
  assert.equal(JSON.parse(raw).length, 2);
  assert.doesNotMatch(raw, /还没收到|Authorization|offline-example/);
  await act("close");
  await act("riskCheck");
  await seen("增强规则通过");
  await seen("R52");
  await seen("邮费我们全部报销");
  await p.locator(".riskLine.flagged").waitFor();
  assert.equal(await p.locator(".riskLine.flagged span").innerText(), "但我保证今天到账");
  await p.selectOption("#riskCase", "S02");
  assert.equal(await p.locator(".riskLine").count(), 0);
  await act("riskPreview");
  await seen("未命中结果承诺");
  await p.fill("#riskText", "您说有人保证双屏兼容，但我保证明天退款。");
  await seen("已编辑 · 无参考判定");
  await act("riskPreview");
  await p.locator(".riskLine.flagged").waitFor();
  assert.equal(await p.locator(".riskLine.flagged span").innerText(), "但我保证明天退款");
  for (const width of [390, 320]) {
    await p.setViewportSize({ width, height: 860 });
    assert.equal(await p.locator("dialog").evaluate(d => d.scrollWidth - d.clientWidth), 0);
    if (width === 390) await p.screenshot({ path: "monitor-clause.png" });
  }
  await p.setViewportSize({ width: 1360, height: 980 });
  await p.fill("#riskText", "“我保证今天到账”是错误示范。");
  await act("riskPreview");
  await seen("未命中结果承诺");
  assert.equal(await p.locator(".riskLine b").innerText(), "转述");
  await p.fill("#riskText", "您说「上次说『保证退款』，能信吗」我肯定给您退款。");
  await act("riskPreview");
  await p.locator(".riskLine.flagged").waitFor();
  assert.equal(await p.locator(".riskLine.flagged span").innerText(), "我肯定给您退款");
  await p.fill("#riskText", "“我保证退款。");
  await act("riskPreview");
  await seen("语义不明确，需复核");
  assert.equal(await p.locator(".riskLine.flagged").count(), 0);
  await p.fill("#riskText", "<b>虚构回复</b>，不能保证退款。");
  await act("riskPreview");
  await seen("<b>虚构回复</b>");
  assert.equal(await p.locator(".riskLine span b").count(), 0);
  await act("riskKeep");
  assert.equal(await p.locator("#riskAnchor b").count(), 1);
  await p.fill("#riskText", "我保证退款申请能通过。");
  await act("riskPreview");
  await seen("结果承诺分句 0 → 1");
  await act("riskForget");
  await p.locator("#riskAnchor").waitFor({state:"hidden"});
  await act("riskKeep");
  await p.fill("#riskText", "我一定帮您查询退款进度，结果以审核为准。");
  await act("riskPreview");
  await seen("结果承诺分句 1 → 0");
  await seen("语义不明确，需复核");
  for (const width of [1360, 390, 320]) {
    await p.setViewportSize({width, height: 920});
    await p.locator("#riskChange").scrollIntoViewIfNeeded();
    assert.equal(await p.locator("dialog").evaluate(d => d.scrollWidth - d.clientWidth), 0);
    if (width === 390) await p.screenshot({ path: "monitor-rewrite.png" });
  }
  await act("riskRestore");
  assert.equal(await p.inputValue("#riskText"), "我保证退款申请能通过。");
  await p.locator(".riskLine.flagged").waitFor();
  await act("riskKeep");
  await p.selectOption("#riskCase", "S03");
  assert.equal(await p.locator("#riskAnchor").innerText(), "");
  await p.setViewportSize({width:1360, height:980});
  const casesFile = p.waitForEvent("download");
  await act("opRegressionDownload");
  const archive = readFileSync(await (await casesFile).path(), "utf8");
  assert.equal(JSON.parse(archive).compound.total, 16);
  assert.doesNotMatch(archive, /虚构回复|我一定帮您查询退款进度|我保证退款申请能通过/);
  await shot("regression");
  await act("close");
  await p.locator('[data-action="opSource"][data-id="live"]').click();
  await seen("后台任务");
  await seen("租约过期");
  assert.equal(await p.locator(".opQueue article").count(), 2);
  assert.doesNotMatch(await p.locator(".opQueue").innerText(), /undefined|NaN/);
  await Promise.all([
    p.waitForResponse(r => r.url().includes("observations?hours=1")),
    p.selectOption("#opHours", "1"),
  ]);
  await seen("累计失败");
  await mobile("queue-mobile");
  await shot("queue");
  await seen("本地脚本");
  await act("opTrace");
  await seen("validate → extract");
  await seen("请求 ID");
  await seen("validate ");
  await mobile("node-times-mobile");
  await act("close");
  assert.deepEqual(errors, []);
  console.log(
    "PASS isolated mock incidents, price, trace, regression, local graph, export, mobile",
  );
} finally {
  await b.close();
}
