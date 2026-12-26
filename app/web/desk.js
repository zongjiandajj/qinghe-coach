// Only render the server's public projection. No case route or undisclosed facts here.
function workSelector() {
  const enabled = sessionStorage.deskMode !== "talk";
  return `<section class="work-choice"><div><b>练习内容</b><small id="work-note">${workNote(enabled)}</small></div><div class="difficulty" role="group" aria-label="练习内容">${[
    ["work", "业务实操"],
    ["talk", "只练对话"],
  ]
    .map(
      ([k, n]) =>
        `<button data-action="workMode" data-id="${k}" aria-pressed="${enabled === (k === "work")}">${n}</button>`,
    )
    .join("")}</div></section>`;
}
function workNote(enabled) {
  return enabled
    ? "核实资料后解答咨询，涉及办理先在业务台登记。自编题仅练对话。"
    : "只通过对话处理买家的问题。切换设置不会改变已开始的练习。";
}
function setWorkMode(k) {
  sessionStorage.deskMode = k;
  for (const el of document.querySelectorAll("[data-action=workMode]"))
    el.setAttribute("aria-pressed", String(el.dataset.id === k));
  $("#work-note").textContent = workNote(k === "work");
  $("#prefSummary").textContent = practiceSummary();
}
function progressPanel(s) {
  const p = s.progress;
  if (!p || s.status !== "ACTIVE" || s.pending) return "";
  const last = p.log.at(-1);
  const left = s.max_turns - s.rev;
  const exam = s.final_exam || s.growth?.stage === 3;
  const prompt =
    left === 1
      ? "下一轮达到本场上限，发送后将自动交卷。"
      : left === 2
        ? exam
          ? "还剩两轮。"
          : "还剩两轮，请留出一轮向买家说明处理结果。"
        : "";
  const why = p.count
    ? `第 ${s.rev} 轮 · ${E(last?.reason)}`
    : s.desk?.log.at(-1)?.turn === s.rev
      ? "业务操作已保存，停滞计数已清零"
      : p.pauses?.at(-1)?.turn === s.rev
        ? "已继续练习，停滞计数已清零"
        : last
          ? E(last.reason)
          : "连续 3 轮没有推进会暂停提醒";
  const paused = p.paused;
  return `<section class="pace ${p.count || prompt ? "attention" : ""}" role="status">
 <div class="pace-top"><b>${paused ? "练习暂停，可以继续" : exam ? "独立考核 · 剩余 " + left + " 轮" : why}</b><span>停滞 ${p.count} / 3</span></div>
 ${
   paused && !exam
     ? `<ol>${p.log
         .filter((h) => !h.skipped)
         .slice(-3)
         .map((h) => `<li>R${h.turn}　${E(h.reason)}</li>`)
         .join("")}</ol>`
     : ""
 }
 ${p.hint && !s.guidance && (p.count || s.desk) ? `<p>${E(p.hint)}</p>` : ""}
 ${s.language_turns?.includes(s.rev) ? "<p class='conduct-note'>这句话可能会冒犯买家，请注意措辞。主管会结合上下文复核。</p>" : ""}
 ${prompt && !paused ? `<b>${prompt}</b>` : ""}
 ${p.count === 2 && left > 1 ? "<p>下一轮仍无进展会暂停，你可以继续或交卷。</p>" : ""}
 ${paused && !coach() ? `<p>继续后计数清零，${p.bonus ? "本场已加过轮次，不再追加。" : "本场额外增加 3 轮，仅一次。"}</p><div class="row wrap">${btn("desk", "继续练习", "primary", "resume")}${btn("desk", "现在交卷", "", "finish")}</div>` : ""}
 </section>${guidanceBox(s)}`;
}
function recordRows(data) {
  return `<dl class="record-rows">${Object.entries(data)
    .map(([k, v]) => `<div><dt>${E(k)}</dt><dd>${E(v)}</dd></div>`)
    .join("")}</dl>`;
}
function deskPanel(s, editable) {
  const d = s.desk;
  if (!d) return "";
  const has = (k) => d.log.find((x) => x.kind === k);
  const lookup = has("lookup"),
    ship = has("logistics"),
    ticket = has("submit");
  const ready = lookup && (!d.needs_logistics || ship) && !d.missing.length;
  const line = (title, body, ok, status = "已查询") =>
    `<section class="work-section ${ok ? "done" : ""}"><div class="work-row"><b>${E(title)}</b><small>${ok ? status : "待办理"}</small></div>${body}</section>`;
  const button = (key, label, locked) =>
    `<button type="button" class="${locked ? "" : "primary"}" data-action="desk" data-id="${key}" ${locked ? "disabled" : ""}>${E(label)}</button>`;
  const actionSelect = (key, label, choices) =>
    `<select aria-label="${label}" id="${key}">${options([["", label], ...choices.map((k) => [k, k])], "")}</select>`;
  const result = (entry) => `<p class="work-result">${E(entry.detail)}</p>`;
  const record = d.record
    ? recordRows(d.record.fields) +
      (Object.keys(d.record.buyer).length
        ? `<div class="buyer-facts"><b>买家提供</b>${recordRows(d.record.buyer)}</div>`
        : "")
    : "";
  const trace = () =>
    d.log
      .map(
        (e) =>
          `<div><small>R${e.turn} 后 · ${E(e.label)}</small>${result(e)}</div>`,
      )
      .join("");
  let body =
    (record ? line(d.object + "详情", record, true) : "") +
    pricePanel(d.market, false) +
    (d.receipt
      ? line(
          "工单进度",
          recordRows(d.receipt),
          true,
          has("feedback") ? "已回复" : has("receive") ? "已接单" : "已提交",
        )
      : "") +
    (d.log.length
      ? `<details class="work-history"><summary>操作记录 · ${d.log.length} 次</summary>${trace()}</details>`
      : "<small>本场还没有业务操作。</small>");
  if (editable) {
    body = line(
      lookup ? d.object + "详情" : "查询" + d.object,
      lookup
        ? record || result(lookup)
        : `<div class="work-form"><input aria-label="本场查询编号" id="work-id" placeholder="先向买家核实资料" value="${E(d.identifier)}" ${d.identifier ? "" : "disabled"}>${button("lookup", "查询", !d.identifier)}</div>`,
      lookup,
    );
    body += pricePanel(d.market, true);
    if (d.needs_logistics)
      body += line(
        "物流轨迹",
        ship ? result(ship) : button("logistics", "查询物流", !lookup),
        ship,
      );
    body += line(
      ticket ? "工单进度" : "选择处理方式",
      ticket
        ? d.receipt
          ? recordRows(d.receipt)
          : result(ticket)
        : ready
          ? `<div class="work-fields">${actionSelect("work-choice", "选择办理事项", d.choices)}${actionSelect("work-channel", "选择反馈渠道", d.channels)}${button("submit", d.form, false)}</div>`
          : `<small>${d.missing.length ? "待核实 · " + E(d.missing.join("、")) : "请先完成上方查询"}</small>`,
      ticket,
      has("feedback") ? "已回复" : has("receive") ? "已接单" : "已提交",
    );
    if (ticket)
      body +=
        (!has("feedback")
          ? "<small>新工单约 30 秒后接单，再过 60 秒返回模拟结果。也可手动推进。</small>"
          : "") + ticketControls(d);
    if (ready && d.market?.skus.length > 1 && !ticket)
      body += "<small>仅解释规格价差可直接回复。买家要求复核时再登记。</small>";
  }
  return `<section class="workbench" id="workbench"><div class="work-head"><h2>模拟业务台</h2><span>本场专用</span></div><div class="work-body">${body}</div><small>模拟操作不占聊天轮次，不会发起真实业务。</small></section>`;
}
function recordOfWork(s) {
  const p = s.progress;
  const legacy = s.reason === "no_progress" && !p;
  if (!p && !legacy) return "";
  const receipt = s.desk ? deskPanel(s, false) : "";
  const explanation = legacy
    ? "旧版只在核实新资料或更正此前的承诺时清零。下面是触发结束的三轮原话和当时的识别结果。"
    : "各轮计数以当轮回复完成时为准。业务办理或选择继续后会清零，模拟推进时间不改变计数。";
  const entries = legacy
    ? s.history.slice(-3).map((t, i) => ({
        turn: t.turn,
        count: i + 1,
        reason: [
          t.text,
          ...(s.trace?.[t.turn - 1]?.events || []).map((x) => eventLabel(x, t)),
        ].join(" · "),
      }))
    : p.log;
  return `${receipt}<details class="work-recap" ${legacy || p?.pauses.length ? "open" : ""}><summary>${legacy ? "为什么连续三轮没有进展？" : "查看每轮进展与暂停记录"}</summary><small>${explanation}</small>${entries
    .map(
      (x) =>
        `<div>${btn("jump", "R" + x.turn + " · " + E(x.reason), "plain", x.turn)}<small>停滞 ${x.count} / 3</small></div>${
          p?.pauses
            .filter((y) => y.turn === x.turn)
            .map(
              (y) =>
                `<small>${y.action === "resume" ? "学员选择继续练习" : "学员选择交卷"}</small>`,
            )
            .join("") || ""
        }`,
    )
    .join("")}</details>`;
}
async function operateDesk(action) {
  const s = active,
    n = route;
  if (
    action === "finish" &&
    !confirm("确认按当前对话交卷？交卷后会进入评分，无法继续本场。")
  )
    return;
  const body = {
    action,
    expected_rev: s.rev,
    expected_steps: (s.desk?.log.length || 0) + s.progress.pauses.length,
    identifier: $("#work-id")?.value || s.desk?.identifier || "",
    choice: $("#work-choice")?.value || "",
    channel: $("#work-channel")?.value || "",
  };
  if (action === "submit" && (!body.choice || !body.channel))
    return notify("请选择办理事项和反馈渠道。");
  try {
    await api("sessions/" + s.session_id + "/desk", body);
  } catch (e) {
    if (!["STALE_REV", "ALREADY_DONE", "CLOSED", "PAUSED"].includes(e.code))
      throw e;
    notify("本场状态已变化，已重新读取。");
  }
  const next = await api("sessions/" + s.session_id);
  if (n !== route) return;
  renderChat(next, n);
  if (action === "resume") $("#text")?.focus({ preventScroll: true });
  else if (
    ["receive", "feedback", "escalate", "follow", "submit"].includes(action) &&
    $(".ticket-steps")
  ) {
    $(".ticket-steps").previousElementSibling.scrollIntoView({
      block: "center",
    });
  } else if (innerWidth <= 900 && action !== "finish")
    $("#workbench")?.scrollIntoView({ block: "nearest" });
}
