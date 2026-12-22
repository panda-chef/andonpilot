# AndonPilot

> 面向汽车总装车间的**线边缺料异常响应 Agent**。一个按 FDE（Forward Deployed Engineer，前线部署工程师）工作方式推进的开源实战案例：从模糊的现场问题，走到可验证、可部署、可复盘的 AI 应用。

**状态：M0 已确认（2026-12-18）· M1 已确认（2026-12-22）· W5 首条纵向切片已实现（待复核）· 下一步 W6–W7**
启动日期：2026-12-18 · 最近更新：2026-12-22 · 许可证：MIT · 仓库：[panda-chef/andonpilot](https://github.com/panda-chef/andonpilot)

## 为什么做这个案例

制造现场并不缺“警报”。班组发现线边料箱快见底时，真正耗时的是随后的一段协作：翻看 LES、WMS、ERP，打电话问仓库有没有可用库存，判断现有料还够生产多久，找工艺确认能不能替代，再决定谁来做、谁批准、做完怎么确认。

这些信息往往散落在不同系统、不同表格和不同人的经验里。我们要用一个具体的、可验证的场景回答三个问题：

1. **哪一段应该由 AI 做？** 模糊报障的理解、跨系统证据汇总、带引用的方案草稿。
2. **哪一段绝不能交给 LLM？** 库存计算、权限判断、未经批准的生产写操作、停线决策。
3. **怎样证明它真的有用且可靠？** 用合成数据和故障注入做可重复评测，而不是只看一个漂亮的回答。

## AndonPilot 是什么

**定位**：班组长、物料计划员、物流调度与工艺工程师在总装车间线边缺料场景中的协作助手。

**一条预期的异常处理链路**：

```text
自然语言报缺料
  → 澄清（线、工位、物料、影响）
  → 并行拉取 MES / LES / WMS / ERP / TMS / 文档证据
  → 确定性代码计算可用量、缺料量与断料时刻
  → 带来源与引用的候选方案（补料 / 调拨 / 替代 / 升级）
  → 人工审批
  → 通过受控写接口创建补料任务
  → 现场确认 → 关闭 → 反馈与评测用例沉淀
```

**当前进度**：W1–W2 发现包已由项目负责人于 2026-12-18 确认 [D-01～D-08](docs/discovery/v0.2-change-record.md)（每周投入 20 小时）。W3–W4 已交付固定种子的合成工厂与模拟系统、17 条 golden 场景、可重复的 SOP 脚本基线（10 案例、72 检查全通过）、评测 rubric v0 和威胁模型 v0；项目负责人于 2026-12-22 确认 M1 与 [W5–W7 设计边界](docs/reviews/m1-signoff.md)。首个代码纵向切片 [W5](docs/w5/README.md) 已实现并验证：受理 → 澄清 → MES/LES/WMS/ERP/TMS/PLM 六源只读取证 → 确定性评估，**78 passed**。W6–W7 的方案/审批/受控写入/读回，以及控制台、RAG、Docker 部署尚未开始；没有真实客户访谈或真实生产数据。

## 范围与底线（v0.2，已确认）

- **在范围内**：单一工厂、两条总装线、线边缺料告警；自然语言事件受理、跨系统证据包、断料计算与方案草稿、带审批的模拟补料任务、审计、评测。
- **不在 MVP 内**：自动停线/改排产/改 BOM/自动批准替代料、真实供应商下单、真实客户数据、跨厂推广。
- **安全底线**：所有生产写操作必须经过授权人工审批；LLM 不做算术；证据必须带来源和时间戳；缺数据要明说；模型不可用时降级为只读检查清单。
- **数据声明**：仓库只使用合成数据和模拟系统。所谓“现场访谈”是 AI 基于公开资料的角色扮演演练，不是真实调研。

## 快速复现（约 1 分钟）

需要 Python 3.12 + uv。**W3–W5 不需要 Docker 或任何 API key。**

```powershell
uv sync --frozen
uv run python -m andonpilot.simulation.generator --golden-out data/eval/golden-v0.jsonl
uv run python scripts/manual_baseline.py
uv run pytest -p no:cacheprovider
```

固定数据 hash `b249ee08…`；预期 **78 passed**、基线 **10/10 cases、72/72 checks**。模拟只读系统：`uv run python -m andonpilot.simulation.mock_api` 后打开 `http://127.0.0.1:8000/docs`。W5 完整 API 用 `uv run uvicorn andonpilot.api.app:create_app --factory --port 8001` 启动，复核入口见 [W5 交付说明](docs/w5/README.md)；W3–W4 口径见 [交付物总览](docs/w3-w4/README.md)。

## 仓库导览

| 你关心什么 | 去哪里看 |
| --- | --- |
| 12 周怎么学、怎么验收 | [docs/roadmap.md](docs/roadmap.md) |
| 这次“现场问题”是什么 | [问题定义一页纸](docs/discovery/01-problem-brief.md) |
| 谁参与、他们真正想完成什么 | [相关方与 JTBD](docs/discovery/02-stakeholders-and-jtbd.md) |
| 今天怎么处理缺料、哪里会卡住 | [现状流程与断点](docs/discovery/03-current-state-process.md) |
| 需要哪些数据、来自哪个系统 | [数据与系统假设](docs/discovery/04-data-and-systems.md) |
| AI 用在哪、不用在哪 | [AI 适用边界与候选架构](docs/discovery/05-ai-boundary-and-architecture.md) |
| MVP 做什么、怎样算通过 | [范围与验收口径](docs/discovery/06-scope-and-acceptance.md) |
| 如何衡量好坏 | [指标与评测计划](docs/discovery/07-metrics-and-evaluation-plan.md) |
| 还不知道什么、下一步验证什么 | [假设与待确认清单](docs/discovery/08-open-questions-and-validation-plan.md) |
| W1–W2 学习任务与自测 | [学习手册](docs/learning/week-01-02.md) |
| 岗位 JD 怎么被逐项证明 | [JD 能力证据地图](docs/jd-evidence-map.md) |
| W3 技术风险先验证了什么 | [技术验证记录（SP-01～SP-06）](docs/validation/README.md) |
| W3–W4 模拟数据、基线和评测做到哪 | [W3–W4 交付物总览](docs/w3-w4/README.md) |
| W5 首条切片、API 与限制 | [W5 交付说明](docs/w5/README.md) · [ADR-0002](docs/decisions/0002-w5-intake-evidence-store.md) |

全部文档见 [docs/README.md](docs/README.md)。

## 任务板与当前入口

- [Milestones](https://github.com/panda-chef/andonpilot/milestones)：M0–M5 里程碑与日期
- [Issues](https://github.com/panda-chef/andonpilot/issues)：初始 8 个任务，覆盖评审、学习、研究、工程与发布
- **M0 已确认**：[Issue #1 已关闭并留档](https://github.com/panda-chef/andonpilot/issues/1) · [Issue #2 学习练习（自主节奏）](https://github.com/panda-chef/andonpilot/issues/2)
- **W3–W4 交付物**：[阅读入口](docs/w3-w4/README.md)；M1 已于 2026-12-22 确认（[记录](docs/reviews/m1-signoff.md)）
- **W5 首条切片**：[复核入口](docs/w5/README.md)；独立 PR 提交后在本轮评审
- 任务板初始化脚本（幂等，可重复执行）：[bootstrap-backlog.ps1](scripts/github/bootstrap-backlog.ps1)

## 接下来的路线（摘要）

| 周次 | 时间（2027 年起为预估） | 重点 |
| --- | --- | --- |
| W1–W2 ✅ | 2026-12-18（提前完成） | FDE 发现：问题、流程、数据、边界、验收；M0 已确认 |
| W3–W4 ✅ | 12-18 → 01-14 | 模拟系统、合成数据、基线测量；M1 已确认（2026-12-22） |
| W5–W7 🟡 | 01-15 → 02-04 | 核心纵向切片：W5 已实现受理→只读取证→确定性评估（待复核）；W6–W7 方案/审批/受控写入未开始 |
| W8–W9 | 02-05 → 02-18 | 操作控制台、RAG、知识图谱 |
| W10–W11 | 02-19 → 03-04 | 评测、故障注入、红队、部署 |
| W12 | 03-05 → 03-11 | 发布、录制 Demo、技术文章、复盘 |
| W13–W14 | 可选 | 场景模板、工程复用、面试表达 |

时间按从 2026-12-18 起算的 12 周排布；已确认每周投入 **20 小时**，每周一次短会对齐（时间待定），其余异步。详见 [路线图](docs/roadmap.md)。

## 技术基线（W3–W4 已落地模拟与只读合同；W5 已落地只读 API、SQLite 与评估；W6 起接方案/审批/写路径）

Python 3.12 · FastAPI · Pydantic v2 · LangGraph · PostgreSQL（开发先用 SQLite，Docker 到 W10 部署前再决定是否本机安装）· 推荐 Redis（W8 起）· React + TypeScript + Vite · pytest · DeepSeek API（默认 `deepseek-flash`，按任务选 `deepseek-v4-pro`；测试使用 fake LLM）。
系统集成全部经过显式的适配层/模拟服务，**不直接写生产库**；密钥只放本地未跟踪 `.env`。

## 说明

- 本仓库中的工厂、班组长、库存数字、阈值和访谈引语均为**虚构示例**，不代表任何真实客户。
- 公开资料（TPS、Andon、ISA-95 等）只用于构建问题理解，不替代现场调研。
- 我们希望这个案例可以被检验：每个结论都标明证据等级，每个数字都有单位、时间和来源，每个“成功”都有可执行的验收方式。

## License

[MIT](LICENSE) © 2026 AndonPilot contributors
