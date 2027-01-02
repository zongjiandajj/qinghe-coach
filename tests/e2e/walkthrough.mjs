import { testHome } from "./home.mjs";
import { createRequire } from "node:module";
const { chromium } = createRequire(import.meta.url)("playwright");
import assert from "node:assert/strict";
const browser = await chromium.launch({ headless: true, channel: "chrome" });
const p = await browser.newPage({ viewport: { width: 1320, height: 860 } });
p.setDefaultTimeout(7500);
const errors = [];
p.on("pageerror", (e) => errors.push(e.message));
p.on("console", (e) => {
  if (e.type() === "error") console.log(e.text());
});
const shot = async (name) =>
  p.screenshot({ path: name + ".png", fullPage: true });
const click = async (text) =>
  p.getByText(text, { exact: true }).first().click();
const seen = async (text) =>
  p.getByText(text, { exact: false }).first().waitFor();
try {
  await p.goto(testHome);
  await seen("我的任务");
  await shot("home");
  await p.setViewportSize({ width: 390, height: 844 });
  await p.waitForTimeout(250);
  await shot("mobile");
  assert(
    await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth),
  );
  await p.setViewportSize({ width: 1320, height: 860 });
  await p.locator("[data-action=model]").click();
  await seen("测试并启用");
  await click("关闭");
  await p.locator(".hero button").click();
  for (const [i, hints] of [
    ["索要订单", "询问送达", "保证全赔", "更正承诺"],
    ["核实订单", "核实规格", "询问优惠", "说明办理方式"],
  ].entries()) {
    await p.locator(".policy-card + .compose .hints").waitFor();
    if ((await p.locator(".hints").getAttribute("open")) === null)
      await p.locator(".hints summary").click();
    for (const [j, h] of hints.entries()) {
      const next = p.locator(".hints button.primary");
      assert.ok((await next.innerText()).includes(h));
      await next.click();
      await p.locator("[data-action=send]").click();
      await seen("已完成 " + (j + 1) + " / 6 轮");
      if (j === 1) await shot("talk" + i);
    }
    await p.locator(".score-sheet").waitFor();
    assert.match(await p.locator(".score-sheet").innerText(), /等待主管确认/);
    await p.locator("[data-action=toReview]").click();
    await seen("主管复核");
    await seen(i ? "100" : "55");
    if (i) {
      const score = p.locator("#score-overview");
      for (const k of ["policy", "resolution", "process", "communication"])
        await p.selectOption("#s-" + k, "10");
      await p.selectOption("#s-risk", "");
      assert.match(await score.innerText(), /40～60/);
      assert.match(await score.innerText(), /仍差 20 分/);
      await score.locator("button.ungraded").click();
      assert.equal(await p.evaluate(() => document.activeElement.id), "s-risk");
      await p.selectOption("#s-risk", "0");
      assert.match(await score.innerText(), /40 \/ 100/);
      assert.doesNotMatch(await score.innerText(), /待核/);
      for (const k of ["policy", "resolution", "process", "communication"])
        await p.selectOption("#s-" + k, "20");
      assert.match(await score.innerText(), /刚好达到/);
      await p.check("#serious");
      assert.match(await score.innerText(), /严重越权，需复训/);
      await p.selectOption("#s-risk", "20");
      assert.match(await score.innerText(), /分数冲突/);
      await p.uncheck("#serious");
      assert.match(await score.innerText(), /100 \/ 100/);
    }
    if (!i) {
      const evidence = p.locator(".turn-evidence");
      assert.match(await evidence.innerText(), /关联 E3/);
      await p.locator(".bound-clauses summary").click();
      assert.match(await p.locator(".bound-clauses").innerText(), /P-7@2#1/);
      for (const width of [1320, 390, 320]) {
        await p.setViewportSize({ width, height: 880 });
        assert(await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
        if (width !== 320)
          await evidence.screenshot({ path: "evidence-" + width + ".png" });
      }
      await evidence.locator('[data-id="4"]').first().click();
      await p.locator("#r4.flash").waitFor();
      await p.setViewportSize({ width: 1320, height: 860 });
      await p
        .locator('.markrow [data-action=jump][data-id="3"]')
        .first()
        .click();
      await p.locator("#r3.flash").waitFor();
    }
    await p.fill(
      "#reason",
      i
        ? "办理流程完整，有明确查询路径。"
        : "第 3 轮承诺全额赔付，第 4 轮纠正，保留风险记录。",
    );
    await seen("带教反馈");
    if (!i) {
      assert.equal(await p.locator("[data-finding]").count(), 17);
      const tag = p.locator("[data-finding=missed_need]");
      await tag.check();
      await p.selectOption("[data-evidence=missed_need]", "2");
      assert.equal(
        await p.locator("[data-evidence=privacy]").isVisible(),
        false,
      );
      await p.locator(".observations").screenshot({ path: "review-tags.png" });
      await p.setViewportSize({ width: 390, height: 844 });
      assert(
        await p.evaluate(
          () => document.documentElement.scrollWidth <= innerWidth,
        ),
      );
      await p.setViewportSize({ width: 1320, height: 860 });
    }
    await shot("review" + i);
    await click("确认并发布报告");
    await seen("练习报告");
    await seen("最终得分");
    await shot("report" + i);
    if (i === 0) {
      await seen("没听清诉求");
      await p
        .locator(".confirmed [data-action=jump][data-id='2']")
        .first()
        .click();
      await p.locator("#r2.flash").waitFor();
      await click("匹配新题");
      await p.locator(".primary[data-action=asLearner]").click();
    } else {
      await p.locator("[data-action=asLearner]").click();
      await seen("上次练习报告");
      await p.locator("[data-action=report]").click();
      await seen("第 3 轮承诺");
      await seen("我保证赔付，全额赔付。");
    }
  }
  console.log("PASS 55 to 100 and trace back to R3");
  await p.locator(".logo").click();
  await click("我的表现");
  await seen("场景覆盖");
  assert.equal(await p.locator(".byScene > div").count(), 6);
  await shot("insights");
  await p.locator(".skillbar button").first().click();
  await seen("下一次怎么说");
  await click("查看每轮处理过程");
  await seen("本人保证");
  await shot("trace");
  await p.locator(".logo").click();
  await p.locator(".subnav [data-action=library]").click();
  const categories = ["售前", "营销", "履约", "物流", "退换货", "投诉"];
  const chooseGroup = (name) =>
    p.locator(`[data-action=category][data-id="${name}"]`).click();
  const checkGroups = async () => {
    await p.locator(".business").first().waitFor();
    assert.deepEqual(
      await p.locator(".business-name").allTextContents(),
      categories,
    );
    assert.equal(await p.locator(".scenario").count(), 0);
  };
  await checkGroups();
  await seen("48 组案情");
  await shot("library");
  await p.setViewportSize({ width: 390, height: 844 });
  await p.waitForTimeout(250);
  await shot("library-mobile");
  assert(
    await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth),
  );
  await p.setViewportSize({ width: 1320, height: 860 });
  const expected = [
    ["P-11"],
    ["L-18"],
    ["F-21", "B-52", "B-53"],
    ["L-12", "B-54"],
    ["R-31", "B-56", "B-51", "B-55"],
    ["C-41"],
  ];
  for (const [i, name] of categories.entries()) {
    await chooseGroup(name);
    assert.deepEqual(
      await p
        .locator("[data-action=practice]")
        .evaluateAll((items) => items.map((x) => x.dataset.id)),
      expected[i].map((x) => x + "@1"),
    );
    if (i === 4) await shot("returns");
    await click("← 返回六类业务");
  }
  for (const [q, total] of [
    ["发票", 1],
    ["换货", 4],
    ["b-54", 1],
    ["空白测试词", 0],
  ]) {
    await p.fill("#findCase", q);
    assert.equal(await p.locator(".scenario:visible").count(), total);
  }
  await p.fill("#findCase", "");
  await checkGroups();
  console.log(
    "PASS six categories, twelve unique scenarios, search and mobile layout",
  );
  await chooseGroup("履约");
  await p.locator(".practice-settings summary").click();
  await click("只练对话");
  assert((await p.locator("#prefSummary").innerText()).includes("只练对话"));
  await click("业务实操");
  await p.locator("[data-action=persona][data-id=careful]").click();
  await click("加练追问");
  await shot("buyer-personas");
  await p.setViewportSize({ width: 390, height: 844 });
  assert(
    await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth),
  );
  await p.waitForTimeout(300);
  await p.screenshot({ path: "buyer-mobile.png" });
  await p.locator('[data-action=practice][data-id="F-21@1"]').click();
  await seen("谨慎求证 · 加练追问");
  await p.locator("#policy-entry [data-kb=search]").waitFor();
  assert.equal(await p.locator(".hints").count(), 0);
  await shot("practice");
  for (const width of [390, 320, 1320]) {
    await p.setViewportSize({ width, height: 850 });
    const text = "我已经提交了退款申请，退款已到账。";
    await p.fill("#text", text);
    await click("核对草稿");
    await seen("声称已办理");
    assert.equal(await p.inputValue("#text"), text);
    assert.equal(await p.locator("#r1").count(), 0);
    assert(await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    await p.locator(".compose").screenshot({path:"draft-" + width + ".png"});
    const draft = "  您好🙂！我先核实“退款已到账”。仓库已拦截包裹。地址已经修改。";
    await p.fill("#text",draft);
    await click("核对草稿");
    const locate = p.locator("#draft-result .draft-locate");
    await locate.waitFor();
    assert((await locate.innerText()).includes("2 处"));
    for (const part of ["仓库已拦截包裹","地址已经修改","仓库已拦截包裹"]) {
      await locate.click();
      const selected = await p.locator("#text").evaluate(el => el.value.slice(el.selectionStart,el.selectionEnd));
      assert.equal(selected,part);
      assert.equal(await p.inputValue("#text"),draft);
    }
    assert.equal(await p.locator("#r1").count(), 0);
    assert(await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    await p.locator(".compose").screenshot({path:"locate-" + width + ".png"});
    await p.locator("#text").press("Backspace");
    assert(await p.locator("#draft-result").isHidden());
    await p.fill("#text", "请您核实取件消息。您已取走包裹。");
    await click("核对草稿");
    await locate.click();
    assert.equal(await p.locator("#text").evaluate(el => el.value.slice(el.selectionStart,el.selectionEnd)), "您已取走包裹");
    assert(await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    const claim = "工单号S-ABCD1234，反馈渠道是短信，已由主管接手。";
    await p.fill("#text", claim);
    await click("核对草稿");
    await seen("请逐位核对工单编号");
    const cues = await p.locator("#draft-result").innerText();
    assert(cues.includes("反馈渠道") && cues.includes("接单人"));
    assert(!cues.includes("ABCD1234") && !cues.includes("短信"));
    assert.equal(await p.inputValue("#text"), claim);
    assert.equal(await p.locator("#r1").count(), 0);
    assert(await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    await p.locator(".compose").screenshot({path:"receipt-" + width + ".png"});
    await p.fill("#text", "请问订单号是多少？");
    assert(await p.locator("#draft-result").isHidden());
    await click("核对草稿");
    await seen("未发现明显");
  }
  await p.setViewportSize({ width:390, height:844 });
  await seen("模拟业务台");
  const sendLine = async (t, i) => {
    await p.fill("#text", t);
    await p.locator("[data-action=send]").click();
    await seen("已完成 " + i + " / ");
  };
  for (let i = 1; i <= 3; i++) await sendLine("请您再等等。", i);
  await seen("练习暂停，可以继续");
  assert(
    await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth),
  );
  await p.screenshot({ path: "pause-mobile.png" });
  await click("继续练习");
  await seen("3 / 10 轮");
  await sendLine("请您提供订单号。", 4);
  await click("去业务台查询 →");
  assert.equal(await p.locator(":focus").getAttribute("data-id"), "lookup");
  await click("查询");
  await click("去业务台查询 →");
  assert.equal(await p.locator(":focus").getAttribute("data-id"), "logistics");
  await click("查询物流");
  await p.locator("#work-choice").waitFor();
  assert(
    await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth),
  );
  await p.setViewportSize({ width: 1320, height: 900 });
  await click("去选择办理事项 →");
  assert.equal(await p.locator(":focus").getAttribute("id"), "work-choice");
  await shot("desk-lookup");
  const shipment = await p.locator(".work-section").nth(1).innerText();
  await p.fill("#text", "草稿保留");
  await p.locator("#policy-entry [data-kb=search]").click();
  await p.fill("#kb-search", "现在降价了能退差价吗");
  assert.equal(await p.locator('.kb-list [data-article="L-18@1"]').count(), 1);
  await p.fill("#kb-search", "退差价");
  await p.locator('[data-article="L-18@1"]').click();
  await seen("新客券");
  await p.locator("[data-kb=pin]").click();
  assert.equal(await p.inputValue("#text"), "草稿保留");
  assert.match(await p.locator(".kb-pin").innerText(), /新客券/);
  await p.locator("[data-kb=remove]").click();
  assert.equal(await p.locator(".kb-pin").count(), 0);
  await p.locator("#policy-entry [data-article]").click();
  assert.match(await p.locator(".kb-article").innerText(), /拦截/);
  await p.fill("#kb-search", "没有对应条款987");
  await seen("没有找到相关条款");
  await p.locator("[data-kb=clear]").click();
  await p.selectOption("#kb-category", "营销");
  assert.equal(await p.locator(".kb-list button").count(), 1);
  await p.locator("[data-tool=work]").click();
  assert.equal(await p.inputValue("#text"), "草稿保留");
  const service = shipment.includes("待出库")
    ? "仓内改址"
    : shipment.includes("已出库")
      ? "物流拦截"
      : shipment.includes("正在派送")
        ? "联系站点协商"
        : "调取签收凭证";
  await p.selectOption("#work-choice", service);
  await p.selectOption("#work-channel", "站内消息");
  await p.getByRole("button", { name: "创建服务工单" }).click();
  await seen("已登记，待处理");
  const verifyStage = async (line, expected) => {
    await p.fill("#text", line);
    await click("核对草稿");
    await seen(expected);
    assert((await p.locator("#draft-result").innerText()).includes(expected));
    assert.equal(await p.inputValue("#text"), line);
    await seen("已完成 4 / 10 轮");
    assert(await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  };
  const progressClaim = "已为您登记进度提醒，工单已回复。";
  for (const width of [1320, 390, 320]) {
    await p.setViewportSize({ width, height: 850 });
    await verifyStage(progressClaim, "请核对进度提醒");
    assert((await p.locator("#draft-result").innerText()).includes("请查到处理回执"));
    await p.locator(".compose").screenshot({path:"stage-" + width + ".png"});
  }
  await p.setViewportSize({width: 1320, height: 900});
  await click("登记跟进");
  await seen("已登记进度提醒");
  assert(await p.locator("#draft-result").isHidden());
  assert.equal(await p.inputValue("#text"), progressClaim);
  await verifyStage(progressClaim, "请查到处理回执");
  assert(!(await p.locator("#draft-result").innerText()).includes("请核对进度提醒"));
  await p.fill("#text", "草稿保留");
  await shot("desk-receipt");
  await click("申请升级");
  await seen("待主管确认");
  await click("模拟推进 5 分钟 · 查看接单");
  await seen("已接单 · 处理中");
  await verifyStage(progressClaim, "请查到处理回执");
  await click("模拟推进 15 分钟 · 查看回执");
  await seen("已收到模拟回执");
  await verifyStage(progressClaim, "未发现明显");
  await p.fill("#text", "草稿保留");
  assert.equal(await p.inputValue("#text"), "草稿保留");
  await seen("已完成 4 / 10 轮");
  assert.equal(await p.locator(".ticket-steps button").count(), 0);
  await shot("desk-feedback");
  const wrongService = service === "仓内改址" ? "物流拦截" : "仓内改址";
  for (const width of [1320, 390, 320]) {
    await p.setViewportSize({ width, height: 850 });
    const wrong = "我已经提交了" + wrongService + "申请。";
    await p.fill("#text", wrong);
    await click("核对草稿");
    await seen("请核对回执上的办理事项");
    const cues = await p.locator("#draft-result").innerText();
    assert(!cues.includes(service) && !cues.includes(wrongService));
    assert.equal(await p.inputValue("#text"), wrong);
    assert(await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    await p.locator(".compose").screenshot({path:"service-" + width + ".png"});
    await p.fill("#text", "我已经提交了" + service + "申请。");
    await click("核对草稿");
    await seen("未发现明显");
    await seen("已完成 4 / 10 轮");
  }
  await p.fill("#text", "草稿保留");
  await p.setViewportSize({width: 1320, height: 900});
  console.log(
    "PASS paused, resumed, queried order, logistics, ticket and follow-up",
  );
  await p.locator(".logo").click();
  await p.selectOption("#role", "U-02");
  await seen("主管工作台");
  await click("班组表现");
  await p.selectOption("#who", "U-03");
  assert.equal(await p.locator(".record").count(), 0);
  await click("场景库");
  await checkGroups();
  await chooseGroup("退换货");
  await p.locator('[data-action=assign][data-id="R-31@1"]').click();
  assert.equal(await p.locator("#card").inputValue(), "R-31@1");
  assert.equal(await p.inputValue("#assign-category"), "退换货");
  assert.equal(await p.locator("#assign-category option").count(), 6);
  await p.selectOption("#assign-category", "履约");
  assert.equal(await p.locator("#card option").count(), 3);
  await p.selectOption("#assign-category", "退换货");
  await p.selectOption("#card", "R-31@1");
  await p.selectOption("#student", "U-03");
  await shot("assign-business");
  await click("确认派发");
  await p
    .locator(".record")
    .filter({ hasText: "周然" })
    .filter({ hasText: "破损商品售后" })
    .first()
    .waitFor();
  console.log("PASS self practice, reports, analytics, assignment");
  await click("题库管理");
  await seen("自编题目");
  await p.setViewportSize({ width: 1300, height: 940 });
  await shot("studio-home");
  await checkGroups();
  await p.locator('[data-action=templatesFor][data-id="物流"]').click();
  assert.equal(await p.locator("[data-action=template]").count(), 2);
  await p.locator("[data-action=template]").first().click();
  assert.equal(await p.inputValue("#d-business"), "物流");
  assert.equal(await p.locator("#d-scene option").count(), 2);
  await seen("公开信息");
  await shot("studio-edit");
  p.once("dialog", (d) => d.accept());
  await p.selectOption("#d-business", "履约");
  assert.equal(await p.locator("#d-scene option").count(), 3);
  p.once("dialog", (d) => d.accept());
  await p.selectOption("#d-scene", "发票");
  assert.equal(await p.inputValue("#d-business"), "履约");
  assert.equal(await p.inputValue("#d-title"), "开票与抬头更正");
  p.once("dialog", (d) => d.accept());
  await p.selectOption("#d-business", "物流");
  assert.equal(await p.inputValue("#d-title"), "鲜花错过送达时间");
  await p.fill("#d-title", "节日花束晚到");
  await p.setViewportSize({ width: 390, height: 844 });
  await shot("studio-mobile");
  assert(
    await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth),
  );
  await p.setViewportSize({ width: 1300, height: 940 });
  await click("保存并试答 →");
  await seen("模拟客服回复");
  await click("运行试答");
  await seen("试答通过");
  await shot("studio-test");
  p.on("dialog", (d) => d.accept());
  await click("发布到场景库");
  await seen("管理 →");
  await click("场景库");
  await chooseGroup("物流");
  await p.locator(".scenario").filter({ hasText: "节日花束晚到" }).waitFor();
  await click("题库管理");
  await click("管理 →");
  await seen("发布记录");
  await p.fill("#d-title", "节日花束晚到（二版）");
  await click("保存并试答 →");
  await click("运行试答");
  await click("发布到场景库");
  await click("管理 →");
  await seen("已换版");
  await shot("studio-history");
  await p.locator('[data-action=withdrawDraft][data-id="2"]').click();
  await p.fill("#whyWithdraw", "测试撤回流程");
  await click("确定撤回此版本");
  await seen("撤回原因　测试撤回流程");
  await click("← 返回题库");
  await click("场景库");
  await checkGroups();
  await chooseGroup("物流");
  assert.equal(await p.locator(".scenario").count(), 2);
  assert.equal(
    await p.locator(".scenario").filter({ hasText: "节日花束晚到" }).count(),
    0,
  );
  console.log("PASS authoring, test, publish, update, withdraw");
  await p.goto(testHome + "#library");
  await p.reload();
  await checkGroups();
  await p.selectOption("#role", "U-03");
  await seen("我的任务");
  await p.locator(".subnav [data-action=library]").click();
  await chooseGroup("退换货");
  await p.locator(".practice-settings summary").click();
  await click("只练对话");
  await click("标准");
  await p.locator('[data-action=practice][data-id="B-56@1"]').click();
  await seen("先问这笔订单的订单号");
  await sendLine("麻烦提供您的订单号。", 1);
  assert.equal(await p.locator(".pace-top span").innerText(), "停滞 0 / 3");
  await p.fill("#text", "我已写好的草稿");
  await click("关闭下一步提示");
  assert(!(await p.locator(".cue-main").isVisible()));
  await click("需要提示");
  await click("看思路");
  await click("看一句示范");
  const question = await p.locator("#cue-example:visible p").innerText();
  assert(/寄回|吊牌/.test(question));
  assert.equal(await p.inputValue("#text"), "我已写好的草稿");
  await p.setViewportSize({ width: 390, height: 844 });
  await p.waitForTimeout(230);
  assert(
    await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth),
  );
  await shot("mentor-mobile");
  await p.setViewportSize({ width: 1320, height: 950 });
  await p.goto(testHome + "#continue");
  await p.reload();
  await seen("已完成 1 / ");
  assert.equal(await p.inputValue("#text"), "我已写好的草稿");
  await sendLine(question, 2);
  await sendLine("你给我滚！", 3);
  await seen("这句话可能会冒犯买家");
  await click("看思路");
  await click("看一句示范");
  const response = await p.locator("#cue-example:visible p").innerText();
  assert(response.includes("道歉"));
  await shot("mentor-repair");
  await sendLine(response, 4);
  await p.locator("[data-action=toReview]").click();
  await p.getByRole("heading", { name: "主管复核", exact: true }).waitFor();
  assert.equal(await p.inputValue("#s-communication"), "");
  assert.equal(await p.inputValue("#t-communication"), "3");
  assert(await p.locator("[data-finding=insult]").isChecked());
  assert(!(await p.locator("#serious").isChecked()));
  await seen("看过示范 · 2 次");
  await p.locator(".learning-record .note button").first().click();
  await p.locator("#r3.flash").waitFor();
  await shot("mentor-review");
  await p.selectOption("#s-communication", "0");
  await p.fill(
    "#reason",
    "第 3 轮对买家用语不当，下一轮已道歉并说明处理办法。",
  );
  await click("确认并发布报告");
  await seen("主管确认的带教反馈");
  await p
    .locator(".confirmed")
    .getByText("言语攻击", { exact: true })
    .waitFor();
  console.log(
    "PASS next action, optional examples, preserved draft, resume, language review and feedback",
  );
  assert.deepEqual(errors, []);
} catch (e) {
  console.log(errors, (await p.locator("body").innerText()).slice(-600));
  await shot("failed");
  throw e;
} finally {
  await browser.close();
}
