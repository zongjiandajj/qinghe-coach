// Growth plans are computed by the server from the current learner's signed reports.
const stageNames = ["带教练习", "减少提示", "独立考核"];
const stageNotes = ["有思路和示范", "只给一句方向", "换题，可查政策，独立作答"];
const stageName = (n) => stageNames[n - 1];
const growthLabel = (r) =>
  r.growth_stage
    ? dims[r.skill] + " · " + stageName(r.growth_stage)
    : modeName(r.mode);
let growthData;
function growthHeader(s) {
  if (!s.growth) return "";
  const { skill, stage } = s.growth;
  return `<div class="growth-chip"><b>${dims[skill]}专项</b>第 ${stage} / 3 步　·　${stageName(stage)}　·　${stageNotes[stage - 1]}</div>`;
}
function resultNote(s, a, final, learner) {
  if (!s.growth) return "";
  const { skill, stage } = s.growth;
  const outcome = a.growth;
  if (!final)
    return (
      growthHeader(s) +
      `<small>本场重点核对${dims[skill]}。发布后按最终分数和已确认的反馈确定下一步。</small>`
    );
  if (!outcome) return "";
  const message = outcome.passed
    ? stage === 3
      ? "独立考核通过"
      : "本步达标"
    : stage === 3
      ? "独立考核未达标"
      : "本步需巩固";
  const next = outcome.next_stage;
  return `<section class="growth-receipt ${outcome.passed ? "" : "again"}"><small>${dims[skill]} · ${stageName(stage)} · 单项 ${a.items[skill].score} / 20</small>
    <h3>${message}</h3><p>${E(outcome.reasons.join("，"))}${outcome.reasons.length ? "。" : ""}${!next ? "本次换题考核已达标，去看看还有哪项值得练。" : a.serious ? "先回到风险合规带教练习。" : "下一步 · " + stageName(next) + "，换一道题再练。"}</p>
    ${btn(coach() ? "learnGrowth" : "growth", coach() ? "切回学员看成长路线 →" : "查看下一步 →", "plain", learner)}</section>`;
}
function routeArt(n) {
  return `<svg class="route-art" viewBox="0 0 204 114" aria-hidden="true" fill="none">
  <path d="M1 102 Q40 34 97 74 T204 39 V114 H1Z" fill="#1e6455"/>
  <path d="M4 114 Q69 94 113 62 T203 47 V114Z" fill="#34836a"/>
  <path d="M4 114 Q77 86 126 87 T204 58 V114Z" fill="#89b688"/>
  <path d="M32 106 Q113 105 98 87 T150 56" stroke="#e1f1ce" stroke-width="3.5" stroke-linecap="round" stroke-dasharray="3 7"/>
  <path d="M151 56V9" stroke="#fff7df" stroke-width="3.5" stroke-linecap="round"/>
  <path d="M153 9L191 19 153 31Z" fill="#ffc56a"/>
  <path d="M51 40l6-5 6 5 7-5M97 21l6-4 5 4 6-4" stroke="#a8dcc2" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/>
  <circle cx="${[32, 98, 150][n - 1]}" cy="${[106, 87, 56][n - 1]}" r="6" fill="#ffc56a" stroke="#fff7df" stroke-width="2.5"/>
  </svg>`;
}
function pathButton(plan) {
  if (plan.status === "NO_CARD")
    return "<p>这项能力暂时没有可用的内置题。可以先到题库自主练习。</p>";
  const names = coach()
    ? {
        READY: "安排本次训练",
        ASSIGNED: "切为学员开始",
        ACTIVE: "查看进行中的练习",
        SCORING: "查看评分进度",
        REVIEW_PENDING: "去复核",
      }
    : {
        READY: "开始专项练习",
        ASSIGNED: plan.stage === 3 ? "开始独立考核" : "开始本次训练",
        ACTIVE: "继续本场训练",
        SCORING: "查看评分进度",
        REVIEW_PENDING: "切换主管复核",
      };
  return btn("takeGrowth", names[plan.status] + "　→", "go-growth");
}
function routeCard(d) {
  const p = d.plan;
  return `<section class="route-card">
  ${routeArt(p.stage)}
  <div class="route-text"><small>${p.why === "first" ? "初次练习" : p.why === "steady" ? "巩固练习" : "本次专项"}　/　第 ${p.stage} 步，共 3 步</small>
  <h2>${dims[p.skill]}</h2><p>${E(p.goal)}</p></div>
  <ol class="steps-line">${stageNames.map((name, i) => `<li class="${i + 1 < p.stage ? "done" : i + 1 === p.stage ? "now" : ""}" ${i + 1 === p.stage ? 'aria-current="step"' : ""}><i>${i + 1 < p.stage ? "✓" : i + 1}</i><div><b>${name}</b><small>${stageNotes[i]}</small></div></li>`).join("")}</ol>
  <div class="route-start"><div>${p.title ? `<small>${E(p.category)}　·　${p.practical ? "业务实操" : "只练对话"}${p.stage === 3 ? "　·　加练追问" : ""}</small><h3>${E(p.title)}</h3>` : ""}</div>${pathButton(p)}</div></section>`;
}
function explainPlan(d) {
  const p = d.plan,
    k = p.skill,
    f = d.stats[k],
    e = p.evidence,
    latest = p.attempts[0];
  const hasExam = d.last?.stage === 3 && d.last.outcome.passed;
  let line = !d.count
    ? "还没有已发布的报告，先从回应买家顾虑开始。第一份报告会记录起点。"
    : f.hits
      ? `${d.count === 1 ? "首份报告显示，" + dims[k] + "还可以加强。先换题练一次。" : "最近 " + d.recent.length + " 场里，有 " + f.hits + " 场的" + dims[k] + "需要加强。"}`
      : `近期没有反复出现的扣分项，建议换个场景巩固${dims[k]}。`;
  if (e?.label === "严重越权")
    line = "主管确认过严重越权。先练习说明权限边界，再处理其他薄弱项。";
  if (latest)
    line = latest.outcome.passed
      ? `上一步已达标。${p.stage === 3 ? "这次换场景独立处理，交卷后再看反馈。" : "这次只给一句方向，试着自己组织回复。"}`
      : latest.outcome.reasons.join("，") + "。换一道题再试。";
  return `<section class="panel path-reason"><div class="split"><h2>${latest ? "上一步复盘" : "为什么练这项"}</h2>${latest ? btn("report", "上场报告 ↗", "plain", latest.report_id) : ""}</div>
  <p>${E(line)}</p>
  ${latest ? `<div class="growth-comparison"><span>${dims[k]}</span><b>${p.baseline == null ? "" : p.baseline + " → "}${latest.scores[k]} / 20</b><small>${p.baseline == null ? "上场单项分" : "起点 → 上场单项分"}</small></div>` : ""}
  ${
    e
      ? `<blockquote><div class="split"><small>${E(e.title)} · R${e.turn}</small><b>${e.score} / 20</b></div><p>“${E(e.quote)}”</p>${btn("growthQuote", "回看这句原话 ↗", "plain")}</blockquote>
    <div class="growth-tip"><b>${E(e.label)}</b><p>${E(e.tip)}</p></div>`
      : hasExam && !latest
        ? `<div class="growth-tip"><b>已通过 · ${dims[d.last.skill]}</b><p>换题独立考核得分 ${d.last.total} 分。</p>${btn("report", "看考核报告 →", "plain", d.last.report_id)}</div>`
        : !latest
          ? '<div class="growth-tip"><b>练完以后</b><p>常规云端练习可自动出报告，遇到风险或独立考核要由主管确认。发布后再来这里继续。</p></div>'
          : ""
  }
  </section>`;
}
function shortDate(v) {
  const t = new Date(v);
  return t.getMonth() + 1 + "/" + t.getDate();
}
function skillTable(d) {
  const list = [...d.recent].reverse();
  const top = `<div class="split"><h2>五项能力</h2><small>单项满分 20 分</small></div>`;
  if (!list.length)
    return `<section class="panel skill-sheet">${top}<div class="growth-zero">${Object.values(
      dims,
    )
      .map((k) => `<div><b>${k}</b><small>待评估</small></div>`)
      .join(
        "",
      )}</div><p class="small">首份报告发布后，这里会显示五项得分。</p></section>`;
  return `<section class="panel skill-sheet">${top}
 <p class="small">最近 ${list.length} 场，从左到右按发布时间排列。点分数看报告，橙色表示该场有低分或改进反馈。</p>
 <table class="score-grid"><thead><tr><th scope="col">能力</th><th class="mean">近期均分</th>${list.map((r, i) => `<th scope="col"><small>${i === list.length - 1 ? "最近" : "第" + (d.count - list.length + i + 1) + "场"}</small></th>`).join("")}<th scope="col">独立考核</th></tr></thead>
 <tbody>${Object.entries(dims)
   .map(([k, label]) => {
     const f = d.stats[k];
     return `<tr><th scope="row">${label}</th><td class="mean"><progress aria-label="${label}均分" max="20" value="${f.average}"></progress><b>${f.average}</b></td>
 ${list.map((r, i) => `<td><button data-action="report" data-id="${E(r.report_id)}" class="mark-cell ${r.flags[k] ? "low" : ""}" title="${E(r.title)} · ${label} ${r.scores[k]} 分${r.flags[k] ? " · " + E(r.flags[k]) : ""}" aria-label="第${d.count - list.length + i + 1}场 ${label} ${r.scores[k]} 分${r.flags[k] ? "，需加强" : ""}">${r.scores[k]}</button></td>`).join("")}
 <td>${f.last_exam ? btn("report", f.cleared ? "已通过 ↗" : "待巩固 ↗", "plain", f.last_exam) : "<small>未考核</small>"}</td></tr>`;
   })
   .join("")}</tbody></table>
 <details><summary>练哪项、怎么晋级？</summary>
 <p>只统计已发布且有效的报告，错题重练单独记录。最近 5 场里，单项低于 15 分、复核标记要改进或严重越权，都算一次提醒。同一项每场只记一次，已通过独立考核的旧问题不再用于排题。</p>
 <p>优先处理严重越权，其次看同一项出现问题的场数和均分。没有明显问题时安排巩固。同一专项会尽量换场景。流程核实和问题解决练业务实操，其他专项练对话。</p>
 <p>每步都要总分至少 80、无严重越权，专项至少 15 分且没有该项改进标签。第一、二步未达标就换题练同一步。独立考核还须完成整场处理，未达标就退回第二步。出现严重越权则重新练风险合规。看示范不扣分。考核通过只代表本次模拟表现。</p></details></section>`;
}
function growthLog(d) {
  if (!d.history.length) return "";
  return `<section class="panel growth-log"><div class="split"><h2>专项记录</h2><small>最近 ${d.history.length} 场</small></div>
 ${d.history
   .map(
     (
       h,
     ) => `<article><div><b>${dims[h.skill]} · ${stageName(h.stage)}</b><small>${shortDate(h.date)}　${E(h.title)}${h.examples ? "　看过示范" : ""}</small></div>
 <div><b>${h.scores[h.skill]} / 20</b><small>总分 ${h.total}</small></div><span class="tag ${h.outcome.passed ? "" : "warn"}">${h.outcome.passed ? (h.stage === 3 ? "考核通过" : "达标") : "需巩固"}</span>${btn("report", "看报告 →", "plain", h.report_id)}</article>`,
   )
   .join("")}</section>`;
}
async function growthPage(id) {
  const stamp = move();
  await refresh();
  if (route !== stamp) return;
  const who = coach() ? id || db.learners[0]?.id : db.user.id;
  if (!who) {
    view.innerHTML = nav("growth") + "<p>暂无可查看的学员。</p>";
    return;
  }
  const d = await api("growth?learner_id=" + encodeURIComponent(who));
  if (route !== stamp) return;
  growthData = d;
  view.innerHTML =
    nav("growth") +
    `<div class="growth-page">
 <div class="heading split"><div><h1>${coach() ? E(d.learner.name) + "的能力成长" : "能力成长"}</h1><p>${d.count} 份有效报告　·　${d.passed_exams} 次独立考核通过</p></div>${
   coach()
     ? `<select id="growth-person" aria-label="查看学员成长">${options(
         db.learners.map((x) => [x.id, x.name]),
         who,
       )}</select>`
     : btn("insights", "查看全部表现 →", "plain")
 }</div>
 ${d.pending_appeals.length ? `<section class="panel paused-reports">
   <h2>${d.pending_appeals.length} 份申诉待复核</h2>
   <p>以下原报告暂不计入能力均分、弱项和考核通过次数。复核完成后，按最终结果重新统计。</p>
   ${d.pending_appeals.map((id, i) => {
     const row = db.assignments.find(r => r.report_id === id);
     return btn("report", (row ? title(row) : "报告 " + (i + 1)) + " · 查看原报告 →", "plain", id);
   }).join("")}</section>` : ""}
 <div class="growth-lead">${routeCard(d)}${explainPlan(d)}</div>${skillTable(d)}${growthLog(d)}</div>`;
  compareGrowth(d);
  if ($("#growth-person"))
    $("#growth-person").onchange = (e) =>
      safe(() => growthPage(e.target.value));
  if (d.plan.status === "SCORING")
    timer = setTimeout(() => safe(() => growthPage(who)), 1800);
}
async function takeGrowth() {
  const d = growthData,
    p = d.plan;
  let aid = p.assignment_id;
  if (!aid) {
    try {
      const task = await api("growth/start", {
        learner_id: d.learner.id,
        version: p.version,
      });
      aid = task.assignment_id;
    } catch (e) {
      if (!["STALE_PLAN", "NO_GROWTH_CARD"].includes(e.code)) throw e;
      await growthPage(d.learner.id);
      return notify("练习安排已更新，请查看新题。");
    }
    if (coach()) {
      await growthPage(d.learner.id);
      return notify("训练已安排，学员可以从能力成长进入。");
    }
  }
  await refresh();
  const task = db.assignments.find((x) => x.id === aid);
  if (!task || task.status === "HELD") return growthPage(d.learner.id);
  if (task.status === "ASSIGNED" && coach()) return actions.asLearner(aid);
  if (task.status === "REVIEW_PENDING" && !coach())
    return actions.toReview(aid);
  return openTask(aid);
}
async function growthQuote() {
  const e = growthData.plan.evidence;
  await inspect(e.report_id, true);
  if (detail?.report_id === e.report_id && $("#r" + e.turn))
    actions.jump(e.turn);
}

// Compare two signed reports without changing the training recommendation.
function compareGrowth(d) {
  if (d.recent.length < 2) return;
  const rows = [...d.recent].reverse();
  const reports = rows.map((row, i) => [
    i,
    "第" + (d.count - rows.length + i + 1) + "场 · " + row.title,
  ]);
  const section = document.createElement("section");
  section.className = "panel growth-compare";
  section.innerHTML = `<div class="split"><h2>两场原话对照</h2>
    <select id="compare-skill" aria-label="对照能力">${options(
      Object.entries(dims), d.last?.skill || d.plan.skill,
    )}</select></div>
    <p class="small">从最近 ${rows.length} 份有效报告中选两场。题目、提示和难度可能不同，分差仅供复盘。</p>
    <div class="pair-options"><label>较早一场<select id="compare-first"></select></label>
    <label>较近一场<select id="compare-last"></select></label></div>
    <div id="pair-result" aria-live="polite"></div>`;
  $(".skill-sheet").after(section);
  const skill = $("#compare-skill");
  const first = $("#compare-first");
  const last = $("#compare-last");
  first.innerHTML = options(reports.slice(0, -1), rows.length - 2);
  function draw() {
    const key = skill.value;
    const earlier = rows[Number(first.value)];
    const later = rows[Number(last.value)];
    const delta = later.scores[key] - earlier.scores[key];
    const change = delta === 0 ? "两场同分" : (delta > 0 ? "高 " : "低 ") + Math.abs(delta) + " 分";
    function card(r) {
      const citation = r.evidence[key];
      const context = [shortDate(r.date), r.stage ? stageName(r.stage) : "常规任务"];
      if (r.examples) context.push("看过示范");
      return `<article>
        <div class="split"><small>${E(context.join(" · "))}</small><b>${r.scores[key]} / 20</b></div>
        <blockquote>“${E(citation.quote)}”</blockquote>
        ${r.flags[key] ? `<b class="pair-flag">${E(r.flags[key])}</b>` : ""}
        <p>${E(citation.reason)}</p>
        ${btn("growthCitation", "回看第 " + citation.turn + " 轮 ↗", "plain", r.report_id)}
      </article>`;
    }
    $("#pair-result").innerHTML = `<p class="pair-summary">${dims[key]}　${earlier.scores[key]} → ${later.scores[key]} 分　·　${change}</p>
      <div class="pair-cards">${card(earlier)}${card(later)}</div>`;
  }
  first.onchange = () => {
    const min = Number(first.value) + 1;
    last.innerHTML = options(reports.slice(min), Math.max(min, Number(last.value) || rows.length - 1));
    draw();
  };
  skill.onchange = last.onchange = draw;
  first.onchange();
}
async function growthCitation(id) {
  const entry = growthData.recent.find((r) => r.report_id === id);
  if (!entry) return;
  const turn = entry.evidence[$("#compare-skill").value].turn;
  await inspect(id, true);
  if (detail?.report_id === id && $("#r" + turn)) actions.jump(turn);
}
