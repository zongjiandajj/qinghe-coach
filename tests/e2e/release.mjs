import { testHome } from "./home.mjs";
import { createRequire } from "node:module";
import assert from "node:assert/strict";
const { chromium } = createRequire(import.meta.url)("playwright");
const browser = await chromium.launch({ headless: true, channel: "chrome" });
const p = await browser.newPage({ viewport: { width: 1350, height: 840 } });
const errors = [];
p.on("pageerror", (e) => errors.push(e.message));
p.on("response", (r) => {
  if (r.status() >= 400) console.log(r.status(), r.url());
});
p.setDefaultTimeout(8500);
try {
  await p.goto(testHome);
  const click = (a) =>
    p
      .locator("[data-action=" + a + "]")
      .first()
      .click();
  await click("floor");
  await p.selectOption("#shift-level", "hard");
  await click("prepareShift");
  const seats = p.locator("#seats .seat");
  await seats.nth(2).waitFor();
  assert(await seats.nth(2).isDisabled());
  await p.screenshot({ path: "shift.png" });
  await seats.first().click();
  await p.fill("#text", "第一位草稿");
  assert.equal(await p.locator("[data-action=guidance]").count(), 0);
  await seats.nth(1).click();
  await p.waitForFunction(() => document.querySelector("#text")?.value === "");
  await p.fill("#text", "第二位草稿");
  await seats.first().click();
  await p.waitForFunction(
    () => document.querySelector("#text")?.value === "第一位草稿",
  );
  await p.fill("#text", "您好，麻烦提供订单号。");
  await click("send");
  await p.locator("#r1").waitFor();
  await p.locator("#text").waitFor();
  await p.setViewportSize({ width: 390, height: 844 });
  await seats.nth(2).waitFor();
  assert(
    await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth),
  );
  p.on("dialog", (d) => d.accept());
  await click("exit");
  await p.waitForFunction(
    () =>
      document.querySelectorAll("#seats .seat")[2]?.disabled === false ||
      !document.querySelector("#seats"),
  );
  if ((await seats.count()) === 0) await click("floor");
  await seats.nth(2).click();
  await p.locator("#text").waitFor();
  assert.deepEqual(errors, []);
  console.log("PASS reception queue / drafts / response / handoff / mobile");
} catch (e) {
  console.log(errors, (await p.locator("body").innerText()).slice(-500));
  throw e;
} finally {
  await browser.close();
}
