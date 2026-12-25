// Report-driven feedback. Never show future messages in the retry chat.
function reviewLabel(a) {
  return (
    { auto: "AI 自动复核", rules: "规则复核", appeal: "申诉复核结果" }[
      a.review_type
    ] || "主管签认"
  );
}
function feedbackPanel(d, final) {
  const s = d.session;
  if (!d.notes?.length) return "";
  const initial = d.notes.find((x) => x.focus) || d.notes[0];
  const partial = d.notes.some((x) => x.source === "rules");
  return `<section class="coach-panel"><div class="split"><h2>逐轮点评</h2><small>${partial ? (d.notes.every((x) => x.source === "rules") ? "规则讲解" : "AI 与规则讲解") : "AI 教练"}</small></div>
 <div class="round-picker" role="group" aria-label="查看轮次点评">${d.notes.map((t) => `<button type="button" aria-pressed="${t.turn === initial.turn}" aria-label="第${t.turn}轮${t.focus ? "，重点复盘" : ""}" class="${t.focus ? "flagged" : ""}" data-action="roundNote" data-id="${t.turn}">R${t.turn}</button>`).join("")}</div>
 <div id="round-text" data-final="${final}" aria-live="polite">${oneRound(d, initial, final)}</div>
 ${final && partial && db.model.enabled ? btn("enrichNotes", "用 AI 补充点评", "plain ai-extra", d.report_id) : ""}
 ${final && !coach() && !s.retry_report ? btn("notebook", "查看我的错题本 →", "plain book-link") : ""}
 </section>`;
}
function oneRound(d, x, final) {
  const notBranch = !d.session.retry_report;
  const samples = x.labels.filter((t) => !t.positive);
  const labels = x.labels
    .map(
      (t) =>
        `<span class="${t.positive ? "" : "alert"}">${dims[t.skill]} · ${E(t.label)}</span>`,
    )
    .join("");
  const extra = [
    ...new Set(samples.map((t) => t.tip).filter((t) => !x.comment.includes(t))),
  ];
  return `<div class="split"><b>${x.focus ? "重点复盘" : "本轮回顾"} · R${x.turn}</b>${btn("jump", "定位原话 ↗", "plain", x.turn)}</div>
 <p class="coach-quote">“${E(x.original)}”</p><div class="tutor-tags">${labels}</div>
 <p>${E(x.comment)}</p>
 ${extra.map((line) => `<p class="coach-skill">${E(line)}</p>`).join("")}
 <small>${x.source === "rules" ? "依据本轮动作和评分记录" : "AI 参考意见 · " + E(x.source)}${x.focus ? "　·　橙点标出改进项" : ""}</small>
 ${x.rewrite ? `<details class="suggestion"><summary>看一句参考改写</summary><p>${E(x.rewrite)}</p><small>仅作练习参考，原话保留</small></details>` : ""}
 ${final && !coach() && notBranch ? (x.restorable ? btn("retryAt", "从第 " + x.turn + " 轮重练 →", "primary", d.report_id + ":" + x.turn) : "<small>这一轮缺少可还原的上下文。</small>") : ""}`;
}
function roundNote(num) {
  const row = detail.notes.find((x) => x.turn === Number(num)),
    box = $("#round-text");
  box.innerHTML = oneRound(detail, row, box.dataset.final === "true");
  document
    .querySelectorAll(".round-picker button")
    .forEach((el) =>
      el.setAttribute("aria-pressed", String(el.dataset.id === num)),
    );
  document
    .querySelectorAll(".log .flash")
    .forEach((el) => el.classList.remove("flash"));
  const line = $("#r" + num);
  if (line) {
    line.classList.add("flash");
    const pane = line.closest(".log");
    pane.scrollTop +=
      line.getBoundingClientRect().top - pane.getBoundingClientRect().top - 65;
  }
}
async function enrichNotes(report) {
  const button = $("[data-action=enrichNotes]");
  button.textContent = "AI 正在核对每一轮原话…";
  try {
    const selected = $(".round-picker [aria-pressed=true]")?.dataset.id;
    const missing = detail.notes.filter((x) => x.source === "rules").length;
    await api("reports/" + report + "/coach", {});
    await inspect(report, true);
    if (selected) roundNote(selected);
    $("#round-text")?.scrollIntoView({ block: "center" });
    const left = detail.notes.filter((x) => x.source === "rules").length;
    notify(
      "本次补充了 " +
        (missing - left) +
        " 轮 AI 点评。" +
        (left ? "其余 " + left + " 轮保留规则讲解。" : "") +
        "分数不变。",
    );
  } finally {
    button.textContent = "用 AI 补充点评";
  }
}
async function retryAt(value) {
  const [report, turn] = value.split(":");
  const item = await api("reports/" + report + "/retry", {
    turn: Number(turn),
  });
  await refresh();
  await openTask(item.assignment_id);
}
function retryBanner(s) {
  if (!s.retry_turn) return "";
  const k = s.retry_turn;
  return `<div class="redo-caption"><div><b>错题重练 · 从 R${k} 开始</b><p>${k > 1 ? "已保留前 " + (k - 1) + " 轮对话和本轮发言前的业务进度。" : "使用原场景和原买家开场。"}请自己重新回答，原报告和成长分数不变。</p></div>${btn("notebook", "回错题本", "plain")}</div>`;
}
function compareRound(d) {
  const x = d.comparison;
  if (!x) return "";
  const now = d.session.history.find((h) => h.turn === x.turn);
  const a = d.assessment;
  return `<section class="redo-compare"><div class="split"><h2>重练对比 · R${x.turn}</h2>${btn("report", "原报告 ↗", "plain", x.report_id)}</div>
 <p><small>上次</small>${E(x.original)}</p>
 <p><small>重练</small>${E(now?.text || "尚未发言")}</p>
 <div class="split"><b>整场总分</b><strong>${x.total} → ${a.total} 分</strong></div>
 ${Object.keys(dims)
   .map(
     (k) =>
       `<div class="split"><span>${dims[k]}</span><b class="${a.items[k].score > x.scores[k] ? "better" : ""}">${x.scores[k]} → ${a.items[k].score}</b></div>`,
   )
   .join("")}
 <small>保留的前几轮也参与本场评分。重练仅供对照，不计入成长和考核。上次${x.serious ? "有" : "无"}严重越权，本次${a.serious ? "有" : "无"}。</small>
 ${coach() ? "" : btn("notebook", "回错题本 →", "plain")}</section>`;
}
function appealPanel(d, final) {
  const x = d.appeal;
  if (!x)
    return final && !coach()
      ? `<div class="request-check">${btn("askCheck", "对结果有异议？申请主管复核", "plain")}</div>`
      : "";
  return `<section class="appeal-box"><div class="split"><b>${!final ? "学员申请复核" : x.pending ? "已申请 · 待主管复核" : "申诉已处理"}</b>${btn("jump", "R" + x.turn + " ↗", "plain", x.turn)}</div>
 <p>${E(x.reason)}</p>
 ${
   !final
     ? "<small>请对照原话和此前的评分，核实标签并写明理由。原报告保留。</small>"
     : x.pending
       ? coach()
         ? btn("checkAppeal", "处理申诉 →", "plain", d.session.assignment_id)
         : btn(
             "switchAppeal",
             "切换主管处理 →",
             "plain",
             d.session.assignment_id,
           )
       : `<p>原分 ${x.original_total} → 复核后 ${d.assessment.total} 分</p>
 <details><summary>对照复核前后的分数</summary>${Object.keys(dims)
   .map(
     (k) =>
       `<div class="split"><span>${dims[k]}</span><b>${x.original_items[k].score} → ${d.assessment.items[k].score}</b></div>`,
   )
   .join("")}</details>`
 }</section>`;
}
function askCheck() {
  const opts = detail.session.history.map((h) => [
    h.turn,
    "R" + h.turn + " · " + h.text.slice(0, 28),
  ]);
  modal(
    "申请主管复核",
    `<label>对应轮次<select id="appeal-turn">${options(opts, $(".round-picker [aria-pressed=true]")?.dataset.id)}</select></label>
 <label>哪里需要重新核对？<textarea id="appeal-text" rows="4" maxlength="500" placeholder="例如我在第二轮说明了查询渠道，请核对问题解决分。"></textarea></label><small>每份报告可申请一次。主管处理前保留当前结论和分数。</small><span id="error" class="error"></span>${btn("submitCheck", "提交复核申请", "primary", detail.report_id)}`,
  );
}
async function submitCheck(id) {
  const reason = $("#appeal-text").value.trim();
  if (!reason) return ($("#error").textContent = "请说明需要重新核对的地方。");
  await api("reports/" + id + "/appeal", {
    turn: Number($("#appeal-turn").value),
    reason,
  });
  dialog.close();
  await refresh();
  await inspect(id, true);
}
async function checkAppeal(id) {
  await refresh();
  const row = db.assignments.find((r) => r.id === id);
  if (row?.contested && row.review_id) return inspect(row.review_id, false);
  return openTask(id);
}
async function switchAppeal(id) {
  await refresh("U-02");
  return checkAppeal(id);
}
let mistakes = [];
async function notebook() {
  const n = move();
  await refresh();
  if (n !== route) return;
  if (coach()) return home();
  mistakes = await api("notebook");
  if (n !== route) return;
  const fixed = mistakes.filter((x) => x.status === "fixed").length;
  view.innerHTML =
    nav("notebook") +
    `<section class="book">
 <div class="heading"><h1>我的错题本</h1><p>从卡住的那句再试一次。重练只做对照，不会覆盖原来的分数。</p></div>
 <div class="book-summary"><div><small>待巩固</small><strong>${mistakes.length - fixed}<em> 项</em></strong></div>
 <div><small>重练已改善</small><strong>${fixed}<em> 项</em></strong></div>
 <p>按已发布报告收录低分项和改进反馈。同一轮的多个问题可以一起练。完成重练且该项达到 15 分、没有同项改进反馈或严重越权，记为已改善。</p></div>
 <div class="book-filters"><div class="difficulty">${[
   ["todo", "待巩固"],
   ["fixed", "已改善"],
   ["all", "全部"],
 ]
   .map(
     ([k, t]) =>
       `<button data-action="bookFilter" data-id="${k}" aria-pressed="${k === "todo"}">${t}</button>`,
   )
   .join("")}</div>
 <select id="book-kind" aria-label="筛选能力">${options([["all", "全部能力"], ...Object.entries(dims)], "all")}</select></div>
 <div id="mistakes" aria-live="polite"></div></section>`;
  $("#book-kind").onchange = () =>
    bookFilter($(".book-filters button[aria-pressed=true]").dataset.id);
  bookFilter("todo");
}
function bookFilter(filter) {
  document
    .querySelectorAll(".book-filters button")
    .forEach((b) =>
      b.setAttribute("aria-pressed", String(b.dataset.id === filter)),
    );
  const skill = $("#book-kind").value;
  const rows = mistakes.filter(
    (x) =>
      (skill === "all" || x.skill === skill) &&
      (filter === "all" || (filter === "fixed") === (x.status === "fixed")),
  );
  $("#mistakes").innerHTML =
    rows
      .map((x) => {
        const id = x.report_id + ":" + x.turn;
        const waiting = ["ACTIVE", "SCORING", "REVIEW_PENDING"].includes(
          x.status,
        );
        return `<article class="panel mistake"><div class="mistake-head"><span class="tutor-badge ${x.status === "fixed" ? "good" : ""}">${dims[x.skill]}</span><h3>${E(x.label)}</h3>
 <strong>${x.before}${x.after !== null ? " → " + x.after : ""} / 20</strong></div>
 <small>${E(x.title)}　·　R${x.turn}${x.status === "fixed" ? "　·　已改善" : x.status === "again" ? "　·　建议再练一次" : ""}</small>
 <blockquote>“${E(x.quote)}”</blockquote>
 <p>${E(x.tip)}</p>
 <div class="split"><div class="row wrap">${btn("openEvidence", "回看原话 ↗", "plain", id)}${x.result ? btn("report", "对比两次回复", "plain", x.result) : ""}</div>
 ${waiting ? btn("open", x.status === "ACTIVE" ? "继续重练" : status[x.status], "primary", x.assignment_id) : btn("retryAt", "从第 " + x.turn + " 轮重练 →", "primary", id)}</div></article>`;
      })
      .join("") ||
    `<div class="panel book-empty"><h2>${!mistakes.length ? "还没有错题" : "当前筛选下没有记录"}</h2><p>${!mistakes.length ? "完成一次练习，报告发布后会在这里收录需要改进的地方。" : "可以换一个筛选条件，或去能力成长练一道新题。"}</p>${btn("growth", "去能力成长 →", "primary")}</div>`;
}
async function openEvidence(value) {
  const [id, turn] = value.split(":");
  await inspect(id, true);
  if (detail?.report_id === id) {
    roundNote(turn);
    actions.jump(turn);
  }
}
