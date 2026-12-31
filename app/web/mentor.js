// Only the brief learning cue arrives with the chat. A sample requires an explicit request.
const cueKey = () => "quiet-" + db.user.id;
function guidanceBox(s) {
  const g = s.guidance;
  if (!g) return "";
  if (g.brief)
    return `<div class="next-guide"><div class="cue-main"><div><span>方向</span><b>${E(g.task)}</b></div></div></div>`;
  const hide = sessionStorage.getItem(cueKey()) === "yes";
  const seen = s.example_views.some((x) => x.turn === s.rev + 1);
  return `<section class="next-guide" id="next-guide">
   <div class="cue-rest" ${hide ? "" : "hidden"}>${btn("guidance", "需要提示", "plain", "show")}</div>
   <div class="cue-body" ${hide ? "hidden" : ""}>
      <div class="cue-main"><div><span>下一步</span><b>${E(g.task)}</b></div>
      <button class="plain" data-action="guidance" data-id="why" aria-controls="cue-more" aria-expanded="false">看思路</button></div>
      <div id="cue-more" hidden><p>${E(g.why)}</p>
        ${g.can_show ? `<div class="cue-options">${btn("guidance", seen ? "再看示范" : "看一句示范", "", "sample")}<small>复盘会标记看过示范，不影响计分。</small></div><div id="cue-example" hidden><small>示范说法 · 请用自己的话回复</small><p></p></div>` : ""}
      </div>
      ${g.target ? btn("guidance", g.target === "submit" ? "去选择办理事项 →" : "去业务台查询 →", "plain cue-link", "desk") : ""}
   </div>
 </section>`;
}
function guidanceSwitch(s) {
  if (!s.guidance || s.guidance.brief) return "";
  const hidden = sessionStorage.getItem(cueKey()) === "yes";
  return `<button class="plain guide-switch" data-action="guidance" data-id="toggle">${hidden ? "开启下一步提示" : "关闭下一步提示"}</button>`;
}
async function guidance(action) {
  const s = active,
    n = route;
  const box = $("#next-guide");
  if (!box || !s.guidance) return;
  if (action === "toggle" || action === "show") {
    const hide =
      action === "toggle" && sessionStorage.getItem(cueKey()) !== "yes";
    sessionStorage.setItem(cueKey(), hide ? "yes" : "no");
    box.querySelector(".cue-body").hidden = hide;
    box.querySelector(".cue-rest").hidden = !hide;
    $(".guide-switch").textContent = hide ? "开启下一步提示" : "关闭下一步提示";
    if (action === "show") box.querySelector("[data-id=why]").focus();
    return;
  }
  if (action === "desk") {
    showAgentTool("work");
    const key = s.guidance.target;
    const control =
      key === "submit"
        ? $("#work-choice")
        : document.querySelector(`#workbench [data-id="${key}"]`);
    if (control) {
      control.focus({ preventScroll: true });
      control.scrollIntoView({ block: "center" });
    }
    return;
  }
  if (action === "why") {
    const more = $("#cue-more"),
      button = box.querySelector("[data-id=why]");
    more.hidden = !more.hidden;
    button.setAttribute("aria-expanded", String(!more.hidden));
    button.textContent = more.hidden ? "看思路" : "收起思路";
    if (!more.hidden) box.scrollIntoView({ block: "nearest" });
    return;
  }
  if (action !== "sample" || !s.guidance.can_show) return;
  try {
    const result = await api("sessions/" + s.session_id + "/desk", {
      action: "example",
      expected_rev: s.rev,
      expected_steps: (s.desk?.log.length || 0) + s.progress.pauses.length,
    });
    if (n !== route || s !== active) return;
    $("#cue-example p").textContent = result.text;
    $("#cue-example").hidden = false;
    box.querySelector(".cue-options").hidden = true;
    $("#cue-example").scrollIntoView({ block: "nearest" });
  } catch (e) {
    if (
      !["STALE_REV", "TURN_PENDING", "CLOSED", "PAUSED", "NO_EXAMPLE"].includes(
        e.code,
      )
    )
      throw e;
    const latest = await api("sessions/" + s.session_id);
    if (n === route && s === active) renderChat(latest, n);
    notify("本场进度已更新，请按新提示继续。");
  }
}
function learningRecord(s) {
  const examples = s.example_views || [],
    flags = s.language_turns || [];
  if (!examples.length && !flags.length) return "";
  const evidence = flags
    .map((turn) => btn("jump", "R" + turn, "plain", turn))
    .join("");
  return `<div class="learning-record">
 ${flags.length ? `<div class="note warn"><b>请核对服务用语</b><div class="row wrap">${evidence}</div><p>点轮次回看上下文，在「沟通安抚」中选分。若有误报，请取消「言语攻击」标签。</p></div>` : ""}
 ${examples.length ? `<details><summary>看过示范 · ${examples.length} 次</summary><small>记录查看行为，不代表照用了示范。分数仍根据实际回复评定。</small><div class="row wrap">${examples.map((x) => (x.turn <= s.rev ? btn("jump", "R" + x.turn + " 发送前 · " + E(x.step), "plain", x.turn) : "<small>交卷前 · " + E(x.step) + "</small>")).join("")}</div></details>` : ""}
 </div>`;
}

// A draft check is an explicit local request. Editing invalidates even an in-flight result.
function clearDraftCheck() {
  const result = $("#draft-result");
  if (!result) return;
  result.hidden = true;
  result.replaceChildren();
}
async function draftCheck() {
  const s = active, field = $("#text"), output = $("#draft-result");
  if (!output || !field || !s.desk) return;
  const text = field.value;
  if (!text.trim()) {
    field.focus();
    return notify("先写一句准备回复买家的话。");
  }
  const steps = s.desk.log.length + s.progress.pauses.length;
  const marker = document.createTextNode("正在核对…");
  output.replaceChildren(marker);
  output.hidden = false;
  let result;
  try {
    result = await api("sessions/" + s.session_id + "/draft-check", {
      expected_rev: s.rev, expected_steps: steps, text,
    });
  } catch (e) {
    if (marker.parentNode === output) clearDraftCheck();
    throw e;
  }
  if (marker.parentNode !== output || s !== active || field.value !== text ||
      s.desk.log.length + s.progress.pauses.length !== steps) return;
  output.classList.toggle("attention", !!result.issues.length);
  output.innerHTML = result.issues.map(x =>
    `<p><b>${E(x.issue)}</b>${E(x.tip)}</p>`).join("") ||
    "<p>未发现明显的回执矛盾或结果承诺，请再核对店铺政策。</p>";
  // Python returns code point offsets. textarea selections use UTF-16 units.
  const units = [0];
  for (const char of text) units.push(units[units.length - 1] + char.length);
  result.issues.forEach(({issue, spans}, i) => {
    if (!spans?.length) return;
    let cursor = 0;
    const locate = document.createElement("button");
    locate.type = "button";
    locate.className = "draft-locate";
    locate.textContent = spans.length === 1 ? "定位原句" : "逐句定位 · " + spans.length + " 处";
    locate.setAttribute("aria-label", locate.textContent + " · " + issue);
    locate.onclick = () => {
      if (s !== active || field.value !== text || output.hidden ||
          s.desk.log.length + s.progress.pauses.length !== steps) return clearDraftCheck();
      const [start, end] = spans[cursor];
      field.focus();
      field.setSelectionRange(units[start], units[end]);
      field.scrollIntoView({block:"nearest"});
      if (spans.length > 1) locate.textContent = "下一处 · 已定位 " + (cursor + 1) + " / " + spans.length;
      cursor = (cursor + 1) % spans.length;
    };
    output.children[i].append(locate);
  });
  output.insertAdjacentHTML("beforeend", "<small>本机规则核对 · 未发送给买家，不计分</small>");
  output.scrollIntoView({block:"nearest"});
}
