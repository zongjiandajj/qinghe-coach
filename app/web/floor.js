// The server owns queue position and timing. Client ticks only interpolate the display.
let floorTimer, floorClock, receiptTimer;
function stopWatching() {
  clearTimeout(floorTimer);
  clearInterval(floorClock);
  clearTimeout(receiptTimer);
}
const levelName = { easy: "入门", normal: "标准", hard: "挑战" };
const timeLabel = (ms) =>
  ms == null ? "未回复" : (ms / 1000).toFixed(1) + " 秒";
function timing(r) {
  return `首响 ${timeLabel(r.first_ms)} · 最近 ${timeLabel(r.last_ms)} · 超时 ${r.late}/${r.replies} 次`;
}
function auditPanel(s) {
  return (
    (s.shift
      ? `<p class="shift-note">并发接待 · 每轮目标 ${s.shift.target} 秒　${timing(s.shift)}</p>`
      : "") +
    (s.audit?.length
      ? `<section class="panel discrepancies"><h2>业务核对 · ${s.audit.length} 处需留意</h2>${s.audit.map((x) => `<article>${btn("jump", "R" + x.turn + "　“" + E(x.quote) + "”", "plain", x.turn)}<b>${E(x.issue)}</b><p>当时记录　${E(x.proof)}</p><p>下次可以这样做　${E(x.tip)}</p></article>`).join("")}<details><summary>查看本场店铺政策</summary><p>${E(s.policy)}</p></details></section>`
      : "")
  );
}
function seats(rows, current) {
  return rows
    .map((r) => {
      const queued = r.status === "QUEUED",
        held = r.status === "HELD",
        live = r.status === "ACTIVE";
      const seen = "seat-seen-" + r.sid;
      if (r.sid === current) sessionStorage.setItem(seen, String(r.rev));
      const unread =
        live && !r.busy && Number(sessionStorage.getItem(seen) ?? -1) < r.rev;
      const title = queued
        ? "等待空位"
        : held
          ? "已暂停"
          : r.busy
            ? "买家回复中"
            : live
              ? "等待回复"
              : r.status === "EXITED"
                ? "已退出"
                : r.status === "PUBLISHED"
                  ? "查看报告"
                  : r.status === "SCORING"
                    ? "评分中"
                    : "等主管复核";
      return `<button class="seat" ${queued || held || current === r.sid ? "disabled" : ""} data-action="seat" data-id="${E(r.assignment)}" aria-current="${current === r.sid}">
    <span>${unread ? '<i aria-label="新消息"></i>' : ""}买家 0${r.seat}　${E(r.title)}</span>
    <b>${title} ${r.waited != null ? `<time data-wait="${r.waited}" data-limit="${r.target}"></time>` : ""}</b>
    <small>${queued ? "任一接待结束后自动接入" : held ? "本题暂停服务" : E(live ? r.message || "处理中…" : timing(r))}</small></button>`;
    })
    .join("");
}
function watchBoard(n, current = "", initial) {
  const panel = $("#seats");
  let stamp = 0;
  function paint(rows) {
    if (panel !== $("#seats") || route !== n) return;
    stamp = Date.now();
    // Preserve focus during timer updates.
    const focus = panel.contains(document.activeElement)
      ? document.activeElement.dataset.id
      : null;
    panel.innerHTML = seats(rows, current);
    if (focus)
      panel
        .querySelector('[data-id="' + focus + '"]')
        ?.focus({ preventScroll: true });
    tick();
    if ($("#summary") && rows.length) {
      const total = rows.reduce((a, r) => a + r.replies, 0),
        late = rows.reduce((a, r) => a + r.late, 0);
      $("#summary").textContent =
        `${levelName[rows[0].level]} · 每轮 ${rows[0].target} 秒　|　${total ? "按时回复 " + (total - late) + " / " + total + " 次" : "等待首次回复"}　|　${rows[0].source}`;
    }
  }
  function tick() {
    for (const el of panel.querySelectorAll("time")) {
      const left =
        Number(el.dataset.limit) -
        Number(el.dataset.wait) -
        Math.floor((Date.now() - stamp) / 1000);
      el.textContent = (left < 0 ? "超时 " : "剩 ") + Math.abs(left) + " 秒";
      el.classList.toggle("urgent", left <= 15);
    }
  }
  async function update() {
    if (route !== n || panel !== $("#seats")) return;
    try {
      if (!document.hidden && !busy) {
        const data = await api("floor?compact=true");
        if (route !== n || panel !== $("#seats")) return;
        paint(data.rows);
        if (
          !current &&
          !data.rows.some((x) =>
            ["QUEUED", "ACTIVE", "SCORING"].includes(x.status),
          ) &&
          !$("#shift-level")
        )
          return floorPage();
      }
    } catch {
      if (route === n)
        panel.setAttribute("aria-label", "接待状态同步失败，正在重试");
    }
    if (route === n && panel === $("#seats"))
      floorTimer = setTimeout(update, 2500);
  }
  if (initial) paint(initial);
  floorClock = setInterval(tick, 1000);
  floorTimer = setTimeout(update, initial ? 2500 : 100);
}
async function floorPage() {
  const n = move();
  await refresh();
  if (n !== route) return;
  if (coach()) return home();
  const {
    rows,
    recommend: [level, reason],
  } = await api("floor");
  if (n !== route) return;
  const ongoing = rows.some((x) => ["ACTIVE", "QUEUED"].includes(x.status));
  view.innerHTML =
    nav("floor") +
    `<div class="heading"><h1>多会话接待</h1><p>同时接待 2 位买家，第 3 位排队。结束一单后自动补位，切换买家时保留各自的草稿。</p></div>
 ${rows.length ? `<section class="panel reception"><div class="split"><h2>${ongoing ? "当前接待" : "上次接待"}</h2><small id="summary"></small></div><div id="seats"></div><small>${E(rows[0].rationale)} · 计时从接入或买家发来新消息开始，后台生成回复和排队不计时。离开页面仍计时。</small></section>` : ""}
 ${
   ongoing
     ? ""
     : `<section class="panel planner"><div><h2>开始一组新练习</h2><p>${E(reason)}，推荐「${levelName[level]}」。</p>
 <p>${db.model.enabled ? "AI 根据薄弱项编排三位买家的诉求和性格，并生成开场。生成失败时用本地题库补充。" : "当前用本地题库随机组题。启用云端模型后可由 AI 编排。"}</p></div>
 <div class="row wrap"><select aria-label="接待难度" id="shift-level">${options(
   [
     ["auto", "跟随成绩调节"],
     ["easy", "入门 · 120 秒"],
     ["normal", "标准 · 75 秒"],
     ["hard", "挑战 · 45 秒"],
   ],
   "auto",
 )}</select>${btn("prepareShift", "生成并开始接待", "primary")}</div>
 <small id="preparing" role="status">挑战模式会追加追问，关闭话术提示。计时仅用于训练复盘，不扣业务分。</small></section>`
 }
 <div class="shift-help"><b>接待顺序</b><span>先读诉求，优先处理快超时的消息。</span><span>查订单和政策，向买家解释核查结果。</span><span>涉及办理时提交申请，凭回执反馈。</span></div>`;
  if (rows.length) watchBoard(n, "", rows);
}
async function prepareShift() {
  $("#preparing").textContent = "正在准备 3 位买家，完成后开始计时…";
  try {
    await api("floor", { level: $("#shift-level").value });
  } catch (e) {
    if (e.code !== "SHIFT_ACTIVE") {
      $("#preparing").textContent = "生成未完成，可以重试。";
      throw e;
    }
  }
  await floorPage();
}
function watchReceipts(s, n) {
  if (
    !s.desk?.receipt ||
    s.status !== "ACTIVE" ||
    s.pending ||
    s.desk.log.some((o) => o.kind === "feedback")
  )
    return;
  async function sync() {
    if (n !== route || active !== s) return;
    try {
      if (!busy && !document.hidden) {
        const next = await api("sessions/" + s.session_id);
        if (n !== route || active !== s) return;
        if (
          !busy &&
          next.desk.log.length > s.desk.log.length &&
          next.rev === s.rev &&
          !next.pending &&
          next.status === "ACTIVE"
        ) {
          const bench = $("#workbench");
          if (!bench) return;
          // Replace only the work area. Keep the chat caret, draft and knowledge search.
          clearDraftCheck();
          s.desk = next.desk;
          const hidden = bench.hidden;
          bench.outerHTML = deskPanel(s, !coach() && !s.progress.paused);
          $("#workbench").hidden = hidden;
          bindPrices(s);
          notify(s.desk.log.at(-1).detail);
          return watchReceipts(s, n);
        }
      }
    } catch {
      /* temporary connection loss */
    }
    if (n === route && active === s) receiptTimer = setTimeout(sync, 5000);
  }
  receiptTimer = setTimeout(sync, 5000);
}
