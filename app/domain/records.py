"""Read-only projections of simulated records. No lookup writes or model calls."""

from app.domain import market

# Original order lines belong to the shop. Buyer observations are separate.
# Keep these in the same order as the built-in casebook, never export the table.
ORDER_LINES = {
    "L-12@1": ("生日礼物", "猫粮", "活动装饰套装", "加急配送订单"),
    "L-18@1": ("电饭锅 · 3 升", "耳机", "收纳箱 · 大号", "商品名称未记录"),
    "R-31@1": ("水杯", "花瓶", "保温杯", "台灯"),
    "B-52@1": ("茶具套装 · 杯子、茶壶", "毛巾 · 4 条", "活动商品", "耳机 · 含充电线"),
    "B-55@1": ("蓝牙音箱", "耳机", "键盘", "投影仪"),
    "B-56@1": ("鞋子", "外套", "衬衫", "裤子"),
}
BUYER_FIELDS = {
    "same_item": "比价规格",
    "discount": "优惠来源",
    "demand": "本次诉求",
    "contents": "实收情况",
    "fault": "故障描述",
    "exchange": "商品情况",
    "photos": "留存凭证",
    "port": "接口说明",
}


def price_rows(card, known):
    data = market.snapshot(card)
    if not data:
        return {"商品报价": "历史数据不全，请补充商品页凭证"}, {}
    rows = {
        "实付金额": f"¥{data['paid']}",
        "购买时间": f"{data['paid_days']} 天前 · 模拟",
    }
    if len(data["skus"]) > 1:
        rows["大号现价"] = f"¥{data['skus'][0]['price']} · 模拟商品库"
    comparison = {}
    if "same_item" in known:
        price = "¥" + str(data["advertised"])
        if "小号" in known["same_item"]:
            comparison["页面报价"] = "小号 · " + price
        else:
            comparison["比价金额"] = price
    return rows, comparison


def lookup_view(s, identifier):
    """Reconstruct old lookups too. Never promote a buyer claim into a shop fact."""
    card = s.card
    ref = card["card_ref"]
    index = card["variant"]
    known = {k: card["hidden"][k] for k in s.disclosed if k in card["hidden"]}
    rows = {"订单号": identifier}
    comparison = {}
    if ref in ORDER_LINES:
        rows["商品"] = ORDER_LINES[ref][index]
    if ref == "L-18@1":
        amounts, comparison = price_rows(card, known)
        rows.update(amounts)
    elif ref == "P-11@1":
        rows = {
            "电脑型号": identifier,
            "咨询商品": "双屏扩展坞",
            "兼容验证": "暂无实测结论",
        }
    elif ref == "C-41@1":
        rows = {
            "原工单": identifier,
            "工单状态": known.get("case_ref", "未同步")
            .split(identifier)[-1]
            .strip(" ，。")
            .removeprefix("显示"),
        }
    elif ref in {"B-51@1", "B-53@1"}:
        field = "refund" if ref == "B-51@1" else "invoice"
        rows["退款记录" if field == "refund" else "开票记录"] = known.get(
            field, "未同步"
        )
    elif ref == "B-52@1":
        rows["发货清单"] = (
            "2 个包裹 · 分开发货",
            "1 个包裹",
            "1 个包裹 · 未列赠品",
            "1 个包裹",
        )[index]
    elif ref == "B-56@1":
        rows["库存 / 退回"] = ("大一码有货", "小号无货", "大号有货", "退回件待验收")[
            index
        ]
    elif ref == "B-55@1":
        rows["保修档案"] = (
            "保修期内",
            "保修期内",
            "已过保 1 个月",
            "保修期内 · 有维修记录",
        )[index]
    elif ref == "F-21@1":
        rows.update({"身份校验": "已通过", "配送方式": "快递配送"})
    elif ref == "B-54@1":
        rows["配送状态"] = "已签收"
    elif ref == "R-31@1":
        rows["售后类型"] = "商品破损"
    if ref in {"L-12@1", "F-21@1", "B-54@1"}:
        rows["物流记录"] = (
            "见下方轨迹"
            if any(op["kind"] == "logistics" for op in s.operations)
            else "待查询"
        )
    for key, label in BUYER_FIELDS.items():
        if key in known:
            comparison[label] = known[key]
    return dict(fields=rows, buyer=comparison)


def receipt_view(ticket, followed, escalated, accepted, feedback):
    status = "已登记，待处理"
    if escalated or ticket["label"] == "申请主管升级":
        status = "已申请升级，待主管确认"
    if accepted:
        status = "已接单 · 处理中"
    if feedback:
        status = "已回复 · 请向买家反馈"
    return {
        "工单编号": ticket["ticket"],
        "办理事项": ticket["label"],
        "当前进度": status,
        "反馈渠道": ticket["channel"],
        "进度提醒": "已登记进度提醒" if followed else "未登记",
        **({"处理人": accepted["owner"]} if accepted else {}),
        "处理结果": feedback["detail"] if feedback else "尚无回执 · 可模拟推进进度",
    }
