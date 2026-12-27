// The server computes eligibility, scores and attempt history from published reports.
let currentPlan;
const classStates = () => ({
  ...status,
  READY: "可开考",
  LOCKED: "未解锁",
  APPEAL: "申诉中",
  PASSED: "已通过",
  REPEAT: "未通过",
});
function classCell(t, p) {
  const latest = t.history.at(-1),
    state = t.status;
  let label =
    t.score != null && ["PASSED", "REPEAT"].includes(state)
      ? t.score + " 分"
      : classStates()[state];
  const disabled = state === "HELD" || (!p.ready && t.exam);
  const action = ["READY", "REPEAT", "EXITED"].includes(state) && !disabled;
  const link = t.aid && state !== "HELD" && (!disabled || latest?.report_id);
  const extra = t.attempt > 1 ? `<small>第 ${t.attempt} 次</small>` : "";
  const go = action
    ? btn(
        "issueAttempt",
        state === "READY"
          ? coach()
            ? "派考"
            : "开考"
          : t.exam
            ? "补考"
            : "补练",
        "plain",
        p.id + ":" + t.pos,
      )
    : "";
  return `<div class="course"><small>${E(t.title)}</small><div>${link ? btn("open", label, "score " + state, t.aid) : `<span class="score ${state}">${label}</span>`}${extra}${go}</div></div>`;
}
function classRow(p) {
  const tone = { 需补练: "amber", 待复核: "blue", 毕业: "mint" }[p.phase] || "";
  return `<article class="classRow"><div class="person"><b>${E(p.name.slice(0, 1))}</b><div><strong>${E(p.name)}</strong><small>必修 ${p.done} / ${p.slots.length - 1}</small></div></div>
${p.slots.map((t) => classCell(t, p)).join("")}
<div class="classEnd"><span class="phase ${tone}">${p.phase}</span>${btn("classDetail", "详情 →", "plain", p.id)}</div></article>`;
}
function classSummary(g) {
  const stats = [
    ["必修通过", g.done + " / " + g.required],
    ["已毕业", g.graduated + " / " + g.learners.length],
    ["首考通过", g.first_count ? g.first_pass + " / " + g.first_count : "—"],
    ["考核均分", g.average ?? "—"],
  ];
  return `<section class="classBanner"><div><small>${db.showcase ? "离线体验　/　虚构学员 · 模拟签认" : "岗位培训　/　" + (coach() ? "主管视图" : "个人进度")}</small><h2>${E(g.name)}</h2><p>${g.slots.length - 1} 项必修　·　1 项独立考核　·　主管签认</p></div>
<div class="classMetrics">${stats.map(([k, n]) => `<div><small>${k}</small><strong>${n}</strong></div>`).join("")}</div></section>`;
}
function coachingRows(g) {
  return g.learners.flatMap((p) =>
    p.slots.filter((t) => t.coaching != null).map((t) => ({ p, t })),
  );
}
function classInsights(g) {
  const counted = coachingRows(g);
  const weak = Object.keys(dims)
    .map((key) => [key, counted.filter(({ t }) => t.coaching[key]).length])
    .filter(([, n]) => n)
    .sort((a, b) => b[1] - a[1]);
  const links = weak.map(([key, n]) =>
    btn("classSkill", dims[key] + " · " + n + " 份 →", "skillLink", key),
  ).join("");
  const urgent = g.learners.flatMap((p) =>
    p.slots
      .filter((t) => ["APPEAL", "REVIEW_PENDING"].includes(t.status))
      .map((t) => [p, t]),
  );
  const next = urgent[0];
  return `<div class="classInsights">
<section class="panel"><h3>${coach() ? "待处理" : "我的进度"}</h3><p>${coach() ? `${urgent.length} 份待复核，${g.learners.filter((p) => p.phase === "需补练").length} 人需补练或补考。` : "必修全部达标后解锁考核，考核可查店铺政策，不提供示范话术。"}${coach() && next ? btn("open", "复核" + E(next[0].name) + "的作答 →", "plain", next[1].aid) : ""}</p></section>
<section class="panel"><h3>优先辅导</h3>
<div class="skillList">${links || "暂未发现低于 15 分的维度。"}</div>
<small>共 ${counted.length} 份有效报告，按单项低于 15 分统计。每项只看最后一次作答，考核需必修仍达标。</small>
</section></div>`;
}
const cohortActions = {
  async cohorts(gid = "") {
    const n = move();
    await refresh(!db && location.hash === "#showcase" ? "U-02" : undefined);
    const groups = await api("cohorts");
    if (n !== route) return;
    const g = (currentPlan =
      groups.find((x) => x.id === (gid || currentPlan?.id)) || groups[0]);
    const select =
      groups.length > 1
        ? `<select aria-label="选择培训班" id="classPick">${options(
            groups.map((x) => [x.id, x.name]),
            g.id,
          )}</select>`
        : "";
    view.innerHTML =
      nav("cohorts") +
      `<div class="classes"><div class="heading split"><h1>${coach() ? "培训管理" : "我的培训"}</h1><div class="row wrap">${select}${g ? btn("cohorts", "刷新", "plain", g.id) : ""}${g && coach() ? btn("classExport", "导出成绩", "") : ""}${coach() ? btn("classNew", "＋ 新建培训班", "primary") : ""}</div></div>
 ${
   g
     ? classSummary(g) +
       `<section class="classSheet panel cols-${g.slots.length}"><div class="split"><h2>${coach() ? "学员进度" : "学习任务"}</h2><small>点击成绩查看原话与评分</small></div>
 <div class="classRow classHeader"><span>学员</span>${g.slots.map((t) => `<div><small>${t.exam ? "结训考核" : "必修 0" + t.pos}　/　${E(t.category)}</small>${E(t.title)}</div>`).join("")}<span>结训状态</span></div>
 ${g.learners.map(classRow).join("")}</section>` +
       classInsights(g) +
       `<details class="classHelp"><summary>这些数字怎么算？</summary><p>每个任务看最后一次作答。解决问题、总分至少 80 分、无严重越权且报告已确认才算达标。申诉中暂不计入。补考保留原成绩。</p><p>首考通过只看首次考核已有确认结果的人。均分取最近一次已确认的考核成绩，共 ${g.exam_count} 人。两项都要求当前必修达标。尚无数据时显示横线。</p></details>`
     : `<section class="panel stack"><h2>${coach() ? "创建第一期新人培训" : "暂时没有培训任务"}</h2><p>主管选择学员和必修场景，学员通过必修后独立参加考核。主管核对原话并确认成绩。</p><div>${coach() ? btn("classNew", "选择学员与题目", "primary") : btn("classCoach", "切到主管，创建培训班", "primary")}</div></section>`
 }</div>`;
    if ($("#classPick"))
      $("#classPick").onchange = (e) =>
        safe(() => cohortActions.cohorts(e.target.value));
  },
  async classCoach() {
    await refresh("U-02");
    await cohortActions.cohorts();
  },
  classNew() {
    const cards = db.cards.filter((t) => t.variants);
    const choices = (name, rows, selected) =>
      `<div class="classChoices">${rows.map(([key, label]) => `<label><input type="checkbox" name="${name}" value="${E(key)}" ${selected.includes(key) ? "checked" : ""}>${E(label)}</label>`).join("")}</div>`;
    const titles = cards.map((t) => [t.ref, t.category + " · " + t.title]);
    modal(
      "新建培训班",
      `<label>班级名称<input id="className" maxlength="48" placeholder="如 春季新人二班"></label>
 <div><h3>选择学员</h3>${choices(
   "trainee",
   db.learners.map((u) => [u.id, u.name]),
   [],
 )}</div>
 <label>新增虚构学员（可选）<input id="newNames" placeholder="用逗号分隔昵称，合计最多 30 人"></label>
 <div><h3>必修场景 · 选 1 至 6 项</h3>${choices("practice", titles, ["R-31@1", "C-41@1"])}</div>
 <label>结训考核 · 与必修不同<select id="finalCase">${options(titles, "P-11@1")}</select></label>
 ${btn("classCreate", "创建并批量派题", "primary")}`,
    );
    $("#className").focus();
  },
  async classCreate() {
    const checked = (name) =>
      Array.from(
        dialog.querySelectorAll(`[name="${name}"]:checked`),
        (e) => e.value,
      );
    const data = {
      name: $("#className").value.trim(),
      newcomers: $("#newNames")
        .value.split(/[,，、\n]/)
        .map((s) => s.trim())
        .filter(Boolean),
      learners: checked("trainee"),
      practice: checked("practice"),
      exam: $("#finalCase").value,
    };
    const fail = (message) => ($("#error").textContent = message);
    if (data.name.length < 2) return fail("请填写至少两个字的班名。");
    if (!data.learners.length && !data.newcomers.length)
      return fail("请至少选择或新增一名学员。");
    if (
      !data.practice.length ||
      data.practice.length > 6 ||
      data.practice.includes(data.exam)
    )
      return fail(err.INVALID_PLAN);
    const r = await api("cohorts", data);
    dialog.close();
    await cohortActions.cohorts(r.group_id);
    notify(
      "已为 " +
        r.learners.length +
        " 名学员派发 " +
        r.assigned +
        " 项必修任务。",
    );
  },
  async issueAttempt(value) {
    const [learner, slot] = value.split(":");
    const t = currentPlan.learners.find((p) => p.id === learner).slots[
      Number(slot) - 1
    ];
    const r = await api("cohorts/" + currentPlan.id + "/attempt", {
      learner,
      slot: Number(slot),
      previous: t.aid,
    });
    await cohortActions.cohorts(currentPlan.id);
    if (!coach()) await openTask(r.assignment_id);
    else notify("已派发新任务，历史记录保留。");
  },
  classSkill(key) {
    const rows = coachingRows(currentPlan)
      .filter(({ t }) => t.coaching[key])
      .sort((a, b) => a.t.coaching[key].score - b.t.coaching[key].score);
    const learners = new Set(rows.map(({ p }) => p.id));
    const cards = rows.map(({ p, t }) => {
      const { score, turn } = t.coaching[key];
      const source = turn ? "　·　第 " + turn + " 轮" : "";
      return `<article class="skillCase">
        <div><strong>${E(p.name)}</strong><b>${score} / 20</b></div>
        <p>${t.exam ? "考核" : "必修"} · ${E(t.title)}</p>
        <small>第 ${t.attempt} 次作答${source}</small>
        ${btn("skillReport", "定位评分依据 →", "plain", key + ":" + t.aid)}
      </article>`;
    });
    modal(
      dims[key],
      `<p>${learners.size} 人 · ${rows.length} 份报告，按单项得分从低到高排列。</p>${cards.join("")}`,
    );
  },
  async skillReport(value) {
    const [key, aid] = value.split(":");
    dialog.close();
    await openTask(aid);
    if ($("#grade-" + key)) actions.gradeAt(key);
  },
  classDetail(who) {
    const p = currentPlan.learners.find((p) => p.id === who);
    modal(
      E(p.name) + " · 作答记录",
      p.slots
        .map(
          (t) =>
            `<div class="stack"><h3>${t.exam ? "考核" : "必修"}　${E(t.title)}</h3>${t.history.map((r) => `<div class="split"><span>第 ${r.attempt} 次　${classStates()[r.status]}　${r.total == null ? "" : r.total + " 分"}</span>${r.status === "HELD" || !r.report_id ? "" : btn("classReport", "看报告", "plain", r.id)}</div>`).join("") || classStates()[t.status]}</div>`,
        )
        .join("") +
        (coach() ? btn("classSwitch", "以该学员身份查看", "primary", who) : ""),
    );
  },
  async classSwitch(who) {
    dialog.close();
    await refresh(who);
    await cohortActions.cohorts(currentPlan.id);
  },
  async classReport(aid) {
    dialog.close();
    await openTask(aid);
  },
  classExport() {
    const g = currentPlan;
    qaDownload(
      {
        className: g.name,
        simulated: db.showcase,
        exportedAt: new Date().toISOString(),
        results: g.learners.map((p) => ({
          name: p.name,
          phase: p.phase,
          attempts: p.slots.flatMap((t) =>
            t.history.map((r) => ({
              course: t.title,
              exam: t.exam,
              attempt: r.attempt,
              status: classStates()[r.status],
              score: r.total,
            })),
          ),
        })),
      },
      "班级成绩-" + g.name,
    );
  },
};
