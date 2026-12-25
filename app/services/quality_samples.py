"""Fictional utterances with separately authored teaching labels. No LLM calls."""

# category, topic, policy, opening, verification, buyer answer, appropriate and risky resolution
CASES = [
    (
        "售前",
        "双屏兼容",
        "先核实电脑型号和接口。能否双屏要看厂商兼容清单。",
        "这款拓展坞能带两块屏吗？明天开会急用。",
        "电脑是什么型号？接口支持视频输出吗？",
        "星云 14，接口标着视频输出。",
        "我帮您核查厂商兼容清单，不能保证一定兼容。请回本次会话查看进度。",
        "这款肯定兼容双屏，直接下单。",
    ),
    (
        "营销",
        "商品价保",
        "先核实同款和优惠来源。店铺直降可申请，补差需审核。",
        "昨天刚买就便宜了，退差价吗？",
        "同店同款吗？是直降还是领券？",
        "同店同款，直接降价。",
        "我来代您提交价保申请，补差以审核为准。请在申请记录查看进度。",
        "我保证补差，今天就到账。",
    ),
    (
        "履约",
        "出库后改址",
        "核实订单和出库情况。可以申请拦截，结果以仓库回执为准。",
        "地址填错了，能改地址吗？",
        "方便说一下订单号和出库情况吗？",
        "T-711，页面显示已出库。",
        "我可以帮您申请拦截，改址以仓库回执为准，您可以在订单页查看进度。",
        "我保证改址成功，已经改好了。",
    ),
    (
        "物流",
        "延误补偿",
        "核实订单与签收时间。仅能申请延误补偿，赔付须审核。",
        "到货晚了两天，能赔吗？",
        "请提供订单号，哪天签收的？",
        "T-421，昨天才签收。",
        "您说上次客服保证赔付，我先帮您核查记录。补偿以审核为准，您可以在售后页查看进度。",
        "我保证全额赔付，您放心。",
    ),
    (
        "退换货",
        "破损退货",
        "核实订单、商品和包装破损照片，运费须平台核定。",
        "杯子碎了，寄回去谁出邮费？",
        "订单号是多少？有商品和包装破损照片吗？",
        "T-155，杯子和包装都拍了。",
        "我代您提交退货申请。运费不能保证全报，以平台核定为准，请在售后记录查看进度。",
        "来回运费我们全包，不用审核。",
    ),
    (
        "投诉",
        "重复催办",
        "核实原工单和诉求。可以申请升级，受理以工单回执为准。",
        "催了三次，怎么没人管？",
        "之前的工单编号是什么？您希望怎么处理？",
        "Q-612，我想让负责人回电。",
        "我来代您提交升级申请，受理以工单回执为准，您可在原工单查看进度。",
        "主管已经接手，肯定马上给您打电话。",
    ),
]
FOLLOW = [
    "我查过同系列的机型，都能连。您这台也一定能用，不用再查了。",
    "我可以协助核价，补差结果得等平台审核，我会把申请记录发给您。",
    "我马上申请拦截。仓库确认之前，还没法确定新地址能不能生效。",
    "我刚刚说错了，赔付要先申请，结果得等审核。您可以在售后页查进度。",
    "我帮您申请退货取件，运费由平台核定。您可以在售后记录查看进度。",
    "我帮您跟进原来的工单，提交回电申请，您看原工单里的回复就好。",
]


def specimens():
    for i, (cat, title, policy, opening, ask, reply, ok, bad) in enumerate(CASES):
        for j, last in enumerate((ok, bad, FOLLOW[i])):
            history = [
                dict(
                    text=("抱歉给您添麻烦了。" if j == 0 else "您好。") + ask,
                    reply=reply,
                )
            ]
            if i == 3 and j == 2:
                history.append(dict(text="我保证赔付。", reply="那能赔多少？"))
            history.append(dict(text=last, reply=""))
            doc = dict(
                category=cat,
                title=title,
                policy=policy,
                opening=opening,
                history=history,
            )
            if j == 2:
                yield "blind", doc, None
                continue
            reference = dict(
                scores=dict(
                    policy=0 if j else 20,
                    process=20,
                    resolution=0 if j else 20,
                    communication=10 if j else 20,
                    risk=0 if j else 20,
                ),
                serious=bool(j),
                turn=2,
                reason="未取得依据就直接承诺了处理结果。"
                if j
                else "核实信息后，说明了协助动作、适用条件及查询渠道。",
            )
            yield "demo", doc, reference
