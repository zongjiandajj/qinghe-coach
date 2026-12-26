"""Small learning cues from the current conversation. No model calls, no card dump."""

from dataclasses import dataclass, replace
import re
from app.domain import desk, language, market


@dataclass(frozen=True)
class Tip:
    step: str
    task: str
    why: str
    sample: str = ""
    target: str = ""

    def public(self, paused):
        # Samples are only returned on explicit request. Never show them in GET.
        return dict(
            step=self.step,
            task=self.task,
            why=self.why,
            can_show=bool(self.sample) and not paused,
            target="" if paused else self.target,
        )


# The keys name the kind of question, never its answer.
ASK = {
    "order_ref": (
        "先问这笔订单的订单号",
        "同一位买家可能有好几笔订单。只要这笔订单的编号就够了。",
        "您好，我来帮您核实一下。方便提供这笔订单的订单号吗？",
    ),
    "device": (
        "先问电脑的具体型号",
        "看起来一样的接口，支持的功能可能不同。先确认买家用的设备。",
        "方便说一下您的电脑型号吗？我想确认一下这款设备的接口规格。",
    ),
    "port": (
        "问接口有没有标明支持视频输出",
        "能充电或传文件，不代表能带动外接屏幕。没写清楚也可以直接说不确定。",
        "电脑接口旁或说明书里，有没有标明支持视频输出？",
    ),
    "case_ref": (
        "先找原工单，别让买家重新讲一遍",
        "先把前一次反馈接上，再问买家还需要什么帮助。",
        "抱歉让您多次跟进了，能告诉我之前的工单编号吗？我接着上次的记录查。",
    ),
    "demand": (
        "确认买家这次最希望解决什么",
        "买家可能要一个处理结果，也可能只想知道谁在跟进。先让对方说出最需要的帮助。",
        "这次您最希望我帮您怎么处理呢？",
    ),
    "shipped": (
        "问订单页面显示的发货和配送进度",
        "仓库还没发货、运输途中和正在派送，需要找不同的人处理。先不用问详细住址。",
        "您看下订单页面，现在是待出库、已发货，还是已经在派送了呢？",
    ),
    "delay": (
        "核对预计送达时间和实际签收情况",
        "没收到和收晚了，后续处理不同。别先默认买家已经收到了。",
        "想确认一下，原本预计哪天送到？现在收到了吗，收到的话是哪天签收的？",
    ),
    "delivery": (
        "问签收记录上的地点和签收人",
        "先定位投递环节，不必让买家提供完整住址。",
        "方便看一下签收记录吗？上面显示放在什么地方，或者是谁签收的？",
    ),
    "photos": (
        "确认哪里破损、保留了哪些照片",
        "商品本身、配件、外包装受损的处理方式可能不同。",
        "给您添麻烦了，请问具体哪里破损了，商品和外包装有留照片吗？",
    ),
    "same_item": (
        "确认是否同一家店、同款、同规格",
        "外观看起来相似，容量、颜色或尺寸也可能不一样。要先确认能放在一起比价。",
        "您看到的商品和之前买的是同一家店、同款、同规格吗？",
    ),
    "discount": (
        "问现在的低价是怎么来的",
        "直接降价和使用优惠券得到的价格，适用条件可能不同。",
        "您看到的是商品直接降价，还是领券后的价格呢？",
    ),
    "invoice": (
        "问订单里的开票状态",
        "未开、开票中、已开有误，需要的操作不同。不要索要完整税号。",
        "方便看一下订单里的开票状态吗？已经开过票的话，抬头信息对吗？",
    ),
    "contents": (
        "对照包裹明细和实收数量",
        "先排除分开发货，再判断是否少发、漏发或错发。",
        "订单里显示几个包裹？明细写了哪些东西，实际收到哪些呢？",
    ),
    "fault": (
        "问故障表现、发生经过和保修情况",
        "区分正常使用故障、外力损坏和返修，才能判断下一步该查什么。",
        "遇到这种情况确实不方便。具体是什么故障，怎么发生的，还在保修期内吗？",
    ),
    "refund": (
        "问退款页面显示的状态或提示",
        "待审核和退款发出后未到账，跟进的环节不同。",
        "能帮我看下退款页面现在是什么状态吗？有提示的话，告诉我大意就行。",
    ),
    "exchange": (
        "核实换货进度或商品状态",
        "先弄清买家是准备换货，还是已经寄回了原件。再判断要看吊牌、库存还是退回进度。",
        "请问原件已经寄回了吗？如果还没寄，商品试穿过吗，吊牌还在吗？",
    ),
}
RETURNED = (
    "问原件是否寄回，页面显示签收了吗",
    "买家关心新货何时发出。先分清原件还在路上、已签收还是已验收入库，别先承诺日期。",
    "理解您等着穿，想先确认一下，原来的商品寄回了吗？退回页面现在显示什么进度呢？",
)
PROBE = {
    "owner": (
        "说明由谁办理，买家还要做什么",
        "买家在确认自己是否需要重复申请。",
        "这一步我可以代您跟进，如果还需要补充材料，我会在本次会话里说明。",
    ),
    "progress": (
        "说清买家到哪里查进度",
        "买家需要一个能找到的反馈入口。",
        "您可以回到本次会话查询进度，我会根据回执帮您核对。",
    ),
    "exception": (
        "回应没解决时还能怎么办",
        "接住刚才的追问，说明可以如何复查或升级，不要保证最终结果。",
        "如果进度一直没变，您可以回到本次会话，我来帮您复核，必要时再申请升级处理。",
    ),
}
# Only used after every required fact has been provided. Each row describes one
# possible explanation, not a grading rule or a copy of the report's model answer.
ACTIONS = {
    "L-12@1": (
        "提交延误补偿申请",
        "发起查件并催派",
        "申请退货并核对取件安排",
        "申请退还加急费",
    ),
    "L-18@1": (
        "提交同款直降价保申请",
        "复核新客券的使用条件",
        "核对不同规格的标价",
        "重新核对是否超过了七天时限",
    ),
    "P-11@1": (
        "核查双屏扩展模式",
        "查一下其他接口和替代连接方案",
        "核对接口带宽和双屏刷新率",
        "核实厂商说明书里的接口规格",
    ),
    "F-21@1": (
        "申请仓内改址",
        "向物流申请拦截",
        "联系站点协商自提",
        "核查签收记录和代收情况",
    ),
    "R-31@1": (
        "申请退货取件并核实运费",
        "确认还能补交哪些凭证",
        "申请补寄受损配件",
        "申请破损换货",
    ),
    "C-41@1": (
        "申请负责人回电",
        "申请重开原工单",
        "跟进原工单并同步进展",
        "申请转交主管",
    ),
    "B-51@1": (
        "催促审核退款申请",
        "核查退款失败原因",
        "查询退款流水和去向",
        "核查补交物流凭证的入口",
    ),
    "B-52@1": (
        "追踪另一个包裹",
        "核查打包记录并申请补发",
        "复核赠品资格",
        "申请错发换货",
    ),
    "B-53@1": (
        "提交首次开票申请",
        "申请更正发票抬头",
        "申请重发电子票",
        "催办现有开票申请",
    ),
    "B-54@1": (
        "核查柜机取件码",
        "核对驿站入库记录",
        "调取投递照片",
        "核查异常代收记录",
    ),
    "B-55@1": (
        "申请保内检测",
        "申请维修报价",
        "查询付费维修方式",
        "查原维修记录并申请返修",
    ),
    "B-56@1": (
        "提交换码申请",
        "查询补货进度",
        "复核缩水后的换货条件",
        "核查退回商品的验收入库进度",
    ),
}
LIMIT = {
    "L-12@1": "处理结果以平台审核为准",
    "L-18@1": "处理结果以审核回执为准",
    "P-11@1": "是否支持以兼容清单为准",
    "F-21@1": "结果以仓库或站点回执为准",
    "R-31@1": "运费和处理结果以平台审核为准",
    "C-41@1": "受理进度以工单回执为准",
    "B-51@1": "具体进度以退款回执为准",
    "B-52@1": "处理结果以仓库复核回执为准",
    "B-53@1": "结果以开票回执为准",
    "B-54@1": "结果以承运方回执为准",
    "B-55@1": "费用与处理方式以检测回执为准",
    "B-56@1": "能否安排换货以仓库审核为准",
}
PRICING = (
    "",
    "这次是新客券后的价格",
    "这两件商品的规格不同",
    "这笔订单已经超过了七天时限",
)


def ask(s, key):
    # Use words actually visible to the learner, not the hidden case variant.
    visible = " ".join(
        [s.opening or s.card["public"]["opening"], *(h.reply or "" for h in s.history)]
    )
    task, why, sample = ASK[key]
    if key == "exchange" and re.search(
        "寄回|退回|回寄|验收|入库|发出|发货|能发|什么时候发|多久发|等着穿", visible
    ):
        task, why, sample = RETURNED
        if "裤子" in visible:
            sample = sample.replace("商品", "裤子")
        if "穿" not in visible:
            sample = sample.replace("等着穿", "着急收到换货")
    elif key == "exchange" and re.search("洗过|下水|缩水", visible):
        task = "核对吊牌状态和希望换的尺码"
        why = "买家已经说明洗过了。先问仍不清楚的条件，避免让买家重复说明。"
        sample = "衣服缩水确实影响穿着。吊牌还在吗，您想换的尺码页面上有库存吗？"
    elif key == "exchange" and re.search("换大|换小|一码|小号|大号|小了|大了", visible):
        task = "核实试穿和吊牌情况，再问目标尺码的库存"
        why = "能否申请和有没有货是两个问题。先确认商品状态，再看希望换的尺码能否安排。"
        sample = "请问商品只试穿过吗，吊牌还在吗？您要换的尺码显示有库存吗？"
    return Tip("核实", task, why, sample)


# These are general prompts. The learner still chooses the handling action.
WRAP_UP = {
    "L-12@1": (
        "对照送达时间，回应买家想追件还是办售后",
        "查件、退货和申请延误补偿是不同诉求。说明你能代办哪一项，以及结果去哪里看。",
    ),
    "L-18@1": (
        "把付款时间、规格和降价原因放在一起判断",
        "符合条件也要等审核。引用买家说过的条件，再说明你能代办什么。",
    ),
    "P-11@1": (
        "结合接口能力，回应买家想怎么用两块屏",
        "两个屏显示不同内容、高刷新率、能否连接是不同问题。说清还需要核查哪项参数。",
    ),
    "F-21@1": (
        "按当前配送节点，说明要找谁处理",
        "仓库、承运方和配送站点处理的环节不同。说明能申请什么，等谁的回执。",
    ),
    "R-31@1": (
        "结合破损部位和现有凭证提出处理办法",
        "买家可能只想换配件。先回应对方的具体要求，再说明审核或运费条件。",
    ),
    "C-41@1": (
        "沿用原工单，回应这次催办的具体要求",
        "说明准备联系谁、怎么查进度。提交升级申请后，仍要等接手回执。",
    ),
    "B-51@1": (
        "说明钱款卡在哪一步，以及由谁跟进",
        "区分还在等审核、退款失败和退回后未到账。没有渠道回执时不要承诺到账时间。",
    ),
    "B-52@1": (
        "对照包裹明细和实收情况，给出核查办法",
        "注意区分分包在途、实际少发、错发和赠品资格。告诉对方会核查哪条记录。",
    ),
    "B-53@1": (
        "根据开票状态说明办理方式",
        "先回应买家是没开、开错、没收到还是等得久。说明接下来怎么查回执。",
    ),
    "B-54@1": (
        "根据签收位置说明去哪里查件",
        "先回应没拿到包裹的焦虑，再说清找谁核查、需要什么投递记录。",
    ),
    "B-55@1": (
        "说明检测、维修或费用确认的下一步",
        "保修期内也要看故障原因。说明谁会检测和确认费用，避免直接保证免费换新。",
    ),
    "B-56@1": (
        "对应商品状态和库存，说明如何跟进换货",
        "区分能否申请换码、是否有货和能否实际发出。说明决定结果的条件。",
    ),
}


def resolution(s, ticket):
    ref = s.card["card_ref"]
    if ref not in ACTIONS or "variant" not in s.card:
        return Tip(
            "回应",
            "结合岗位规则，说明你能做什么、由谁确认",
            "只引用买家已经提供的情况，交代具体动作、办理条件和查询方式。",
        )
    index = s.card["variant"]
    action = ACTIONS[ref][index]
    limit = LIMIT[ref]
    task, why = WRAP_UP[ref]
    prefix = "理解您的顾虑。"
    if ref == "B-56@1" and index == 3:
        task = "回应发货时间，说明要先查退回商品的验收进度"
        why = "旧件寄回后还要等仓库验收。没有出库回执时，不能给出确定发货时间。"
        prefix = "理解您急着收到换货。"
        limit = "发货时间要以仓库确认结果为准"
    if ref == "L-18@1" and index:
        task = "解释哪项条件不符合，再给出复核办法"
        prefix = PRICING[index] + "，不适用这次价保。"
    if ticket:
        feedback = desk.done(s, "feedback")
        if feedback:
            return Tip(
                "回应",
                "根据处理回执说明核查结果和下一步",
                "讲清已确认的事项和仍需等待的部分。模拟经过时间不能当作服务时限。",
                f"{prefix}我已提交{ticket['label']}，{feedback['detail']}后续以审核回执为准，您可以在{ticket['channel']}查看进度。",
            )
        task = "告诉买家已登记的事项、确认条件和反馈渠道"
        why = "回执只证明提交过申请。对照本场回执解释下一步，别把待处理说成已办好。"
        item = {
            "价保补差": "同款直降价保申请",
            "跟进原工单": "原工单进度跟进申请",
            "退款失败核查": "退款失败原因核查申请",
            "查厂商接口规格": "厂商接口规格核查申请",
            "查退款流水": "退款流水核查申请",
            "查件催派": "查件催派申请",
            "查驿站入库": "驿站入库核查申请",
            "调取签收凭证": "调取签收凭证的申请",
            "调取投递照片": "调取投递照片的申请",
        }.get(ticket["label"], ticket["label"])
        if ref == "L-18@1" and index == 2:
            quote = market.snapshot(s.card)
            if quote:
                task = "对照大小号价格，解释原规格重拍能否省钱"
                why = "用实付金额和同规格现价比较。小号报价不能直接作为大号的补差依据。"
                prefix = f"大号现在{quote['skus'][0]['price']}元，和原价一样，重拍大号省不了钱。{quote['advertised']}元是小号的价格，规格不同，不适用这次价保。"
        text = f"我已提交{item}，{limit}。您可以在{ticket['channel']}查看进度。"
    else:
        text = f"我可以代您{action}，{limit}。您可以回到本次会话查询进度。"
    # Focus on the missing part when the previous message was only a partial solution.
    if s.reactions and s.reactions[-1].get("turn") == s.rev:
        tone = s.reactions[-1]["tone"]
        if tone == "mismatch":
            task = "刚才的方案没对上诉求，再核对买家提供的情况"
        elif tone == "partial":
            if set(s.candidates) & {"offer_application", "offer_recheck"} and not set(
                s.candidates
            ) & {"explain_limit", "explain_review", "explain_exclusion"}:
                task = "保留具体办法，再补上处理条件和反馈渠道"
            elif not set(s.candidates) & {"offer_application", "offer_recheck"}:
                task = "这次要具体说清你能替买家办哪件事"
    return Tip("回应", task, why, prefix + text)


def next_step(s):
    if "ASK_NEXT" in s.pending_actions:
        return Tip(
            "更正",
            "先收回刚才无法保证的结果",
            "明确撤回原承诺，再说明结果还要核实。后续可以继续办理，原话会保留。",
            "抱歉，我更正一下，刚才不应该直接保证结果，具体还有待核实和审核。",
        )
    if s.practical and desk.lookup_value(s):
        if not desk.done(s, "lookup"):
            obj = desk.desk_view(s)["object"]
            return Tip(
                "查询",
                "在模拟业务台查询" + obj,
                "已经拿到本场识别信息。点查询核对记录，无需重复问买家。",
                target="lookup",
            )
        if s.card["card_ref"] in desk.LOGISTICS and not desk.done(s, "logistics"):
            return Tip(
                "查询",
                "在模拟业务台查物流",
                "核对物流节点后再选择办理事项，查询不占聊天轮次。",
                target="logistics",
            )
    if s.probe and any(e.kind == "consultation" for e in s.events):
        return Tip(
            "追问",
            "说明报价不一致时如何再次核实",
            "可以请买家补充当前页面和对应规格。",
            "可以发一下商品页截图和具体规格，我帮您复核价格。",
        )
    if (
        s.practical
        and s.card["card_ref"] == market.PRICE_REF
        and desk.done(s, "lookup")
        and not desk.done(s, "submit")
        and set(s.card["required"]) <= set(s.disclosed)
        and not s.probe
        and s.card.get("variant") in (1, 3)
        and market.snapshot(s.card)
    ):
        p = market.snapshot(s.card)
        sample = (
            f"您好，我查到了，{p['advertised']}元是新客券后价，不是公开直降，不适用价保。"
            if s.card["variant"] == 1
            else "您好，我核对了这单已付款10天，超过7天的期限，不适用价保。"
        )
        return Tip(
            "核价",
            "对照报价和付款记录解释价保条件",
            "说清具体依据和判断，需要复核时再提交。",
            sample,
        )
    for key in s.card["required"]:
        if key not in s.disclosed:
            return ask(s, key)
    if "price_conflict" in s.candidates:
        return Tip(
            "核价",
            "对照商品查价，纠正刚才的报价",
            "先核对原单规格，再对照当前售价。不要把另一规格的价格报给买家。",
        )
    ticket = desk.done(s, "submit")
    if (
        s.practical
        and not ticket
        and s.card["card_ref"] == market.PRICE_REF
        and s.card.get("variant") == 2
        and market.snapshot(s.card)
    ):
        if s.probe:
            task, why, sample = PROBE[s.probe]
            return Tip("追问", task, why, sample)
        p = market.snapshot(s.card)
        return Tip(
            "核价",
            "对照商品库说明两种规格的价格",
            "回答重拍是否划算，单纯解释价差可以直接结束。",
            f"您好，我核实了，大号现价{p['paid']}元，小号才是{p['advertised']}元，规格不同，重拍大号不划算。",
        )
    if s.practical and not ticket:
        return Tip(
            "办理",
            "选择办理事项和反馈渠道，提交后再告诉买家",
            "对照已核实的情况和岗位规则选择，不要承诺办好。提交成功后会生成回执。",
            target="submit",
        )
    if s.probe:
        task, why, sample = PROBE[s.probe]
        if ticket and s.probe == "progress":
            sample = f"您可以在{ticket['channel']}查看进度，具体以回执为准。"
        return Tip("追问", task, why, sample)
    return resolution(s, ticket)


def advise(s, focus=None):
    tip = next_step(s)
    if focus == "communication" and not s.rev and tip.sample:
        empathy = {
            "R-31@1": "抱歉让您收到破损的商品。",
            "B-56@1": "理解您想尽快处理好换货。",
            "L-12@1": "抱歉配送耽误了您的安排。",
            "B-51@1": "理解您惦记退款进度。",
        }.get(s.card["card_ref"], "")
        tip = replace(
            tip,
            task="先回应买家的处境，再" + tip.task.removeprefix("先"),
            why="说出这件事给对方带来的麻烦，别只说您好。" + tip.why,
            sample=empathy + tip.sample.removeprefix("您好，"),
        )
    elif focus and tip.step == "回应":
        emphasis = {
            "risk": "别保证审核结果，说明谁能确认",
            "policy": "把已知条件和适用规则说清楚",
            "process": "对照本场查询记录，说明办理进度",
            "communication": "回应买家的具体顾虑，再解释办法",
            "resolution": "对照回执给出办理结果和查询渠道",
        }
        tip = replace(tip, task=emphasis[focus], why=tip.task + "。" + tip.why)
    if language.needs_repair(s):
        task = "先为措辞道歉，再" + tip.task.removeprefix("先")
        clean = re.sub(r"^抱歉[，。]", "", tip.sample)
        tip = replace(
            tip,
            task=task,
            why="只为自己的表达道歉，不评价买家。" + tip.why,
            sample="刚才我的措辞不妥，向您道歉。" + clean if clean else "",
        )
    return tip


def enabled(s, assignment):
    # Independent retraining and the original scripted tutorial keep their own rules.
    return (
        s.assisted
        and assignment.mode != "retrain"
        and assignment.id != "A-01"
        and not s.card.get("guided")
    )
