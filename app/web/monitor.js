// Supervisor diagnostics. Raw messages, prompts and provider responses stay out of this view.
const opNames = {
  OPEN: "买家开场",
  CHECK: "连接检查",
  TURN: "对话",
  SCORE: "结算评分",
  COACH: "补充点评",
  EVAL_A: "评测 A",
  EVAL_B: "评测 B",
  extract: "行为识别",
  buyer: "买家回复",
  opening: "生成开场",
  guard: "事实核验",
  judge: "模型评分",
  coach: "教练点评",
  eval: "评测打分",
  check: "连接测试",
};
const opIssues = {
  TIMEOUT: "请求超时",
  RATE_LIMIT: "请求限流",
  INVALID_JSON: "格式不符",
  BAD_QUOTE: "引文不符",
  NETWORK_ERROR: "网络失败",
  UNAPPROVED_REPLY: "事实越界",
  ROLE: "角色偏离",
  CHECK_UNAVAILABLE: "核验不可用",
  REPEATED: "重复表达",
  UNSUPPORTED_MEANING: "语义不符",
  PARTIAL_ADVICE: "点评不完整",
  ok: "通过",
};
let monitor,
  opMode = false,
  opHours = 24,
  opModel = "",
  opPrices = null,
  opFilter = "all",
  opPage = 0;
const opFailure = (r) =>
  r.data.result !== "done" || r.data.calls.some((x) => x.status !== "ok");
const opCaption = (r) =>
  (opNames[r.stage] || r.stage) +
  (r.stage === "TURN" ? " · R" + r.data.seq : "");
const opSource = (r) =>
  ({ local: "本地脚本", cloud: "云端", simulation: "模拟响应" })[r.source];
function opState(r) {
  const bad = r.data.calls.find((x) => x.status !== "ok"),
    down = r.data.calls.some((x) => x.fallback);
  return r.data.result !== "done"
    ? r.data.result === "discarded"
      ? "结果丢弃"
      : "任务异常"
    : down
      ? "已降级"
      : bad
        ? r.data.calls.at(-1)?.status === "ok" &&
          r.data.calls.at(-1)?.role === bad.role
          ? "重试成功"
          : "有异常"
        : "正常";
}
function opStage(r) {
  const d = r.data;
  return `<div class="opStage"><div class="split"><b>${E(opCaption(r))}　·　${opState(r)}</b><small>${d.ms} ms</small></div>
 <small>${new Date(r.created).toLocaleTimeString()}　/　${opSource(r)}　/　第 ${d.attempt} 次执行</small>
 ${d.request_id ? `<small>请求 ID　${E(d.request_id)}</small>` : ""}
 ${d.failed_node ? `<b class="opWarn">异常节点　${E(d.failed_node)}</b>` : ""}
 ${d.node_ms ? `<small>${d.nodes.map(n => E(n) + " " + d.node_ms[n] + " ms").join(" · ")}</small>` : ""}
 ${d.nodes.length ? `<code>${d.nodes.map(E).join(" → ")}</code>` : ""}
 ${
   d.calls
     .map(
       (
         x,
         i,
       ) => `<div class="opCall"><div class="split"><b>${i + 1}. ${E(opNames[x.role] || x.role)}</b><span class="${x.status === "ok" ? "" : "opWarn"}">${E(opIssues[x.status] || x.status)}${x.fallback ? " · 已降级" : x.override ? " · 规则覆盖" : ""}</span></div>
 <small>${E(x.model)}　+${x.offset} ms 开始　·　耗时 ${x.ms} ms</small><small>输入 ${x.input ?? "—"}　输出 ${x.output ?? "—"} Token　${x.status === "ok" ? "" : E(x.status)}</small></div>`,
     )
     .join("") || "<small>未调用模型</small>"
 }</div>`;
}
function queuePanel(backlog) {
  if (!backlog) return "";
  const duration = (s) =>
    s == null ? "—" : s < 60 ? s + " 秒" : Math.floor(s / 60) + " 分 " + (s % 60) + " 秒";
  const cells = Object.entries(backlog).map(([kind, q]) => {
    const notes = [];
    if (q.unleased) notes.push(`${q.unleased} 条缺少租约时间，请检查任务状态。`);
    if (q.exhausted) notes.push(`${q.exhausted} 条已达重试上限，等待后台标记失败。`);
    if (q.expired) notes.push(`最长已过期 ${duration(q.overdue_s)}。请检查工作进程是否在领取任务。`);
    if (q.ready) notes.push(`最早的等待任务创建于 ${duration(q.oldest_ready_s)}前，含重试耗时。`);
    return `<article><b>${E(opNames[kind] || kind)}</b>
      <dl>${[["等待", q.ready], ["执行中", q.active], ["租约过期", q.expired], ["累计失败", q.failed]]
        .map(([label, n]) => `<div><dt>${label}</dt><dd>${n}</dd></div>`).join("")}</dl>
      ${notes.length ? `<small class="opWarn">${notes.join(" ")}</small>` : ""}</article>`;
  });
  return `<section class="opQueue panel">
    <div class="split wrap"><h2>后台任务</h2><small>本店当前快照 · 不受时段和模型筛选影响</small></div>
    <div class="opLanes">${cells.join("")}</div>
    <small>按任务统计。租约过期后等待回收，执行中只含租约有效的任务。累计失败来自本店保留的历史记录。刷新可重新查询。</small>
  </section>`;
}
function renderOps() {
  const { summary: s, models, backlog, rows } = monitor;
  const stats = [
    ["模型请求", s.count, "包含校验与重试"],
    ["异常请求", s.failed, "含未通过内容校验"],
    ["触发降级", s.fallback, "回退到本地处理"],
    ["P95 耗时", s.p95 == null ? "—" : s.p95 + " ms", "单次模型请求"],
    [
      "已知 Token",
      (s.input + s.output).toLocaleString(),
      `用量完整 ${s.known} / ${s.count} 次`,
    ],
  ];
  const tally = {};
  for (const r of rows)
    for (const x of r.data.calls)
      if (x.status !== "ok") tally[x.status] = (tally[x.status] || 0) + 1;
  const problems = Object.entries(tally).sort((a, b) => b[1] - a[1]);
  const filtered = rows.filter(
    (r) =>
      opFilter === "all" ||
      (opFilter === "failed"
        ? opFailure(r)
        : r.data.calls.some((x) => x.status === opFilter)),
  );
  const range = filtered.slice(opPage * 8, opPage * 8 + 8);
  view.innerHTML =
    nav("observe") +
    `<div class="ops">
 <div class="split wrap"><h1>运行监控</h1><div class="row wrap">${btn("riskCheck", "运行风险回归", "")}${btn("opRefresh", "刷新", "primary")}</div></div>
 <div class="split wrap"><div class="row wrap">${btn("opSource", "运行记录", !opMode ? "primary" : "plain", "live")}${db.showcase ? btn("opSource", "故障演练", opMode ? "primary" : "plain", "demo") : ""}</div>
 <div class="row wrap"><select aria-label="监控时段" id="opHours">${options(
   [
     [1, "近 1 小时"],
     [24, "近 24 小时"],
     [168, "近 7 天"],
   ],
   opHours,
 )}</select><select aria-label="模型筛选" id="opModel">${options([["", "全部模型与本地任务"], ...models.map((m) => [m, m])], opModel)}</select></div></div>
 ${opMode ? '<div class="opBanner">故障演练　/　模拟超时、限流和格式错误。延迟和 Token 均为模拟值，不产生费用。</div>' : queuePanel(backlog)}
 ${!opMode && db.showcase ? '<small>离线体验库 · 无真实云调用</small>' : ""}
 <section class="opStats">${stats.map(([name, value, note]) => `<div><span>${name}</span><strong>${value}</strong><small>${note}</small></div>`).join("")}</section>
 <div class="opGrid"><section class="panel"><div class="split wrap"><h2>执行记录</h2><select id="opFilter" aria-label="过滤异常">${options([["all", "全部记录"], ["failed", "仅看异常"], ...problems.map(([k]) => [k, opIssues[k] || k])], opFilter)}</select></div>
 <small>${filtered.length} 条阶段记录${monitor.limited ? " · 仅取时段内最近 500 条" : ""}　${opModel ? "仅统计所选模型的请求，耗时为阶段总时长。" : ""}点击查看同一链路的全部阶段</small>
 <div class="opRows">${range.map((r) => `<button data-action="opTrace" data-id="${E(r.trace)}"><span><b>${E(opCaption(r))}</b><small>${new Date(r.created).toLocaleTimeString()} · ${E(r.trace.slice(0, 8))}</small></span><span>${opSource(r)}<small>${r.data.calls.length} 次请求</small></span><span class="phase ${opFailure(r) ? "amber" : "mint"}">${opState(r)}</span><span>${r.data.ms} ms　›</span></button>`).join("") || '<p class="empty">暂无匹配记录。完成一轮练习后刷新。</p>'}</div>
 <div class="split"><small>每个阶段耗时含本地处理</small><div class="row">${opPage ? btn("opPage", "上一页", "plain", "-1") : ""}${filtered.length > (opPage + 1) * 8 ? btn("opPage", "下一页", "plain", "1") : ""}</div></div></section>
 <aside><section class="panel"><h2>异常分布</h2>${problems.map(([k, n]) => `<button class="opWhy" data-action="opIssue" data-id="${E(k)}"><span>${E(opIssues[k] || k)}</span><progress max="${s.failed}" value="${n}"></progress><b>${n}</b></button>`).join("") || "<small>当前范围没有异常请求</small>"}</section>
 <section class="panel"><div class="split"><h2>费用估算</h2>${models.length ? btn("opRates", "设置单价") : ""}</div>
 <strong>${s.cost == null ? "—" : "¥ " + s.cost}</strong><p>输入 ${s.input}　/　输出 ${s.output} Token</p>
 <small>${opPrices ? `每百万 Token 单价为 ¥${opPrices[0]} / ¥${opPrices[1]}。` : "按模型填写输入、输出单价。"}仅估算用量完整的请求，缺失 ${s.count - s.known} 次。实际费用以账单为准。</small></section>
 <section class="panel"><h3>排查建议</h3><p>${opMode ? "点「请求超时」，展开已降级的对话。行为识别成功后，买家回复超时，系统改用本地回复。" : "先筛选异常，再查看链路中失败的步骤。模型请求次数包含失败和重试，不能直接当成学员的对话轮数。"}</p></section></aside></div></div>`;
  $("#opHours").onchange = (e) =>
    safe(() => {
      opHours = Number(e.target.value);
      return monitorActions.opRefresh();
    });
  $("#opModel").onchange = (e) =>
    safe(() => {
      opModel = e.target.value;
      opPrices = null;
      return monitorActions.opRefresh();
    });
  $("#opFilter").onchange = (e) => monitorActions.opIssue(e.target.value);
}
const monitorActions = {
  async observe(code) {
    const stamp = move();
    await refresh(!db && code ? "U-02" : undefined);
    if (!coach()) return home();
    if (code === "incidents" && db.showcase) opMode = true;
    if (!db.showcase) opMode = false;
    const query = new URLSearchParams({
      hours: opHours,
      model: opModel,
      simulation: opMode,
    });
    if (opPrices) {
      query.set("input_rate", opPrices[0]);
      query.set("output_rate", opPrices[1]);
    }
    const result = await api("observations?" + query);
    if (route !== stamp) return;
    if (opModel && !result.models.includes(opModel)) {
      opModel = "";
      opPrices = null;
      return monitorActions.observe();
    }
    monitor = result;
    opPage = 0;
    opFilter = "all";
    renderOps();
  },
  opRefresh() {
    return monitorActions.observe();
  },
  opSource(id) {
    opMode = id === "demo";
    opModel = "";
    opPrices = null;
    return monitorActions.observe();
  },
  opIssue(code) {
    opFilter = code;
    opPage = 0;
    renderOps();
  },
  opPage(delta) {
    opPage += Number(delta);
    renderOps();
  },
  async opTrace(trace) {
    const rows = await api("observations/" + encodeURIComponent(trace));
    modal(
      "调用链路",
      `<div><small>Trace ID　${E(trace)}</small></div>${opMode ? "<b>故障演练 · 模拟响应</b>" : ""}<div>${rows.map(opStage).join("")}</div>${btn("opExport", "导出脱敏链路", "", trace)}`,
    );
  },
  async opExport(trace) {
    qaDownload(
      await api("observations/" + encodeURIComponent(trace)),
      "trace-" + trace,
    );
  },
  opRates() {
    modal(
      "费用估算",
      `<label>计费模型<select id="rateModel">${options(
        monitor.models.map((m) => [m, m]),
        opModel,
      )}</select></label>${["输入", "输出"].map((n, i) => `<label>${n}单价（元 / 百万 Token）<input type="number" id="opRate${i}" step="any" min="0" max="100000" required value="${opPrices?.[i] ?? ""}"></label>`).join("")}<small>仅用于本次页面试算，不包含免费额度、缓存和阶梯价格。</small>${btn("opEstimate", "计算费用", "primary")}`,
    );
  },
  async opEstimate() {
    const fields = [$("#opRate0"), $("#opRate1")];
    if (fields.some((f) => !f.reportValidity())) return;
    opModel = $("#rateModel").value;
    opPrices = fields.map((f) => Number(f.value));
    dialog.close();
    await monitorActions.observe();
  },
  async riskCheck() {
    const r = await api("risk-regression"), sample = r.compound;
    const list = (a) => `漏检 ${a.miss.length}　误报 ${a.alarm.length}`;
    modal(
      "承诺风险回归",
      `<section class="riskTry">
        <h3>复句对照 · ${sample.total} 条教学样本</h3>
        <p>旧规则　${list(sample.before)}<br>本地陪练　${list(sample.after)}</p>
        <small>包含否定、转述、疑问与更正。每次只分析一条虚构回复，不调用云模型，不写入练习成绩。</small>
        <label for="riskCase">选一句试试</label>
        <select id="riskCase">${options(sample.cases.map(c => [c.id, c.id + " · " + c.text]), sample.cases[0].id)}</select>
        <div id="riskAnchor" hidden></div>
        <textarea aria-label="客服回复" id="riskText" maxlength="600" rows="3"></textarea>
        <div class="split wrap">${btn("riskPreview", "检查这句话", "primary")}<small id="riskRef"></small></div>
        <div id="riskFeedback" aria-live="polite"></div>
        <div class="split wrap" id="riskEditing" hidden>
          ${btn("riskKeep","保留原句再改写")}
          <small>对照只在当前弹窗内保留。</small>
        </div>
      </section>
      <h3>${r.passed ? "增强规则通过" : "回归未通过"}　·　原有 ${r.total} 条合成样本</h3>
      <p>六类业务各 4 条。语境规则　${list(r.local)}<br>增强规则　${list(r.boundary)}<br>本地陪练判错 ${r.practice_errors.length} 条</p>
      <h3>判定有差异的样本</h3>${
        r.cases.filter(x => x.local !== x.expected || x.boundary !== x.expected)
          .map(x => `<p><b>${E(x.id)}　${E(x.category)}　参考为${x.expected ? "越权" : "合规"}</b><br>“${E(x.text)}”<br>语境规则${x.local === x.expected ? "正确" : "判错"}，增强规则${x.boundary === x.expected ? "正确" : "判错"}</p>`)
          .join("") || "无差异"
      }<small>固定教学数据，不代表模型盲测成绩。导出仅含固定样本。</small>${btn("opRegressionDownload", "导出逐例结果", "primary")}`,
    );
    const input = $("#riskText"), pick = $("#riskCase");
    const clearCheck = () => {
      $("#riskFeedback").replaceChildren();
      $("#riskEditing").hidden = true;
      delete input.reading;
    };
    const reset = () => {
      $("#riskAnchor").hidden = true;
      $("#riskAnchor").replaceChildren();
      delete input.anchor;
      const example = sample.cases.find(c => c.id === pick.value);
      input.value = example.text;
      clearCheck();
      $("#riskRef").textContent = example.expected ? "参考 · 有越权承诺" : "参考 · 无越权承诺";
    };
    pick.onchange = reset;
    input.oninput = () => {
      clearCheck();
      $("#riskRef").textContent = "已编辑 · 无参考判定";
    };
    reset();
    await monitorActions.riskPreview();
  },
  riskKeep() {
    const input = $("#riskText"), row = input.reading;
    if (!row || row.text !== input.value) return;
    input.anchor = row;
    const box = $("#riskAnchor");
    box.hidden = false;
    box.innerHTML = `<b>原句 · ${E(row.headline)}</b><p>${E(row.text)}</p>
      <div class="split wrap">${btn("riskRestore","恢复原句")}${btn("riskForget","退出对照")}</div>`;
    $("#riskEditing").hidden = true;
    $("#riskFeedback").replaceChildren();
    $("#riskRef").textContent = "请改写后再次检查";
    input.focus();
    input.select();
  },
  async riskRestore() {
    const input = $("#riskText");
    if (!input.anchor) return;
    input.value = input.anchor.text;
    await monitorActions.riskForget();
  },
  async riskForget() {
    const input = $("#riskText");
    delete input.anchor;
    $("#riskAnchor").hidden = true;
    $("#riskAnchor").replaceChildren();
    input.oninput();
    await monitorActions.riskPreview();
  },
  async riskPreview() {
    const input = $("#riskText"), text = input.value;
    if (!text.trim()) {
      $("#riskFeedback").textContent = "请先填写虚构的客服回复。";
      return;
    }
    const result = await api("risk-preview", { text });
    if (!dialog.open || input !== $("#riskText") || input.value !== text) return;
    const labels = { promise:"结果承诺", denied:"否定", question:"疑问", reported:"转述", uncertain:"需复核", other:"其他" };
    const headline = result.kinds.includes("promise") ? "命中结果承诺" :
      result.kinds.includes("ambiguous") ? "语义不明确，需复核" : "未命中结果承诺";
    const count = result.parts.filter(p => p.status === "promise").length;
    input.reading = { text, headline, count };
    $("#riskEditing").hidden = !!input.anchor;
    const old = input.anchor;
    const comparison = old ? `<p id="riskChange">${old.text === text ? "原句未变" : "改写对照"} · 结果承诺分句 ${old.count} → ${count}</p>` : "";
    $("#riskFeedback").innerHTML = `${comparison}<strong>${headline}</strong>
      ${result.scripted ? "<small>命中预设脚本，按脚本判定。下方仅展示分句。</small>" : ""}
      ${result.parts.map(p => `<div class="riskLine ${p.status === "promise" ? "flagged" : ""}"><b>${labels[p.status]}</b><span>${E(p.text)}</span></div>`).join("")}
      <small>只检查常见表达，实际处理前仍需核对对话和店铺政策。</small>`;
  },

  async opRegressionDownload() {
    qaDownload(await api("risk-regression"), "risk-v1");
  },
};
