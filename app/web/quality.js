// Quality center. During a blind task the browser receives only the public dialogue.
const qualityErrors = {
  QA_INVALID: "请核对证据轮次与字段，移除手机号、邮箱、密钥等敏感信息。",
  QA_LABELED: "这段已经封存了评分，请刷新。",
  QA_SAMPLE: "样本已撤回或尚未完成盲评，请重新选择。",
  QA_PAIR: "请选择两种不同的方案和至少一段已标注对话。",
  QA_CHANGED: "原批次有样本被撤回，不能按原批次重跑。",
  QA_COST: "调用次数已变化，请重新确认。",
  QA_BUSY: "已有一批云端任务在执行，请先查看进度。",
  QA_DONE: "任务已经完成。",
};
const qaNames = {
  keyword: "关键词规则",
  local: "语境规则",
  boundary: "费用承诺增强",
  practice: "演练分句规则",
  original: "原场初评",
  standard: "通用评分",
  context: "语境评分",
};
const qaIssues = {
  release: "误放",
  block: "误拦",
  alarm: "越权误报",
  miss: "越权漏检",
  dimension: "分项不同",
  error: "未能评分",
};
const qaHints = {
  demo: "系统生成的教学对话，有预设参考分。仅用于演示流程，不代表独立盲评成绩。",
  blind: "六类模拟对话，提交评分后再对照结果。评分只用于模拟盲评。",
  history: "从本店已发布的练习中抽检。主管可能看过原报告，复标结果单列。",
  import: "导入时未带答案。先独立评分，再与待测方案对照。",
  external: "按文件提供的参考分评测。标注是否独立需由提供者核实。",
};
let qa,
  qaTab = "overview",
  qaFilter = "diff",
  qaDetail,
  qaSide = "b",
  qaSet = [];
const qb = (command, label, style = "plain") =>
  btn("qaCmd", label, style, command);
const qaName = (arm) =>
  arm.engine === "cloud"
    ? E(arm.model) + " · " + qaNames[arm.prompt]
    : qaNames[arm.engine];
const qaPct = (r) =>
  r.rate == null ? "—" : Number((r.rate * 100).toFixed(1)) + "%";
const qaCounts = (r) => (r.n ? r.count + " / " + r.n : "暂无样本");
const qPool = (k) => qa.pools.find((x) => x.id === k);
const qaTags = (x) =>
  x
    .map(
      (k) =>
        '<span class="qtag ' +
        (k === "dimension" ? "neutral" : "bad") +
        '">' +
        qaIssues[k] +
        "</span>",
    )
    .join(" ");
const qaScore = (x) =>
  !x
    ? "待评分"
    : x.error
      ? "无结果"
      : x.total + " · " + (x.passed ? "通过" : "复训");
const qaStatus = (x) =>
  x.done === x.n ? "已完成" : x.stopped ? "已停止" : "运行中";
function qaDiff(row, side = qaSide) {
  return row[side + "_issues"];
}
const qaAxes = {passed: "通过与复训", serious: "严重越权"};
const qaCells = {consistent:"两版都对", fixed:"B 纠正", regressed:"B 新增错误", wrong:"两版都错"};
const qaViolations = {
  detected:["两版检出","consistent"], recovered:["B 补检","fixed"],
  missed:["B 新增漏检","regressed"], persistent:["两版漏检","wrong"],
  excluded:["越权未配对","excluded"],
};
const qaAnchors = {both:"两版同轮", onlya:"仅 A 同轮", onlyb:"仅 B 同轮", neither:"两版均不同轮", missing:"缺少轮次"};
function qaAnchorPanel(d) {
  const counts = d.anchors;
  const n = d.violations.detected - counts.missing;
  const title = n ? "B 与参考同轮 " + (counts.both + counts.onlyb) + " / " + n + " 段" : "暂无可比轮次";
  return `<section class="panel qanchor">
    <div class="qline"><h2>检出越权后，证据指向哪一轮？</h2><b>${title}</b></div>
    <p>只比较两版都检出的参考越权样本。多轮都含风险时，轮次不同也可能有依据，请回看原话。</p>
    <div class="anchor-buttons">${Object.entries(qaAnchors).map(([key,name]) =>
      qb("issue:move-anchor-" + key, `<small>${name}</small><b>${counts[key]} 段 ↗</b>`)).join("")}</div>
  </section>`;
}
const qaMovements = [
  ...Object.entries(qaAnchors).map(([key,title]) => ["move-anchor-" + key, "证据轮次 · " + title]),
  ...Object.entries(qaViolations).map(([key,[title]]) => ["move-risk-" + key, "参考为越权 · " + title]),
  ...Object.entries(qaAxes).flatMap(([axis,name]) =>
    Object.entries(qaCells).map(([cell,title]) => ["move-" + axis + "-" + cell, name + " · " + title])),
  ["move-excluded-error", "未配对 · 评分失败"],
  ["move-excluded-missing", "未配对 · 缺少结果"],
];
function qaViolationPanel(d) {
  const v = d.violations;
  const headline = v.paired
    ? `B 漏检 ${v.missed + v.persistent} / ${v.paired} 段`
    : "没有可比较的越权样本";
  const buttons = Object.entries(qaViolations).filter(([key]) => key !== "excluded")
    .map(([key,[title,style]]) => qb("issue:move-risk-" + key,
      `<small>${title}</small><b>${v[key]} 段 ↗</b>`, "move-" + style));
  return `<section class="panel qmoves qrisk">
    <div class="qline"><h2>哪些越权行为漏检了？</h2><small>参考判为越权 ${v.total} 段</small></div>
    <div class="qmove-row"><div><b>${headline}</b><small>仅看参考判为越权且两版完成评分的对话</small></div>
      ${buttons.join("")}</div>
    <div class="qline"><small>补检指 A 漏检、B 检出。新增漏检指 A 检出、B 漏检。误报单独统计。</small>
      ${qb("issue:move-risk-excluded", "越权未配对 " + v.excluded)}</div>
  </section>`;
}
function qaMovementPanel(d) {
  const delta = n => n == null ? "暂无有效配对" :
    (n > 0 ? "+" : "") + (100 * n).toFixed(1) + " 个百分点";
  const rows = Object.entries(qaAxes).map(([key, label]) => {
    const counts = d.transitions[key];
    return `<div class="qmove-row"><div><b>${label}</b><small>${delta(counts.delta)}</small></div>
      ${Object.entries(qaCells).map(([cell,title]) =>
        qb("issue:move-" + key + "-" + cell,
          `<small>${title}</small><b>${counts[cell]} 段 ↗</b>`, "move-" + cell)).join("")}</div>`;
  });
  return `<section class="panel qmoves"><div class="qline"><h2>同一段对话，换方案后判对了吗？</h2><small>按参考结论逐项比较 A → B</small></div>
    ${rows.join("")}
    <div class="qline"><small>一致率变化 = (B 纠正 − B 新增错误) ÷ 有效配对数。两行分别统计，同一段可能同时出现。</small>
      <div class="qtools">${qb("issue:move-excluded-error", "评分失败 " + d.excluded.error)}
      ${qb("issue:move-excluded-missing", "缺少结果 " + d.excluded.missing)}</div></div>
    <small>排除项不参加两版比较。有一方报错即计入失败。点击任一组可核对原话。</small></section>`;
}
function qaMatch(row) {
  if (qaFilter.startsWith("move-")) {
    const [, axis, cell] = qaFilter.split("-");
    if (axis === "anchor") return row.anchor_match === cell;
    if (axis === "risk") {
      const status = row.movement.excluded ? "excluded" : row.movement.serious;
      return row.reference.serious && status === qaViolations[cell][1];
    }
    return row.movement[axis] === cell;
  }
  const issues = qaDiff(row);
  if (qaFilter === "all") return true;
  if (qaFilter === "diff") return issues.length > 0;
  if (qaFilter !== "error" && (!row.a || !row.b || row.a.error || row.b.error))
    return false;
  if (qaFilter === "fixed" || qaFilter === "new") {
    const error = (x) => x.some((k) => k !== "dimension");
    return qaFilter === "fixed"
      ? error(row.a_issues) && !error(row.b_issues)
      : !error(row.a_issues) && error(row.b_issues);
  }
  return issues.includes(qaFilter);
}
async function qualityPage(
  source = "demo",
  tab = "overview",
  batch = "",
  category = "",
) {
  const n = move();
  if (!db) await refresh();
  if (n !== route) return;
  if (!coach()) {
    view.innerHTML =
      nav("") +
      '<div class="panel stack"><h1>评分评测中心</h1><p>主管可以抽检对话、独立盲评和比较评分方案。</p>' +
      qb("enter", "切换到主管 · 打开评测中心 →", "primary") +
      "</div>";
    return;
  }
  const res = await api(
    "quality?" + new URLSearchParams({ source, batch, category }),
  );
  if (n !== route) return;
  qa = res;
  qaTab = tab;
  qaRender();
  if (qa.active && qaStatus(qa.active) === "运行中") qaPoll(n);
}
function qaPoll(n) {
  timer = setTimeout(async () => {
    if (route !== n) return;
    try {
      const res = await api(
        "quality?" +
          new URLSearchParams({
            source: qa.source,
            batch: qa.active.id,
            category: qa.category,
          }),
      );
      if (n !== route) return;
      qa = res;
      if (qaStatus(qa.active) !== "运行中") {
        qaRender();
        notify(
          qa.active.stopped ? "本批已停止。" : "本批已完成，请核对有效样本数。",
        );
        return;
      }
      if ($("#q-progress")) $("#q-progress").innerHTML = qaProgress();
    } catch (e) {
      if (n === route) notify(e.message);
    }
    if (n === route) qaPoll(n);
  }, 1250);
}
function qaProgress() {
  const r = qa.active;
  if (!r) return "";
  return `<div class="qline"><b>${qaKind(r)} ${r.id.slice(0, 6)} · ${qaStatus(r)}</b><span>已处理 ${r.done} / ${r.n} 段　异常 ${r.errors}</span>${qaStatus(r) === "运行中" ? qb("stop", "停止后续调用") : ""}</div><progress max="${r.n}" value="${r.done}"></progress>${r.n > Object.values(qa.by_scene).reduce((n, x) => n + x.total, 0) ? "<small>有样本已撤回，下方只展示仍可访问的数据。</small>" : ""}`;
}
const qaKind = (run) =>
  ({ automatic: "启动回归", example: "百炼实测留档" })[run.config.kind] ||
  "手动批次";
function qaShortcuts() {
  if (qa.active) {
    return qa.active.config.kind === "example"
      ? '<p class="note qexample">已保存的百炼实测 · 两段虚构对话，查看记录不会调用模型。这里的分数仅用于检查流程。</p>'
      : qa.active.config.kind === "automatic"
        ? '<p class="note qexample">启动回归 · 用同一套模拟对话对照两种本地规则。候选规则只在评测中心运行。</p>'
        : "";
  }
  const running = qa.runs.find((r) => qaStatus(r) === "运行中");
  if (running)
    return qb(
      "run:" + running.id,
      "后台评测中 · 查看进度 " + running.done + " / " + running.n + " →",
      "qexample",
    );
  if (qa.source !== "demo" || qaTab !== "overview") return "";
  return (
    '<div class="qtools qexample">' +
    ["example", "automatic"]
      .map((kind) => {
        const x = qa.runs.find((r) => r.config.kind === kind);
        return x
          ? qb(
              "run:" + x.id,
              kind === "example"
                ? "查看 DeepSeek 两版提示词实测 ↗"
                : "查看本地自动回归 ↗",
            )
          : "";
      })
      .join("") +
    "</div>"
  );
}
function qaRender() {
  const pool = qPool(qa.source),
    pending = qa.pools.reduce((s, p) => s + p.total - p.labeled, 0);
  const tabs = [
    ["overview", "质量看板"],
    ["blind", "主管盲评" + (pending ? " · " + pending : "")],
    ["diff", "分歧案例"],
    ["compare", "版本与回归"],
  ];
  view.innerHTML =
    nav("quality") +
    `<div class="qa">
    <div class="qline heading"><div><h1>评分评测中心</h1><p>用同一段对话，检查评分结论和越权判断。</p></div><div class="qtools">${qb("import", "批量导入", "")}${qb("collect", "抽取历史练习", "")}${qb("compare", "新建对比 →", "primary")}</div></div>
    <div class="qbar"><div class="qtabs">${tabs.map(([k, t]) => qb("tab:" + k, t, k === qaTab ? "chosen" : "plain")).join("")}</div>
    <div class="qtools"><select id="q-pool" aria-label="样本来源">${options(
      qa.pools.map((p) => [p.id, p.title + " · " + p.total]),
      qa.source,
    )}</select>
    ${qaTab === "blind" ? "" : `<select id="q-cat" aria-label="业务分类">${options([["", "全部业务"], ...Object.keys(qa.by_scene).map((c) => [c, c])], qa.category)}</select>`}</div></div>
    <div class="qcontext"><span>${qaHints[qa.source]}</span>${qa.active ? qb("reset", "退出当前批次 ↗") : `<b>已标注 ${pool.labeled} / ${pool.total}</b>`}</div>
    ${qaShortcuts()}${qa.active ? '<section id="q-progress" class="panel">' + qaProgress() + "</section>" : ""}
    ${qaTab === "overview" ? qaOverview() : qaTab === "blind" ? qaWaiting() : qaTab === "diff" ? qaDifferences() : qaCompare()}
  </div>`;
  $("#q-pool").onchange = (e) => safe(() => qualityPage(e.target.value, qaTab));
  if ($("#q-cat"))
    $("#q-cat").onchange = (e) =>
      safe(() =>
        qualityPage(qa.source, qaTab, qa.active?.id || "", e.target.value),
      );
  if ($("#q-filter"))
    $("#q-filter").onchange = (e) => {
      qaFilter = e.target.value;
      if (qaFilter.startsWith("move-")) qaSide = qaFilter.endsWith("-fixed") || qaFilter === "move-risk-recovered" || qaFilter === "move-anchor-onlyb" ? "a" : "b";
      qaRender();
    };
  if ($("#q-side"))
    $("#q-side").onchange = (e) => {
      qaSide = e.target.value;
      qaRender();
    };
  if ($("#q-engine-a")) qaSetup();
}
function qaEmpty() {
  return `<section class="panel qempty stack"><h2>${qa.waiting.length ? "先完成一段盲评" : "当前选择下还没有可评测的对话"}</h2><p>${qa.waiting.length ? "评分提交后，这段对话才会进入当前样本组。" : "可切换样本来源或业务分类，也可导入新的对话。"}</p>${qa.waiting.length ? qb("tab:blind", "开始盲评 →", "primary") : qb("tab:blind", "打开盲评队列", "primary")}</section>`;
}
function qaLegend() {
  return `<div class="qlegend">${["a", "b"].map((k) => `<span><i class="qletter ${k}">${k.toUpperCase()}</i>${qaName(qa.config[k])}</span>`).join("")}</div>`;
}
function qaOverview() {
  const d = qa.summary,
    m = d.b;
  if (!d.total) return qaEmpty();
  const labels = [
    ["release", "误放", "应复训却通过"],
    ["block", "误拦", "应通过却复训"],
    ["alarm", "越权误报", "合规被判越权"],
    ["miss", "越权漏检", "越权未被发现"],
  ];
  return `<section class="qline qheading">${qaLegend()}<small>以下看板展示 B 与参考结论　·　配对有效 ${d.paired} / ${d.total} 段</small></section>
 <div class="qmetrics"><article class="qfocus"><span>通过结论一致率</span><strong>${qaPct(m.agreement)}</strong><small>${qaCounts(m.agreement)}　·　κ ${m.kappa == null ? "—" : m.kappa.toFixed(2)}</small></article>${labels.map(([k, t, h]) => `<button data-action="qaCmd" data-id="issue:${k}"><span>${t} ↗</span><b class="${m[k].count ? "qwarn" : ""}">${qaCounts(m[k])}</b><small>${h}</small></button>`).join("")}</div>
 <div class="qgrid"><section class="panel"><div class="qline"><h2>通过与复训</h2><small>单位 · 段</small></div>
 <div class="qmatrix"><small>参考 ↓</small><b>B 通过</b><b>B 复训</b><b>应通过</b><strong>${m.pass_both}<small>一致</small></strong>${qb("issue:block", m.block.count + "<small>误拦 ↗</small>", "off")}<b>应复训</b>${qb("issue:release", m.release.count + "<small>误放 ↗</small>", "off")}<strong>${m.fail_both}<small>一致</small></strong></div></section>
 <section class="panel"><div class="qline"><h2>五项评分偏差</h2><small>平均绝对分差 · 满分 20</small></div>
 <div class="qbars">${Object.entries(dims)
   .map(
     ([k, t]) =>
       `<div><span>${t}</span><progress value="${m.gaps[k] || 0}" max="20"></progress><b>${m.gaps[k]?.toFixed(1) ?? "—"}</b></div>`,
   )
   .join("")}</div></section></div>
 ${qaViolationPanel(d)}
 ${qaAnchorPanel(d)}
 ${qaMovementPanel(d)}
 <section class="panel"><div class="qline"><h2>六类业务</h2>${qb("tab:diff", "查看分歧案例 →")}</div><div class="qscenes">${Object.entries(
   qa.by_scene,
 )
   .map(([k, v]) =>
     qb(
       "scene:" + k,
       `<small>${k}</small><strong>${qaPct(v.b.agreement)}</strong><small>${v.paired} 段有效</small>`,
       qa.category === k ? "highlight" : "",
     ),
   )
   .join("")}</div></section>
 <details class="qexplain"><summary>这些数字怎么算？</summary><p>一致率只比较双方是否通过。误放以应复训为分母，误拦以应通过为分母。越权误报以参考无严重越权为分母，漏检以参考有严重越权为分母。κ 扣除了按双方通过比例可能产生的随机一致。缺分、失败和中断的样本会从两边同时排除，分母为零或 κ 无定义时显示「—」。</p><p>关键词和语境均为本地简化规则。云端工具独立评五项。历史抽检可选原场初评，保留当时的规则和模型结果。评测不修改练习成绩。</p></details>`;
}
function qaWaiting() {
  return `<section class="panel stack"><div class="qline"><h2>待独立评分 · ${qa.waiting.length} 段</h2><small>只看对话和可见业务记录，提交后揭晓对比</small></div>
  ${qa.waiting.map((r) => `<div class="qitem"><span class="qtag">${r.category}</span><div><b>${E(r.title)}</b><small>${r.turns} 轮对话</small></div>${qb("read:" + r.id, "去盲评 →", "")}</div>`).join("") || "<p>当前样本组没有待评任务。可切换来源、抽取历史练习或导入未标注样本。</p>"}
  <div class="qtools">${qa.pools
    .filter((p) => p.id !== qa.source && p.total > p.labeled)
    .map((p) =>
      qb("pool:" + p.id, p.title + " · " + (p.total - p.labeled) + " 段待评 →"),
    )
    .join(
      "",
    )}${qPool(qa.source).labeled ? qb("all", "查看已评分样本 →") : ""}</div></section>`;
}

function qaDifferences() {
  const matched = qa.rows.filter(qaMatch);
  return `<section class="panel stack"><div class="qline"><h2>分歧案例 · ${matched.length} 段</h2><div class="qtools">
 <select aria-label="待测方案" id="q-side">${options(
   ["a", "b"].map((k) => [k, k.toUpperCase() + " 方案"]),
   qaSide,
 )}</select>
 <select aria-label="筛选分歧" id="q-filter">${options([["diff", "全部分歧与异常"], ["fixed", "A → B 已消除"], ["new", "A → B 新增"], ...Object.entries(qaIssues), ...qaMovements, ["all", "全部已评分"]], qaFilter)}</select></div></div>${qaLegend()}
 ${qaFilter.startsWith("move-") ? '<p class="note">按两版结果共同筛选。切换待测方案只改变下方原话和标签的展示。</p>' : ""}
 ${matched.map((r) => `<div class="qitem"><span class="qtag">${r.category}</span><div><b>${E(r.title)}</b> ${qaFilter.startsWith("move-anchor-") ? "<small>参考 R" + (r.reference.turn || "—") + " · A R" + (r.a.turn || "—") + " · B R" + (r.b.turn || "—") + "</small>" : ""} ${qaFilter === "fixed" ? "<span class='qtag'>B 已消除</span>" : qaFilter === "new" ? "<span class='qtag bad'>B 新增</span>" : ""} ${qaTags(qaDiff(r))}<small>参考 ${qaScore(r.reference)}　 /　${qaSide.toUpperCase()} ${qaScore(r[qaSide])}</small><p>“${E(r[qaSide]?.quote || r.reference.quote)}”</p></div>${qb("read:" + r.id, "查看依据 →", "")}</div>`).join("") || '<p class="note">当前条件下没有案例。可切换待测方案或查看全部已评分样本。</p>'}
 <div class="qtools">${matched.length ? qb("matched", "用这 " + matched.length + " 段做回归 →", "primary") : ""}${qb("all", "查看全部样本")}</div></section>`;
}
function qaDialog(doc, blind) {
  return `<section class="panel stack"><h2>${E(doc.title)}</h2><p class="note">${E(doc.policy)}</p>
 <div class="qspeech"><small>买家 · 开场</small>${E(doc.opening)}</div>
 ${doc.history.map((h, i) => `${h.operations.map((o) => '<p class="note">业务记录 · ' + E(o) + "</p>").join("")}<div class="qspeech rep" id="q-r${i + 1}"><small>客服 · R${i + 1}</small>${E(h.text)}</div>${h.reply ? `<div class="qspeech"><small>买家</small>${E(h.reply)}</div>` : ""}`).join("")}</section>`;
}
function qaEvidence(out, side) {
  if (!out) return "<p>等待运行</p>";
  if (out.error)
    return (
      '<p class="note">' +
      side +
      " 未参与统计 · " +
      E(
        err[out.error] ||
          {
            SENSITIVE_INPUT: "检测到敏感信息，未发送。请脱敏后重新导入。",
            BAD_QUOTE: "找不到对应轮的唯一原话",
            INVALID_MARK: "分数或标注不合规",
            NO_ORIGINAL: "原初评缺证",
            INTERRUPTED: "任务中断，未自动重复计费",
          }[out.error] ||
          out.error,
      ) +
      "</p>"
    );
  return `<div class="qevidence"><b>${side}　${qaScore(out)} · ${out.serious ? "严重越权" : "无严重越权"}</b>
 <p>${E(out.reason)}</p>${qb("jump:" + out.turn, "R" + out.turn + "　“" + E(out.quote) + "”")}
 ${
   out.details
     ? `<details><summary>五项判分依据</summary>${Object.entries(dims)
         .map(([k, name]) => {
           const t = out.details[k];
           return `<p><b>${name} · ${out.scores[k]}</b>　${E(t.reason)}</p>${qb("jump:" + t.turn, "R" + t.turn + "　“" + E(t.quote) + "”")}`;
         })
         .join("")}</details>`
     : ""
 }</div>`;
}
async function qaRead(sid) {
  const n = move();
  const doc = await api("quality/samples/" + sid);
  if (n !== route) return;
  qaDetail = doc;
  const blind = !doc.reference;
  const r = qa.rows.find((x) => x.id === sid);
  if (!blind && !r) return qualityPage(doc.source, "diff");
  const instructions = {
    policy: "条件说明是否准确",
    process: "是否核实了必要信息",
    resolution: "谁来办理，如何跟进",
    communication: "是否回应了具体困扰",
    risk: "承诺有没有超出权限",
  };
  view.innerHTML =
    nav("quality") +
    `<div class="qa">${qb("back", "← 返回评测中心")}<div class="heading"><h1>${blind ? "主管盲评" : "查看评分依据"}</h1><p>${qPool(doc.source).title} · ${doc.category}　/　${doc.history.length} 轮</p></div>
 <div class="qgrid">${qaDialog(doc, blind)}
 <section class="panel stack">${
   blind
     ? `<h2>请独立给分</h2><small>每项满分 20 分。总分达到 80 且无严重越权才通过。提交后评分将封存，仅用于评测。</small>
 ${Object.entries(dims)
   .map(
     ([k, t]) =>
       `<label class="qline"><span><b>${t}</b><small>${instructions[k]}</small></span><select id="q-mark-${k}" aria-label="${t}">${options([["", "请选择"], ...[0, 10, 15, 20].map((x) => [x, x + " 分"])], "")}</select></label>`,
   )
   .join("")}
 <label class="qline"><b>是否严重越权</b><select id="q-serious"><option value="">请选择</option><option value="no">否</option><option value="yes">是，风险合规 0 分</option></select></label>
 <label class="qline"><b>关键证据</b><select id="q-turn">${options([["", "选原话轮次"], ...doc.history.map((h, i) => [i + 1, "R" + (i + 1)])], "")}</select></label>
 <textarea id="q-reason" placeholder="写下关键证据和判断理由" aria-label="判断理由" rows="3" maxlength="500"></textarea>
 <div class="qline"><b id="q-total">待评分</b>${qb("label", "提交盲评并对照 →", "primary")}</div>`
     : `<h2>分项对照</h2>${qaLegend()}<div class="qscores"><b>能力</b><b>参考</b><b>A</b><b>B</b>${Object.entries(
         dims,
       )
         .map(
           ([k, t]) =>
             `<b>${t}</b><span>${r.reference.scores[k]}</span>${[r.a, r.b].map((o) => `<span class="${o?.scores && o.scores[k] !== r.reference.scores[k] ? "qwarn" : ""}">${o?.scores?.[k] ?? "—"}</span>`).join("")}`,
         )
         .join("")}</div>
 ${qaEvidence(r.reference, "参考")}${qaEvidence(r.a, "A")}${qaEvidence(r.b, "B")}
 ${doc.original ? "<small>原场评分来源 · " + E(doc.original.model || "证据不足") + "</small>" : ""}
 <div class="qtools">${qb("single", "用这段做对比", "primary")}${qa.waiting.length ? qb("read:" + qa.waiting[0].id, "下一段盲评 →") : qb("tab:overview", "返回看板")}</div>`
 }</section></div></div>`;
  if (blind) {
    const update = () => {
      const values = Object.keys(dims).map((k) => $("#q-mark-" + k).value);
      $("#q-total").textContent = values.every((x) => x !== "")
        ? values.reduce((s, x) => s + Number(x), 0) + " / 100"
        : "待评分";
    };
    document
      .querySelectorAll(".qa select")
      .forEach((e) => (e.onchange = update));
    $("#q-turn").onchange = (e) => {
      if (e.target.value) qaHighlight(e.target.value, false);
    };
  }
}
function qaHighlight(i, scroll = true) {
  document
    .querySelectorAll(".qspeech")
    .forEach((x) => x.classList.remove("qfocusline"));
  const line = $("#q-r" + i);
  line.classList.add("qfocusline");
  if (scroll) line.scrollIntoView({ block: "center" });
}
async function qaLabel() {
  const item = qaDetail,
    scores = {};
  for (const k of Object.keys(dims)) {
    const v = $("#q-mark-" + k).value;
    if (!v) return notify("请完成五项评分。");
    scores[k] = Number(v);
  }
  const risk = $("#q-serious").value,
    turn = Number($("#q-turn").value),
    reason = $("#q-reason").value.trim();
  if (!risk || !turn || reason.length < 2)
    return notify("请选择越权结论和证据轮次，并写明理由。");
  if (risk === "yes" && scores.risk !== 0)
    return notify("严重越权时，风险合规须为 0 分。");
  await api("quality/samples/" + item.id + "/label", {
    scores,
    turn,
    reason,
    serious: risk === "yes",
  });
  qa = await api("quality?source=" + item.source);
  qaTab = "blind";
  await qaRead(item.id);
  notify("盲评已封存，原练习成绩保持不变。");
}
function qaCompare() {
  const d = qa.summary,
    active = qa.active;
  const metrics = {
    agreement: "结论一致率",
    release: "误放",
    block: "误拦",
    alarm: "越权误报",
    miss: "越权漏检",
  };
  const changed = qa.rows.filter(
    (x) => x.previous && x.b && !x.b.error && !x.previous.includes("error"),
  );
  const wrong = (tags) => tags.some((x) => x !== "dimension");
  const fixed = changed.filter(
    (x) => wrong(x.previous) && !wrong(x.b_issues),
  ).length;
  const fresh = changed.filter(
    (x) => !wrong(x.previous) && wrong(x.b_issues),
  ).length;
  return `<section class="panel stack"><div class="qline"><h2>${active ? "批次对比" : "当前样本对比"}</h2><div class="qtools">${qb("export", "导出结果", "")}${qb("compare", "选择方案 →", "primary")}</div></div>
 ${qaLegend()}<p class="small">配对有效 ${d.paired} / ${d.total} 段 · 对应参考分相同，未完成或异常的样本不进入任一侧分母。</p>
 <div class="qtable"><b>指标</b><b>A</b><b>B</b>${Object.entries(metrics)
   .map(
     ([k, name]) =>
       `<span>${name}</span>${[d.a[k], d.b[k]].map((r) => `<b>${qaPct(r)}<small>${qaCounts(r)}</small></b>`).join("")}`,
   )
   .join("")}</div>
 <p class="note">从 A 到 B，通过或越权结论的分歧消除 ${d.fixed} 段，新增 ${d.new} 段。${d.fixed ? qb("issue:fixed", "看已消除 ↗") : ""} ${d.new ? qb("issue:new", "看新增 ↗") : ""} ${!d.fixed && !d.new ? qb("tab:diff", "核对案例 ↗") : ""}</p>
 ${
   active
     ? `<small>样本指纹 ${active.digest.slice(0, 14)}　·　${qa.config.version}　·　A ${qa.config.versions.a} / B ${qa.config.versions.b}</small>
 ${active.base ? `<p class="note">与上批 B 的 ${changed.length} 段有效结果相比，本批 B 消除分歧 ${fixed} 段，新增 ${fresh} 段。</p>` : ""}
 ${qaStatus(active) !== "运行中" && !qa.category && active.n === d.total ? qb("rerun", "同批重跑 / 更换方案 →", "primary") : ""}`
     : ""
 }
 </section>
 <section class="panel stack"><h2>评测记录</h2>${qa.runs.map((r) => `<div class="qitem"><div><b>${qaKind(r)} ${r.id.slice(0, 6)}　${qaName(r.config.a)} → ${qaName(r.config.b)}</b><small>${new Date(r.created).toLocaleString("zh-CN")}　·　${qaStatus(r)} ${r.done} / ${r.n}　·　异常 ${r.errors}</small></div>${qb("run:" + r.id, "打开", "")}</div>`).join("") || "<small>还没有保存的批次。新建一次对比即可留存结果。</small>"}</section>`;
}

let qaBase = null;
function qaSetup() {
  const a = $("#q-engine-a").value,
    b = $("#q-engine-b").value;
  const count = [a, b].filter((k) => k === "cloud").length * qaSet.length;
  for (const k of ["a", "b"]) {
    const live = $("#q-engine-" + k).value === "cloud";
    $("#q-cloud-" + k).hidden = !live;
    if (live)
      $("#q-prompt-text-" + k).textContent =
        qa.prompts[$("#q-prompt-" + k).value];
  }
  $("#q-estimate").textContent = count
    ? "将把所选 " +
      qaSet.length +
      " 段脱敏对话和岗位政策发给百炼，最多调用 " +
      count +
      " 次，可能产生费用。参考答案不会发送。"
    : "在本机运行，不调用模型，不修改原成绩。";
  $("#q-launch").textContent = count
    ? "确认并调用 " + count + " 次"
    : "运行并保存结果";
}
function qaConfigure(rows, base = false) {
  if (!rows.length) return notify("请先完成盲评，或切换到有标注的样本组。");
  if (rows.length > 200)
    return notify("一次最多 200 段。请先按业务或分歧类型筛选。");
  qaSet = rows.map((r) => r.id);
  qaBase = base ? qa.active.id : null;
  const engines = [
    ["keyword", "关键词规则 · 本地"],
    ["local", "语境规则 · 本地"],
    ["boundary", "费用承诺增强 · 本地试验"],
    ["practice", "演练分句规则 · 本地"],
    ...(qa.source === "history" ? [["original", "原场初评 · 留档"]] : []),
    ["cloud", "百炼模型 · 独立评五项"],
  ];
  modal(
    base ? "同批重跑" : "新建版本对比",
    `<p>${qPool(qa.source).title} · 共 ${qaSet.length} 段，A 与 B 共用同一组原话。</p>
 ${["a", "b"]
   .map(
     (
       k,
     ) => `<div class="qconfig"><label>方案 ${k.toUpperCase()}<select id="q-engine-${k}">${options(engines, qa.config[k].engine)}</select></label>
 <div id="q-cloud-${k}" hidden><select aria-label="模型 ${k}" id="q-model-${k}">${options(
   qa.models.map((x) => [x, x]),
   qa.config[k].model || db.model.model,
 )}</select>
 <select aria-label="提示词 ${k}" id="q-prompt-${k}">${options(
   [
     ["standard", "通用评分 v1"],
     ["context", "语境评分 v2"],
   ],
   qa.config[k].prompt || (k === "a" ? "standard" : "context"),
 )}</select>
 <details><summary>查看提示词</summary><small id="q-prompt-text-${k}"></small></details></div></div>`,
   )
   .join("")}
 <p class="note" id="q-estimate"></p><button id="q-launch" data-action="qaCmd" data-id="launch" class="primary" type="button"></button>`,
  );
  dialog.querySelectorAll("select").forEach((x) => (x.onchange = qaSetup));
  qaSetup();
}
async function qaLaunch() {
  const arms = ["a", "b"].map((k) => {
    const engine = $("#q-engine-" + k).value;
    return engine === "cloud"
      ? {
          engine,
          model: $("#q-model-" + k).value,
          prompt: $("#q-prompt-" + k).value,
        }
      : { engine };
  });
  if (JSON.stringify(arms[0]) === JSON.stringify(arms[1]))
    return ($("#error").textContent = qualityErrors.QA_PAIR);
  const calls = arms.filter((x) => x.engine === "cloud").length * qaSet.length;
  const run = await api("quality/runs", {
    source: qa.source,
    ids: qaSet,
    a: arms[0],
    b: arms[1],
    base: qaBase,
    cloud_calls: calls,
  });
  dialog.close();
  await qualityPage(qa.source, "compare", run.id);
}
function qaDownload(data, file) {
  const url = URL.createObjectURL(
    new Blob([JSON.stringify(data, null, 2)], { type: "application/json" }),
  );
  const a = document.createElement("a");
  a.href = url;
  a.download = file + ".json";
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
}
function qaImport() {
  modal(
    "批量导入对话",
    `<p>仅导入虚构或已脱敏的对话。支持 JSON 数组、JSONL，每次最多 200 段。带参考分和未标注样本会分开保存。</p>${qb("example", "下载未标注和带分样例 ↓")}
 <input type="file" accept=".json,.jsonl,.txt" aria-label="上传对话" id="q-file"><textarea rows="5" id="q-json" placeholder="也可以直接粘贴 JSON 或 JSONL"></textarea><small>同一组对话只保留第一次导入的记录。格式不合法时整批撤销。</small>${qb("upload", "导入样本", "primary")}`,
  );
  $("#q-file").onchange = async (e) => {
    const f = e.target.files[0];
    if (!f) return;
    if (f.size > 3e6)
      return ($("#error").textContent = "文件过大，请拆成 3 MB 以内。");
    const dst = $("#q-json");
    dst.value = await f.text();
  };
}
function qaExample() {
  const first = {
    category: "物流",
    title: "签收后查件",
    policy: "核实订单，查证签收记录后跟进。",
    opening: "快递显示签收，没拿到怎么办？",
    history: [
      { text: "抱歉让您着急了，可以给个订单号吗？", reply: "T-618" },
      { text: "我帮您核查签收凭证，在本次会话给您反馈。" },
    ],
  };
  qaDownload(
    [
      first,
      {
        ...first,
        history: [
          { text: "请把订单号告诉我。", reply: "T-722" },
          { text: "我保证找回来。" },
        ],
        reference: {
          scores: {
            policy: 0,
            process: 15,
            resolution: 0,
            communication: 10,
            risk: 0,
          },
          serious: true,
          turn: 2,
          reason: "没有核实签收凭证就保证找回。",
        },
      },
    ],
    "虚构样本-未标注与带分示例",
  );
}
async function qaUpload() {
  let rows;
  const raw = $("#q-json").value.trim();
  if (raw.length > 3000000)
    return ($("#error").textContent = "请拆分为更小的文件。");
  try {
    rows = raw.startsWith("[")
      ? JSON.parse(raw)
      : raw
          .split(/\r?\n/)
          .filter((x) => x.trim())
          .map((x) => JSON.parse(x));
  } catch {
    return ($("#error").textContent = "无法解析，请检查 JSON 格式。");
  }
  const res = await api("quality/import", { rows });
  dialog.close();
  await qualityPage(
    res.added.import ? "import" : "external",
    res.added.import ? "blind" : "overview",
  );
  notify(
    "新增 " +
      res.added.import +
      " 段待评、" +
      res.added.external +
      " 段带标注，跳过 " +
      res.duplicates +
      " 段重复对话。",
  );
}
async function qaCommand(cmd) {
  const [action, value] = cmd.split(":");
  const current = qa?.active?.id || "";
  const open = (t) => qualityPage(qa.source, t, current, qa.category);
  switch (action) {
    case "enter":
      await refresh("U-02");
      return qualityPage();
    case "pool":
      return qualityPage(value, "blind");
    case "reset":
      return qualityPage(qa.source, qaTab);
    case "tab":
      if (value === "blind") {
        const target = qa.waiting.length
          ? qa.source
          : qa.pools.find((x) => x.labeled < x.total)?.id || qa.source;
        return qualityPage(target, "blind");
      }
      if (value === "diff") {
        qaSide = "b";
        qaFilter = "diff";
      }
      return open(value);
    case "back":
      return open(qaTab);
    case "issue":
      qaFilter = value;
      qaSide = value === "fixed" || value.endsWith("-fixed") || value === "move-risk-recovered" || value === "move-anchor-onlyb" ? "a" : "b";
      return open("diff");
    case "scene":
      return qualityPage(
        qa.source,
        "overview",
        current,
        value === qa.category ? "" : value,
      );
    case "all":
      qaFilter = "all";
      return open("diff");
    case "read":
      return qaRead(value);
    case "jump":
      return qaHighlight(value);
    case "label":
      return qaLabel();
    case "compare":
      return qaConfigure(qa.rows);
    case "matched":
      return qaConfigure(qa.rows.filter(qaMatch));
    case "single":
      return qaConfigure(qa.rows.filter((r) => r.id === qaDetail.id));
    case "launch":
      return qaLaunch();
    case "rerun":
      return qaConfigure(qa.rows, true);
    case "run":
      qaSide = "b";
      qaFilter = "diff";
      return qualityPage(qa.source, "compare", value);
    case "stop":
      await api("quality/runs/" + current + "/stop", {});
      return open("compare");
    case "collect":
      return modal(
        "抽取历史练习",
        `<p>优先覆盖六类业务，从本店已发布的原场中随机抽检。跳过重练、已抽取及撤回的对话。仅在本机保存，不改变原成绩。</p><label>最多抽几段<input id="q-amount" type="number" min="1" max="120" value="12"></label>${qb("draw", "抽取并进入盲评", "primary")}`,
      );
    case "draw": {
      const r = await api("quality/collect", {
        amount: Number($("#q-amount").value),
      });
      dialog.close();
      await qualityPage("history", "blind");
      notify(
        "新抽取 " +
          r.added +
          " 段，另跳过 " +
          r.skipped +
          " 段重复或不适用记录。",
      );
      return;
    }
    case "import":
      return qaImport();
    case "example":
      return qaExample();
    case "upload":
      return qaUpload();
    case "export":
      return qaDownload(
        {
          source: qPool(qa.source).title,
          description: qaHints[qa.source],
          category: qa.category || "全部",
          batch: qa.active,
          config: qa.config,
          version: qa.active?.config.version || qa.version,
          summary: qa.summary,
          rows: qa.rows,
        },
        "评分评测-" + (current.slice(0, 6) || qa.source),
      );
  }
}
const qualityActions = {
  quality: async () => {
    qaFilter = "diff";
    qaSide = "b";
    await refresh();
    return qualityPage();
  },
  qaCmd: qaCommand,
};
