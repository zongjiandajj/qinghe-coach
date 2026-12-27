# 运行环境与验证记录

[项目首页](../README.md) · [架构](architecture.md) · [移动端培训页](v12/class-mobile.png)

## 本地运行

- 本次在 macOS、Python 3.11.3 下验证。使用普通用户，确保 `/tmp` 可写。依赖 `fcntl`、Unix 套接字和 `pgserver` 自带的数据库程序，Windows 原生环境不适用。Linux 容器验证见下文，WSL2 尚未单独验证。
- 按首页创建环境后运行 `python -m scripts.showcase --open`。体验版在临时目录中初始化独立 PostgreSQL，使用合成话术通过应用接口和 Worker 预演。4 名学员、8 项必修中 7 项达标，3 人参加考核，其中 2 人已有确认成绩，分别为 100 和 70，均分 85。另 1 人待复核。签认与改分均由脚本模拟。页面重载保留同一进程内的操作，重启后重建。
- 持久模式运行 `python -m scripts.serve --open`。若 8769 端口占用，可用 `COACH_PORT=8790 python -m scripts.serve --open`。数据库仅通过本机私有套接字访问。请从项目根目录启动，正常退出使用 Ctrl+C。
- 持久模式可选阿里云百炼。在界面「设置」配置本人的密钥、地域和模型，或在启动前使用 `DASHSCOPE_API_KEY` 环境变量。默认模型 `deepseek-v4.1-flash`，按账户实际可用模型选择。可选 `BAILIAN_REGION`、`BAILIAN_WORKSPACE` 和 `BAILIAN_MODEL`。本地保存的设置优先。测试连接与模型请求可能计费，所需对话内容会传给服务商。只使用虚构数据。请勿提交环境变量、密钥、数据库、成绩导出或个人练习截图。
- 体验版清除百炼密钥环境变量，禁止保存云配置。离线脚本能验证流程和指定话术，不能代表云端自由对话表现。体验版和持久版使用不同的登录 Cookie。

## Docker 演示

`docker compose up --build --wait` 在本机 8783 端口启动离线体验版。容器从 Python 3.11 Bookworm 构建环境复制 Python 和依赖，使用 PostgreSQL 16 Bookworm 提供的数据库程序，无需安装宿主机版 pgserver。仅映射本机 HTTP 端口，未挂载宿主机数据或密钥。GET /health 检查服务和数据库读权限，不验证云端或后台进程。实测环境为 Docker Desktop、Linux ARM64 容器。

项目根目录执行 `scripts/test-container.sh` 可在独立 Linux 容器复跑离线套件和体验班自检。脚本构建当前代码，使用 Git 跟踪的测试和文档作为只读输入。默认 postgres 用户启动临时数据库，不发布端口，退出后移除测试容器。新建的测试文件需先加入 Git 才会被复制。可用 `COMPOSE_PROJECT_NAME=coach-check scripts/test-container.sh` 隔离开发环境。GitHub Actions 的 Ubuntu 任务执行相同检查，macOS 任务另验原生依赖。

## v1.0 本机验证

见[本版验收记录](v1.md)，下方保留旧版数据以便追溯。

## v0.13 本机验证

```bash
python -m scripts.test_all --tb=short -rs
python -m scripts.showcase --check
python -m scripts.test_all -k v13 --tb=short
python -m scripts.regression
```

| 范围 | 观察结果 |
| --- | --- |
| Python 全量 | 326 项通过，0 项失败，1 项跳过 |
| 其中班级接口 | 3 项通过。涵盖整批回滚、身份范围、并发补考、申诉与题目撤回 |
| 体验班自检 | 4 名学员、10 场对话，核对必修、首考和毕业数量 |
| 浏览器 | 6 组流程分别通过。新增班级页检查 1360、390、320 像素布局与成绩导出 |

[监控测试](../tests/api/test_training.py#L2385) 覆盖跨店访问、无用量、模拟超时、按单价试算、异常脱敏、监控写入失败、回归失败和 P95 取值。[故障演练](observability.md) 通过 Chrome 检查 1360、390 和 320 像素布局、费用、导出和节点路径。

班级案例见 [班级测试](../tests/api/test_training.py#L2239)。两个不同幂等键同时为同一次未通过记录申请补考，一个返回 201，另一个返回 409。申请复核会使毕业人数从 1 回到 0，复核确认后恢复到 1。开考后如果必修被申诉，继续发送消息也会被拦截。

浏览器验收需另装 Chrome 与 Node.js。本机使用 Node 24 和 Playwright 1.62.1。以下命令依次占用本机 8771 端口，截图保存在 `.browser-test/`。GitHub Actions 工作流包含 Python 测试、体验班自检、承诺风险回归、容器构建与健康检查，远程运行结果以实际仓库为准。

```bash
npm install --no-save --no-package-lock playwright@1.62.1
python -m scripts.test_browser
python -m scripts.test_browser --growth
python -m scripts.test_browser --tutor
python -m scripts.test_browser --quality
python -m scripts.test_browser --cohorts
python -m scripts.test_browser --monitor
```

## 评测结果如何解读

1. [本地看板](v12/qa-dashboard.png) 的 11/12 是语境规则与教学参考的通过结论一致数，样本为系统生成的 12 段对话。另有 6 段供模拟盲评。不同来源分开统计。
2. [两版提示词留档](v11/cloud-run.json) 是此前两段模拟对话的百炼调用结果。可在评测中心查看[分项差异](v12/qa-cloud-detail.png)。样本量很小，参考来自教学案例，不支持泛化或业务提效结论。v0.13 验收没有重新调用云端。
3. [C25](../tests/live/test_bailian.py#L139) 默认跳过。需要独立标注、未参与开发的新合成对话，显式启用云调用和相应密钥。随包教学案例不能替代这组数据。

上述测试数量用于说明功能回归范围。没有生产用户、真实业务订单、线上准确率或培训时长改善数据。

## 检查源码讲解的跳转位置

在项目根目录执行 `python -m pytest -q tests/test_docs.py`，无需启动服务。测试检查首页与 docs 中的相对文件和图片路径，以及 Python 单行锚点是否有效。链接标题末尾用反引号注明函数名时，测试会用 Python 语法树确认对应行的定义。修改源码后若行号偏移，错误信息会列出旧链接与函数所在行。外部网址和 Markdown 章节标题不在检查范围内。

## 分开核对通过结论和越权判断

在评分评测中心打开质量看板。点「严重越权」一行的「B 纠正」，检查 A 原先判错的对话，再切到 B 查看同一批对话的评分依据。两版都错的样本可直接选为下一批回归样本。

![教学对话逐项对照](qa-movement.png)

本机教学样本 12 段，关键词规则作为 A，语境规则作为 B。通过结论上两版都对 8 段，B 纠正 3 段，两版都错 1 段，B 未新增错误。严重越权一行的计数恰好相同。两行分别比较，不能相加。教学参考由脚本构造，不能据此推断实际客服表现。

- 配对以同一段对话、相同参考结论且两方均得到有效结果为前提。任一侧评分失败计入 error，其次任一侧缺少结果计入 missing。二者都不进入分母。
- 每个维度内，两版都对、B 纠正、B 新增错误、两版都错互斥。变化量是 B 和 A 的一致率之差，换算为百分点。没有有效配对时不显示变化值。
- 旧的整段「已消除」「新增」仍按两项判断合并计算。逐项比较能揭示一项判断改善、另一项判断变差的情况。导出 JSON 中 summary.transitions 为汇总，rows 的 movement 标明每一段的归属。分数差异另外统计。

## 按低分维度定位报告

在体验班点「优先辅导 → 问题解决」。首屏有 9 份有效报告。周然的考核同时命中问题解决和沟通安抚，两项各计 1 份。点「定位评分依据」直接跳到问题解决的 0 / 20 分，点第 3 轮原话可回看上下文。这里使用脚本模拟改分，演示人工复核链路。

![手机上查看学员、课程、作答次数与证据轮次](v12/coaching.png)

- 学员只查看本人的数据。按每人每门课的最后一次作答取数，单项低于 15 分才进入辅导列表。同一份报告可能出现多次，跨维度不能相加。
- 待复核、申诉中、撤题、已派补考但尚未出分均不计入。必修被重新申诉时，已完成的考核也暂停纳入，待必修重新通过后恢复。历史作答仍可在「详情」追溯。
- 课程的 coaching 为 null 表示不参与统计，空对象表示报告有效且无低分项。各项只传分数和证据轮次。原话需打开有权限的报告查看。
