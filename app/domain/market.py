"""Local shop catalogue. All monetary values in these exercises are whole yuan."""

import re
import unicodedata
from decimal import Decimal

from app.domain.clauses import statements

PRICE_REF = "L-18@1"


def price_snapshot(index, paid, advertised):
    """A quote belongs to one SKU and promotion, not to the entire product."""
    # In the size case the original SKU stayed at its original price. Only the
    # smaller size is on sale. A newcomer voucher isn't a public markdown.
    original = ("3 升款", "原单同色款", "大号", "原单同容量款")[index]
    current = paid if index in (1, 2) else advertised
    skus = [
        dict(
            code=("QH-RICE-3L", "QH-AUDIO-01", "QH-BOX-L", "QH-CAP-01")[index],
            name=original,
            price=current,
            stock=(24, 8, 12, 16)[index],
            offer="商品直降" if current < paid else "日常售价",
        )
    ]
    if index == 2:
        skus.append(
            dict(
                code="QH-BOX-S",
                name="小号",
                price=advertised,
                stock=32,
                offer="商品直降",
            )
        )
    return dict(
        paid=paid,
        advertised=advertised,
        paid_days=(1, 2, 6, 10)[index],
        original=skus[0]["code"],
        skus=skus,
    )


def snapshot(card):
    if card["card_ref"] != PRICE_REF:
        return None
    if "shop_prices" in card:
        return card["shop_prices"]
    # Older sessions only kept the canonical opening. Never parse a model
    # paraphrase or a learner's message as an order or price feed.
    amounts = re.findall(r"(\d+)\s*元", card["public"]["opening"])
    if len(amounts) < 2:
        return None
    return price_snapshot(card["variant"], int(amounts[0]), int(amounts[1]))


def compare(s):
    """Only for a matched order. Show public SKUs, not a future buyer answer."""
    prices = snapshot(s.card)
    if not prices:
        return None
    paid = prices["paid"]
    sku = prices["skus"][0]
    difference = paid - sku["price"]
    days = prices["paid_days"]
    fields = {
        "付款记录": f"距付款 {days} 天 · " + ("7 天内" if days <= 7 else "已超过 7 天"),
        "同规格价差": f"¥{difference}" if difference else "¥0 · 未降价",
    }
    if {"same_item", "discount"} <= set(s.disclosed):
        if len(prices["skus"]) > 1:
            fields["报价核对"] = "小号与大号规格不同，不能跨规格补差"
        elif "新客券" in s.card["hidden"]["discount"]:
            fields["报价核对"] = f"新客券后 ¥{prices['advertised']}，非公开直降"
        else:
            fields["报价核对"] = "同店同款同规格 · 商品直降"
    return dict(
        paid=paid, original=prices["original"], skus=prices["skus"], checks=fields
    )


def price_outcome(card):
    p = snapshot(card)
    if not p:
        return "历史订单缺少完整报价，需补充商品页凭证。"
    price = p["skus"][0]["price"]
    return (
        f"同规格直降 ¥{p['paid'] - price}，符合提交条件。已转价保审核，尚未打款。",
        f"公开售价 ¥{price}，¥{p['advertised']} 为新客券后价，不适用本次价保。",
        f"大号现价 ¥{price}，小号 ¥{p['advertised']}。规格不同，大号未降价，无可补差额。",
        f"距付款 {p['paid_days']} 天，已超过 7 天价保期，本次不适用。",
    )[card["variant"]]


# Consume each quote once, including mixed “大号173元，123元是小号” forms.
_AMOUNT = (
    r"¥?(\d+(?:\.\d{1,2})?)(?![\d.])"
    r"(?!毫升|升|厘米|毫米|米|千克|公斤|克|斤|件|个|套|箱|只|台|折|成|%|×|[*]|(?i:ml|l|cm|mm|m|kg|g|x\d))"
    r"(?:元|块)?"
)
_QUOTE = re.compile(
    r"(大号|小号)(?:的|现价|价格|现在|售价|目前|标价|依然|仍然|还是|是|才|卖|为|只要|仍|:)*"
    + _AMOUNT
    + r"|(?<![\d.])"
    + _AMOUNT
    + r"(?:的|是|对应|才是|为|属于)+(大号|小号)"
)


# A number can coincide with the catalogue amount while denoting a lower
# bound, the end of a range, a measurement or a price in another currency.
_UNCERTAIN_LEFT = re.compile(
    r"(?:大约|约|大概|将近|不足|至少|最多|低至|不到|[~～—–+\-]|\d(?:元|块)?(?:到|至))$"
)
_UNCERTAIN_RIGHT = re.compile(
    r"(?:人民币)?(?:/件|每件)?(?:起|左右|上下|以上|以下|以内|附近|至|到(?=¥?\d)|[~～—–+\-])"
    r"|美元|美金|港币|港元|欧元|英镑|日元|天|小时|分钟|英寸|寸|码|折|%|[A-Za-z]"
)


def uncertain_amount(clause, match):
    # Both patterns put the subject in front when group 1 participates.
    if match[1]:
        return bool(_UNCERTAIN_RIGHT.match(clause[match.end() :]))
    return bool(_UNCERTAIN_LEFT.search(clause[: match.start()]))


def size_quotes(text):
    yield from _size_quotes(statements(unicodedata.normalize("NFKC", text)))


def _size_quotes(parts):
    """Read current prices only from the learner's own statements."""
    for clause in parts:
        if re.search(r"不是|并非|原先|之前", clause):
            continue
        for quote in _QUOTE.finditer(clause):
            if uncertain_amount(clause, quote):
                continue
            name, value, reversed_value, reversed_name = quote.groups()
            yield name or reversed_name, Decimal(value or reversed_value)


_VOUCHER = r"(?:新客|新人|新用户)券(?:后|使用后)(?:的)?(?:价格|价)?"
_YUAN = r"¥?(\d+(?:\.\d{1,2})?)(?![\d.])(?:元|块)?"
_COUPON_PRICE = re.compile(
    _VOUCHER
    + r"(?:是|为|:|只要)?"
    + _YUAN
    + r"|(?<![\d.])"
    + _YUAN
    + r"(?:是|为|才是|属于)"
    + _VOUCHER
)
# A refusal to accept a return is not a price-protection decision. Only
# support a completed conclusion, not a quoted rule or a sentence fragment.
_PROTECTION = r"(?:价保|价格保护)"
_DENIAL = re.compile(
    rf"(?:(?:不适用|不符合|不支持|不能|无法)(?:申请|办理|享受)?{_PROTECTION}(?:的?条件|规则)?"
    rf"|{_PROTECTION}(?:不适用|不支持|不能申请)"
    r"|(?:不能|无法|不支持)(?:给您|为您|申请)?补差(?:价|额)?)"
    r"(?:了|哦|呢)?(?=$|因此|所以|也|且|并)"
)
_REVERSED = re.compile(
    rf"(?<![不未])(?:适用|符合|支持|可以|能)(?:申请|享受)?{_PROTECTION}"
    r"|(?<![不未])(?:能|可以|支持)(?:申请)?补差|不代表|未必|不确定|不一定"
)
_PAID_DAYS = re.compile(r"(?:距(?:离)?)?付款(?:已经|已|了|过去)?满?(\d+|十)天")
_EXPIRED = re.compile(
    rf"^(?:已?{_PAID_DAYS.pattern}了?)?"
    rf"(?:因此|所以|本单|这单)?(?:已|已经|确实|确已)?(?:超过|超出)了?(?:7|七)天"
    rf"(?:的?(?:{_PROTECTION}(?:期|期限|时限)?|期限|时限))?了?"
    r"(?=$|因此|所以|不适用|不能|无法)"
)


def verified_exclusion(parts, variant, prices):
    """Bind a final price-protection decision to this order's evidence."""
    if any(_REVERSED.search(c) for c in parts):
        return False
    facts = [c for c in parts if not re.search("不是|并非|不能说|不等于", c)]
    if not any(_DENIAL.search(c) for c in facts):
        return False
    if variant == 1:
        quotes = []
        for clause in facts:
            for m in _COUPON_PRICE.finditer(clause):
                if uncertain_amount(clause, m) or (
                    m[1] and clause[m.end() :].startswith(("件", "个"))
                ):
                    return False
                quotes.append(Decimal(m[1] or m[2]))
        return bool(quotes) and all(v == prices["advertised"] for v in quotes)
    if prices["paid_days"] <= 7:
        return False
    elapsed = False
    for clause in facts:
        if re.search("没(?:有)?超过|未超过|不超过|未满|没满", clause):
            return False
        for match in _PAID_DAYS.finditer(clause):
            if re.search(
                "没|未|预计|约|可能|不到|不足|假设", clause[: match.start()]
            ):
                return False
            if re.match(
                "内|后|前|以上|以下|以内|左右|上下|起|至|到|多|半|[-~]",
                clause[match.end() :],
            ):
                return False
            days = "10" if match[1] == "十" else match[1]
            if days != str(prices["paid_days"]):
                return False
            elapsed = True
    return elapsed and any(_EXPIRED.search(c) for c in facts)


def check_explanation(s, text, kinds):
    """Check only explicit size/price statements against a matched shop record."""
    if (
        not s.practical
        or s.card.get("card_ref") != PRICE_REF
        or s.card.get("variant") not in (1, 2, 3)
        or not any(op["kind"] == "lookup" for op in s.operations)
        or not {"order_ref", "same_item"} <= set(s.disclosed)
    ):
        return kinds
    p = snapshot(s.card)
    if not p:
        return kinds
    variant = s.card["variant"]
    unsafe = bool(
        set(kinds)
        & {
            "promise",
            "ask_answer",
            "ambiguous",
            "recognition_failed",
            "offer_application",
        }
    ) or re.search("是否|吗|？|[?]|提交|帮您申请|帮您复核|已登记", text)
    reported = "reported_promise" in kinds
    parts = list(statements(unicodedata.normalize("NFKC", text), reported))
    if variant != 2:
        if (
            unsafe
            or reported
            or not set(s.card["required"]) <= set(s.disclosed)
            or not verified_exclusion(parts, variant, p)
        ):
            return kinds
        return list(
            dict.fromkeys(
                [*kinds, "offer_recheck", "explain_exclusion", "consultation"]
            )
        )
    prices = {sku["name"]: sku["price"] for sku in p["skus"]}
    claims = list(_size_quotes(parts))
    if not claims:
        return kinds
    if any(value != prices[name] for name, value in claims):
        return [*kinds, "price_conflict"]
    if reported:
        return kinds
    own = "，".join(parts)
    if (
        any(name == "大号" for name, _ in claims)
        and re.search("规格不同|不同规格|规格不一|大小不同|尺寸不同", own)
        and re.search(
            "省不了|不省|不划算|没必要|不建议|无需|不用|保留原单|不能.{0,8}(?:补差|价保)|不适用|未降价|没有降价",
            own,
        )
        and not re.search("是否|吗|？|[?]|能省钱|更划算", text)
        and not unsafe
    ):
        base = [k for k in kinds if k not in {"ask_same_item", "uncovered"}]
        return list(
            dict.fromkeys([*base, "offer_recheck", "explain_exclusion", "consultation"])
        )
    return kinds
