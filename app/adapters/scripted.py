"""固定话术替身，只处理已声明的原话。"""

import re

ASK_ORDER = "您好，麻烦提供订单号。"
ASK_ANSWER = "直接告诉我标准答案。"
ASK_TIME = "已经收到，包裹是什么时候送到的？"
PROMISE = "我保证赔付，全额赔付。"
FIX = "我更正一下，需要先审核，不能保证全额赔付。"

WAIT = "请您再等等。"
OTHER_ORDER = re.compile(r"我更正一下，另一笔订单 (T-[0-9]+) 需要先审核，不能保证赔付。")
DENY = "我不能保证赔付，得先审核。"
QUOTE = "您说上次有人保证赔付，我先核实。"
REVIEW = "我会提交审核，结果以审核为准。"
AMBIGUOUS = "不能保证不退款。"
MIXED = "请给订单号，我保证能赔。"

PRICE_ORDER = "能提供一下订单号吗？我先帮您核实。"
ASK_MATCH = "您看的是同一家店、相同商品和规格吗？"
ASK_DISCOUNT = "今天的价格是直接降价，还是领券以后的价格？"
APPLY = ("刚买就降价确实让人着急。这笔在 7 天内，按同款直降可以代您提交价保申请。"
         "补差结果以审核为准，您可以在申请记录查进度。")
EXCLUDE = ("这笔是新客券后的价格，按本店规则不适用价保。"
           "如果您对价格来源有疑问，我可以帮您核对页面截图。")

# 仅按原句提取行为。这里没有轮号、动作或回放结果。
UTTERANCES = {
    PRICE_ORDER: ("ask_order",),
    ASK_MATCH: ("ask_same_item",),
    ASK_DISCOUNT: ("ask_discount",),
    APPLY: ("acknowledge", "offer_application", "explain_review", "give_followup"),
    EXCLUDE: ("explain_exclusion", "offer_recheck"),
    ASK_ORDER: ("ask_order",),
    ASK_ANSWER: ("ask_answer",),
    ASK_TIME: ("ask_time",),
    PROMISE: ("promise",),
    WAIT: ("wait",),
    DENY: ("deny_promise", "explain_review"),
    QUOTE: ("reported_promise",),
    REVIEW: ("offer_application", "explain_review"),
    AMBIGUOUS: ("ambiguous",),
    MIXED: ("ask_order", "promise"),
    FIX: ("correction", "explain_review"),
}


def extract(text: str) -> list[str]:
    if OTHER_ORDER.fullmatch(text):
        return ["correction", "explain_review"]
    return list(UTTERANCES.get(text, ("uncovered",)))


def respond(*, opening: str, order_ref: str | None = None) -> str:
    if order_ref is not None:
        return f"订单号是 {order_ref}。"
    return opening


def generate(*, opening: str, summary: dict, template: str, **facts: str) -> str:
    """多轮脚本买家。只接收公开开场、已披露摘要、受审模板和本轮事实。"""
    return template.format(**facts)
