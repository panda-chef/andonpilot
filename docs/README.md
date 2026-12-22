# 文档导航

版本：v0.4（M0/M1 已确认；W5 首条纵向切片已实现，待复核） · 最后更新：2026-12-22

## 阅读顺序

1. 先读 [问题定义一页纸](discovery/01-problem-brief.md)，回答“我们在解决谁的什么问题”。
2. 再读 [范围与验收口径](discovery/06-scope-and-acceptance.md)，确认 MVP 做到哪里。
3. 看 [发现包 v0.2 变更记录](discovery/v0.2-change-record.md) 与 [M0 签字表](reviews/week-01-02-signoff.md)，确认已冻结的口径。
4. 进入 [W3–W4 交付物](w3-w4/README.md)：模拟工厂与数据字典、手工基线、rubric、威胁模型（M1 已确认）。
5. 看 [W5 首条纵向切片](w5/README.md)：受理、澄清、只读取证、确定性评估、API 合同与复核入口。
6. 想深入时读相关方、现状流程、数据系统和 AI 边界；设计与确认记录见 [ADR-0002](decisions/0002-w5-intake-evidence-store.md) 与 [M1 记录](reviews/m1-signoff.md)。
7. 学习与交付节奏见 [W1–W2 学习手册](learning/week-01-02.md) 和 [12 周路线图](roadmap.md)。

## 文档地图

| 文档 | 作用 | 状态 |
| --- | --- | --- |
| [项目章程 ADR-0001](decisions/0001-project-charter.md) | 已确认的起点、边界和工作方式 | Accepted |
| [路线图](roadmap.md) | 12 周计划、里程碑与退出条件 | 初稿 |
| [JD 能力证据地图](jd-evidence-map.md) | 每项岗位要求将来用什么证据证明 | 持续更新 |
| [01 问题定义一页纸](discovery/01-problem-brief.md) | 五问：谁、为什么、怎么算成功、边界、时间 | Draft v0.1 |
| [02 相关方与 JTBD](discovery/02-stakeholders-and-jtbd.md) | 角色、任务、决策权与张力 | Draft v0.1 |
| [03 现状流程与断点](discovery/03-current-state-process.md) | 现状/目标流程、关键时刻、异常 | Draft v0.1 |
| [04 数据与系统](discovery/04-data-and-systems.md) | 系统清单、实体字段、SoT、新鲜度、数据质量 | Draft v0.1 |
| [05 AI 适用边界与候选架构](discovery/05-ai-boundary-and-architecture.md) | 用/不用 AI 的判断、风险控制、工作流草案 | Draft v0.1 |
| [06 范围与验收口径](discovery/06-scope-and-acceptance.md) | MVP 范围、AC、异常场景、RICE | Draft v0.1 |
| [07 指标与评测计划](discovery/07-metrics-and-evaluation-plan.md) | 指标定义、安全红线、评测方法 | Draft v0.1 |
| [08 假设与待确认清单](discovery/08-open-questions-and-validation-plan.md) | 不知道什么、默认值、怎么验证、何时验证 | Draft v0.1 |
| [09 模拟访谈](discovery/09-simulated-interviews.md) | 第一轮角色扮演预演（非真实访谈）与局限 | Draft v0.1 |
| [10 术语与参考资料](discovery/10-references-and-glossary.md) | 制造术语、公开来源 | Draft v0.1 |
| [W1–W2 学习手册](learning/week-01-02.md) | 学习目标、阅读任务、练习与自测 | Draft v0.1 |
| [W1–W2 评审签字表](reviews/week-01-02-signoff.md) | D-01～D-08 决策、意见与待关闭项 | 已确认（M0 通过） |
| [发现包 v0.2 变更记录](discovery/v0.2-change-record.md) | 确认口径、每周 20 小时与 Docker 说明 | Confirmed v0.2 |
| [M1 与设计确认记录](reviews/m1-signoff.md) | 2026-12-22 确认 M1、接受 W5–W7 设计边界 | 已确认（M1 通过） |
| [W3–W4 技术风险验证](validation/README.md) | SP-01～SP-06 的小型实验、原始结果与限制 | v0.1 |
| [W3–W4 交付物总览](w3-w4/README.md) | 四条命令复现、退出条件证据、评审重点 | M1 已确认（2026-12-22） |
| [合成工厂与数据字典](w3-w4/simulation-data.md) | sim-v0.1 数据结构、时间/计算口径、API 合同、17 场景 | v0.1 |
| [手工 SOP 基线与结果](w3-w4/manual-baseline.md) | 基线方法、10 例 72 检查、计时口径与边界 | v0.1 |
| [评测 rubric v0](w3-w4/evaluation-rubric-v0.md) | 硬门禁、红线、维度评分、逐场景判据、防作弊 | 草案待评审 |
| [威胁模型 v0](w3-w4/threat-model-v0.md) | 资产、信任边界、威胁对照控制与验证、残余风险 | 草案待评审 |
| [W5–W7 核心纵向切片技术设计](design/w5-w7-vertical-slice.md) | 受控 Agent 链路的组件边界、接口、审批/幂等/状态与分周验收；v0.2 已按独立评审修订 | Accepted v0.2 |
| [W5 首条纵向切片交付说明](w5/README.md) | 受理→澄清→六源只读取证→确定性评估；API、测试事实、限制与复核清单 | 已实现，待复核 |
| [ADR-0002：W5 数据与证据边界](decisions/0002-w5-intake-evidence-store.md) | SQLite 不可变快照、审计链、展示裁剪、演示身份选择 | Accepted |

## GitHub 任务板

- [Milestones M0–M5](https://github.com/panda-chef/andonpilot/milestones) · [Issues](https://github.com/panda-chef/andonpilot/issues)
- W1–W2：[Issue #1 发现包评审与签字（M0 已确认并关闭）](https://github.com/panda-chef/andonpilot/issues/1) · [Issue #2 学习练习（自主练习，保持开放）](https://github.com/panda-chef/andonpilot/issues/2)
- W3–W4 与 W5–W7 设计：PR #10 已合并；项目负责人于 2026-12-22 确认 M1 与设计边界（[记录](reviews/m1-signoff.md)）
- W5 首条切片：本地 [W5 交付说明](w5/README.md)；本轮提交独立 PR 供复核，W6–W7 增量尚未开始
- 任务板由 [bootstrap-backlog.ps1](../scripts/github/bootstrap-backlog.ps1) 幂等引导；标签、里程碑、Issue 与仓库 topics 均可用脚本回读核对。

## 证据等级标签

阅读本仓库时请先看标签，不把假设当事实：

| 标签 | 含义 | 例子 |
| --- | --- | --- |
| **[公开资料]** | 可追溯的行业/标准公开信息 | TPS 的 JIT 与自働化；ISA-95 分层 |
| **[模拟]** | 本次用 AI 角色扮演或合成数据产生的材料，**不是真实访谈/生产数据** | 模拟班组长引语；示例库存 |
| **[假设]** | 目前没有证据、供下一步验证的命题 | “计划员平均要打 3 通电话” |
| **[决策]** | 已由项目负责人确认，或记录在 ADR 中的选择 | 场景选“线边缺料”，采用模拟调研 |
| **[待确认]** | 需要业务方（本项目里由你以产品负责人身份）确认 | 审批矩阵、验收门槛、阈值 |

## 写作约定

- 所有时间使用 Asia/Shanghai；跨班次计算保留日期，不写“昨天/明天”。
- 数量必须带单位；时间必须带“观测时间”和“来源系统”。单位换算显式记录。
- 所有“事实”尽量链接到来源；所有结论写清推导或对应的 AC。
- 文档中的数字如果没有标 `[公开资料]` 且不是算术定义，一律视为 `[模拟]` 或 `[假设]`。
- 需求变更先改文档和决策记录，再改代码；不为演示临时绕过门禁。
