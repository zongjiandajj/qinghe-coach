// Search only store material already published to this user's dashboard.
// No customer text, work orders or answer keys enter the search index.
const storeTerms = {
  "L-12": "晚到 迟到 快递慢 催派 没到 超时 加急费 赔付",
  "L-18":
    "价保 保价 降价 退差价 补差价 价格保护 比价 重拍 变便宜 新人券 新客券 大小号 规格不同 直降 差价",
  "P-11": "扩展坞 双屏 显示器 外接 视频输出 Type-C",
  "F-21": "改地址 改址 换地址 拦截 收货地址 修改地址",
  "R-31": "碎了 坏了 运费 配件补寄 包装 破损 照片",
  "C-41": "投诉 催办 升级 主管 找领导 回电 重开",
  "B-51": "退款 退钱 没到账 原路退回 催退 退款失败",
  "B-52": "漏发 少件 缺件 少发 没给够 补发 分包 少收到 分开发货 错发 赠品 少了",
  "B-53": "发票 开票 抬头 报销 更正 重开票",
  "B-54": "签收 没收到 找不到包裹 代收 驿站 快递柜 取件码",
  "B-55": "保修 维修 修理 售后 返修 故障 过保",
  "B-56": "尺码 换码 换货 补货 库存 退回入库 换大 换小",
};

function storeArticles(s) {
  return db.cards
    .filter((c) => c.info?.policy)
    .map((c) => ({
      ref: c.ref,
      title: c.title || sceneTitle(c.ref),
      category: c.category,
      // Never replace a session's original terms with a newer edition.
      text: c.ref === s.card_ref ? s.policy : c.info.policy,
    }));
}

function conversationTerms(s) {
  // Only suggest known vocabulary, never paste a buyer message or number.
  const lexicon = new Set(Object.values(storeTerms).join(" ").split(" "));
  const utterances = [s.opening, ...s.history.map((t) => t.reply)]
    .filter(Boolean)
    .reverse();
  const words = [];
  for (const text of utterances) {
    const found = [...lexicon].filter((term) =>
      text.toLowerCase().includes(term.toLowerCase()),
    );
    for (const term of found.sort((a, b) => b.length - a.length)) {
      if (!words.some((w) => w.includes(term))) words.push(term);
    }
    if (words.length >= 3) break;
  }
  return words.slice(0, 3);
}

function policySearch(articles, query, category, related) {
  const terms = query.trim().toLowerCase().split(/\s+/).filter(Boolean);
  const eligible = articles.filter((a) => !category || category === a.category);
  const direct = eligible
    .filter((a) => {
      const index = [a.title, a.category, a.text, storeTerms[id(a.ref)] || ""]
        .join(" ")
        .toLowerCase();
      return terms.every((t) => index.includes(t));
    })
    .sort((a, b) => Number(b.ref === related) - Number(a.ref === related));
  if (direct.length || terms.length !== 1) return direct;
  // Longer questions may include filler words surrounding a store keyword.
  return eligible.filter((a) =>
    (storeTerms[id(a.ref)] || "")
      .split(" ")
      .some((term) => term && terms[0].includes(term.toLowerCase())),
  );
}

function agentTools(s, editable) {
  if (s.status !== "ACTIVE") return deskPanel(s, false);
  return `<div class="agent-tools">
    ${
      s.desk
        ? `<div class="agent-tabs" role="group" aria-label="客服工具">
      <button type="button" data-tool="work" aria-pressed="true">业务办理</button>
      <button type="button" data-tool="knowledge" aria-pressed="false">店铺知识库</button>
    </div><div class="worklinks">${[s.desk.object, "商品", "物流", "售后"].map((name, i) => `<button type="button" data-area="${i}">${E(name)}</button>`).join("")}</div>${deskPanel(s, editable)}`
        : ""
    }
    <section id="knowledge" aria-label="店铺知识库" ${s.desk ? "hidden" : ""}>
      <div class="kb-search"><input type="search" id="kb-search" maxlength="80" placeholder="搜政策，如保价、漏发…" aria-label="搜索店铺政策">
      <select id="kb-category" aria-label="筛选业务分类">${options([["", "全部分类"], ...db.categories.map((g) => [g.name, g.name])], "")}</select></div>
      <div class="kb-terms">${conversationTerms(s)
        .map(
          (term) =>
            `<button type="button" data-term="${E(term)}">${E(term)}</button>`,
        )
        .join("")}</div>
      <div id="kb-answers"></div>
      <small>青禾示范店 · 内部知识库　查询不占轮次</small>
      <button type="button" class="plain back-reply" data-kb="reply">返回回复框 ↑</button>
    </section>
  </div>`;
}

function showAgentTool(name) {
  const work = $(".agent-tools #workbench");
  const kb = $("#knowledge");
  if (!kb) return;
  if (work) work.hidden = name !== "work";
  kb.hidden = Boolean(work) && name === "work";
  for (const b of document.querySelectorAll("[data-tool]"))
    b.setAttribute("aria-pressed", String(b.dataset.tool === name));
}

function bindKnowledge(s) {
  const kb = $("#knowledge"),
    bar = $("#policy-entry");
  if (!kb || !bar) return;
  const docs = storeArticles(s);
  const byRef = (ref) => docs.find((a) => a.ref === ref);
  const related = byRef(s.card_ref);
  const q = $("#kb-search"),
    filter = $("#kb-category"),
    results = $("#kb-answers");
  const storageKey = "policy-pin-" + s.session_id;
  let pinned = byRef(sessionStorage.getItem(storageKey));
  function quickBar() {
    const chosen = pinned || related;
    bar.innerHTML = `<div class="kb-quick">
      <button type="button" data-kb="search"><span aria-hidden="true">⌕</span> 查政策</button>
      ${chosen ? `<button type="button" class="kb-related" data-article="${E(chosen.ref)}">${pinned ? "已固定" : "相关"} · ${E(chosen.title)} ↗</button>` : ""}
      ${s.desk ? '<button type="button" class="kb-desk" data-kb="work">业务台 ↓</button>' : ""}
    </div>${pinned ? `<div class="kb-pin"><button type="button" class="plain" data-kb="remove">取消固定</button>${E(pinned.text)}</div>` : ""}`;
  }
  function list() {
    const found = policySearch(docs, q.value, filter.value, s.card_ref);
    const browse = !q.value.trim() && !filter.value;
    results.innerHTML = `<div class="kb-count"><b>${browse ? "店铺知识库" : "匹配的政策"}</b><small role="status">共 ${found.length} 条</small></div>
    ${
      found.length
        ? `<div class="kb-list">${found.map((a) => `<button type="button" data-article="${E(a.ref)}"><span>${E(a.category)}</span>${E(a.title)}${a === related ? "<em>本场相关</em>" : "<i>›</i>"}</button>`).join("")}</div>`
        : '<p class="kb-empty">没有找到相关条款。试试更短的关键词或切换分类。规则未明确时，请先向主管确认，避免承诺结果或时限。</p>'
    }
    ${browse ? "" : '<button type="button" class="plain" data-kb="clear">清除筛选</button>'}`;
  }
  function article(a) {
    if (!a) return list();
    const clauses = a.text.match(/[^。！？]+[。！？]?/gu) || [a.text];
    results.innerHTML = `<button class="plain kb-back" data-kb="list">← 返回政策列表</button>
      <article class="kb-article"><small>${E(a.category)} · ${E(a.ref.replace("@", " / 第 "))} 版 · ${a === related ? "本场相关" : "已发布"}</small>
      <h2>${E(a.title)}</h2>
      ${clauses.map((c) => `<p>${E(c)}</p>`).join("")}
      <button type="button" class="primary" data-kb="pin" data-ref="${E(a.ref)}">${a === pinned ? "取消固定" : "固定到回复框上方"}</button>
      </article>`;
  }
  function toReply() {
    const input = $("#text");
    if (input) {
      input.focus({ preventScroll: true });
      input.scrollIntoView({ block: "center" });
    }
  }
  function show(name) {
    showAgentTool(name);
    $(".agent-tools").scrollIntoView({ block: "nearest" });
  }
  function navigate(e) {
    const b = e.target.closest("button");
    if (!b) return;
    if (b.dataset.term) {
      q.value = b.dataset.term;
      filter.value = "";
      list();
      return;
    }
    if (b.dataset.area) {
      showAgentTool("work");
      const i = Number(b.dataset.area);
      const sections = [
        ...document.querySelectorAll("#workbench .work-section"),
      ];
      const target = [
        sections[0],
        $(".shop-price") || (s.desk.object === "设备档案" ? sections[0] : null),
        sections.find((x) => x.textContent.includes("物流轨迹")),
        sections.at(-1),
      ][i];
      if (!target)
        return notify(
          i === 1
            ? "本场没有独立商品报价。价保题请先查询订单。"
            : "本场没有独立运单，先查看订单详情。",
        );
      target.scrollIntoView({ block: "nearest" });
      target.animate(
        [{ backgroundColor: "#d8f3df" }, { backgroundColor: "transparent" }],
        800,
      );
      return;
    }
    if (b.dataset.tool) {
      showAgentTool(b.dataset.tool);
      return;
    }
    if (b.dataset.article) {
      article(byRef(b.dataset.article));
      show("knowledge");
      return;
    }
    switch (b.dataset.kb) {
      case "search":
        list();
        show("knowledge");
        q.focus();
        break;
      case "clear":
        q.value = "";
        filter.value = "";
        list();
        q.focus();
        break;
      case "work":
        show("work");
        break;
      case "reply":
        toReply();
        break;
      case "list":
        list();
        break;
      case "remove":
      case "pin": {
        const next = byRef(b.dataset.ref);
        pinned = next === pinned ? undefined : next;
        if (pinned) sessionStorage.setItem(storageKey, pinned.ref);
        else sessionStorage.removeItem(storageKey);
        quickBar();
        if (next) article(next);
        else list();
        showAgentTool("work");
        toReply();
        break;
      }
    }
  }
  q.addEventListener("input", list);
  filter.addEventListener("change", list);
  $(".agent-tools").addEventListener("click", navigate);
  bar.addEventListener("click", navigate);
  list();
  quickBar();
}
