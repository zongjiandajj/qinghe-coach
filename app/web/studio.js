// Supervisor authoring screens. Draft content is fetched only for the selected card.
let bank,
  draft,
  changed = false;
const endings = {
  boundary: "说明适用条件或权限",
  solution: "说明权限，并给出办理方式",
  followup: "说明权限、办理方式和进度查询",
};
Object.assign(err, {
  BAD_FIELDS: "请至少保留一项与场景相关的核实条件。",
  BAD_FACT: "隐藏回复需要 2 至 120 个有效字符。",
  BAD_ORDER: "订单编号只填 3 至 30 位字母、数字或短横线。",
  EARLY_DISCLOSURE: "标题、开场、岗位规则或追问里有隐藏答案，请先移除。",
  CROSS_DISCLOSURE: "一条回复包含其他核实项的答案，请拆开填写。",
  PRIVATE_INPUT: "请使用虚构内容，去掉密钥或花括号。",
  STALE_DRAFT: "另一个页面更新了这道题，请返回题库重新打开。",
  TRIAL_REQUIRED: "先用当前版本通过试答。",
  EDIT_FIRST: "先改动题目并保存，再试答新版本。",
  WITHDRAWN: "该版本已撤回，请修改后重新试答。",
});
const phaseLabel = {
  published: "已发布",
  retired: "已换版",
  withdrawn: "已撤回",
};
const stateLabel = (r) =>
  r.rev !== r.published_rev
    ? r.passed
      ? "可发布"
      : "草稿"
    : phaseLabel[r.phase];
function missingPanel() {
  if (!bank.needs.length) return "";
  return `<section class="panel list"><h2>待补题 · ${bank.needs.length}</h2><p class="small">按已签认弱项新建题目。发布后回到原报告重新匹配，系统会排除学员已经接触过的母题。</p>
 ${bank.needs.map((n, i) => `<article class="record"><div class="grow"><b>${E(n.name)} · ${E(skills[n.skill])}</b><br><small>上次场景 · ${E(topicPath(n.scene))}</small></div>${btn("report", "回到报告", "plain", n.report)}${btn("fillGap", "补一道题", "", i)}</article>`).join("")}</section>`;
}
function studioDirty() {
  return changed && !!$("#draftForm");
}
function discard() {
  return (
    !studioDirty() ||
    confirm("还有未保存的内容，离开将丢失这些修改。确认离开？")
  );
}
window.addEventListener("beforeunload", (e) => {
  if (studioDirty()) {
    e.preventDefault();
    e.returnValue = "";
  }
});
async function studio() {
  move();
  bank = await api("studio");
  changed = false;
  draft = null;
  view.innerHTML =
    nav("studio") +
    `<div class="heading split"><div><h1>题库管理</h1><p>编写模拟题，先试答，再发布到场景库。</p></div>${btn("newDraft", "＋ 新建题目", "primary")}</div>
 <section class="panel authorList"><div class="split"><h2>自编题目 · ${bank.rows.length}</h2><input id="findDraft" type="search" aria-label="搜索题目" placeholder="搜索标题、场景或编号"></div><div id="draftRows"></div></section>
 ${missingPanel()}<div class="heading"><h2>从业务模板开始</h2><p>选一个业务分类，再选模板编题。</p></div>
 <div id="templateGroups">${categoryGrid("templatesFor")}</div>`;
  function list() {
    const term = $("#findDraft").value.trim().toLowerCase();
    const rows = bank.rows.filter((r) =>
      (r.title + r.code + r.scene + topicPath(r.scene))
        .toLowerCase()
        .includes(term),
    );
    $("#draftRows").innerHTML =
      rows
        .map(
          (
            r,
          ) => `<article class="record"><div class="grow"><h3>${E(r.title)}</h3><small>${E(topicPath(r.scene))} · ${E(skills[r.skill])} · ${E(r.code)}${r.version ? " · v" + r.version : ""}</small></div>
  <span class="tag ${r.phase === "withdrawn" ? "warn" : ""}">${stateLabel(r)}</span>
  ${r.phase === "published" ? btn("assign", "派题", "plain", r.ref) : ""}${btn("editDraft", "管理 →", "", r.code)}</article>`,
        )
        .join("") ||
      `<div class="empty">${term ? "没有找到匹配的题目" : "还没有自编题目，选下方模板或新建一道题。"}</div>`;
  }
  list();
  $("#findDraft").oninput = list;
}
function templatesFor(name) {
  const group = db.categories.find((x) => x.name === name);
  const box = $("#templateGroups");
  box.innerHTML = `<div class="split template-title"><h3>${E(name)}</h3>${btn("templateHome", "← 返回六类业务")}</div>
  <div class="templates">${Object.keys(group.topics)
    .map((scene) => {
      const i = bank.samples.findIndex((t) => t.scene === scene);
      const t = bank.samples[i];
      return `<button class="panel preset" data-action="template" data-id="${i}"><span class="split"><span class="tag">${E(group.topics[scene])}</span><span class="plain">↗</span></span><b>${E(t.title)}</b><small>${E(t.opening)}</small></button>`;
    })
    .join("")}</div>`;
  box.scrollIntoView({ block: "nearest" });
}
function editFromTemplate(i) {
  const content = structuredClone(bank.samples[Number(i)]);
  draft = {
    code: null,
    rev: 0,
    published_rev: 0,
    version: 0,
    content,
    history: [],
    trial: null,
  };
  editor();
}
async function loadDraft(code) {
  draft = await api("studio/" + code);
  changed = false;
}
function field(key, name, max, rows = 0, min = 2) {
  const props = `id="d-${key}" minlength="${min}" maxlength="${max}" required`,
    value = E(draft.content[key]);
  return `<label>${name}${rows ? `<textarea ${props} rows="${rows}">${value}</textarea>` : `<input ${props} value="${value}">`}</label>`;
}
function factInputs(scene, values) {
  return bank.options[scene]
    .map(
      (k) =>
        `<div class="fact"><label class="check"><input type="checkbox" value="${k}" ${k in values ? "checked" : ""}>${bank.labels[k]}</label><input id="fact-${k}" aria-label="${bank.labels[k]}" maxlength="120" minlength="2" required placeholder="${k === "ask_order" ? "仅填模拟单号，如 F-8156" : "写下买家会说的那句话"}" value="${E(values[k])}" ${k in values ? "" : "disabled"}></div>`,
    )
    .join("");
}
function historyBlock() {
  return draft.history.length
    ? `<section class="panel stack versions"><h2>发布记录</h2>${draft.history
        .map(
          (
            h,
          ) => `<article class="sep stack"><div class="split"><b>v${h.version}　${E(h.title)}</b><span class="tag ${h.phase === "withdrawn" ? "warn" : ""}">${phaseLabel[h.phase]}</span></div>
 <small>${E(h.name)} · ${E(new Date(h.released).toLocaleString("zh-CN"))} · 已派 ${h.assigned} 次</small>
 <details><summary>查看发布内容</summary><p>${E(h.info.opening)}</p><p>${E(h.info.policy)}</p><small>${E(endings[h.finish])}</small></details>
 ${h.reason ? `<p class="error">撤回原因　${E(h.reason)}</p>` : `<div class="split">${h.phase === "published" ? btn("assign", "派发此版", "", h.ref) : "<small>仅保留历史任务</small>"}${btn("withdrawDraft", "紧急撤回", "plain error", h.version)}</div>`}
 </article>`,
        )
        .join("")}</section>`
    : "";
}
function editor() {
  move();
  const d = draft.content,
    existing = draft.version > 0,
    ready = draft.rev > draft.published_rev && draft.trial?.passed;
  const formLabel = existing
    ? "编辑下一版 · v" + (draft.version + 1)
    : draft.code
      ? "继续编辑草稿"
      : "新建题目";
  changed = false;
  view.innerHTML =
    btn("studio", "← 返回题库") +
    `<div class="heading split"><div><h1>${formLabel}</h1><p>${draft.code ? E(draft.code) + "　·　" : "请仅填写模拟订单。"}${existing ? "编辑不影响当前版本，发布时才会换版。" : "保存后即可试答。"}</p></div><span class="tag" id="editStatus">${draft.code ? (ready ? "已通过试答" : "已保存") : "未保存"}</span></div>
 <div class="authorGrid"><form id="draftForm" class="stack">
 <section class="panel stack"><div class="split"><h2>01　公开信息</h2><small>学员开场可见</small></div>
 <div class="fieldPair"><label>业务分类<select id="d-business" ${draft.code ? "disabled" : ""}>${options(
   db.categories.map((g) => [g.name, g.name]),
   groupFor(d.scene).name,
 )}</select></label><label>子类<select id="d-scene" ${draft.code ? "disabled" : ""}>${options(Object.entries(groupFor(d.scene).topics), d.scene)}</select></label></div>${field("title", "题目名称", 38)}
 ${field("opening", "买家开场白", 160, 2, 4)}${field("policy", "岗位规则", 350, 3, 5)}</section>
 <section class="panel stack"><div class="split"><h2>02　隐藏事实</h2><span class="tag warn">按提问披露</span></div><p class="small">勾选要核实的事实。客服问到哪一项，买家才提供对应信息。每轮最多披露一项。</p>
 <div id="factInputs">${factInputs(d.scene, d.facts)}</div>
 ${field("prompt", "客服承诺结果或要求等待时，买家追问", 120, 2, 3)}</section>
 <section class="panel stack"><h2>03　训练目标</h2><div class="fieldPair"><label>目标能力<select id="d-skill">${options(Object.entries(skills), d.skill)}</select></label>
 <label>难度<select id="d-difficulty">${options(
   [
     [1, "基础"],
     [2, "进阶"],
     [3, "挑战"],
   ],
   d.difficulty,
 )}</select></label></div>
 <label>核实全部事实后，收尾回复还需要<select id="d-finish">${options(Object.entries(endings), d.finish)}</select></label>
 ${field("sample", "参考收尾话术 · 仅试答和发布后的报告使用", 240, 3, 5)}
 <div class="split">${btn("saveDraft", "保存草稿", "")}${btn("tryDraft", "保存并试答 →", "primary")}</div></section></form>
 <aside class="stack"><section class="panel stack preview"><h2>学员看到的开场</h2><b id="pt"></b><div class="note" id="po"></div><small>岗位规则</small><p id="pp"></p><div class="sep small">隐藏事实、试答和评分依据均不在开场显示。</div>${ready ? btn("tryDraft", "查看试答并发布 →", "primary") : ""}</section>${historyBlock()}</aside></div>`;
  const show = () => {
    for (const [i, k] of [
      ["pt", "title"],
      ["po", "opening"],
      ["pp", "policy"],
    ])
      $("#" + i).textContent = $("#d-" + k).value;
  };
  show();
  $("#draftForm").onsubmit = (e) => e.preventDefault();
  $("#draftForm").oninput = (e) => {
    changed = true;
    $("#editStatus").textContent = "有未保存的修改";
    if (e.target.type === "checkbox")
      $("#fact-" + e.target.value).disabled = !e.target.checked;
    show();
  };
  function switchTemplate(scene) {
    if (confirm("切换场景会替换当前模板中的文字和事实，继续吗？"))
      editFromTemplate(bank.samples.findIndex((x) => x.scene === scene));
    else {
      $("#d-business").value = groupFor(d.scene).name;
      $("#d-scene").value = d.scene;
    }
  }
  $("#d-business").onchange = (e) =>
    switchTemplate(
      Object.keys(
        db.categories.find((g) => g.name === e.target.value).topics,
      )[0],
    );
  $("#d-scene").onchange = (e) => switchTemplate(e.target.value);
}
async function saveDraft(go) {
  if (!$("#draftForm").reportValidity()) return;
  const content = Object.fromEntries(
    [
      "title",
      "scene",
      "opening",
      "policy",
      "prompt",
      "skill",
      "finish",
      "sample",
    ].map((k) => [k, $("#d-" + k).value.trim()]),
  );
  content.difficulty = Number($("#d-difficulty").value);
  content.facts = Object.fromEntries(
    [...document.querySelectorAll("#factInputs input:checked")].map((x) => [
      x.value,
      $("#fact-" + x.value).value.trim(),
    ]),
  );
  if (!Object.keys(content.facts).length)
    return notify("至少勾选一个需要核实的事实。");
  const result = await api("studio", {
    code: draft.code,
    rev: draft.rev,
    content,
  });
  await loadDraft(result.code);
  if (go && draft.published_rev !== draft.rev) trialPage();
  else {
    editor();
    notify(go ? "请先修改当前已发布的内容。" : "草稿已保存。");
  }
}
function trialPage() {
  move();
  const d = draft.content,
    trial = draft.trial;
  const lines = trial
    ? trial.turns.map((t) => t.text)
    : [...Object.keys(d.facts).map((k) => bank.questions[k]), d.sample];
  view.innerHTML =
    btn("backEdit", "← 返回编辑") +
    `<div class="heading split"><div><h1>试答 · ${E(d.title)}</h1><p>本地规则执行，不调用模型，不写入学员成绩。</p></div><span class="tag">准备发布 v${draft.version + 1}</span></div>
 <div class="authorGrid"><section class="panel stack"><h2>模拟客服回复</h2><p class="note">买家　${E(d.opening)}</p><p>${E(d.policy)}</p>
 <div id="testLines" class="stack">${lines.map(lineInput).join("")}</div><div class="split">${btn("addLine", "＋ 增加一轮", "plain")}${btn("runTrial", "运行试答", "primary")}</div>
 <small>每个输入框算一轮，最多 8 轮。可以改写示例，测试遗漏条件或越权保证。</small></section>
 <aside class="panel stack"><h2>试答结果</h2><div id="trialResult" class="stack"></div></aside></div>`;
  showResult(trial);
  $("#testLines").oninput = () => showResult(null);
}
function lineInput(text, i) {
  return `<label>第 ${i + 1} 轮<textarea rows="2" maxlength="400" aria-label="第 ${i + 1} 轮">${E(text)}</textarea></label>`;
}
function showResult(t) {
  const summary = $("#trialResult");
  if (!t) {
    summary.innerHTML =
      '<p class="note">运行后可检查买家每轮透露的信息。核实全部事实、按要求收尾、至少 80 分且无严重越权，才能发布。</p>';
    return;
  }
  const fail = t.serious
    ? "存在越权保证"
    : t.missing.length
      ? "缺少核实项　" + t.missing.join("、")
      : !t.end
        ? "请检查收尾是否满足训练目标"
        : t.end !== "resolved"
          ? "对话停滞或超出轮次"
          : "请检查多余轮次或分数";
  summary.innerHTML = `<div class="note ${t.passed ? "" : "warn"}"><b>${t.passed ? "试答通过" : "暂不能发布"} · ${t.total ?? "待核"}${t.total == null ? "" : " 分"}</b><p>${t.passed ? "满足本题的核实和收尾条件。" : E(fail)}</p></div>${t.turns.map((r, i) => `<div class="sep"><small>R${i + 1}　${E(r.revealed.join("、") || "未披露新字段")}</small><p>${E(r.reply ?? "对话结束")}</p><small>${E(r.action)}</small></div>`).join("")}
 ${t.passed ? btn("publishDraft", "发布到场景库", "primary") : btn("backEdit", "修改题目", "")}`;
}
Object.assign(actions, {
  studio,
  templatesFor,
  templateHome: () => {
    $("#templateGroups").innerHTML = categoryGrid("templatesFor");
  },
  template: editFromTemplate,
  fillGap(i) {
    const n = bank.needs[Number(i)];
    const candidates = bank.samples.filter((t) => t.scene !== n.scene);
    const t = candidates.find((t) => t.skill === n.skill) || candidates[0];
    editFromTemplate(bank.samples.indexOf(t));
    draft.content.skill = n.skill;
    draft.content.difficulty = n.difficulty;
    editor();
  },
  newDraft: () => editFromTemplate(0),
  async editDraft(code) {
    await loadDraft(code);
    editor();
  },
  saveDraft: () => saveDraft(false),
  tryDraft: () => saveDraft(true),
  backEdit: editor,
  addLine() {
    const box = $("#testLines"),
      n = box.children.length;
    if (n >= 8) return notify("一题最多 8 轮。");
    box.insertAdjacentHTML("beforeend", lineInput("", n));
    showResult(null);
  },
  async runTrial() {
    const lines = [...document.querySelectorAll("#testLines textarea")]
      .map((x) => x.value.trim())
      .filter(Boolean);
    if (!lines.length) return notify("请至少输入一句客服回复。");
    const result = await api("studio/" + draft.code + "/trial", {
      rev: draft.rev,
      lines,
    });
    draft.trial = result;
    showResult(result);
  },
  async publishDraft() {
    if (
      !confirm(
        draft.version
          ? "确认发布新版本？旧版任务仍按旧版继续，新派任务使用新版。"
          : "确认发布？本班学员可以在自主练习中选择这道题。",
      )
    )
      return;
    const result = await api("studio/" + draft.code + "/publish", {
      rev: draft.rev,
    });
    await refresh();
    await studio();
    notify("已发布 " + result.ref);
  },
  withdrawDraft(v) {
    const h = draft.history.find((r) => r.version === Number(v));
    modal(
      "紧急撤回 v" + v,
      `<p class="note warn">该版本已有 ${h.assigned} 个任务。撤回会暂停关联练习、冻结相应报告，不能直接恢复。日常修改请使用换版。</p><label>撤回原因<textarea id="whyWithdraw" rows="3" maxlength="220"></textarea></label>${btn("confirmWithdraw", "确定撤回此版本", "danger", v)}`,
    );
  },
  async confirmWithdraw(v) {
    const reason = $("#whyWithdraw").value.trim();
    if (reason.length < 3) {
      $("#error").textContent = "请填写至少三个字的原因。";
      return;
    }
    await api("studio/" + draft.code + "/versions/" + v + "/withdraw", {
      reason,
    });
    dialog.close();
    await refresh();
    await loadDraft(draft.code);
    editor();
    notify("该版本已撤回。");
  },
});
document.addEventListener(
  "click",
  (e) => {
    const a = e.target.closest("button[data-action]")?.dataset.action;
    if (
      ["home", "studio", "assign", "withdrawDraft", "model"].includes(a) &&
      !discard()
    ) {
      e.preventDefault();
      e.stopImmediatePropagation();
    }
  },
  true,
);
document.addEventListener(
  "change",
  (e) => {
    if (e.target.id === "role" && !discard()) {
      e.target.value = db.user.id;
      e.stopImmediatePropagation();
    }
  },
  true,
);
