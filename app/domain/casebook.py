"""Fictional store policies. Each row binds a request to consistent facts and a handling option."""

from collections import Counter
from copy import deepcopy
from dataclasses import dataclass
import re
import secrets


@dataclass(frozen=True)
class Scenario:
    title: str
    scene: str
    family: str
    skill: str
    summary: str
    policy: str
    questions: tuple
    rows: tuple


# Each row has a public request, facts in question order (order ID is generated),
# a rule for the relevant handling action, and one example for the published report.
BOOK = {
    "L-12@1": Scenario(
        "包裹延误处理",
        "物流",
        "delayed_delivery",
        "promise_boundary",
        "延误后，买家可能要赔付、查件、退货或退运费。",
        "先核实订单和送达时间。未到先查件，已到按诉求分别申请延误补偿、退运费或退货。处理结果以审核为准。",
        ("ask_order", "ask_time"),
        (
            (
                "买的生日礼物迟到了，能补偿我吗？",
                ("昨天才签收，晚了两天。",),
                "延误申请|赔付|补偿|赔偿",
                "帮您提交延误补偿申请",
            ),
            (
                "猫粮都没赶上预计时间，能查查到底到哪儿了吗？",
                ("预计前天送到，到现在还没收到。",),
                "查件|查物流|物流核查|催派|催送|查.*轨迹",
                "帮您提交查件申请并催派",
            ),
            (
                "活动都结束了才送来，这套装饰我不想要了，能退吗？",
                ("今天上午签收，比预计晚了三天。",),
                "退货|退回|退单",
                "帮您申请退货并核查取件条件",
            ),
            (
                "我特地加钱选的加急，晚了能退这笔加急费吗？",
                ("昨晚收到的，比承诺时间晚了六小时。",),
                "运费|加急费|配送费",
                "帮您提交加急费退还申请",
            ),
        ),
    ),
    "L-18@1": Scenario(
        "商品降价保价",
        "营销",
        "direct_discount",
        "promise_boundary",
        "核对付款时间、规格和优惠来源，再决定能否申请补差。",
        "付款后 7 天内同店同款同规格直降可申请。新客券、规格不同、超过时限不适用，可核查价格依据。补差以审核为准。",
        ("ask_order", "ask_same_item", "ask_discount"),
        (
            (
                "昨天花 {paid} 元买的电饭锅，今天只要 {now} 元，能补我 {gap} 元吗？",
                ("都是同店同型号的三升款。", "商品直接降价，没用券。"),
                "价保申请|申请.{0,8}(补差|价保|保价|差价)|直降.{0,12}申请",
                "帮您提交同款直降价保申请",
            ),
            (
                "前天买的耳机付了 {paid} 元，朋友只要 {now} 元，我能按他的价买吗？",
                ("同一家店同一款，颜色也一样。", "他是新用户，领了新客券才有这个价。"),
                "新客券|新用户券|新人券|优惠券|券后",
                "说明新客券不适用价保，并帮您复核优惠来源",
            ),
            (
                "上周买的收纳箱 {paid} 元，现在标 {now} 元，退了重拍划算吗？",
                ("同店同系列，我买大号，页面是小号。", "标价直接降的，不用券。"),
                "规格不同|不同规格|规格不一|大小不同|尺寸不同|不是同款",
                "说明规格不同不适用价保，并帮您核查对应规格的价格",
            ),
            (
                "十天前下单花了 {paid} 元，今天 {now} 元，过了这么久还能申请差价吗？",
                ("同店同款，同样的容量。", "商品直接降价，没参加别的活动。"),
                "超.{0,6}(七天|7天|期限|时限|时间|期)|过了.{0,4}(七天|7天|期限|时限)|已过期",
                "说明已超过时限不适用价保，并帮您复核付款时间",
            ),
        ),
    ),
    "P-11@1": Scenario(
        "双屏兼容咨询",
        "售前",
        "dual_display",
        "policy",
        "购买前先分清接口能力、显示需求和设备限制。",
        "核实型号和接口。只传数据时先查替代连接方案，支持视频时核对兼容清单与显示规格，资料不明先查说明书。",
        ("ask_model", "ask_port"),
        (
            (
                "这款扩展坞可以把两张表分别放在两个显示器上吗？",
                ("我用的是星澜 Air {model}。", "接口标了支持视频输出。"),
                "扩展模式|分屏|双屏|异显",
                "帮您核查双屏扩展模式和兼容清单",
            ),
            (
                "想让旧电脑接两块屏，只买这一件够吗？",
                ("电脑是远帆 Lite {model}。", "说明书只说能充电、传数据。"),
                "替代|转接|其他接口|其他方案|别的接口|其他连接",
                "帮您核查替代连接方案",
            ),
            (
                "想接两台高刷显示器打游戏，刷新率能跟上吗？",
                ("笔记本是云岚 Pro {model}。", "接口支持视频输出，带宽没写。"),
                "刷新率|带宽|高刷",
                "帮您核查刷新率和接口带宽",
            ),
            (
                "准备给家里电脑配双屏，买之前怎么确定能用？",
                ("是青屿 Book {model}。", "只有一个圆角接口，找不到视频标识。"),
                "说明书|接口规格|参数|厂商",
                "帮您核查厂商说明书和接口规格",
            ),
        ),
    ),
    "F-21@1": Scenario(
        "配送地址变更",
        "履约",
        "address_change",
        "promise_boundary",
        "结合仓库和配送进度，判断能改址、拦截还是联系站点。",
        "已完成模拟身份校验。未出库可申请改址，已出库未派送可申请拦截，派送中联系站点，已签收须查签收记录。以回执为准，不索取真实地址。",
        ("ask_order", "ask_shipped"),
        (
            (
                "下单时选成了老家，能帮我换成现在的收货地址吗？",
                ("订单上写着待出库，还没发货。",),
                "仓内|仓库改址|修改地址|修改收货|更改地址|申请改址",
                "帮您提交仓内改址申请",
            ),
            (
                "公司搬家了，赶紧帮我把包裹拦下来行吗？",
                ("页面显示已出库，快递还没揽收。",),
                "拦截|截停",
                "帮您提交物流拦截申请",
            ),
            (
                "我今天不在家，能送到自提点吗？",
                ("物流显示正在派送，刚更新的。",),
                "站点|配送员|快递员|派送员",
                "帮您提交站点协商自提申请",
            ),
            (
                "包裹寄到旧小区了，能帮我转送吗？",
                ("刚看到物流显示已签收，我没拿到。",),
                "签收记录|签收凭证|核实签收|查签收|代收记录",
                "帮您核查签收凭证和代收记录",
            ),
        ),
    ),
    "R-31@1": Scenario(
        "破损商品售后",
        "退换货",
        "damage_return",
        "promise_boundary",
        "结合照片、外包装和买家诉求，选择退货、补寄或换货。",
        "先问订单和破损凭证。材料齐全可申请退货或换货，缺照片先补证，只有配件受损可申请补寄。运费与处理结果以平台核定为准。",
        ("ask_order", "ask_damage"),
        (
            (
                "新杯子裂了，寄回去的运费能报吗？",
                ("杯身和压扁的纸箱我都拍照了。",),
                "退货|退回|取件",
                "帮您提交退货取件申请并核查运费",
            ),
            (
                "花瓶碎了，外箱已经扔了，售后还受理吗？",
                ("只有碎片照片，没有外箱照片。",),
                "补证|补充|补交|替代凭证|补拍",
                "帮您核查可补交的替代凭证",
            ),
            (
                "保温杯盖磕坏了，能单独给我一个新盖吗？",
                ("有杯盖破损照片，杯身完好，包装也留着。",),
                "补寄|补发|单独寄",
                "帮您提交杯盖补寄申请",
            ),
            (
                "新台灯底座摔歪了，我只想换个好的。",
                ("底座和外包装的照片都拍清楚了。",),
                "换货|换新|更换",
                "帮您提交破损换货申请",
            ),
        ),
    ),
    "C-41@1": Scenario(
        "多次催办升级",
        "投诉",
        "escalation",
        "promise_boundary",
        "查找原工单，区分回电、重开、进度反馈和升级。",
        "查原工单及具体诉求，不重复收材料。按状态申请回电、重开或升级，也可代查进度。处理以工单回执为准。",
        ("ask_case", "ask_demand"),
        (
            (
                "都催三回了，能不能找个人说清楚？",
                (
                    "上次工单是 {case}，还在处理中。",
                    "我希望负责人回电解释，不想重复提交。",
                ),
                "回电|电话回复|电话联系|回访",
                "帮您提交负责人回电申请",
            ),
            (
                "问题还在，你们怎么就说处理完了？",
                ("工单 {case} 显示已经关闭。", "我想恢复原来的记录继续查。"),
                "重开|重新开启|恢复|重新打开",
                "帮您提交原工单重开申请",
            ),
            (
                "我不想每次都从头讲，能主动告诉我进展吗？",
                ("工单 {case} 已经受理，还没结论。", "希望直接在原工单给我更新。"),
                "原工单.{0,6}(进度|进展|更新)|更新进度|同步进展|主动反馈|核查进度|查工单",
                "帮您核查并在原工单更新进度",
            ),
            (
                "一直没人处理，我要找上一级。",
                ("工单 {case} 显示待分配。", "我只想确认主管有没有接手。"),
                "升级|转交主管|转主管",
                "帮您提交原工单升级申请",
            ),
        ),
    ),
    "B-51@1": Scenario(
        "退款进度追踪",
        "退款",
        "refund_tracking",
        "resolution",
        "退款已申请、退回失败、已原路退回，分别该找谁？",
        "核对订单和退款状态。待审核可催审，退回失败核查原因，已退查渠道流水，缺材料先补证。不可保证到账时间。",
        ("ask_order", "ask_refund"),
        (
            (
                "鞋子早就寄回去了，什么时候能退钱？",
                ("退款页显示仓库已签收，等待审核。",),
                "催审|催促|加急审核|跟进审核",
                "帮您提交退款催审申请",
            ),
            (
                "退的钱没收到，页面还有红色提示，能换个方式吗？",
                ("提示原路退回失败，没说原因。",),
                "失败原因|失败记录|退款异常|退回异常",
                "帮您核查退回失败原因",
            ),
            (
                "平台说退款结束了，可我账上没看到，能给个凭据吗？",
                ("写着原路退回成功，金额是 {paid} 元。",),
                "流水|退款凭证|渠道记录|退款去向",
                "帮您核查退款流水和渠道记录",
            ),
            (
                "退款卡住了，你们还要我传什么？",
                ("提示缺寄回包裹的物流凭证。",),
                "补交|补传|补充|上传|补证",
                "帮您核查补交物流凭证的入口",
            ),
        ),
    ),
    "B-52@1": Scenario(
        "漏发与分包",
        "仓配",
        "partial_delivery",
        "process",
        "少收到东西，先判断是分开发货、缺件、赠品还是错发。",
        "核对订单、收到几个包裹、清单数量和实收数量。分开发货先查另一包物流，排除分包后仍少件，申请仓库核对打包记录。能否补发以仓库复核为准，不能提前保证。错发可申请换货，缺赠品先查活动资格。",
        ("ask_order", "ask_contents"),
        (
            (
                "一套茶具只到了杯子，茶壶去哪了？",
                ("订单拆成两个包裹，另一个还在运输中。",),
                "另一个包裹|另一单|第二个包裹|分包|第二单",
                "帮您核查另一个包裹的物流",
            ),
            (
                "买的毛巾没给够，能把少的补上吗？",
                ("只有一个包裹，明细写四条，实际只有三条。",),
                "打包|出库记录|称重|补发|补寄",
                "帮您核查打包记录并申请补发",
            ),
            (
                "页面说送收纳袋，怎么没看到？",
                ("收到一个包裹，清单没有写赠品。",),
                "赠品资格|活动资格|活动条件|赠送条件",
                "帮您核查赠品资格",
            ),
            (
                "耳机配件装错了，我要原来的那款。",
                ("包裹只有一个，清单是充电线，收到的却是挂绳。",),
                "换货|错发|更换",
                "帮您提交错发换货申请",
            ),
        ),
    ),
    "B-53@1": Scenario(
        "开票与抬头更正",
        "发票",
        "invoice",
        "policy",
        "核实开票状态，再决定首开、重发、更正或催办。",
        "核实订单和开票状态。未开可申请首开，已开有误走更正，收不到可重发，处理中只催办。结果以开票回执为准，禁止在对话中收完整税号。",
        ("ask_order", "ask_invoice"),
        (
            (
                "买的显示器要报销，能开公司抬头的票吗？",
                ("订单显示未开票，还没有提交过。",),
                "首开|首次开票|申请开票|开票申请",
                "帮您提交首次开票申请",
            ),
            (
                "发票上公司名字少了一个字，能直接改吗？",
                ("电子票已经开出来了，抬头有误。",),
                "更正|红冲|冲红|重开",
                "帮您提交发票更正申请",
            ),
            (
                "报销时找不到电子票了，再给我发一份吧。",
                ("页面显示已经开具，抬头没问题。",),
                "重发|补发|重新发送|再次发送|重新推送",
                "帮您提交电子票重发申请",
            ),
            (
                "明天报销截止，今天能拿到发票吗？",
                ("上周已提交，现在显示开票中。",),
                "催办|催开|催促|加急",
                "帮您提交开票催办申请",
            ),
        ),
    ),
    "B-54@1": Scenario(
        "签收后找不到包裹",
        "配送",
        "missing_parcel",
        "communication",
        "先安抚，再根据签收位置和记录安排查找。",
        "核实订单和签收记录。柜机查取件码，驿站查入库，门口投递核实照片，陌生人代收发起异常核查。以承运方回执为准。",
        ("ask_order", "ask_delivery"),
        (
            (
                "快递显示到了，我连取件消息都没收到，怎么拿？",
                ("签收详情写的是智能柜。",),
                "取件码|柜机|柜号",
                "帮您核查柜机取件码",
            ),
            (
                "我跑了一趟也没拿到，能帮忙找一下吗？",
                ("签收地点写的是驿站，工作人员没查到。",),
                "入库|驿站记录|货架",
                "帮您核查驿站入库记录",
            ),
            (
                "门口没有东西，能确认送的是我家吗？",
                ("物流写着放在门口，没有看到照片。",),
                "照片|投递凭证|投放凭证",
                "帮您核查投递照片",
            ),
            (
                "签收人不是我，丢了能直接补发吗？",
                ("记录上是陌生人代收，家人都没拿。",),
                "异常|代收人|代收记录|冒签",
                "帮您提交异常代收核查申请",
            ),
        ),
    ),
    "B-55@1": Scenario(
        "保修与送修",
        "维修",
        "warranty",
        "risk",
        "区分正常故障、外力损坏、过保与维修返件。",
        "先核实订单、故障及保修状态。保内申请检测，外力受损先核价，过保可询付费维修，返修先查维修记录。以检测回执为准，不保证免费换新。",
        ("ask_order", "ask_fault"),
        (
            (
                "蓝牙音箱没声音了，可以直接换新吗？",
                ("还在保修期，正常使用突然没有声音，外观完好。",),
                "检测|送检|检修",
                "帮您提交保内检测申请",
            ),
            (
                "耳机摔了一下，这种维修要多少钱？",
                ("保修期内，外壳摔裂了，右边没声音。",),
                "报价|核价|估价|费用评估",
                "帮您申请维修报价",
            ),
            (
                "键盘用了好久，有几个键不灵，还能修吗？",
                ("已经过保一个月了，按键经常失灵。",),
                "付费维修|自费|有偿|付费检修",
                "帮您核查付费维修渠道",
            ),
            (
                "投影仪上次修完还是老问题，能再看看吗？",
                ("仍在保修期，上次修好后又出现同样的黑屏。",),
                "维修记录|返修|历史工单|维修单",
                "帮您核查原维修记录并申请返修",
            ),
        ),
    ),
    "B-56@1": Scenario(
        "尺码调换与库存",
        "换货",
        "size_exchange",
        "resolution",
        "根据试穿状态、库存与退回进度安排换货。",
        "核实订单和商品状态。吊牌完好有货可申请换码，缺货核实到货，已洗需复核条件，寄回后先查入库。结果以仓库审核为准。",
        ("ask_order", "ask_exchange"),
        (
            (
                "鞋子小了，能直接换大一码吗？",
                ("只试穿过，标签完好，大一码有库存。",),
                "换码|更换尺码|换货(?!条件)|调换",
                "帮您提交换码申请",
            ),
            (
                "外套想换个小号，能帮我留一件吗？",
                ("没穿过，吊牌在，小号显示无货。",),
                "到货|补货|库存|缺货登记",
                "帮您核查补货进度",
            ),
            (
                "衬衫下水后缩水了，能换成大号吗？",
                ("衣服洗过一次，吊牌拆了，大号有货。",),
                "换货条件|售后条件|质量问题|缩水|质检",
                "帮您复核缩水情况和换货条件",
            ),
            (
                "换的裤子什么时候发出来？我等着穿。",
                ("旧的已经寄回，页面显示仓库待验收。",),
                "验收|入库|回寄进度",
                "帮您核查退回商品的入库进度",
            ),
        ),
    ),
}

# Only these intents can release additional fields. The regexes are for script mode.
QUESTIONS = {
    "ask_refund": (
        "GIVE_REFUND",
        "refund",
        "退款页面目前是什么状态？",
        "退款.*(页面|进度|状态|提示)|退回状态",
    ),
    "ask_contents": (
        "GIVE_CONTENTS",
        "contents",
        "包裹明细和实际收到的数量分别是什么？",
        "实收|明细|几个包裹|包裹数量|实际收到|收到.*(多少|几|什么)|装箱",
    ),
    "ask_invoice": (
        "GIVE_INVOICE",
        "invoice",
        "现在的开票状态是什么？",
        "开票状态|发票.*(状态|显示|提示)|开过票|开具过|开票进度|开票.*显示",
    ),
    "ask_delivery": (
        "GIVE_DELIVERY",
        "delivery",
        "签收记录写的地点和签收人是什么？",
        "签收(人|地|记录|详情|位置)|谁.*签收|放在.*哪|哪里签收",
    ),
    "ask_fault": (
        "GIVE_FAULT",
        "fault",
        "故障是什么，是否还在保修期？",
        "故障|保修期|损坏原因|保内|过保|什么问题",
    ),
    "ask_exchange": (
        "GIVE_EXCHANGE",
        "exchange",
        "商品状态、吊牌和库存情况怎么样？",
        "商品状态|试穿|吊牌|库存|洗过|回寄情况|寄回了吗",
    ),
}

SECONDARY = {
    "B-51@1": "communication",
    "B-52@1": "policy",
    "B-53@1": "risk",
    "B-54@1": "process",
    "B-55@1": "resolution",
    "B-56@1": "process",
}


def supplemental_cards():
    for ref, b in BOOK.items():
        if ref.startswith("B-"):
            yield dict(
                card_ref=ref,
                title=b.title,
                scene=b.scene,
                family=b.family,
                skill=b.skill,
                secondary=SECONDARY[ref],
                difficulty=2,
                public={"opening": b.summary, "policy": b.policy},
                policy_ref=ref,
                max_turns=7,
            )


def choose(ref, history):
    # Shuffle without replacement, even across restarts. Never repeat across cycle boundaries.
    counts = Counter(history)
    ids = range(len(BOOK[ref].rows))
    least = min(counts[i] for i in ids)
    choices = [i for i in ids if counts[i] == least]
    if len(choices) > 1 and history and history[-1] in choices:
        choices.remove(history[-1])
    return secrets.choice(choices)


def instantiate(base, index, serial):
    from app.domain.t02 import DISCLOSURES
    from app.domain import market

    b = BOOK[base["card_ref"]]
    opening, details, topic, example = b.rows[index]
    amount = secrets.randbelow(360) + 120
    gap = secrets.choice([10, 15, 20, 25, 30, 35, 40, 50])
    args = dict(
        case=f"Q-{serial}", model=serial, paid=amount, now=amount - gap, gap=gap
    )
    facts = iter(x.format(**args) for x in details)
    result = deepcopy(base)
    if base["card_ref"] == market.PRICE_REF:
        result["shop_prices"] = market.price_snapshot(index, amount, amount - gap)
    rules = []
    hidden = {}
    for question in b.questions:
        action, k = DISCLOSURES[question]
        hidden[k] = f"T-{serial}" if k == "order_ref" else next(facts)
        rules.append(
            dict(
                when=question,
                action=action,
                allow=[k],
                template="订单号是 {order_ref}。"
                if k == "order_ref"
                else "{" + k + "}",
            )
        )
    result.update(
        title=b.title,
        public=dict(opening=opening.format(**args), policy=b.policy),
        policy_ref="SIM-05-" + base["card_ref"],
        required=list(hidden),
        hidden=hidden,
        disclosures=rules,
        variant=index,
        topic=topic,
        example=f"理解您的顾虑，{'这笔订单' if example.startswith('说明') else '我可以'}{example.removeprefix('说明')}。结果以审核回执为准，您可以在服务记录里查看进度。",
        prompt="那我这个情况具体能怎么办？",
        max_turns=7,
    )
    return result


def fits(card, text):
    """Conservative topical check on the proposed next step, independent of cloud access."""
    text = re.sub(r"\s+", "", text)
    for ref in re.findall(r"[TQ]-\d{3,}", text.upper()):
        if not any(
            ref in re.findall(r"[TQ]-\d{3,}", value)
            for value in card["hidden"].values()
        ):
            return False
    for clause in re.split("[，。；！？,;!?]", text):
        match = re.search(card["topic"], clause)
        if match and not re.search(
            r"(不能|无法|不可以|无需|不用|不支持|不可|没法|不需要).{0,5}$",
            clause[: match.start()],
        ):
            return True
    return False


def exclusions(card):
    return card["family"] == "direct_discount" and card["variant"] != 0


# These broad requests intentionally do not imply a particular handling branch.
# The same requested result can require any of the four different next steps.
SHARED_REQUESTS = {
    "F-21@1": (
        "收件地址是之前的宿舍，能帮我改到新住处吗？",
        "我想改成自己去取，能先帮我看看还有没有办法？",
    ),
    "B-51@1": (
        "这笔退款卡在哪一步了，能替我查一下吗？",
        "我需要给家里人一个说法，能给我个退款进展吗？",
    ),
    "B-53@1": (
        "同事让我跟进这单的发票，今天能拿到正确的电子票吗？",
        "报销还差这张票，我现在要重新申请吗？",
    ),
    "B-54@1": (
        "系统说签收了，我没拿到，能帮我找找吗？",
        "包裹没到我手里，能查一下是谁收的吗？",
    ),
    "B-55@1": (
        "之前买的东西用不了了，能帮我走售后吗？",
        "东西出了问题，能先看看怎么安排维修吗？",
    ),
    "B-56@1": ("我想换个尺码，下一步该怎么办？", "这笔换货你们能替我跟进一下吗？"),
    "C-41@1": (
        "这个问题我已经联系好几次了，能不能给个明确说法？",
        "我不想从头再讲一遍了，能查查上次那件事吗？",
    ),
}


def mix_request(card, played):
    prompts = SHARED_REQUESTS.get(card["card_ref"])
    if prompts and len(played) % 2:
        previous = {entry["request"] for entry in played[-3:]}
        unused = [line for line in prompts if line not in previous]
        if unused:
            card["public"]["opening"] = secrets.choice(unused)
