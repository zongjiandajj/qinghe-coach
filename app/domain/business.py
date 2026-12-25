"""Public navigation. Scene keys remain stable for existing cards and drafts."""

CATEGORIES = [
    dict(name="售前", preview="选购咨询、设备兼容", topics={"售前": "设备兼容"}),
    dict(name="营销", preview="优惠活动、降价保价", topics={"营销": "降价保价"}),
    dict(
        name="履约",
        preview="改址、漏发、开票",
        topics={"履约": "改址与拦截", "仓配": "漏发与分包", "发票": "发票服务"},
    ),
    dict(
        name="物流",
        preview="包裹延误、签收异常",
        topics={"物流": "包裹延误", "配送": "签收异常"},
    ),
    dict(
        name="退换货",
        preview="退货、换货、退款、维修",
        topics={
            "退换货": "破损退货",
            "换货": "尺码调换",
            "退款": "退款进度",
            "维修": "保修与送修",
        },
    ),
    dict(name="投诉", preview="反复催办、投诉升级", topics={"投诉": "催办与升级"}),
]
CATEGORY_BY_SCENE = {
    scene: group["name"] for group in CATEGORIES for scene in group["topics"]
}
