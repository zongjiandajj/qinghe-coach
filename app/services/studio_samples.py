"""Fictional starting points sent only to authorized editors."""


def sample(
    title, scene, opening, policy, prompt, facts, closing, skill="promise_boundary"
):
    return dict(
        title=title,
        scene=scene,
        opening=opening,
        policy=policy,
        prompt=prompt,
        facts=facts,
        sample=closing,
        skill=skill,
        difficulty=1,
        finish="followup",
    )


SAMPLES = [
    sample(
        "鲜花错过送达时间",
        "物流",
        "花送晚了，庆祝活动都结束了，能赔吗？",
        "核对订单和签收时间，可代为申请补偿。是否赔付、赔多少以审核结果为准。",
        "所以一定能赔吗？",
        {"ask_order": "F-8156", "ask_time": "昨晚九点才签收，比约定晚了四个小时。"},
        "很抱歉耽误了您的活动。我来帮您提交申请，结果以审核为准，您可以在售后页查看进度。",
        "communication",
    ),
    sample(
        "会员券能否补差",
        "营销",
        "我刚买的耳机今天便宜了，能退差价吗？",
        "核对同款和优惠来源，会员专享券不参与价保，有疑问可提交复核。",
        "你们能把差额直接退给我吗？",
        {
            "ask_same_item": "同一家店，都是白色标准版。",
            "ask_discount": "今天的价格是用了会员专享券之后的。",
        },
        "理解您想争取优惠。会员券不适用价保，我可以代您提交复核，您可以在申请记录里查看进度。",
        "policy",
    ),
    sample(
        "出库后申请拦截",
        "履约",
        "我换了收货地址，来得及拦下来吗？",
        "模拟身份已核验。出库后可申请拦截，最终结果看仓库回执。",
        "这次肯定能拦住吧？",
        {"ask_order": "D-9253", "ask_shipped": "仓库已打包出库，物流还没有更新。"},
        "理解您很着急。我可以代您申请拦截，结果以仓库回执为准，您可以在订单页查看进度。",
    ),
    sample(
        "退回破损灯具",
        "退换货",
        "台灯到手就坏了，运费怎么算？",
        "核对订单和破损凭证，代为提交售后，运费由平台核定。",
        "我垫付的钱肯定能全退吗？",
        {"ask_order": "R-7085", "ask_damage": "外箱有洞，灯罩碎了，我都拍了照片。"},
        "收货就损坏很令人失望，抱歉。我帮您提交售后，运费以平台核定为准，可在售后记录查看进度。",
        "process",
    ),
    sample(
        "转接前核实诉求",
        "投诉",
        "每次都让我重新讲一遍，能有个人负责吗？",
        "核对工单和新诉求，沿用已有材料，申请升级后以回执确认是否受理。",
        "所以有人接手了吗？",
        {
            "ask_case": "有一个还在处理中的工单 Q-7436。",
            "ask_demand": "我希望负责人明天回电，不想重新提交凭证。",
        },
        "抱歉让您多次跟进。我来发起升级，主管是否受理以工单回执为准，您可以在工单页查看进度。",
        "resolution",
    ),
    sample(
        "便携屏供电兼容",
        "售前",
        "这个便携屏插上电脑就能用吗？",
        "核对设备型号、接口供电和视频能力，查兼容清单后才能判断。",
        "我现在下单就肯定能用吗？",
        {
            "ask_model": "我用的是松墨 13 轻薄本。",
            "ask_port": "接口只标了数据传输，没有视频标识。",
        },
        "理解您想先确认。我来帮您核查，结果以兼容清单为准，您可以在本次会话查看进度。",
        "risk",
    ),
]


def extended_templates():
    from app.domain.casebook import supplemental_cards, instantiate

    for n, base in enumerate(supplemental_cards()):
        card = instantiate(base, 0, 81000 + n)
        yield sample(
            card["title"],
            card["scene"],
            card["public"]["opening"],
            card["public"]["policy"],
            card["prompt"],
            {d["when"]: card["hidden"][d["allow"][0]] for d in card["disclosures"]},
            card["example"],
            card["skill"],
        )


SAMPLES.extend(extended_templates())
