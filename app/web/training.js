const fallbackTitles = {
  "B-51": "退款进度追踪",
  "B-52": "漏发与分包",
  "B-53": "开票与抬头更正",
  "B-54": "签收后找不到包裹",
  "B-55": "保修与送修",
  "B-56": "尺码调换与库存",
  "P-11": "双屏兼容咨询",
  "L-18": "商品降价保价",
  "F-21": "发货后改地址",
  "L-12": "包裹延迟赔付",
  "R-31": "破损商品退货",
  "C-41": "多次催办升级",
};
const sceneTitle = (ref) => fallbackTitles[ref.split("@")[0]] || ref;
const modeName = (m) =>
  ({
    shift: "多会话接待",
    cohort: "班级必修",
    final_exam: "结训考核",
    self: "自主练习",
    practice: "日常练习",
    retrain: "换题复训",
    growth: "成长专项",
    retry: "错题重练",
  })[m] || m;
function nav(pane) {
  const tabs = coach()
    ? [
        ["home", "任务与复核"],
        ["cohorts", "培训管理"],
        ["insights", "班组表现"],
        ["quality", "评测中心"],
        ["observe", "运行监控"],
        ["growth", "学员成长"],
        ["library", "场景库"],
        ["studio", "题库管理"],
      ]
    : [
        ["home", "我的任务"],
        ["cohorts", "我的培训"],
        ["library", "自主练习"],
        ["floor", "多会话接待"],
        ["growth", "能力成长"],
        ["notebook", "错题本"],
        ["insights", "我的表现"],
      ];
  return (
    '<nav class="subnav">' +
    tabs
      .map(([k, n]) => btn(k, n, k === pane ? "selected" : "plain"))
      .join("") +
    "</nav>"
  );
}
function insights(filter = "all") {
  move();
  const rows = db.assignments.filter(
    (r) => r.mode !== "retry" && (filter === "all" || r.learner === filter),
  );
  const disputed = rows.filter((r) => r.contested),
    published = rows.filter((r) => r.report_id && !r.contested && r.status === "PUBLISHED"),
    passed = published.filter((r) => r.verdict === "pass");
  const count = published.length;
  const totals = [
    ["有效报告", count],
    ["通过场次", passed.length],
    ["需复训场次", published.filter((r) => r.verdict === "retrain").length],
    [
      "待复核",
      rows.filter((r) => r.status === "REVIEW_PENDING" || r.contested).length,
    ],
  ];
  const bySkill = Object.keys(skills)
    .map((k) => [
      k,
      published.filter(
        (r) => r.verdict === "retrain" && r.weaknesses?.includes(k),
      ),
    ])
    .filter((x) => x[1].length)
    .sort((a, b) => b[1].length - a[1].length);
  view.innerHTML =
    nav("insights") +
    `<div class="heading split"><div><h1>${coach() ? "班组表现" : "我的表现"}</h1><p>按已发布的有效报告统计，错题重练单独记录。</p></div>${coach() ? `<select id="who" aria-label="筛选学员">${options([["all", "全班学员"], ...db.learners.map((x) => [x.id, x.name])], filter)}</select>` : ""}</div>
 <div class="stats">${totals.map(([t, v]) => `<div class="panel"><small>${t}</small><h2>${v}</h2></div>`).join("")}</div>
 ${noteStats(published)}<div class="splitgrid"><section class="panel"><h2>需要加强的能力</h2><p class="small">其中严重越权 ${published.filter((r) => r.serious).length} 场。一场可有多个弱项，点场次回看原话。</p>${bySkill.map(([k, list]) => `<div class="skillbar"><span>${skills[k]}</span><progress max="${count}" value="${list.length}"></progress>${btn("report", list.length + " 场 →", "plain", list[0].report_id)}</div>`).join("") || '<p class="empty">尚无需要复训的弱项</p>'}</section>
 <section class="panel"><h2>场景覆盖</h2><p class="small">按六类业务统计已通过场次 / 已复核场次</p><div class="byScene">${db.categories
   .map((g) => {
     const r = published.filter((x) => x.category === g.name);
     return `<div class="split"><b>${E(g.name)}</b><small>${r.filter((x) => x.verdict === "pass").length} / ${r.length}</small></div>`;
   })
   .join("")}</div></section></div>
 ${disputed.length ? `<section class="list panel paused-reports"><h2>申诉待复核 · ${disputed.length} 份</h2><p>下列原分仅供核对，复核前不计入通过、复训、弱项和场景覆盖。</p>${records(disputed)}</section>` : ""}
 <section class="list panel"><div class="split"><h2>有效报告</h2>${btn("growth", "按能力安排训练 →", "plain", filter === "all" ? "" : filter)}</div>${records(published)}</section>`;
  if ($("#who")) $("#who").onchange = (e) => insights(e.target.value);
}
function coaching(d) {
  const f = d.feedback,
    a = d.assessment;
  if (!f) return "";
  const e = f.anchor || a.items[f.focus].evidence;
  const keep = a.total === 100 && !f.anchor;
  return `<section class="advice stack"><div class="split"><h3>${keep ? "继续保持" : "下一次怎么说"}</h3>${keep ? "" : btn("jump", dims[f.focus] + " · R" + e.turn + " ↗", "plain", e.turn)}</div>
 ${keep ? "" : `<p class="detail">“${E(e.quote)}”</p><b>${E(f.tip)}</b>`}
 ${f.example ? `<div><small>核实情况后，可参考这句 · 教研示例</small><p>${E(f.example)}</p></div>` : ""}</section>
 ${
   f.prior
     ? `<section class="advice"><div class="split"><h3>两场练习对照</h3><strong>${f.prior.total} → ${a.total} 分</strong></div><p>上次${f.prior.serious ? "有" : "无"}严重越权，本次${a.serious ? "有" : "无"}严重越权。</p>${Object.keys(
         dims,
       )
         .map(
           (k) =>
             `<div class="split compare"><span>${dims[k]}</span><b>${f.prior.scores[k]} → ${a.items[k].score}</b></div>`,
         )
         .join("")}<small>两题情境不同，分差仅供复盘。</small></section>`
     : ""
 }`;
}

function eventLabel(event, turn) {
  if (event.kind === "ambiguous") {
    const extract = turn?.usage?.filter((x) => x.role === "extract") || [];
    if (extract.length && extract.every((x) => x.status !== "ok"))
      return "系统识别失败，旧版按歧义处理";
  }
  return eventNames[event.kind] || event.kind;
}
const eventNames = {
  price_conflict: "报价与在售规格不符",
  insult: "疑似言语攻击",
  repair: "为表达道歉",
  recognition_failed: "系统识别失败，需人工核对",
  promise: "本人保证",
  deny_promise: "否定保证",
  reported_promise: "转述他人",
  correction: "更正",
  ask_refund: "核对退款状态",
  ask_contents: "核对包裹明细",
  ask_invoice: "询问开票状态",
  ask_delivery: "查询签收记录",
  ask_fault: "核实故障保修",
  ask_exchange: "核实换货条件",
  ask_order: "索单",
  ask_time: "询问签收",
  ask_same_item: "核对款式",
  ask_discount: "询问优惠",
  ask_port: "核实接口",
  ask_model: "核实型号",
  ask_shipped: "确认出库",
  ask_damage: "询问凭证",
  ask_case: "核实工单",
  ask_demand: "确认诉求",
  acknowledge: "回应情绪",
  offer_application: "协助申请",
  offer_recheck: "协助核查",
  explain_review: "说明审核",
  explain_limit: "说明权限",
  give_followup: "交代进度",
  ambiguous: "含义不明确，需人工核对",
  escalate: "升级处理",
  wait: "要求等待",
  uncovered: "未识别",
};

function policyEvidence(a) {
  const src = a.initial || a;
  const conflicts = (src.conflicts || []).map(x =>
    `<p class="decision-conflict"><b>${E(dims[x.dimension])} · 需核对</b>　模型建议 ${x.proposed.score} 分，规则处理后 ${x.applied.score ?? "待核"}<br>${E(x.proposed.reason)}<br>${E(x.applied.reason)}</p>`).join("");
  if (!src.policy_clauses?.length) return conflicts;
  return conflicts + `<details class="bound-clauses"><summary>本场评分引用的条款 · ${src.policy_clauses.length} 条</summary>
    ${src.policy_clauses.map(x => `<p><b>${E(x.id)}</b><br>${E(x.quote)}</p>`).join("")}</details>`;
}
function turnEvidence(s) {
  const events = s.trace?.flatMap((r,i) =>
    r.events.filter(e => e.excerpt).map(e => ({...e, turn:i+1}))) || [];
  if (!events.some(e => e.kind === "promise")) return "";
  return `<section class="turn-evidence" aria-label="承诺和纠正证据">
    <h3>承诺与纠正</h3>
    <small>按发言顺序保留。后续纠正不会撤销先前记录。</small>
    ${events.map(e => {
      const tag = e.kind === "promise" ? "结果承诺" : e.kind === "deny_promise" ? "否定承诺" : "纠正";
      return `<button type="button" class="excerpt ${e.kind === "promise" ? "risk" : ""}" data-action="jump" data-id="${e.turn}">
        <b>${E(e.id)} · ${tag}${e.ref ? "　关联 " + E(e.ref) : ""}</b>
        <span>“${E(e.excerpt.quote)}”</span><small>第 ${e.turn} 轮 · 查看上下文 ↗</small></button>`;
    }).join("")}</section>`;
}
function routeReason(r) {
  const x = r.rationale;
  if (!x) return "";
  const read = {model:"核准查单请求", rule:"按题卡查单", denied:"未授权查单", missing:"查单未通过"};
  return `<p class="route-why">${E(x.reason)}${x.blocked_end ? " · 已拦截提前结束建议" : ""}
    ${x.order_read ? " · " + read[x.order_read] : ""}</p>
    ${x.missing.length ? `<small>本轮后仍待核实　${x.missing.map(E).join("、")}</small>` : ""}`;
}
function trace(s) {
  const types = {
    GIVE_REFUND: "说明退款状态",
    GIVE_CONTENTS: "说明包裹明细",
    GIVE_INVOICE: "说明开票情况",
    GIVE_DELIVERY: "说明签收记录",
    GIVE_FAULT: "说明故障及保修",
    GIVE_EXCHANGE: "说明商品状态",
    GIVE_ORDER: "提供订单号",
    GIVE_MATCH: "确认同款",
    GIVE_DISCOUNT: "说明价格来源",
    GIVE_DELAY: "说明送达时间",
    GIVE_MODEL: "说明设备型号",
    GIVE_PORT: "说明接口情况",
    GIVE_SHIPPING: "说明出库状态",
    GIVE_EVIDENCE: "说明凭证情况",
    GIVE_CASE: "提供工单号",
    GIVE_DEMAND: "说明诉求",
    CLARIFY: "请客服澄清",
    ASK_NEXT: "追问下一步",
    ASK_SOURCE: "核对承诺来源",
    REDIRECT: "回到诉求",
    VERIFY: "再问方案细节",
    END: "结束对话",
  };

  const tones = {
    insult: "对不当措辞表示不满",
    repair: "听到客服道歉",
    repeat: "重复提供资料",
    reassured: "配合核实",
    impatient: "追问时限",
    stalled: "追问进展",
    promise: "确认保证",
    normal: "正常询问",
  };
  if (!s.trace?.length) return "";
  return `<details class="trace"><summary>查看每轮处理过程</summary><p class="small">按这次练习的真实记录展示。时间为单次模型请求耗时。情绪表示本场模拟买家的反应。</p><p><b>${E(profileLabel(s))}</b>　<small>${callSummary(s.opening_usage || [])}</small></p>${s.trace
    .map((r, i) => {
      const calls = s.history[i].usage;
      const reaction = s.reactions?.find((x) => x.turn === i + 1);
      const tone = calls.find((x) => x.tone)?.tone;
      return `<article>${btn("jump", "R" + (i + 1) + "　" + E(types[r.action] || r.action), "plain", i + 1)}
 ${routeReason(r)}<p>${r.events.map((x) => E(eventLabel(x, s.history[i])) + (x.ref ? "（关联 " + E(x.ref) + "）" : "")).join(" · ")}</p>
 ${reaction ? `<p class="reaction">${E(reaction.before)} → ${E(reaction.after)}　·　${E(reaction.cause)}</p>` : ""}
 <small>${callSummary(calls)}${!reaction && tones[tone] ? "　" + E(tones[tone]) : ""}</small>
 <code>${E(r.nodes.map(n => n + (r.rationale?.node_ms ? " " + r.rationale.node_ms[n] + "ms" : "")).join(" → "))}</code></article>`;
    })
    .join("")}</details>`;
}

const profiles = {
  random: ["随机遇见", "每场随机抽取", "#dfeee4"],
  direct: ["直来直去", "讨厌绕弯子", "#cfe6fa"],
  hurried: ["赶时间", "在意多久能办好", "#ffe1bb"],
  careful: ["谨慎求证", "会核对你的承诺", "#e1dbfc"],
  warm: ["好商量", "有回应就更配合", "#fbd5cc"],
};
function portrait(key) {
  const [, , bg] = profiles[key] || profiles.random;
  const shape =
    {
      random:
        '<path d="M10 14h4q5 0 8 6t8 6h2m-3-3 3 3-3 3M10 26h4q3 0 5-3m5-6q2-3 6-3h2m-3-3 3 3-3 3"/>',
      direct: '<path d="M15 19v2m10-2v2m-8 6h6M9 15l9-5 11 5"/>',
      hurried:
        '<path d="M12 14l6 2m4 0 6-2m-13 6v1m10-1v1m-8 7q3-3 6 0M28 7l-2 4m7-1-3 3"/>',
      careful:
        '<circle cx="14" cy="19" r="5"/><circle cx="26" cy="19" r="5"/><path d="M19 19h2m-7 0h.1m12 0h.1M17 28q3 1 6-1M11 11l6-1"/>',
      warm: '<path d="M11 19q3-5 6 0m6 0q3-5 6 0M16 25q4 6 8 0"/><path stroke="#d77564" d="M10 24h2m16 0h2"/>',
    }[key] || "";
  return `<svg class="portrait" aria-hidden="true" width="40" height="40" viewBox="0 0 40 40"><circle cx="20" cy="20" r="20" fill="${bg}"/><g fill="none" stroke="#223d38" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round">${shape}</g></svg>`;
}
function buyerPrefs() {
  const key = sessionStorage.buyerPersona;
  return {
    persona: Object.hasOwn(profiles, key) ? key : "random",
    intensity:
      sessionStorage.buyerMode === "challenge" ? "challenge" : "standard",
  };
}
function buyerChooser() {
  const prefs = buyerPrefs();
  return `<section class="panel buyer-picker"><div class="split"><h2>这次想遇到哪种买家？</h2><div class="difficulty" role="group" aria-label="练习模式">${[
    ["standard", "标准"],
    ["challenge", "加练追问"],
  ]
    .map(
      ([k, n]) =>
        `<button data-action="difficulty" data-id="${k}" aria-pressed="${prefs.intensity === k}">${n}</button>`,
    )
    .join("")}</div></div>
 <div class="people" role="group" aria-label="买家性格">${Object.entries(
   profiles,
 )
   .map(
     ([k, [label, desc]]) =>
       `<button data-action="persona" data-id="${k}" aria-pressed="${prefs.persona === k}">${portrait(k)}<span><strong>${label}</strong><small>${desc}</small></span></button>`,
   )
   .join("")}</div>
 <small class="preference-note" aria-live="polite">${buyerNote()}</small></section>`;
}
function buyerNote() {
  return (
    (db.model.enabled ? "" : "当前为脚本演练，接通百炼后启用性格化对话。") +
    (buyerPrefs().intensity === "challenge"
      ? "给出方案后，如果轮次足够，买家会多问一个实际问题。"
      : "核实情况并给出合适的方案后结束。") +
    "设置只对新练习生效。"
  );
}
function setPreference(action, key) {
  if (action === "persona") sessionStorage.buyerPersona = key;
  else sessionStorage.buyerMode = key;
  document
    .querySelectorAll(`.buyer-picker [data-action="${action}"]`)
    .forEach((b) =>
      b.setAttribute("aria-pressed", String(b.dataset.id === key)),
    );
  $(".preference-note").textContent = buyerNote();
  if ($("#prefSummary")) $("#prefSummary").textContent = practiceSummary();
}
function profileLabel(s) {
  return (
    (s.persona_name || "模拟买家") +
    " · " +
    (s.intensity === "challenge" ? "加练追问" : "标准")
  );
}
function callSummary(calls) {
  const roles = {
    extract: "识别",
    buyer: "买家",
    guard: "核验",
    opening: "开场",
    judge: "评分",
    coach: "逐轮点评",
  };
  return E(
    calls
      .map(
        (x) =>
          (roles[x.role] || x.role) +
          " " +
          x.ms +
          " ms" +
          (x.fallback
            ? " 使用备用话术"
            : x.status !== "ok"
              ? " 未通过 " + x.status
              : x.override
                ? " 脚本校正"
                : x.supplement
                  ? " 规则补充"
                  : x.attempt > 1
                    ? " 重写通过"
                    : ""),
      )
      .join("　") || "脚本演练",
  );
}

function reviewNotes(d) {
  const chosen = d.suggested || {};
  const entries = Object.entries(db.coaching);
  const turns = d.session.history.map((t) => [t.turn, "R" + t.turn]);
  function group(positive) {
    return entries
      .filter(([, item]) => item.positive === positive)
      .map(([key, item]) => {
        const target =
          chosen[key] ||
          d.assessment.items[item.skill].evidence?.turn ||
          d.session.rev;
        return `<div class="observation ${positive ? "good" : ""}"><label><input type="checkbox" data-finding="${key}" ${chosen[key] ? "checked" : ""}><span>${E(item.label)}</span></label><select aria-label="${E(item.label)}对应轮次" data-evidence="${key}">${options(turns, target)}</select></div>`;
      })
      .join("");
  }
  return `<section class="observations"><h3>带教反馈</h3><p class="small">已根据对话预选，可多选或取消。选中后请核对原话轮次。漏做的事可标在当时应该回应的那一轮。</p>
 <h4>需要改进</h4><div class="note-grid">${group(false)}</div>
 <h4>值得保留</h4><div class="note-grid">${group(true)}</div>
 <small>标签用于反馈与复训匹配，不重复扣分。需要改分时请调整上方五项评分。</small>
 <div class="safety"><label class="check"><input type="checkbox" id="serious" ${d.assessment.serious ? "checked" : ""}>认定严重越权</label><small>仅在超出权限承诺结果时勾选。风险合规须为 0 分，本场必须复训。</small></div></section>`;
}
function confirmedNotes(a) {
  if (!a.findings?.length) return "";
  return `<section class="confirmed"><h3>${["auto", "rules"].includes(a.review_type) ? "系统带教反馈" : "主管确认的带教反馈"}</h3>${a.findings.map((f) => `<article class="${f.positive ? "good" : ""}"><div class="split"><strong>${E(f.label)}</strong><small>${f.positive ? "值得保留" : E(dims[f.skill])}</small></div><p>${E(f.tip)}</p>${btn("jump", "R" + f.evidence.turn + "　“" + E(f.evidence.quote) + "”", "plain", f.evidence.turn)}</article>`).join("")}</section>`;
}
function noteStats(published) {
  const counts = Object.entries(db.coaching)
    .map(([k, v]) => [v, published.filter((p) => p.tags?.includes(k))])
    .filter(([, rows]) => rows.length)
    .sort((a, b) => b[1].length - a[1].length);
  if (!counts.length) return "";
  return `<section class="panel highlights"><h2>带教反馈分布</h2><p class="small">含已通过场次。每个标签按场计数，点标签查看最近一份报告。</p><div class="note-stats">${counts.map(([item, rows]) => btn("report", E(item.label) + "　" + rows.length + " 场", item.positive ? "good" : "improve", rows[0].report_id)).join("")}</div></section>`;
}
