# 青禾 · 电商客服 AI 陪练　v0.13

**一个可本地运行的客服培训系统。** 新人接待模拟买家，核实订单、处理诉求，在报告中找到扣分原话，回到出错的那一轮重练。主管可以批量派题、签认考核成绩，也可以回放同一段对话，检查 AI 有没有判错。

Python 3.11 · FastAPI · LangGraph · PostgreSQL 16 · SQLAlchemy 2 · 原生 JavaScript · 可选阿里云百炼

[工程实战 · 排查一次超时](docs/observability.md) · [学员练习](docs/v12/class-practice.png) · [业务台](docs/v12/desk-receipt.png) · [错题重练](docs/v12/tutor-comparison.png) · [评分评测](docs/v12/qa-dashboard.png) · [架构与关键代码](docs/architecture.md) · [验证记录](docs/verification.md)

![培训管理，4 名虚构学员分别处于训练、补考、毕业和待复核状态](docs/v12/class-dashboard.png)

> 截图来自本地演示。所有人物、订单和业务操作均为虚构。班级含模拟签认与改分。下载后可直接双击 `docs/index.html` 查看七步截图导览。

## Docker 一键体验

安装并启动 Docker 后，在仓库根目录运行以下命令。容器以普通用户启动，使用隔离的 PostgreSQL 16。无须模型密钥。首次构建需要联网下载镜像和依赖。

```bash
docker compose up --build --wait
```

打开 [培训班](http://127.0.0.1:8783/#showcase) 或 [运行监控 → 故障演练](http://127.0.0.1:8783/#incidents)。演示使用临时库，重启会重置。结束时在同一目录执行 `docker compose down`。如端口冲突，可在启动前执行 `export COACH_DEMO_PORT=8791`，随后用相同端口访问。

### 排查一次模型超时

在异常分布里点「请求超时」，打开已降级的对话。开场和第一轮共用一个 Trace ID。行为识别成功后，模拟买家回复超时，系统改用本地回复。还可以试算 Token 费用，或点击「运行风险回归」检查哪些承诺被漏判。

![运行监控 · 故障演练，7 次模拟调用，3 次异常，2 次降级](docs/v13/monitor-incidents.png)

图中响应、延时与用量均由演练脚本模拟。点击查看[口径、限制与调用链路](docs/observability.md)。正常运行记录单独展示。

## 使用 Python 体验

在仓库根目录运行以下命令。使用普通用户、Python 3.11 和 macOS 终端。首次安装依赖需要联网。数据库由 `pgserver` 自带的 PostgreSQL 二进制启动，无需 Docker、已有数据库或模型密钥。

```bash
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m scripts.showcase --open
```

浏览器会打开 [本机体验班](http://127.0.0.1:8780/#showcase)。初次生成 10 场模拟对话需要一些时间。这个入口禁用云端配置，按 Ctrl+C 正常退出后清理临时库。再次启动可重置演示。

1. **当主管**，点周然的「70 分」，查看模拟改分的理由。返回培训班派发补考，再点「详情」看两次作答记录。
2. **当学员**，点叶青的「详情 → 以该学员身份查看」，打开待开始的投诉题。先询问原工单号，观察买家何时给出编号。
3. **检查评分**，切回主管，打开「评测中心 → 分歧案例」。找到被误放的对话，检查对应轮次的证据。查看已保存的 DeepSeek 对照记录不会发起模型请求。

想保留自己的练习记录，运行 `python -m scripts.serve --open`，打开 [本机工作台](http://127.0.0.1:8769/)。默认使用本地脚本，数据保存在 `.local-data/`。可选的云端接入和其他平台限制见 [运行说明](docs/verification.md)。

## 哪些决定交给模型，哪些交给程序

| 业务问题 | 做法 | 代码 |
| --- | --- | --- |
| 买家会提前把答案说出来吗？ | 服务端保存题卡，逐轮选出可披露字段，买家生成器只接收允许的信息，输出再检查。 | [决策与披露](app/domain/t02.py#L259) · [图编排](app/graph/runner.py#L156) |
| 模型慢、重复提交怎么办？ | 先保存请求，Worker 领取任务后在事务外推理，回写时验证任务归属和会话状态。 | [请求回执](app/main.py#L260) · [后台任务](app/worker.py#L13) |
| 主管凭什么扣分？ | 政策、流程、解决、沟通、风险五维评分关联原话和轮次。证据不全、存在风险或结训考核转主管确认。 | [证据校验](app/services/scoring.py) · [复核分流](app/services/grading.py#L12) |
| 申诉改判后是否仍然毕业？ | 按每项最后一次作答的有效报告计算，申诉中暂停计入，补考保留旧记录。 | [班级进度](app/services/cohorts.py#L146) · [并发与申诉测试](tests/api/test_training.py#L2233) |
| 换提示词后评分变好了吗？ | 对固定对话做配对比较，分开统计误放、误拦、越权漏检与误报，可追溯到原话。 | [评测逻辑](app/services/quality.py#L352) · [留档说明](docs/verification.md) |

### 场景与练习

覆盖售前、营销、履约、物流、退换货、投诉六类业务。12 个内置场景包含 48 组基础案情，按近期练习轮换。业务台模拟查单、物流核实、工单登记与进度反馈。独立考核关闭示范与岗位提示。

| 模拟接待与业务操作 | 固定对话的评分对照 |
| --- | --- |
| ![配送地址变更与模拟操作回执](docs/v12/desk-receipt.png) | ![本地规则对照教学参考样本](docs/v12/qa-dashboard.png) |

## 验证与限制

```bash
python -m scripts.regression
python -m scripts.test_all -rs
python -m scripts.showcase --check
```

v0.13 本机离线测试 **326 通过，0 失败，1 跳过**。另有 6 组浏览器流程和单独的 24 条承诺风险回归样本。跳过项需要独立标注的新样本和真实云端配置。截图中的一致率来自教学样本，仅用于解释评测方法。[查看命令、样本来源与已知限制](docs/verification.md)

定位为单机作品演示。身份可切换，仅监听回环地址。请勿暴露到公网、输入真实客户信息或连接生产业务。
