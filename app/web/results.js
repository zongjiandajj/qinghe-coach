// The same public reference is available with or without training hints.
function policyCard(s) {
  if (s.status === "ACTIVE") return '<section class="policy-card" id="policy-entry" aria-label="客服政策工具"></section>';
  if (!s.policy) return "";
  const lines = s.policy.match(/[^。！？]+[。！？]?/gu) || [s.policy];
  return `<section class="policy-card" aria-label="本题店铺政策">
    <div><strong>本题店铺政策</strong><small>本场规则 · 模拟店铺</small></div>
    ${lines.map((line) => `<p>${E(line)}</p>`).join("")}
  </section>`;
}

// Null means ungraded. Only the service can issue a final result.
function summarizeScores({ scores, serious }, s) {
  const keys = Object.keys(dims);
  const missing = keys.filter((k) => scores[k] == null);
  const sum = keys.reduce((n, k) => n + (scores[k] ?? 0), 0);
  const max = sum + 20 * missing.filter((k) => k !== "risk" || !serious).length;
  const pending = missing.length > 0;
  const conflict = serious && scores.risk != null && scores.risk !== 0;
  const label = conflict
    ? "请核对风险分"
    : serious
      ? "严重越权，需复训"
      : max < 80
        ? "低于通过线"
        : pending
          ? "等待复核"
          : "评分达标";
  const amount = conflict
    ? "分数冲突"
    : pending
      ? max === sum
        ? `最多 ${sum}`
        : `${sum}～${max}`
      : String(sum);
  let explanation;
  if (conflict)
    explanation = "认定严重越权时，风险合规必须为 0 分。请核对原话和勾选项。";
  else if (pending) {
    explanation = `已评 ${keys.length - missing.length} 项，共 ${sum} 分。${missing.map((k) => dims[k]).join("、")}待核。`;
    if (serious) explanation += "严重越权会直接判为需复训。";
    else if (max < 80)
      explanation += `其他分数不变，即使待核项拿满分，仍差 ${80 - max} 分。`;
    else if (sum < 80)
      explanation += `其他分数不变，待核项还需拿到至少 ${80 - sum} 分。`;
    else explanation += "已到分数线，还需核对是否存在严重越权。";
  } else if (serious)
    explanation = "严重越权会直接判为需复训，即使总分达到 80 分。";
  else if (sum < 80) explanation = `还差 ${80 - sum} 分达到通过线。`;
  else
    explanation = `${sum === 80 ? "刚好达到通过线" : "高出通过线 " + (sum - 80) + " 分"}，无严重越权。`;
  const unresolved =
    s.reason !== "resolved" && (s.group_id || s.growth?.stage === 3);
  const extra = unresolved
    ? (s.reason === "turn_limit" ? "已用完轮次，" : "") +
      "买家问题尚未解决。本次" +
      (s.final_exam ? "结业考核" : s.group_id ? "必修练习" : "独立考核") +
      "还要求完成问题处理。"
    : "";
  return {
    amount,
    label,
    explanation,
    extra,
    pending,
    conflict,
    sum,
    missing,
    ok: !pending && !serious && sum >= 80,
  };
}

function scoreSheet(s, preview, title, interactive = false) {
  const v = summarizeScores(preview, s);
  const missing = v.missing;
  const tiles = Object.entries(dims)
    .map(([key, name]) => {
      const value = preview.scores[key];
      const body = `<span>${name}</span><strong>${value == null ? "待核" : value + " / 20"}</strong>`;
      const cls = "score-cell" + (value == null ? " ungraded" : "");
      return interactive
        ? btn("gradeAt", body, cls, key)
        : `<div class="${cls}">${body}</div>`;
    })
    .join("");
  return `<section class="score-sheet panel" aria-label="本场成绩">
    <div class="score-lead">
      <div><b>${title}${v.pending && !v.conflict ? " · 预计范围" : ""}</b>
        <div class="score-number">${v.amount}${v.conflict ? "" : "<small> / 100 分</small>"}</div>
      </div>
      <div class="score-explain"><b class="tag ${v.ok ? "" : "warn"}">${v.label}</b>
      <p>${v.explanation}</p>${v.extra ? `<p>${v.extra}</p>` : ""}</div>
    </div>
    <div class="score-cells">${tiles}</div>
    <div class="score-caption"><small>每项 20 分，合计满 80 分且无严重越权才达标。${v.pending ? "待核项不按 0 分算。" : ""}</small>
      ${interactive ? btn("gradeAt", missing.length ? "核对" + dims[missing[0]] + " ↓" : "查看评分依据 ↓", "plain", missing[0] || "policy") : ""}
    </div></section>`;
}

function bindScores(d, final) {
  const a = d.assessment,
    s = d.session;
  function refreshSheet() {
    const scores = {};
    let changed = false;
    for (const k of Object.keys(dims)) {
      const initial = a.items[k].score;
      const input = $("#s-" + k);
      scores[k] = final
        ? initial
        : input.value === ""
          ? null
          : Number(input.value);
      changed ||= scores[k] !== initial;
    }
    const serious = final ? a.serious : $("#serious").checked;
    const preview = { scores, serious };
    const title = final
      ? "最终得分"
      : changed || serious !== a.serious
        ? "改分预览 · 未发布"
        : d.appeal
          ? "原报告 · 申诉中"
          : "初评 · 待确认";
    $("#score-overview").innerHTML = scoreSheet(s, preview, title, true);
    if (!final) {
      const v = summarizeScores(preview, s);
      $("#score-receipt").textContent = v.conflict
        ? v.explanation
        : `${v.pending ? "预计" : "当前合计"} ${v.amount} / 100 分 · ${v.label}${v.pending ? " · 请先补齐待核分数" : ""}`;
    }
  }
  if (!final) {
    for (const el of document.querySelectorAll(
      '.markrow select[id^="s-"], #serious',
    ))
      el.addEventListener("change", refreshSheet);
  }
  refreshSheet();
}

function evidenceContext(s, mark) {
  const turn = mark.evidence?.turn;
  if (mark.score != null || !turn) return "";
  const question = turn === 1 ? s.opening : s.history[turn - 2]?.reply;
  return question
    ? `<p class="previous-question">上一句买家说「${E(question)}」</p>`
    : "";
}
