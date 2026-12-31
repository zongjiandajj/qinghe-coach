import { testHome } from "./home.mjs";
// Exercise real server commits. Only transport loss is injected.
import { createRequire } from "node:module";
import assert from "node:assert/strict";
const { chromium } = createRequire(import.meta.url)("playwright");
const browser = await chromium.launch({ channel: "chrome", headless: true });
const context = await browser.newContext({ viewport: {width: 1350, height: 960} });
const errors = [];
async function open() {
  const p = await context.newPage();
  p.setDefaultTimeout(10000);
  p.on("pageerror", e => errors.push(e.message));
  await p.goto(testHome);
  await p.locator(".hero button").first().click();
  await p.locator("#text").waitFor();
  return p;
}
async function send(p, text) {
  await p.fill("#text", text);
  await p.click("[data-action=send]");
}
try {
  const a = await open();
  const b = await open();
  const first = "您好，麻烦提供一下订单号。";
  const draft = "您好，您的预计送达时间是什么时候？";
  await b.fill("#text",draft);
  let posts = 0;
  await a.route("**/turns", async route => {
    posts++;
    const response = await route.fetch();
    assert.equal(response.status(), 202);
    await route.abort("failed");
  });
  await send(a, first);
  await a.locator("#r1").waitFor();
  assert.equal(posts,1);
  assert.equal(await a.locator(".unsent-draft").count(),0);
  await b.click("[data-action=send]");
  await b.locator(".unsent-draft summary").click();
  assert.equal(await b.locator("#r1 p").innerText(), first);
  assert.equal(await b.locator(".unsent-draft p").innerText(), draft);
  assert.equal(await b.inputValue("#text"), "");
  await b.screenshot({path:"recovered-draft.png",fullPage:true});
  await b.setViewportSize({width:390,height:844});
  assert(await b.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  const restore = b.getByRole("button",{name:"放入输入框"});
  await b.fill("#text","保留这句话");
  await restore.click();
  assert.equal(await b.inputValue("#text"), "保留这句话");
  await b.fill("#text","");
  await restore.click();
  assert.equal(await b.inputValue("#text"), draft);
  assert.equal(await b.locator(".unsent-draft").count(),0);
  await b.route("**/turns",route=>route.abort("failed"),{times:1});
  const keys = [];
  b.on("request", req => {
    if (req.url().endsWith("/turns")) keys.push(req.headers()["idempotency-key"]);
  });
  await b.click("[data-action=send]");
  await b.locator("#text:enabled").waitFor();
  assert.equal(await b.inputValue("#text"),draft);
  await b.click("[data-action=send]");
  await b.locator("#r2").waitFor();
  assert.equal(keys.length,2);
  assert.ok(keys[0] && keys[0]===keys[1]);
  assert.equal(await b.locator("#r2 p").innerText(),draft);
  assert.deepEqual(errors,[]);
  console.log("PASS lost receipt, two tabs, unsent drafts, same-key retry, narrow layout");
} finally { await browser.close(); }
