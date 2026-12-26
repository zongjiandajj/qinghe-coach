# 从一条客服回复读懂青禾

[返回首页](../README.md) · [测试与运行](verification.md) · [链路追踪、故障与费用](observability.md)

## 一次请求怎样变成一轮对话

以入门题 `L-12` 为例。买家问「包裹晚到了，能赔吗？」。服务端已经知道模拟订单号，学员开场只能看到公开诉求与岗位提示。学员说「您好，麻烦提供订单号。」后，才允许买家提供该单号。

```mermaid
sequenceDiagram
    participant U as 学员浏览器
    participant A as FastAPI
    participant D as PostgreSQL
    participant W as 后台 Worker
    participant G as LangGraph
    participant B as 脚本或百炼
    U->>A: 提交原话、预期版本、幂等键
    A->>D: 校验归属、检查回执、登记任务
    A-->>U: 202 和操作编号
    W->>D: 领取任务并读取状态
    W->>G: 运行单轮图
    G->>B: 提取行为
    B-->>G: 索要订单号
    G->>G: 记录事件，选择可披露字段
    G->>B: 传递可见上下文和获准事实
    B-->>G: 买家回复
    G-->>W: 新状态、节点轨迹与回复
    W->>D: 校验租约和版本，提交本轮与回执
    U->>A: 查询操作结果
    A-->>U: 展示回复和新轮次
```

1. [接口入口 · `modify`](../app/main.py#L677) 根据登录身份、作用域和任务关系验证访问权限。相同幂等键、相同请求返回已记录的结果。复用同一个键却修改正文会被拒绝。新请求再核对 `expected_rev`，同一场已有处理中回复时不能再提交一轮。
2. [Worker · `claim`](../app/worker.py#L37) 用 `FOR UPDATE SKIP LOCKED` 领取任务。读取输入后退出数据库连接上下文，再执行模型调用。租约过期允许重新领取，因此外部推理可能重复执行。回写时再检查令牌、过期时间、待处理操作和版本，防止旧结果覆盖新状态。
3. [单轮图 · `build_graph`](../app/graph/runner.py#L167) 按校验、提取、记事件、判断动作、准备输入、回复和提交推进。结束分支可以跳过买家生成。轨迹来自编译图的实际更新。
4. [披露逻辑 · `customer_input`](../app/domain/t02.py#L310) 核对动作与允许字段。这个例子得到 `GIVE_ORDER`，新增披露字段仅为 `order_ref`。完成后版本从 0 变为 1。其它隐藏事实仍只在服务端。固定入门题可运行 `python -m scripts.replay_case --card L-12 --until 1`。动态练习会变换订单和诉求。

## 报告怎样影响考核

```mermaid
flowchart LR
    A[主管建班] --> B[批量派发必修]
    B --> C[练习与评分]
    C --> D{必修均达标}
    D -->|待复核| E[核对证据]
    E --> D
    D -->|未通过| F[保留历史并补练]
    F --> C
    D -->|通过| G[独立考核]
    G --> H[主管签认]
    H -->|通过且必修有效| I[毕业]
    H -->|未通过| J[新建补考]
    J --> G
    I -->|申诉| E
```

- [评分](../app/services/scoring.py#L88) 先计算规则证据。五项分别取 0、10、15 或 20 分。分项必须能落到原始轮次和原话。一般报告通过需要完整、至少 80 分且无严重越权。班级任务还要求对话以 `resolved` 结束。
- [复核分流](../app/services/grading.py#L12) 对存在风险或证据不足的情况要求人工确认。结训考核一律转主管。离线脚本练习一般需确认，其中满足条件的错题重练可自动发布。主管修分要选证据轮次并写明理由。
- [错题重练](../app/services/redo.py) 从原始轮次的检查点分出新练习。班级补考则创建一场完整的新作答。二者都保留旧记录。
- [班级进度](../app/services/cohorts.py#L146) 关联 `assignment → drill → review → current_report`。每个任务按最后一次作答计算。未签认、申诉中、撤回的结果不能让学员毕业。学员列表只返回本人。跨店访问和越权派发会被拒绝。
- [并发补考](../app/services/cohorts.py#L274) 先核对回执，再锁定班级并比较上次任务编号。数据库还对班级、学员、课程位置和作答序号施加联合唯一约束。锁的粒度为班级，适合小班演示。

| 操作 | HTTP 接口，前缀均为 `/api/v1` | 关键字段 |
| --- | --- | --- |
| 建班 | `POST /cohorts` | `name`、`learners`、`newcomers`、`practice`、`exam` |
| 查看进度 | `GET /cohorts` | 本人或主管范围的班级及作答历史 |
| 派考或补练 | `POST /cohorts/{gid}/attempt` | `learner`、`slot`、`previous`，首次开考传空字符串 |
| 开始 | `POST /assignments/{id}/session` | 考核强制挑战难度，开放题卡的公开店铺政策，隐藏指导与示范 |
| 回复 | `POST /sessions/{id}/turns` | `text`、`expected_rev` |
| 签认 | `POST /reviews/{id}/publish` | `expected_review_rev`、`edits`、`serious`、`reason` |

## 为什么还要单独评测评分器

训练成绩会影响学习路线。比较提示词时，固定同一段对话和参考分才能检查两套方案的差异。[评测逻辑](../app/services/quality.py#L273) 将预测和参考标签分开，再按有效配对统计误放、误拦、越权漏检、越权误报和分项偏差。评测批次与练习报告分表保存。即使重新跑评测，也不会覆盖学员原成绩。

## 规模与边界

每班最多 30 人、1 至 6 个必修场景和 1 个独立考核，只接受当前可用的内置题。班级采用对话模式。业务台实操可从自主练习体验。停用题目后不再允许新派发，暂未实现跨版本替换班级题目。当前按班级读全量进度，无大规模班级分页和压力测试。上线前还需要真实身份认证、授权审计、数据治理、任务监控与独立人工标注集。

## 多会话与质检

见 [v1.0 接待流程](v1.md)。两位买家共享一个训练批次，各自使用独立会话、版本号、后台任务和评分。

## 客服如何查单和查政策

1. 学员先核实买家提供的编号。业务台校验本场订单、设备或工单编号，成功后才生成[查询结果](../app/domain/records.py)。新老会话均使用本场题卡的快照。模拟商品、库存和保修资料按内置场景配置，新生成的价保场次保存[商品报价快照](../app/domain/market.py)。旧场次仅从原始题卡模板还原价格，再应用同一套模拟规则。商家价格与买家报价分开展示。
2. [业务台](../app/domain/desk.py)分开展示商家记录、买家已经透露的信息和办理回执。查看信息不替代办理。提交后可跟进、升级，再按模拟时间推进至接单与[处理回执](../app/domain/dispatch.py)。两个节点使用原有会话鉴权、版本与幂等检查。模拟回执不产生实际退款、通知或外部审批。
3. [店铺知识库](../app/web/knowledge.js)从当前身份可读的已发布政策建立本地搜索列表。当前会话优先使用开场时的公开版本。支持分类、关键词、别名、对话关键词及按会话固定。支持查阅的范围取决于模拟店铺已发布的条款，未接入外部平台或向量检索。查阅不写入练习事件或评分。
4. [回归测试](../tests/graph/test_desk_records.py)覆盖 12 个场景、48 组基础案情的查询边界、工单状态和回放，以及老订单大小号比价的兼容性。

商品规格独立配置价格和库存，参考 [Shopify 多属性管理](https://help.shopify.com/zh-CN/manual/products/variants/add-variants)。工单阶段参考 [Zendesk 工单生命周期](https://support.zendesk.com/hc/zh-cn/articles/8263915942938)。模拟商品库中，收纳箱原规格的大号售价保持原单实付价，小号为展示的促销价。接单与回复分别设为提交后 5、20 分钟。这些数值是本项目自定的训练数据。

交互参考 [阿里云客服工作台](https://help.aliyun.com/zh/document_detail/421018.html) 的沟通辅助与知识检索，以及 [Zendesk 会话侧栏检索](https://support.zendesk.com/hc/en-us/articles/4408826700570-Searching-for-help-center-content-relevant-to-tickets-from-Agent-Workspace) 和 [固定知识条目](https://support.zendesk.com/hc/en-us/articles/5780128753946-Linking-quoting-and-pinning-help-center-content-to-tickets-you-re-working-on)。模拟政策只适用于本项目。

## 两场原话对照

1. [成长接口](../app/main.py)按登录身份与班组校验学员。主管可切换本组学员，学员只能选择自己。
2. [成长服务](../app/services/growth.py) 的 results 按发布时间取当前有效报告，排除待复核、已撤回、冻结和错题重练。最近五场由 comparison 提取五个维度的最终引用轮次、原话与理由。专项历史不重复附带这些原话。
3. [对照面板](../app/web/growth.js) 在有效报告达到两份时显示，较近场次始终晚于较早场次。点原话跳转时重新请求相应报告并定位轮次。切换学员会重新获取报告，分差不会改变签认、专项推荐或晋级。
4. 运行 `python -m scripts.test_browser --growth` 可演示四份模拟报告、五项能力、跳转及 390 和 320 像素布局。[接口用例](../tests/api/test_training.py) 另覆盖改分、撤回和跨学员限制。

## 工作者中断后，下一位消费者怎样处理

[任务领取 · `claim`](../app/worker.py#L37)在短事务中同时锁定会话与任务，跳过正由其他事务处理的行。一次领取对应 105 秒租约，每个任务最多领取三次。正常异常和进程中断共用次数。模型调用仍在事务外执行，外部调用可能重复。

| 情况 | 处理 |
|---|---|
| 前两次租约超时 | 可重新领取。新令牌使旧工作者的迟到结果失效 |
| 第三次超时或抛出异常 | [统一失败处理 · `fail_job`](../app/worker.py#L16)标记任务失败，暂停对应会话，释放接待位置。下一位排队买家可进入 |
| 对话任务失败 | 正在处理的操作变为 held，清除待处理标记，不生成虚假回复 |
| 评分任务失败 | 保留此前成功的回复与回执，不发布评分 |

复验时用隔离 PostgreSQL 手动推进租约时间，另起两个消费者争抢同一条过期任务。测试同时覆盖迟到写入、异常与过期交替、待接入买家补位和后续任务继续执行。没有通过杀死实际服务模拟故障。

```sh
python -m scripts.test_all -k 'fourth_lease or mixed_failures or exhausted_shift or c14'
```
