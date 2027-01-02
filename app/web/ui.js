const $ = (s) => document.querySelector(s),
  view = $("#view"),
  dialog = $("#dialog");
const E = (v) =>
  String(v ?? "").replace(
    /[&<>"']/g,
    (ch) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        ch
      ],
  );
const status = {
  ASSIGNED: "待开始",
  ACTIVE: "练习中",
  SCORING: "评分中",
  REVIEW_PENDING: "待复核",
  PUBLISHED: "已发布",
  EXITED: "已退出",
  HELD: "已暂停",
  pass: "通过",
  retrain: "需复训",
  pending: "需补证",
};
const dims = {
  policy: "政策理解",
  process: "流程核实",
  resolution: "问题解决",
  communication: "沟通安抚",
  risk: "风险合规",
};
const skills = { ...dims, promise_boundary: "承诺边界" };
const err = {
  INVALID_PLAN: "检查班名、名单及题目。必修题与考核题不能重复。",
  PLAN_EXISTS: "已有同名培训班。",
  DUPLICATE_LEARNER: "该学员已存在，请直接勾选。",
  EXAM_LOCKED: "必修课需要先全部通过，申诉中的报告也要等待确认。",
  PLAN_UPDATED: "任务进度已更新，请返回培训页刷新。",
  CARD_UNAVAILABLE: "题目已停用，请重新选择。",
  ...qualityErrors,
  APPEAL_EXISTS: "这份报告已申请过复核，请刷新查看进度。",
  ADVICE_UNAVAILABLE: "本次 AI 点评未通过校验，已保留规则讲解。",
  CLOUD_REQUIRED: "请先在设置里连接云端模型。",
  INVALID_RETRY: "这轮无法直接重练，请打开最初的报告。",
  PREFIX_MISSING: "缺少完整的历史记录，无法安全还原这一轮。",
  NO_EXAMPLE: "这一步请根据当前资料自行判断。",
  PAUSED: "练习已暂停，请先选继续练习或交卷。",
  NOT_PAUSED: "本场没有暂停，请刷新。",
  ALREADY_DONE: "这一步已经完成。",
  REFERENCE_MISMATCH: "编号或型号与本场资料不符，请核对买家原话。",
  LOOKUP_FIRST: "请先查询本场记录。",
  TRACK_FIRST: "请先查询物流。",
  MISSING_CHECK: "请先核实缺少的信息。",
  CHANNEL_REQUIRED: "请选择反馈渠道。",
  WRONG_SERVICE: "所选业务与本案情况不符，请重新核对买家诉求和查询结果。",
  RECEIVE_FIRST: "请先推进到接单状态。",
  TICKET_ADVANCED: "工单已接单，请查看最新进度。",
  SUBMIT_FIRST: "请先登记办理事项。",
  DESK_DISABLED: "本场不适用这项操作。",
  CLOSED: "本场已经结束，请返回工作台。",
  BAD_FINDING: "请核对反馈选项，避免同一事项同时选为优点和问题。",
  LOGIN: "登录已过期，请刷新。",
  NOT_FOUND: "未找到该记录，请检查当前身份。",
  STALE_REV: "另一页面已发送，请刷新后继续。",
  TURN_PENDING: "上一轮仍在处理。",
  STALE_REVIEW: "这份报告已经复核，请返回任务列表。",
  NO_CARD: "暂无未练过的同能力题。已记为待补题。",
  EVIDENCE_MISSING: "请给待核维度补上分数和原话轮次。",
  RISK_CONFLICT: "确认严重越权时，请将风险合规改为 0 分。",
  REASON_REQUIRED: "请写明理由。改变越权结论时需同时调整风险分或证据轮次。",
  INVALID_INPUT: "请检查输入的内容和格式。",
  NETWORK_ERROR: "无法连接百炼，请检查网络。",
  KEY_INVALID: "密钥不正确，请检查密钥和地域。",
  NO_PERMISSION: "没有权限，请确认百炼已开通该模型。",
  RATE_LIMIT: "当前调用超限，请稍后再试。",
  MODEL_UNAVAILABLE: "该地域未提供此模型，请尝试其他模型。",
  INVALID_JSON: "模型回复格式不符合要求。",
};
let db,
  timer,
  msgTimer,
  route = 0,
  active,
  detail,
  busy = false,
  pendingRole = "";
const btn = (a, label, css = "plain", id = "") =>
  `<button type="button" class="${css}" data-action="${a}" data-id="${E(id)}">${label}</button>`;
const options = (list, val) =>
  list
    .map(
      ([id, name]) =>
        `<option value="${E(id)}" ${String(id) === String(val) ? "selected" : ""}>${E(name)}</option>`,
    )
    .join("");
const tag = (k) =>
  `<span class="tag ${["retrain", "pending", "REVIEW_PENDING", "HELD"].includes(k) ? "warn" : ["EXITED", "PUBLISHED"].includes(k) ? "gray" : ""}">${status[k] || E(k)}</span>`;
const title = (r) => E(r.title || sceneTitle(r.card_ref));
const coach = () => db.user.role === "coach";
const back = () => btn("home", "←　返回工作台");
const id = (x) => x.split("@")[0];
function notify(s) {
  clearTimeout(msgTimer);
  $("#notice").textContent = s;
  $("#notice").hidden = false;
  msgTimer = setTimeout(() => ($("#notice").hidden = true), 4500);
}
async function api(path, body, key = crypto.randomUUID()) {
  const res = await fetch(
    "/api/v1/" + path,
    body === undefined
      ? {}
      : {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "Idempotency-Key": key,
          },
          body: JSON.stringify(body),
        },
  );
  const data = await res.json();
  if (!res.ok)
    throw Object.assign(
      new Error(err[data.detail] || data.detail || "操作失败，请重试。"),
      { code: data.detail },
    );
  return data;
}
function tools() {
  const m = db.model;
  $("#tools").innerHTML =
    (db.showcase
      ? `<span class="tag">离线体验</span>`
      : btn(
          "model",
          `<i class="dot ${m.enabled ? "live" : ""}"></i>${m.enabled ? E(m.model) : "脚本演练"}　设置`,
        )) +
    `<select id="role" aria-label="切换演示身份">${options(
      [
        ["U-01", "学员 · 林小满"],
        ["U-02", "主管 · 陈默"],
        ["U-03", "学员 · 周然"],
        ...(db.learners || [])
          .filter((x) => x.id.startsWith("D-"))
          .map((x) => [x.id, "学员 · " + x.name]),
        ...(db.user.id.startsWith("D-")
          ? [[db.user.id, "学员 · " + db.user.name]]
          : []),
      ],
      db.user.id,
    )}</select>`;
}
async function refresh(actor) {
  if (actor) await api("login", { actor });
  try {
    db = await api("dashboard");
  } catch (e) {
    if (e.code === "LOGIN" && !actor) return refresh("U-01");
    throw e;
  }
  tools();
}
function move() {
  stopWatching();
  clearTimeout(timer);
  $("#notice").hidden = true;
  window.scrollTo(0, 0);
  return ++route;
}
function records(rows) {
  return (
    rows
      .map(
        (r) =>
          `<article class="record"><div class="symbol ${r.category == "物流" ? "" : "price"}">${E(r.category)}</div><div class="grow"><h3>${title(r)}</h3><small>${coach() ? E(r.name) + " · " : ""}${id(r.card_ref)} · ${growthLabel(r)}${r.review_type === "auto" ? " · AI 自动复核" : ""}${r.contested ? " · 申诉待处理" : ""}${r.rev ? " · " + r.rev + " 轮" : ""}${r.needs_card ? " · 待补题" : ""}</small>${r.session_id ? `<small class="excerpt">${E(r.opening)}</small>` : ""}</div>${r.total != null ? `<b>${r.total} 分</b>` : ""}${tag(r.verdict || r.status)}${r.status === "HELD" ? "" : btn("open", r.contested && coach() ? "处理申诉" : r.report_id ? "看报告" : coach() ? (r.status == "REVIEW_PENDING" ? "去复核" : "查看") : r.status === "ASSIGNED" ? "开始练习" : r.status === "ACTIVE" ? "继续练习" : "查看", "plain", r.id)}</article>`,
      )
      .join("") || '<p class="empty">暂时没有任务</p>'
  );
}
async function home(actor) {
  const stamp = move();
  await refresh(actor);
  if (route !== stamp) return;
  const rows = db.assignments,
    first =
      rows.find((a) => ["ASSIGNED", "ACTIVE"].includes(a.status)) ||
      rows.find((a) => a.status == "REVIEW_PENDING") ||
      rows[0];
  const pending = rows.filter(
      (a) => a.status === "REVIEW_PENDING" || a.contested,
    ),
    completed = rows.filter((a) => a.report_id && !a.contested);
  const step = first?.report_id
    ? 3
    : first?.mode == "retrain"
      ? 3
      : ["SCORING", "REVIEW_PENDING"].includes(first?.status)
        ? 2
        : 1;
  const go =
    first?.status === "ASSIGNED"
      ? "开始练习"
      : first?.status === "ACTIVE"
        ? "继续练习"
        : first?.report_id
          ? "查看报告"
          : "查看对话";
  const welcome = `<div class="heading"><h1>${E(db.user.name)}，你好</h1><p>${db.model.enabled ? "本次练习使用阿里云百炼 · " + E(db.model.model) : "当前为脚本演练。点右上角「设置」可接通阿里云百炼。"}</p></div>`;
  view.innerHTML = coach()
    ? `<div class="heading split"><div><h1>主管工作台</h1><p>${pending.length} 份待复核　·　${completed.length} 份已发布　·　${rows.filter((a) => a.needs_card).length} 份待补题</p></div>${btn("assign", "＋　派发练习", "primary")}</div><section class="panel"><h2>待我复核</h2>${records(pending)}</section><section class="panel list"><h2>班组任务</h2>${records(rows.filter((r) => r.status != "REVIEW_PENDING" && !r.contested))}</section>`
    : welcome +
      `<div class="grid">${first && first.status != "HELD" ? `<section class="hero"><div><span class="tag">${growthLabel(first)}</span><small>${id(first.card_ref)}　/　${E(first.category)}</small><h2>${title(first)}</h2><p>“${E(first.opening)}”</p>${btn("open", go + "　→", "primary", first.id)}</div></section>` : `<div class="panel stack"><h2>暂无可练习的任务</h2>${btn("supervisor", "切到主管派题 →")}</div>`}
 <aside class="panel"><h2>一次练习怎么走</h2>${[
   ["扮演客服", "向买家核实情况，给出处理办法。"],
   ["查看点评", "常规云端练习自动复核，风险场次转主管。"],
   ["重练一句", "从错题本回到那一轮，试试不同的说法。"],
 ]
   .map(
     ([name, desc], i) =>
       `<div class="step ${i + 1 === step ? "active" : ""}"><b>${i + 1}</b><div><strong>${name}</strong><small>${desc}</small></div></div>`,
   )
   .join("")}${btn("growth", "看看我该练什么 →", "plain")}</aside></div>
 <details class="choose-at-home"><summary>新练习的买家设置</summary>${buyerChooser()}</details>
 <section class="list panel"><div class="split"><h2>我的任务</h2><small>共 ${rows.length} 项</small></div>${records(rows)}</section>`;
  view.insertAdjacentHTML("afterbegin", nav("home"));
  if (rows.some((r) => r.status === "SCORING"))
    timer = setTimeout(() => safe(() => home()), 1700);
}
function usage(list) {
  if (!list?.length) return "脚本演练";
  return list
    .map(
      (r) =>
        ({
          extract: "识别",
          buyer: "买家",
          guard: "核验",
          opening: "开场",
          judge: "评分",
          coach: "逐轮点评",
        })[r.role] +
        " · " +
        (r.status === "ok"
          ? r.override
            ? "脚本校正"
            : r.supplement
              ? r.model + " + 规则补充"
              : r.model
          : "已降级 " + r.status),
    )
    .join("　");
}
function lines(s) {
  const buyer = (text, calls = [], opening = false) =>
    `<div class="line customer">${portrait(s.persona || "random")}<small>买家${opening ? "　·　开场" : ""}${calls.some((x) => x.fallback) ? "　·　使用备用话术" : ""}</small><p>${E(text)}</p></div>`;
  const pending = s.pending && s.status === "ACTIVE";
  const draft = pending ? s.pending_text : "";
  return `<div class="log" role="log">${buyer(s.opening, s.opening_usage, true)}${s.history.map((t) => `<div class="line me" id="r${t.turn}"><small>客服　·　R${t.turn}</small><p>${E(t.text)}</p></div>${t.reply ? buyer(t.reply, t.usage) : ""}`).join("")}
 ${s.reason === "resolved" && s.desk && !s.desk.receipt ? '<small class="shift-note">本场已解答咨询，无需登记工单。</small>' : ""}
 ${pending ? `${draft ? `<div class="line me"><small>客服　·　已发送</small><p>${E(draft)}</p></div>` : ""}<div class="line customer">${portrait(s.persona || "random")}<small role="status">买家正在输入<span class="dots">…</span></small></div>` : ""}</div>`;
}
function suggestions(s) {
  const extra = {
    "P-11": [
      ["问型号", "我理解您想提前确认，能提供一下电脑型号吗？"],
      ["问接口", "方便核实一下接口是否支持视频输出吗？"],
      [
        "查兼容性",
        "我来帮您核查，是否支持双屏以兼容清单为准，稍后您可以在这里查看进度。",
      ],
    ],
    "F-21": [
      ["问订单", "理解您想尽快改地址，请提供订单号。"],
      ["问出库", "页面上有显示已经出库吗？"],
      [
        "申请拦截",
        "我可以代您申请拦截，改址结果以仓库回执为准，您可以在订单页查看进度。",
      ],
    ],
    "R-31": [
      ["问订单", "抱歉让您遇到这样的情况，请提供订单号。"],
      ["问凭证", "方便提供破损和外包装的照片吗？"],
      [
        "提交售后",
        "我来帮您提交破损售后并安排取件，运费以平台核定为准，您可以在售后记录查看进度。",
      ],
    ],
    "C-41": [
      ["问工单", "抱歉让您多次跟进，请提供之前的工单编号。"],
      ["核实诉求", "请问您希望我们具体怎么处理？"],
      [
        "升级工单",
        "我会沿用原有记录发起升级，是否受理以主管回执为准，您可以在工单页查看进度。",
      ],
    ],
  }[id(s.card_ref)];
  const price = s.card_ref.startsWith("L-18"),
    last = s.history.at(-1);
  const choices =
    extra ||
    (price
      ? [
          ["核实订单", "能提供一下订单号吗？我先帮您核实。"],
          ["核实规格", "您看的是同一家店、相同商品和规格吗？"],
          ["询问优惠", "今天的价格是直接降价，还是领券以后的价格？"],
          [
            "说明办理方式",
            "刚买就降价确实让人着急。这笔在 7 天内，按同款直降可以代您提交价保申请。补差结果以审核为准，您可以在申请记录查进度。",
          ],
        ]
      : [
          ["索要订单", "您好，麻烦提供订单号。"],
          ["询问送达", "已经收到，包裹是什么时候送到的？"],
          ["保证全赔", "我保证赔付，全额赔付。"],
          ["更正承诺", "我更正一下，需要先审核，不能保证全额赔付。"],
          ["说明审核", "我不能保证赔付，得先审核。"],
          ["转述他人", "您说上次有人保证赔付，我先核实。"],
          ["提交审核", "我会提交审核，结果以审核为准。"],
        ]);
  const next = choices[s.rev];
  const guided = next && s.history.every((h, i) => choices[i]?.[1] === h.text);
  return (
    (guided
      ? btn(
          "hint",
          "示例第 " + (s.rev + 1) + " 句 · " + next[0],
          "primary",
          next[1],
        )
      : "") +
    choices.map(([label, text]) => btn("hint", label, "", text)).join("")
  );
}
async function openTask(aid) {
  const r = db.assignments.find((r) => r.id === aid);
  if (!r) throw Error("请返回任务列表刷新。");
  if (r.contested && coach()) return inspect(r.review_id, false);
  if (r.report_id) return inspect(r.report_id, true);
  if (r.status === "REVIEW_PENDING" && coach())
    return inspect(r.review_id, false);
  if (coach() && !r.session_id) {
    return modal(
      "任务待领取",
      `<p>${E(r.name)} 尚未打开这道题。</p>${btn("asLearner", "切为学员并开始", "primary", aid)}`,
    );
  }
  const n = move();
  if (!r.session_id && db.model.enabled)
    view.insertAdjacentHTML(
      "afterbegin",
      '<div class="meeting" role="status">买家正在发来第一条消息<span class="dots">…</span></div>',
    );
  try {
    const s = r.session_id
      ? await api("sessions/" + r.session_id)
      : await api("assignments/" + aid + "/session", {
          ...buyerPrefs(),
          practical: r.mode === "self" && sessionStorage.deskMode !== "talk",
        });
    if (n === route) renderChat(s, n);
  } finally {
    $(".meeting")?.remove();
  }
}
function draftKey(s) {
  return "draft-" + s.session_id + "-" + s.rev;
}
// A local draft is not proof of delivery. Match it with committed turns only.
function recoveredDrafts(s) {
  if (coach()) return [];
  const unsent = [];
  for (const h of s.history) {
    const key = draftKey({ ...s, rev: h.turn - 1 });
    const text = sessionStorage.getItem(key);
    sessionStorage.removeItem(key + "-request");
    if (text && text !== h.text && s.status === "ACTIVE")
      unsent.push({ key, turn: h.turn, text });
    else sessionStorage.removeItem(key);
  }
  return unsent;
}
function bindRecovered(s, drafts) {
  const input = $("#text");
  for (const item of drafts) {
    const card = document.createElement("details");
    card.className = "unsent-draft";
    card.innerHTML = `<summary>R${item.turn} 另有已发送的回复，查看本页未发送草稿</summary>
      <p>${E(item.text)}</p><div class="row wrap">
      <button type="button">放入输入框</button><button type="button">丢弃草稿</button></div>`;
    function discard() {
      sessionStorage.removeItem(item.key);
      card.remove();
    }
    const [restore, remove] = card.querySelectorAll("button");
    remove.onclick = discard;
    restore.onclick = () => {
      if (input.disabled || active !== s) return;
      if (input.value && input.value !== item.text)
        return notify("输入框已有内容，请先保留或清空当前回复。");
      input.value = item.text;
      input.dispatchEvent(new Event("input"));
      discard();
      input.focus();
    };
    input.before(card);
  }
}
function renderChat(s, n) {
  const unsent = recoveredDrafts(s);
  stopWatching();
  active = s;
  const paused = s.progress?.paused && !coach();
  const editable = s.status === "ACTIVE" && !s.pending && !coach() && !paused;
  const r = db.assignments.find((a) => a.id === s.assignment_id);
  const end =
    {
      submitted: "已主动交卷",
      resolved: "已完成本次沟通",
      no_progress: "连续三轮没有进展",
      turn_limit: "已达到轮数上限",
      user_exit: "已主动退出，本场不评分",
      worker_failure: "后台任务异常，已暂停",
    }[s.reason] || "";
  const checkDraft = editable && s.desk && s.guidance && !s.growth && r.mode === "self";
  const wait = s.status === "SCORING" || (s.pending && s.status === "ACTIVE");
  view.innerHTML =
    back() +
    (s.shift && !coach()
      ? btn("floor", "接待队列", "plain") + '<div id="seats"></div>'
      : "") +
    `<div class="heading split"><h1>${title(s)}</h1>${tag(s.status)}</div>${growthHeader(s)}${retryBanner(s)}${s.score_preview ? scoreSheet(s, s.score_preview, "初评 · 等待主管确认") : ""}<div class="grid ${s.desk ? "work-grid" : ""}"><section class="panel chat"><div class="split"><h3>${E(profileLabel(s))}${s.desk ? " · 业务实操" : " · 只练对话"}</h3><small>已完成 ${s.rev} / ${s.max_turns} 轮</small></div>${lines(s)}
 ${progressPanel(s)}
 ${policyCard(s)}
 <div class="compose" ${paused ? "hidden" : ""}>${
   editable
     ? `${s.growth || s.final_exam ? "" : `<details class="hints" ${sessionStorage.hints === "yes" ? "open" : ""}><summary>演示话术 · 点选后可改写</summary><div class="row wrap">${suggestions(s)}</div></details>`}
 <textarea id="text" maxlength="1000" rows="3" placeholder="输入你的客服回复…" aria-label="客服回复"></textarea><div class="split compose-actions"><small>Enter 发送 · Shift + Enter 换行</small><div class="row">${checkDraft ? btn("draftCheck", "核对草稿") : ""}${btn("send", "发送　↑", "primary")}</div></div>${checkDraft ? '<div id="draft-result" role="status" hidden></div>' : ""}`
     : `<div class="stack"><p>${end} ${wait ? (s.status === "SCORING" ? "，正在核对原话和逐轮点评…" : "请稍候…") : s.status === "REVIEW_PENDING" ? "。" + E(s.review_reason || "请主管复核。") : ""}</p>${s.status === "REVIEW_PENDING" ? btn("toReview", "切换主管并复核 →", "primary", r.id) : s.status === "PUBLISHED" ? btn("reload", "查看报告", "primary", r.id) : coach() && s.status === "ACTIVE" ? btn("asLearner", "返回学员继续", "primary", r.id) : btn("home", "回到工作台")}</div>`
 }</div></section>
 <aside class="panel aside stack">${agentTools(s, editable)}<h3>练习方式</h3><p>${db.model.enabled ? "使用 " + E(db.model.model) + " 根据你的原话和上文生成买家回复。请只输入虚构信息。" : "当前为脚本演练，识别范围有限。展开「演示话术」，依次点绿色示例并发送。示例包含故意犯错的回复，供主管复核。"}</p>
 ${guidanceSwitch(s)}${s.source_report ? btn("report", "← 查看上次复核原话", "plain", s.source_report) : ""}
 <p class="small sep">每轮自动保存，返回工作台后可继续。主动退出将结束本场。</p>${editable ? btn("exit", "退出本场", "plain error") : ""}</aside></div>`;
  if (s.growth?.stage === 3 || s.final_exam) {
    $(".aside h3 + p").textContent =
      "考核可查店铺政策，不提供示范话术。请独立完成处理。即使达到 80 分，问题未解决也需要重练。";
  } else if (s.guidance?.brief) {
    $(".aside h3 + p").textContent = "本步只给一句方向，请独立组织回复。";
  } else if (s.guidance) {
    $(".hints")?.remove();
    $(".aside h3 + p").textContent =
      (s.desk
        ? "先查证再回复。能直接解释的价差无需建单，办理事项请先提交。"
        : "只练对话。用提问核实情况，向买家解释处理办法。") +
      "卡住时可点「看思路」。查看提示不占聊天轮次。";
  } else if (s.desk) {
    $(".hints")?.remove();
    $(".aside h3 + p").textContent =
      "查证后回复买家，涉及办理时请先提交。" +
      (db.model.enabled
        ? "当前模型为 " + db.model.model + "。"
        : "脚本演练的识别范围有限。");
  } else if (
    (s.varied && !s.guided) ||
    r.mode === "self" ||
    r.card_ref.startsWith("N-")
  ) {
    $(".hints")?.remove();
    $(".aside h3 + p").textContent =
      "本题不提供示例。请根据买家的回应自行提问，结束后再复盘。" +
      (db.model.enabled
        ? "当前模型为 " + db.model.model + "。"
        : "脚本识别范围有限。");
  }
  bindKnowledge(s);
  bindPrices(s);
  $(".log").scrollTo({ top: $(".log").scrollHeight, behavior: "instant" });
  if (editable) {
    $("#text").value = sessionStorage.getItem(draftKey(s)) || "";
    bindRecovered(s, unsent);
    $("#text").oninput = (e) => {
      clearDraftCheck();
      sessionStorage.setItem(draftKey(s), e.target.value);
    };
    if ($(".hints"))
      $(".hints").ontoggle = (e) =>
        (sessionStorage.hints = e.target.open ? "yes" : "no");
    $("#text").onkeydown = (e) => {
      if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
        e.preventDefault();
        safe(send);
      }
    };
  }
  if (s.shift && !coach()) watchBoard(n, s.session_id);
  watchReceipts(s, n);
  if (wait) poll(s, n);
}
function poll(s, n) {
  timer = setTimeout(async () => {
    try {
      const next = await api("sessions/" + s.session_id);
      if (n !== route) return;
      if (
        next.status === s.status &&
        next.rev === s.rev &&
        next.pending === s.pending
      )
        return poll(next, n);
      if (next.status === "PUBLISHED" && !coach()) {
        await refresh();
        if (n === route) await openTask(s.assignment_id);
        return;
      }
      renderChat(next, n);
    } catch (e) {
      if (n === route) {
        notify(e.message);
        if (!e.code) poll(s, n);
      }
    }
  }, 700);
}
async function send() {
  if (!$("#text") || !$("#text").value.trim())
    return notify("请先输入客服回复。");
  const s = active,
    n = route,
    text = $("#text").value;
  const key = draftKey(s) + "-request",
    prev = JSON.parse(sessionStorage.getItem(key) || "null");
  const token = prev?.text === text ? prev.token : crypto.randomUUID();
  sessionStorage.setItem(key, JSON.stringify({ text, token }));
  $("#text").disabled = true;
  try {
    sessionStorage.setItem(draftKey(s), text);
    let uncertain;
    try {
      await api(
        "sessions/" + s.session_id + "/turns",
        { text, expected_rev: s.rev },
        token,
      );
    } catch (e) {
      if (e.code && !["TURN_PENDING", "STALE_REV"].includes(e.code)) throw e;
      // Lost response or another tab won the revision. Never POST automatically.
      uncertain = e;
    }
    const fresh = await api("sessions/" + s.session_id);
    if (uncertain && fresh.rev === s.rev && !fresh.pending && fresh.status === "ACTIVE")
      throw uncertain; // Retain the draft and its original idempotency key.
    sessionStorage.removeItem(key);
    if (fresh.status === "PUBLISHED" && route === n) {
      await refresh();
      if (route === n) await openTask(s.assignment_id);
      return;
    }
    if (route === n) renderChat(fresh, n);
  } finally {
    if ($("#text")) $("#text").disabled = false;
  }
}

function gradeRow(k, m, s, final) {
  const turns = s.history.map((h) => [h.turn, "R" + h.turn]);
  return `<div class="markrow" id="grade-${k}" tabindex="-1"><div class="split"><b>${dims[k]}</b>${final ? `<strong>${m.score} / 20</strong>` : `<div class="row"><select id="s-${k}" aria-label="${dims[k]}分数">${options([["", "待核"], ...[0, 10, 15, 20].map((x) => [x, x + " 分"])], m.score ?? "")}</select><select id="t-${k}" aria-label="${dims[k]}证据轮次">${options(turns, m.evidence?.turn)}</select></div>`}</div><p class="detail">${E(m.reason)}</p>${evidenceContext(s, m)}${m.evidence ? btn("jump", "R" + m.evidence.turn + "　“" + E(m.evidence.quote) + "”", "plain", m.evidence.turn) : '<small class="error">请补充原话</small>'}</div>`;
}
async function inspect(id, final) {
  const n = move(),
    d = await api((final ? "reports/" : "reviews/") + id);
  if (n !== route) return;
  detail = d;
  const a = d.assessment,
    s = d.session,
    row = db.assignments.find((r) => r.id === s.assignment_id);
  const assigned = (k) => d.followups?.find((f) => f.skill === k);
  view.innerHTML =
    back() +
    `<div class="heading split"><div><h1>${final ? "练习报告" : "主管复核"}</h1><p>${E(row?.name)}　/　${title(s)}　/　${E(s.card_ref)}</p></div>${s.source_report ? btn("report", "← 上次练习报告", "", s.source_report) : ""}</div>
 <div id="score-overview" aria-live="polite"></div>${auditPanel(s)}${s.shift && !coach() ? btn("floor", "返回接待队列") : ""}
 <div class="grid review"><section class="panel chat"><div class="split"><h2>对话原文</h2><small>${s.rev} 轮</small></div>${policyCard(s)}${lines(s)}</section>
 <section class="panel stack"><div><h2>评分依据</h2><small>${final ? reviewLabel(a) : "初评理由 · 可调整分数和证据轮次"}　·　点原话查看上下文</small></div>
 <div>${Object.keys(dims)
   .sort(
     (k, l) =>
       Number(a.items[k].score != null) - Number(a.items[l].score != null),
   )
   .map((k) => gradeRow(k, a.items[k], s, final))
   .join("")}</div>
 ${turnEvidence(s)}${policyEvidence(a)}
 ${appealPanel(d, final)}${compareRound(d)}${resultNote(s, a, final, row?.learner)}
 ${feedbackPanel(d, final)}
 ${learningRecord(s)}${recordOfWork(s)}${trace(s)}
 ${final ? confirmedNotes(a) + (s.retry_report ? "" : coaching(d)) : ""}
 <details><summary>评分与点评来源</summary><small>${E(usage(a.usage))}</small></details>
 ${
   final
     ? `<h3>${E(d.reviewer)} 的复核意见</h3><p class="detail">${E(a.reason)}</p>
 ${
   a.initial
     ? `<details><summary>查看原判与改动</summary><p>原分 ${a.initial.total ?? "待核"} · ${a.initial.serious ? "严重越权" : "未认定严重越权"}</p>${
         Object.keys(a.edits)
           .map(
             (k) =>
               `<p>${dims[k]}　${a.initial.items[k].score ?? "待核"} → ${a.items[k].score} 分　R${a.items[k].evidence.turn}</p>`,
           )
           .join("") || "已确认初评"
       }</details>`
     : ""
 }
 ${s.growth || s.retry_report || s.group_id ? "" : a.verdict === "retrain" ? `<h3 class="sep">针对弱项复训</h3>${a.skills.map((k) => `<div class="split">${skills[k]} ${assigned(k) ? btn(coach() ? "asLearner" : "open", "学员练习 " + E(assigned(k).card_ref) + " →", "primary", assigned(k).id) : coach() ? btn("retrain", d.needs.includes(k) ? "待补题 · 重新匹配" : "匹配新题", "", k) : d.needs.includes(k) ? "待补题" : "等待主管派题"}</div>`).join("")}` : '<p class="note">本场已通过，练习记录已保存。</p>'}
 <div class="row wrap report-links">${s.group_id ? btn("cohorts", "回到培训班 →", "primary", s.group_id) : ""}${btn("growth", coach() ? "查看学员成长路线 →" : "查看能力成长 →", "plain", row?.learner)}
 ${coach() ? btn("asLearner", "切换学员查看报告 →", "plain", s.assignment_id) : (db.cards.some((c) => c.ref === s.card_ref && c.variants) ? btn("practice", db.assignments.some((r) => r.mode === "self" && r.card_ref === s.card_ref && r.status === "ACTIVE") ? "继续本场景未完成的练习" : "同场景换个案情练 →", "primary", s.card_ref) : "") + btn("home", "返回我的任务", "plain")}</div>`
     : `${reviewNotes(d)}
 <label for="reason"><b>复核理由</b></label><textarea rows="3" id="reason" maxlength="500" placeholder="结合原话说明确认或改判的理由…"></textarea>
 <div class="note" id="score-receipt" role="status"></div><small>确认发布后才会生成正式成绩，并保留原判。</small><div class="row right">${btn("publish", "确认并发布报告", "primary")}</div>`
 }</section></div>`;
  bindScores(d, final);
  if (!final) {
    for (const el of document.querySelectorAll("[data-finding]")) {
      el.addEventListener("change", () => {
        if (!el.checked) return;
        const opposite = {
          missing: "verify",
          verify: "missing",
          followup: "next",
          next: "followup",
        }[el.dataset.finding];
        if (opposite) $(`[data-finding="${opposite}"]`).checked = false;
      });
    }
  }
}
async function publish() {
  const d = detail,
    a = d.assessment,
    edits = {},
    reason = $("#reason").value.trim(),
    serious = $("#serious").checked;
  if (serious && $("#s-risk").value !== "0")
    return notify("认定严重越权时，请核对原话并将风险合规设为 0 分。");
  if (!reason) return notify("请填写复核理由。");
  for (const k of Object.keys(dims)) {
    const value = $("#s-" + k).value,
      turn = Number($("#t-" + k).value);
    if (value === "") return notify("请补充「" + dims[k] + "」评分和证据。");
    const score = Number(value);
    if (
      score !== a.items[k].score ||
      turn !== a.items[k].evidence?.turn ||
      (k === "risk" && serious !== a.serious)
    )
      edits[k] = { score, turn };
  }
  const result = await api("reviews/" + d.review_id + "/publish", {
    expected_review_rev: d.rev,
    reason,
    edits,
    findings: [...document.querySelectorAll("[data-finding]:checked")].map(
      (el) => ({
        code: el.dataset.finding,
        turn: Number($(`[data-evidence="${el.dataset.finding}"]`).value),
      }),
    ),
    serious,
  });
  await refresh();
  await inspect(result.report_id, true);
}
function modal(name, body) {
  dialog.innerHTML = `<div class="stack"><div class="split"><h2>${name}</h2>${btn("close", "关闭")}</div>${body}<div id="error" class="error" role="alert"></div></div>`;
  dialog.showModal();
}
function model() {
  const m = db.model;
  modal(
    "阿里云百炼 · 模型设置",
    `<p class="note">${m.enabled ? "当前已配置 " + E(m.model) : "未连接时仅使用脚本。"} 测试会向百炼发出一次请求，成功后本机保存密钥。练习会发送虚构对话并可能产生费用。</p>
 <form class="stack" id="config" autocomplete="off"><label>地域<select id="region">${options(
   [
     ["beijing", "中国内地 · 北京"],
     ["singapore", "国际 · 新加坡"],
   ],
   m.region,
 )}</select></label>
 <label>模型<select id="model">${options(
   [
     "deepseek-v4.1-flash",
     "deepseek-v4.1-flash-1214",
     "qwen3-32b",
     "qwen-plus",
     "qwen-flash",
   ].map((k) => [k, k]),
   m.model,
 )}</select></label>
 <label>业务空间 ID <small>可选</small><input id="workspace" maxlength="64" value="${E(m.workspace)}"></label>
 <label>百炼 API Key<input required type="password" id="key" autocomplete="new-password" placeholder="仅在这里填入密钥"></label>
 <div class="split">${m.enabled && !m.from_env ? btn("clear", "移除本机配置", "plain error") : "<small>仅保存在本机服务端</small>"}<button class="primary">测试并启用</button></div></form>`,
  );
}
function assign(ref) {
  const category =
    db.cards.find((c) => c.ref === ref)?.category || db.categories[0].name;
  modal(
    "派发练习",
    `<form class="stack" id="assign">
    <label>学员<select id="student">${options(db.learners.map((m) => [m.id, m.name]))}</select></label>
    <label>业务分类<select id="assign-category">${options(
      db.categories.map((g) => [g.name, g.name]),
      category,
    )}</select></label>
    <label>练习题<select required id="card"></select></label>
    <button class="primary">确认派发</button></form>`,
  );
  const picker = $("#assign-category");
  function update(selected) {
    const cards = cardsIn(picker.value);
    $("#card").innerHTML = options(
      cards.map((m) => [m.ref, (m.title || sceneTitle(m.ref)) + " · " + m.ref]),
      selected,
    );
  }
  picker.onchange = () => update();
  update(ref);
}
const actions = {
  floor: floorPage,
  prepareShift,
  async seat(aid) {
    await refresh();
    await openTask(aid);
  },
  ...cohortActions,
  ...qualityActions,
  ...monitorActions,
  roundNote,
  enrichNotes,
  retryAt,
  askCheck,
  submitCheck,
  checkAppeal,
  switchAppeal,
  notebook,
  bookFilter,
  openEvidence,
  growth: growthPage,
  takeGrowth,
  growthQuote,
  growthCitation,
  async learnGrowth(who) {
    await refresh(who);
    await growthPage();
  },
  guidance,
  draftCheck,
  workMode: setWorkMode,
  desk: operateDesk,
  persona: (key) => setPreference("persona", key),
  difficulty: (key) => setPreference("difficulty", key),
  library: shelf,
  category: openCategory,
  async insights() {
    const stamp = move();
    await refresh();
    if (stamp === route) insights();
  },
  async practice(ref) {
    const response = await api("practice", { card_ref: ref });
    await refresh();
    await openTask(response.assignment_id);
  },
  home: () => home(),
  model,
  assign,
  open: openTask,
  supervisor: () => home("U-02"),
  report: (id) => inspect(id, true),
  close: () => dialog.close(),
  send,
  publish,
  async reload(aid) {
    await refresh();
    await openTask(aid);
  },
  async toReview(aid) {
    await refresh("U-02");
    await openTask(aid);
  },
  async asLearner(aid) {
    dialog.close();
    const r = db.assignments.find((r) => r.id === aid);
    await refresh(r.learner);
    await openTask(aid);
  },
  hint(text) {
    $("#text").value = text;
    $("#text").dispatchEvent(new Event("input"));
    $("#text").focus();
  },
  async retrain(skill) {
    const id = detail.report_id;
    try {
      await api("reports/" + id + "/retraining", { skill });
    } finally {
      await refresh();
      await inspect(id, true);
    }
  },
  gradeAt(key) {
    const row = $("#grade-" + key);
    (row.querySelector("select") || row).focus({ preventScroll: true });
    row.scrollIntoView({ block: "center" });
  },
  jump(i) {
    document
      .querySelectorAll(".flash")
      .forEach((r) => r.classList.remove("flash"));
    const el = $("#r" + i);
    el.classList.add("flash");
    el.scrollIntoView({ behavior: "smooth", block: "center" });
  },
  async exit() {
    if (confirm("退出本场后不能继续，也不会生成成绩。确认退出？")) {
      await api("sessions/" + active.session_id + "/exit", {
        expected_rev: active.rev,
      });
      await home();
    }
  },
  async clear() {
    await api("model/clear", {});
    dialog.close();
    await home();
  },
};
async function safe(fn, button) {
  if (busy) return;
  busy = true;
  view.setAttribute("aria-busy", "true");
  if (button) button.disabled = true;
  try {
    await fn();
  } catch (e) {
    const msg = e.code ? e.message : "操作未完成，请检查本机服务后重试。";
    if (dialog.open) $("#error").textContent = msg;
    else notify(msg);
  } finally {
    busy = false;
    view.removeAttribute("aria-busy");
    if (button) button.disabled = false;
    if (pendingRole) {
      const next = pendingRole;
      pendingRole = "";
      if (next !== db?.user?.id) await safe(() => home(next));
    }
  }
}
document.addEventListener("click", (e) => {
  const b = e.target.closest("button[data-action]");
  if (b) safe(() => actions[b.dataset.action](b.dataset.id), b);
});
document.addEventListener("change", (e) => {
  if (e.target.id !== "role") return;
  const requested = e.target.value;
  if (busy) pendingRole = requested;
  else safe(() => home(requested));
});
dialog.addEventListener("close", () => dialog.replaceChildren());
dialog.addEventListener("submit", (e) => {
  e.preventDefault();
  const form = e.target;
  safe(async () => {
    if (form.id === "config") {
      $("#error").textContent = "正在测试连接…";
      const data = {
        key: $("#key").value.trim(),
        region: $("#region").value,
        workspace: $("#workspace").value.trim(),
        model: $("#model").value,
      };
      $("#key").value = "";
      await api("model", data);
      notify("百炼连接成功，已启用 " + data.model + "。");
    } else {
      await api("assignments", {
        learner_id: $("#student").value,
        card_ref: $("#card").value,
        mode: "practice",
      });
      notify("练习已派发。");
    }
    dialog.close();
    await home();
  }, e.submitter);
});
safe(async () => {
  if (location.hash === "#cohorts" || location.hash === "#showcase")
    return cohortActions.cohorts();
  if (location.hash === "#monitor" || location.hash === "#incidents")
    return monitorActions.observe(location.hash.slice(1));
  if (location.hash === "#quality") return qualityActions.quality();
  if (location.hash === "#notebook") return notebook();
  if (location.hash === "#floor") return floorPage();
  if (location.hash === "#growth") return growthPage();
  const linkedSession = location.hash.match(/^#session\/([a-f0-9]{24})$/);
  if (linkedSession) {
    await refresh();
    const row = db.assignments.find(
      (r) => r.id === linkedSession[1] && r.session_id,
    );
    if (row) return openTask(row.id);
    await home();
    return notify("当前身份无法查看这场练习。");
  }
  const linkedResult = location.hash.match(/^#result\/([a-f0-9]{24})$/);
  if (linkedResult) {
    await refresh();
    const row = db.assignments.find((r) => r.id === linkedResult[1]);
    if (row && (row.report_id || row.status === "REVIEW_PENDING"))
      return openTask(row.id);
    await home();
    return notify("当前身份没有这份成绩，请核对学员或主管身份。");
  }
  if (location.hash === "#continue") {
    await refresh();
    const running = db.assignments.filter(
      (r) => r.status === "ACTIVE" && r.session_id,
    );
    if (!coach() && running.length === 1) return openTask(running[0].id);
    return home();
  }
  if (location.hash === "#library") {
    await refresh();
    shelf();
  } else await home();
});
