// The same public categories drive practice, assignments, reports and authoring.
function groupFor(scene) {
  return db.categories.find((g) => Object.hasOwn(g.topics, scene));
}
function topicPath(scene) {
  const group = groupFor(scene);
  return group.name + " / " + group.topics[scene];
}
function cardsIn(name) {
  const group = db.categories.find((g) => g.name === name);
  return Object.keys(group.topics).flatMap((scene) =>
    db.cards.filter((c) => c.scene === scene),
  );
}
function ongoing(ref) {
  return db.assignments.find(
    (a) => a.mode === "self" && a.card_ref === ref && a.status === "ACTIVE",
  );
}
const artwork = {
  售前: `<path fill="white" d="M17 31h46l4 42H13z"/><path d="M29 37V23a11 11 0 0 1 22 0v14"/><path fill="var(--wash)" d="M18 61h43v9H18z" stroke="none"/><circle fill="var(--wash)" cx="62" cy="55" r="15"/><path d="m73 66 11 11" stroke-width="7"/><path d="M55 54q1-6 7-6" stroke="white"/>`,
  营销: `<path d="M47 17h25l5 28-33 34L13 48Z" fill="white"/><circle cx="64" cy="30" r="4" fill="var(--wash)"/><path d="M65 29C88 4 92 20 78 32"/><path d="M31 52h23"/><circle cx="43" cy="42" r="4" fill="var(--wash)"/><circle cx="43" cy="62" r="4" fill="var(--wash)"/>`,
  履约: `<rect x="19" y="17" width="48" height="59" rx="6" fill="white"/><rect x="32" y="11" width="22" height="12" rx="4" fill="var(--wash)"/><path d="M30 36h25M30 46h16M30 56h9"/><circle cx="65" cy="61" r="17" fill="var(--wash)"/><path d="m57 61 5 5 10-11"/>`,
  物流: `<path d="M16 62V26h42v36Z" fill="white"/><path d="M58 35h14l12 16v11H58z" fill="var(--wash)"/><path d="M66 36v14h17" fill="white"/><path d="M7 37h20M10 46h11" stroke="var(--wash)" stroke-width="8"/><path d="M7 37h20M10 46h11"/><circle cx="31" cy="64" r="8" fill="white"/><circle cx="70" cy="64" r="8" fill="white"/>`,
  退换货: `<path fill="white" d="m27 36 20-10 20 10v23L47 69 27 59Z"/><path fill="var(--wash)" d="m27 36 20 10 20-10-20-10Z"/><path d="M47 46v23M37 31l20 10v9M12 47a35 35 0 0 1 57-27m0-10v11H58M82 48A35 35 0 0 1 25 75m0 10V74h11"/>`,
  投诉: `<path d="M19 50v-8a27 27 0 0 1 54 0v16q0 18-22 18"/><rect fill="white" x="12" y="40" width="15" height="25" rx="6"/><rect fill="white" x="65" y="40" width="15" height="25" rx="6"/><rect x="40" y="72" width="14" height="7" rx="3" fill="var(--wash)"/><path d="M37 34h18q5 0 5 5v10q0 5-5 5h-7l-8 7v-7h-3q-5 0-5-5V39q0-5 5-5Z" fill="white"/><path d="M40 44h.1m5.9 0h.1m5.9 0h.1"/>`,
};
function categoryGrid(action) {
  return `<div class="business-grid">${db.categories
    .map((g) => {
      const cards = cardsIn(g.name);
      const count =
        action === "templatesFor" ? Object.keys(g.topics).length : cards.length;
      const activity =
        action !== "templatesFor" &&
        !coach() &&
        cards.some((c) => ongoing(c.ref));
      return `<button type="button" class="business" data-action="${action}" data-id="${E(g.name)}" aria-label="${E(g.name)}">
      <span class="business-name">${E(g.name)}</span>
      <span class="business-note">${E(g.preview)}</span>
      <span class="business-link">${count} ${action === "templatesFor" ? "个模板" : "个场景"}${activity ? " · 练习中" : ""} <span aria-hidden="true">→</span></span>
      <svg aria-hidden="true" viewBox="0 0 96 96" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round" stroke-linejoin="round">
      <circle fill="var(--wash)" stroke="none" cx="47" cy="48" r="39"/>${artwork[g.name]}
      </svg>
    </button>`;
    })
    .join("")}</div>`;
}
function practiceSummary() {
  const prefs = buyerPrefs();
  return [
    sessionStorage.deskMode === "talk" ? "只练对话" : "业务实操",
    profiles[prefs.persona][0],
    prefs.intensity === "challenge" ? "加练追问" : "标准",
  ].join(" · ");
}
function practiceSettings() {
  if (coach()) return "";
  return `<details class="practice-settings"><summary>练习设置 <span id="prefSummary">${E(practiceSummary())}</span></summary>${workSelector()}${buyerChooser()}</details>`;
}
function scenarioList(cards, searching = false) {
  if (!cards.length)
    return '<p class="empty">没有匹配的题目，试试其他关键词。</p>';
  return `<div class="topic-list panel">${cards
    .map((c) => {
      const count = db.assignments.filter(
        (r) => r.card_ref === c.ref && r.report_id,
      ).length;
      const run = !coach() && ongoing(c.ref);
      const start = run
        ? "继续练习"
        : count && c.variants
          ? "换个案情练"
          : "开始练习";
      return `<article class="scenario"><div>${searching || coach() ? `<small>${E(topicPath(c.scene))}　·　${E(c.ref)}</small>` : ""}
    <h2>${E(c.title || sceneTitle(c.ref))}</h2><p>${E(c.info.opening)}</p></div>
    <div class="topic-action"><small>${run ? "已完成 " + (run.rev || 0) + " 轮" : c.variants ? c.variants + " 组案情轮换" : "自编题 · 只练对话"}${count ? " · 已复核 " + count + " 场" : ""}</small>
    ${coach() ? btn("assign", "派发练习", "", c.ref) : btn("practice", start + " →", run ? "primary" : "", c.ref)}</div></article>`;
    })
    .join("")}</div>`;
}
function shelf() {
  move();
  view.innerHTML =
    nav("library") +
    `<div class="library-header heading"><div><h1>${coach() ? "按业务派题" : "今天想练哪类业务？"}</h1><p>${db.categories.length} 类业务　·　${db.cards.length} 个场景　·　${db.cards.reduce((sum, c) => sum + (c.variants || 1), 0)} 组案情</p></div>
  <label class="case-search"><svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><circle cx="10" cy="10" r="7"/><path d="m16 16 6 6"/></svg><input id="findCase" type="search" placeholder="搜索场景或编号" aria-label="搜索场景或编号"></label></div>
  <div id="categoryHome">${categoryGrid("category")}</div>
  <div id="matches" hidden><div class="split"><small id="visibleCases" role="status"></small>${btn("library", "返回六类业务")}</div>${practiceSettings()}<div id="results"></div></div>`;
  $("#findCase").oninput = filterScenarios;
}
function filterScenarios() {
  const q = $("#findCase").value.trim().toLowerCase();
  $("#categoryHome").hidden = !!q;
  $("#matches").hidden = !q;
  if (!q) {
    $("#results").replaceChildren();
    return;
  }
  const hits = db.categories
    .flatMap((g) => cardsIn(g.name))
    .filter((c) =>
      [c.scene, c.ref, c.title, topicPath(c.scene), c.info.opening]
        .join(" ")
        .toLowerCase()
        .includes(q),
    );
  $("#visibleCases").textContent = "找到 " + hits.length + " 个场景";
  $("#results").innerHTML = scenarioList(hits, true);
}
function openCategory(name) {
  move();
  const cards = cardsIn(name);
  view.innerHTML =
    nav("library") +
    `<div class="heading split"><h1>${E(name)}</h1>${btn("library", "← 返回六类业务")}</div>${practiceSettings()}${scenarioList(cards)}`;
}
