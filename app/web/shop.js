// Read-only catalogue and estimate. Only explicit desk actions change the case.
function pricePanel(m, editable) {
  if (!m) return "";
  const skuRows = m.skus
    .map((sku) => {
      const original = sku.code === m.original;
      const content = `<span>${E(sku.name)}${original ? " · 原单" : ""}</span><b>¥${sku.price}</b><small>${E(sku.offer)} · 库存 ${sku.stock}</small>`;
      return editable && m.skus.length > 1
        ? `<button type="button" data-sku="${E(sku.code)}" aria-pressed="${original}">${content}</button>`
        : `<div>${content}</div>`;
    })
    .join("");
  return `<section class="work-section shop-price">
    <div class="work-row"><b>商品查价</b><small>模拟商品库 · 本场有效</small></div>
    <div class="shop-options" role="group" aria-label="在售规格">${skuRows}</div>
    ${editable ? '<p class="sku-ref"></p>' : ""}
    ${recordRows(m.checks)}
    ${
      editable
        ? `<details class="shop-estimate"><summary>算一算 · 退掉重拍划算吗？</summary>
    <label>预计自付运费等费用（元）<input type="number" step="0.01" min="0" max="99999" value="0" inputmode="decimal" aria-label="预计额外费用"></label>
    <output aria-live="polite"></output><small>假设原单可全额退款。此处只估算商品和费用差额，实际退货资格、库存与成交价以办理时为准。</small></details>`
        : ""
    }
    </section>`;
}

function bindPrices(s) {
  const panel = $(".shop-price");
  const m = s.desk?.market;
  const input = panel?.querySelector("input");
  if (!input || !m) return;
  let selected = m.skus.find((x) => x.code === m.original);
  const output = panel.querySelector("output");
  const estimate = () => {
    if (!input.value || !input.validity.valid) {
      output.textContent = "请输入 0 至 99999 元，最多两位小数。";
      return;
    }
    const extra = Math.round(input.valueAsNumber * 100);
    const diff = (m.paid - selected.price) * 100 - extra;
    const same = selected.code === m.original;
    const impact =
      diff === 0
        ? "不省钱"
        : (diff > 0 ? "少花" : "多花") +
          " ¥" +
          (Math.abs(diff) / 100).toFixed(2);
    output.textContent = `原单 ¥${m.paid} − ${selected.name} ¥${selected.price} − 费用 ¥${(extra / 100).toFixed(2)}。${same ? "重拍同规格" : "换成其他规格"}${impact}。${same ? "" : "规格不同，不能用于原单补差。"}`;
  };
  const select = (sku) => {
    selected = sku;
    for (const el of panel.querySelectorAll("[data-sku]"))
      el.setAttribute("aria-pressed", String(el.dataset.sku === sku.code));
    panel.querySelector(".sku-ref").textContent =
      sku.code +
      " · " +
      (sku.code === m.original ? "与原单规格一致" : "规格不同，不能跨规格比价");
    estimate();
  };
  panel.addEventListener("click", (e) => {
    const button = e.target.closest("[data-sku]");
    if (button) select(m.skus.find((x) => x.code === button.dataset.sku));
  });
  input.addEventListener("input", estimate);
  select(selected);
}

function ticketControls(d) {
  const has = (k) => d.log.some((op) => op.kind === k);
  const accepted = has("receive"),
    replied = has("feedback");
  const follow = has("follow") ? "" : btn("desk", "登记跟进", "", "follow");
  const escalate =
    has("escalate") || d.receipt["办理事项"] === "申请主管升级"
      ? ""
      : btn("desk", "申请升级", "", "escalate");
  return `<div class="work-tail ticket-steps">
    ${!accepted && (follow || escalate) ? `<div class="row wrap">${follow}${escalate}</div>` : ""}
    ${replied ? `<b>已收到模拟回执</b>` : btn("desk", accepted ? "模拟推进 15 分钟 · 查看回执" : "模拟推进 5 分钟 · 查看接单", "primary", accepted ? "feedback" : "receive")}
    <small>${replied ? "请回到聊天中向买家说明结果。" : "推进仅用于演练，不占轮次。模拟时间不能作为给买家的承诺。"} </small>
    <details class="service-track" ${replied ? "open" : ""}><summary>工单轨迹 · ${d.timeline.length} 条</summary>
    ${d.timeline.map((row) => `<div><small>${row.minute ? "提交后 " + row.minute + " 分钟" : "提交时"} · ${E(row.title)}</small><p>${E(row.text)}</p></div>`).join("")}</details>
    </div>`;
}
