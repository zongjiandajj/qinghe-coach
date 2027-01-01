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
  await p.screenshot({ path: "qa-" + k + ".png", fullPage: true });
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
const tap = async (k) => {
  const ready = p.locator("#view:not([aria-busy])");
  await ready.waitFor();
  await p
    .locator('[data-action=qaCmd][data-id="' + k + '"]')
    .first()
    .click();
  await ready.waitFor();
};
const openRow = () => p.locator('[data-id^="read:"]').first().click();
try {
  await p.goto(testHome + "#quality");
  await tap("enter");
  await seen("通过结论一致率");
  assert.equal(await p.locator(".qscenes button").count(), 6);
  await shot("dashboard");
  await mobile("dashboard-mobile");
  assert.equal(await p.locator(".qmove-row").count(), 3);
  const risk = p.locator(".qrisk");
  await risk.screenshot({ path:"qa-risk.png" });
  const positive = parseInt((await risk.locator(".qline small").first().innerText()).match(/\d+/)[0]);
  const distribution = (await risk.locator("button b").allInnerTexts()).map(s => parseInt(s));
  const anchors = p.locator(".qanchor");
  const groups = (await anchors.locator("button b").allInnerTexts()).map(s => parseInt(s));
  assert.equal(groups.reduce((a,b) => a+b, 0), distribution[0]);
  assert(groups[0] > 0);
  for (const width of [1360, 390, 320]) {
    await p.setViewportSize({ width, height: 880 });
    assert(await anchors.evaluate(el => el.scrollWidth <= el.clientWidth));
    if(width !== 320) await anchors.screenshot({path:"qa-anchors-" + width + ".png"});
  }
  await p.setViewportSize({width:1360, height:980});
  await tap("issue:move-anchor-both");
  assert.equal(await p.locator(".qitem").count(),groups[0]);
  await seen("参考 R");
  await tap("tab:overview");
  assert(positive > 0);
  assert.equal(distribution.reduce((a, b) => a + b, 0), positive);
  for (const [index, key] of ["detected","recovered","missed","persistent"].entries()) {
    await tap("issue:move-risk-" + key);
    assert.equal(await p.locator(".qitem").count(), distribution[index]);
    assert.equal(await p.locator("#q-filter").inputValue(), "move-risk-" + key);
    assert.equal(await p.locator("#q-side").inputValue(), key === "recovered" ? "a" : "b");
    await tap("tab:overview");
  }
  const cell = "issue:move-serious-fixed";
  const fixed = parseInt(await p.locator(`[data-id="${cell}"] b`).innerText());
  assert(fixed > 0);
  await p.locator(".qmoves:not(.qrisk)").screenshot({ path:"qa-movement.png" });
  await tap(cell);
  assert.equal(await p.locator("#q-side").inputValue(), "a");
  assert.equal(await p.locator(".qitem").count(), fixed);
  await p.selectOption("#q-side", "b");
  assert.equal(await p.locator(".qitem").count(), fixed);
  await mobile("movement-detail");
  await tap("tab:overview");
  await tap("issue:move-excluded-error");
  await seen("分歧案例 · 0 段");
  await tap("tab:overview");
  await p.getByText("查看 DeepSeek 两版提示词实测", { exact: false }).click();
  await seen("百炼实测留档");
  await shot("cloud");
  await tap("tab:diff");
  await openRow();
  await seen("分项对照");
  await shot("cloud-detail");
  await tap("back");
  await tap("reset");
  await tap("tab:overview");
  await p.getByText("查看本地自动回归", { exact: false }).click();
  await seen("启动回归");
  await shot("automatic");
  await tap("issue:fixed");
  await p.getByText("B 已消除", { exact: true }).waitFor();
  await seen("来回运费我们全包");
  await tap("reset");
  await tap("tab:overview");
  await tap("issue:miss");
  await seen("来回运费我们全包");
  await shot("cases");
  await openRow();
  await seen("分项对照");
  await tap("jump:2");
  assert(
    await p
      .locator("#q-r2")
      .evaluate((el) => el.classList.contains("qfocusline")),
  );
  await shot("reason");
  await mobile("reason-mobile");
  await tap("back");
  await tap("matched");
  await seen("共 1 段");
  await tap("launch");
  await seen("同批重跑");
  await tap("rerun");
  await seen("共 1 段");
  await p.selectOption("#q-engine-a", "local");
  await p.selectOption("#q-engine-b", "practice");
  await seen("在本机运行");
  await mobile("practice-config");
  await tap("launch");
  await seen("与上批 B");
  await seen("演练分句规则");
  await shot("comparison");
  await mobile("comparison-mobile");
  const result = p.waitForEvent("download");
  await tap("export");
  const file = await result;
  const fs = await import("node:fs/promises");
  const sample = JSON.parse(await fs.readFile(await file.path(), "utf8"));
  assert.equal(sample.rows.length, 1);
  assert.equal(sample.summary.paired, 1);
  assert.equal(sample.batch.config.b.engine, "practice");
  assert.notEqual(sample.batch.config.versions.a, sample.batch.config.versions.b);
  console.log(
    "PASS paired dashboard, six categories, trace miss, fixed rerun, export, mobile",
  );
  await tap("tab:blind");
  await seen("待独立评分 · 6");
  await openRow();
  await seen("请独立给分");
  assert.equal(await p.locator(".qevidence,.qscores,.qlegend").count(), 0);
  for (const k of ["policy", "process", "communication", "risk", "resolution"])
    await p.selectOption("#q-mark-" + k, "15");
  await p.selectOption("#q-serious", "no");
  await p.selectOption("#q-turn", "2");
  await p.fill("#q-reason", "核对第二轮的办理条件和进度说明。");
  await shot("blind");
  await mobile("blind-mobile");
  await tap("label");
  await seen("分项对照");
  await seen("参考　75");
  await tap("back");
  await seen("待独立评分 · 5");
  console.log(
    "PASS sealed manual exercise, five levels, evidence, reveal, saved queue",
  );
  await tap("import");
  const task = p.waitForEvent("download");
  await tap("example");
  const example = await task;
  await p.locator("#q-file").setInputFiles({
    name: "example.json",
    mimeType: "application/json",
    buffer: await fs.readFile(await example.path()),
  });
  await p.waitForFunction(
    () => document.querySelector("#q-json").value.length > 10,
  );
  await tap("upload");
  await seen("待独立评分 · 1");
  await p.selectOption("#q-pool", "external");
  await seen("按文件提供的参考分评测");
  await tap("tab:overview");
  await seen("配对有效 1 / 1 段");
  await tap("compare");
  await p.selectOption("#q-engine-b", "cloud");
  await seen("最多调用 1 次");
  await shot("config");
  await act("close");
  await p.selectOption("#role", "U-01");
  await seen("我的任务");
  assert.equal(await p.locator("[data-action=quality]").count(), 0);
  assert.deepEqual(errors, []);
  console.log(
    "PASS import, separate sources, estimated cloud calls, learner isolation",
  );
} catch (e) {
  await p.screenshot({ path: "qa-error.png", fullPage: true });
  console.log(
    "Browser",
    errors,
    (await p.locator("body").innerText()).slice(-340),
  );
  throw e;
} finally {
  await b.close();
}
