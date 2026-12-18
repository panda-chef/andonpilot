# 文档导航

版本：v0.2（M0 已确认） · 最后更新：2026-12-18

## 阅读顺序

1. 先读 [问题定义一页纸](discovery/01-problem-brief.md)，回答“我们在解决谁的什么问题”。
2. 再读 [范围与验收口径](discovery/06-scope-and-acceptance.md)，确认 MVP 做到哪里。
3. 对照 [待确认清单](discovery/08-open-questions-and-validation-plan.md)，完成 W1–W2 的评审。
4. 想深入时读相关方、现状流程、数据系统和 AI 边界。
5. 学习与交付节奏见 [W1–W2 学习手册](learning/week-01-02.md) 和 [12 周路线图](roadmap.md)。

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
| [W3–W4 技术风险验证](validation/README.md) | SP-01～SP-06 的小型实验、原始结果与限制 | v0.1 |

## GitHub 任务板

- [Milestones M0–M5](https://github.com/panda-chef/andonpilot/milestones) · [Issues](https://github.com/panda-chef/andonpilot/issues)
- W1–W2 入口：[Issue #1 发现包评审与签字](https://github.com/panda-chef/andonpilot/issues/1) · [Issue #2 学习练习](https://github.com/panda-chef/andonpilot/issues/2)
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
