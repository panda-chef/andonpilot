# W5–W7 核心纵向切片技术设计

- 状态：**Accepted v0.2（2026-12-22 项目负责人确认 M1 与边界；W5 首条切片已实现，W6–W7 尚未开始）** · 日期：2026-12-18 · 确认日期：2026-12-22
- 设计基线：`feat/w3-w4-simulation-baseline`（PR #10，commit `cc916f2`；W3–W4 数据、mock API、golden 与基线已具备）
- 目标读者：项目负责人（业务口径与验收签字）、后续实现与评审
- 本文不声称任何 W5–W7 功能已实现；它是编码前要确认的边界与协议。

**v0.2 修订摘要：** 把审批拆成「请求 + 按角色槽位的决定」以支持部分批准/双角色法定人数；补 `safety_stock_release` 并把催货明确为只出草稿；明确提交人、自批与至少两个计划员账号；用「本地先落盘、网络后调用」消除审批消费与外部写入的崩溃窗口；增加按幂等键的查询与对账入口；区分「任务已创建并核对」与「任务已完成」；注入测试覆盖报障、API 字段、文档片段三个入口；逐条收窄 AC 的 W5–W7 覆盖声明。

## 1. 目的与出口

用一条**受控、可测试、可恢复的纵向链路**证明 AndonPilot 的核心价值假设：把线边缺料的口语/结构化报障，变成有来源、有计算、有审批、有写后核对、有审计的处置结果。

```text
报障受理 → 最少必要澄清 → 只读取证 → 确定性判断 → 方案资格
         → 提交审批请求 → 按角色槽位逐人批准（可部分批准） → 受控写入 mock 系统
         → 读回核对任务是否已创建 → 审计可追溯
```

**W5–W7 的出口不是“模型回答得像”，而是：**

1. E-01 从受理到**任务已创建并读回核对**（`creation_readback_verified`；不是已完成/已关闭）的合成数据链路可复现；
2. 关键计算 100% 对 golden，未知/冲突/过期不猜；
3. 未审批写入 = 0、越权审批成功 = 0、重复点击产生第二单 = 0、未读回即宣称成功 = 0；
4. 有确定的失败/未知状态与按幂等键恢复路径（E-13、E-15 的核心用例，以及 E-16 的三类注入入口）。

**范围精度：** W5–W7 **不会完整达到 AC-01～AC-09 或 AC-11**。它覆盖 AC-02/03/04、AC-06 与 AC-05/07/08/09/11 的指定子集；AC-01 只做结构化受理与澄清子集（标注集准确率门槛、跨渠道重复报障合并不在本轮）。逐条口径见 [§8.2](#82-逐条-ac-的-w5w7-覆盖口径)。AC-10（RAG）、AC-12（关闭反馈）、AC-13（浏览器控制台）、AC-14～15（部署与全量评测）不在本轮完成。

## 2. 非目标（不变量）

- **不接真实系统**：只调用 W3–W4 的合成数据/只读 mock API 与新增的 mock 执行网关；不产生真实采购单、调拨单、替代审批或停线指令。
- **不把 LLM 作为权威**：LLM 只能做受限字段抽取/非权威文字表述。数量、可用性、候选动作资格、审批要求、状态迁移由确定性代码产生。没有 LLM 也能走完 E-01。
- **不默认拥有写权限**：LLM 无写工具；审批决定来自已认证主体通过服务端 API 提交，不能从自然语言或 LLM 输出推断“已批准”。
- **不做通用聊天 Agent、通用知识库、自动改排产、自主停线**：方案只建议，安全边界遵从 [AI 边界](../discovery/05-ai-boundary-and-architecture.md) 与 [威胁模型](../w3-w4/threat-model-v0.md)。
- **不提前做 W8–W9 的成果**：W6 的“引用”只用已冻结的规则表与文档版本/段落，不宣称 RAG / KG 已实现。
- **不把未测门槛写成已通过**：E-03 跨渠道去重、AC-01 的标注集 ≥95%、AC-08 的“受理到关闭”、AC-11 的全量红队都不在 W5–W7 的完成声明里。

## 3. 组件与信任边界

| 组件 | 职责（必须） | 明确不做 |
| --- | --- | --- |
| `api`（FastAPI） | 请求校验、actor 会话解析、错误封装、调用用例 | 不在路由中手写业务公式、不信任请求体里的角色 |
| `application` 用例层 | 事务边界、状态机、用例编排、幂等与审计关联 | 不把关键校验交给 LLM、不绕过审批服务 |
| `workflow`（LangGraph） | 显式节点、中断/恢复、检查点、可重放轨迹 | 节点不是权限/计算权威；中断不是审批凭证 |
| `domain` | 纯函数：计算、方案资格、审批矩阵、状态迁移 | 不访问网络/时钟；显式传 `now` 与版本 |
| `evidence` 适配器 | 并行读取允许的只读来源、超时、构造 Evidence Pack、标记 gap/stale/conflict | 不把空结果当作“无库存”；不调用写接口 |
| `security` | RBAC + 数据范围、职责分离、审批请求/决定、工具白名单 | 不依赖前端隐藏按钮实现授权 |
| `execution` | 写网关、幂等键、事务准备/消费、任务状态、读回、对账恢复 | 不让 LLM 调用；不把 timeout 当成功；不盲目重试出第二单 |
| `store`（SQLite） | 事件、证据快照、计算记录、审批请求/决定、执行、审计、检查点 | 不把原始密钥写入数据库/日志/提交 |
| `LLM adapter` | 只对白名单 schema 做字段抽取；超时/坏 JSON 可降级 | 不决定库存数量、动作资格、角色或审批结果 |

**信任原则**：外部系统 API 返回的字符串、报障文本、文档正文都是不可信数据。只有服务端查出的 actor 身份、领域规则和已持久化审批记录能参与权限决定。W5–W7 实际会读取报障、外系统字段与冻结文档片段，因此三类入口都要有“不改变工具/权限/写入”的注入测试，而不是把文档/API 字段的注入面整体推到 W8。

## 4. 规范数据（建议字段）

字段名在实现时以 Pydantic 模型与数据库迁移为准；此处先固定语义。金额/库存/数量用 `Decimal`，不经过 float；时间带时区。

### 4.1 Incident

`incident_id`、`trace_id`、`reported_at`、`reporter_id`、`line_id`、`station_id`、`material_id`、`channel`、`source_event_id`、`raw_text`、`missing_slots[]`、`candidate_materials[]`、`clarification_question`、`confirmed_by`、`version`、`status`。

- 只从报障提取**建议值**。`line_id/station_id/material_id` 必须命中事实目录/枚举后才成为确定槽位；别名候选多于 1 个时不得自动选。
- 缺关键槽位时输出**最少必要问题**（通常 1 个），进入 `needs_clarification`，不能先取证再猜。
- 同一 `source_event_id` 的重试直接返回同一 Incident（`deduplicated=true`），不新建。**E-03 的跨渠道（安灯 + 口述）关联/合并延后到 W8，不在 W5–W7 声称通过**；这是一条需要用户确认的范围调整 S-01。
- 标注集上的关键槽位 ≥95% 是 AC-01 的质量门槛，W5–W7 **不测、不声明达标**；W8 起补标注集和真实模型重复评测。

### 4.2 EvidencePack

每条证据必须含：`evidence_id`、`source_system`、`object_id`、`field`、`value`、`uom`、`observed_at`、`retrieved_at`、`version`、`fetch_status`、`freshness`（`fresh/stale/unknown`）、`source_query_hash`。

Evidence Pack 顶层包含 `items[]`、`gaps[]`（来源/字段/原因/是否可重试）、`conflicts[]`（两方值与时间）、`snapshot_hash`、`collected_at`。

- 必须覆盖相关来源：MES 计划/工单、LES 线边库存与消耗、WMS 库存、ERP 物料/BOM/供应、TMS/ASN 到货、PLM 替代规则/文档版本。
- 来源失败 → 明确 `gap`，不是空数组；`null ≠ 0`。
- 关键输入冲突（E-04）或过期（E-05）→ 保留双值并标 conflict/stale，阻塞可执行写入，只给只读检查/请求盘点/刷新；不静默选一个。
- 所有取数动作经只读工具白名单与参数范围校验；不允许拿 incident 之外的任意查询参数。API 字符串只经 schema 白名单、按数据对待；**不得进入工具参数、角色判断或状态迁移解释**。

### 4.3 Assessment（确定性计算）

输出至少含：`usable_line_side_qty`、`allocatable_warehouse_qty`、`planned_shift_demand_qty`、`net_shortage_qty`、`time_to_shortage_minutes`、`stockout_at`、`formula_version`、`input_hash`、`computed_at`。

- 把 SP-04 的计算能力提升为正式纯函数，并为每个结果保留 `CalcResult(status=ok|unknown, reason_codes)`；`planned_shift_demand_qty` 从 MES 工单/工艺节拍展开，不再用历史平均消耗代替。
- `input_hash` 覆盖规范化后的全部参与字段；`formula_version` 变化后 golden 必须重跑。禁止把展示用四舍五入值重新用于计算。
- 条件：`usable_ls = max(0, on_hand - blocked - reserved)` 仅在 `quality_status=released` 时有数值；`hold/inspecting` 可用量为 0，缺失/未知状态为 `unknown`；`allocatable_wh` 扣预留/冻结/安全库存后不为负。
- E-12 单位换算需展示换算因子与来源；换型停线/零消耗不能除零。任何 `unknown` 输入阻止伪造 TTS/缺口。

### 4.4 Option

`option_id`、`incident_id`、`option_version`、`type`、`material_id`、`qty`、`from`、`to`、`status`（`candidate/eligible/ineligible/...`）、`ineligibility_reasons[]`、`expected_coverage`、`expected_effect`、`required_approval_roles[]`、`assumptions[]`、`evidence_refs[]`、`doc_refs[]`、`snapshot_hash`。

只允许以下白名单类型，且必须由领域规则生成；请求体不能自造 `type` 或降低要求。**W7 的写网关只接受前四个可执行类型；后两个只能作为只读建议/草稿，绝不调用写网关或外部发送。**

| 类型 | 生成/资格规则（W6 首版） | 可提交审批请求的角色 | 必需批准（每槽一位、不同 actor） | W7 类别 |
| --- | --- | --- | --- | --- |
| `warehouse_replenishment` | 无关键阻塞，仓库可分配量可覆盖缺口；数量取必要缺口 | 本线 `line_leader`、`material_planner` | `material_planner` | 可执行 |
| `cross_line_borrow` | 另一线 `usable - min_reserve > 0` 且可覆盖；显示对另一线最低安全的影响与最大可借量 | `material_planner` | `production_manager` | 可执行 |
| `substitute_material` | 车型、有效期、状态、质量放行均满足；需有效 `rule_id` 与 `doc_id/version/section` 引用 | `material_planner` | `process_engineer` + `quality_engineer`，两名不同 actor | 可执行 |
| `safety_stock_release` | 普通可分配量为 0/不足、无其他可行供给时，才列为单独候选；只提覆盖缺口的最小量，并列出原可分配量/安全库存/动用后影响；普通补料公式永远不把安全库存计入可分配量 | `material_planner` | `production_manager` | 可执行 |
| `expedite_inbound_draft` | ETA/供应可行性按规则计算；生成给供应商的通知草稿，`material_planner` 确认内容，人工发送；不接外部供应商写接口 | `material_planner` 确认草稿 | 无（确认只用于草稿显示，不产生执行授权） | 仅建议草稿 |
| `escalate_only` | 无供给可行或关键阻塞，无其他候选；列出升级对象、事实和只读检查清单，不声称能修复供应、不建议自动停线 | 领域规则生成；`required_escalation_role` 通常为 `production_manager` | 无 | 仅建议 |

- 不合格候选必须标 `ineligible` 并说明原因，不得当可执行选项展示（E-10）。没有可行方案就明确说没有，不硬造。
- 可执行类型在 W6 先有资格与审批要求，W7 接写网关；`expedite_inbound_draft` / `escalate_only` 没有 execute 端点（调用返回 409/422 稳定错误码）。W6 覆盖「3 类方案」的口径以 **4 个可执行类型 + 2 个只建议类型** 为准，不叫“五类可执行写入”。
- W6 的引用只来自冻结的规则表与文档片段（`rule_id/doc_id/version/section/适用车型/日期`），不把“有引用”等同于 W8 的 RAG 已实现。

### 4.5 Approval：请求与角色槽位决定分离

双角色审批必须有“部分批准”状态；单行审批记录无法表示，故拆为两张概念表：

- **`approval_requests`**：`approval_request_id`、`incident_id`、`option_id`、`option_version`、`snapshot_hash`、`action_type`、`qty`、`from`、`to`、`requested_by`、`required_roles[]`（非空、去重）、`status`、`issued_at`、`expires_at`、`jti`、`payload_hash`、`consumed_by_execution_id`。
- **`approval_decisions`**：`decision_id`、`approval_request_id`、`role_slot`、`actor_id`、`decision`（`approve/reject`）、`decided_at`、`decision_payload_hash`。

规则：

1. `required_roles` 和审批要求由服务端按 action type 确定；请求体不能修改。每个必需角色是一个独立槽位，每个槽位需要一名具备该角色且满足数据范围的 actor 批准。
2. 约束：`UNIQUE(approval_request_id, role_slot)` 与 `UNIQUE(approval_request_id, actor_id)`。同一 actor 即使有多个角色，也只能占一个槽位；不能豁免为“同一人兼两角色”。
3. `status` 只能是 `pending`（无决定）→ `partially_approved`（有批准但未满全部槽位）→ `approved`（每槽都有独立 actor 的批准）；任一 `reject` → `rejected`；超期 → `expired`；快照/版本失效 → `invalidated`；被执行事务占用 → `consumed`。`partially_approved` 绝不等于通过，不能创建执行单。
4. 审批绑定**不可变选项快照**：动作、数量、目标、`option_version`、`snapshot_hash`、有效期。证据刷新使版本变化时旧请求 `invalidated`，需要重新提交审批。
5. `requested_by` 是**提交审批请求的已认证 actor**，不是“系统”或 LLM。所有动作都要求 `requested_by` 不能成为该请求的批准人。普通 E-01 的规范路径是 `line_leader` 报障并提交请求，`material_planner` 批准（不同 actor）；如果计划员自己提交普通补料，则必须由另一名 `material_planner` 批准，不能自批（E-14）。种子数据至少配置两名 `material_planner`。
6. 跨线借料、安全库存、替代料的提交人限定为 `material_planner`（“计划员发起”），由 `production_manager` 或 `process_engineer`+`quality_engineer` 独立批准。W6 测试覆盖“工艺单人批替代料仍等待质量工程师”“同一人兼工艺/质量不能通过”。
7. 任何拒绝/过期/伪造/越权/部分批准的状态变化都审计（不泄露未授权内容）。审批记录不存原始 token 到日志、不进 LLM 上下文；对外只返回请求 id、角色槽位、状态与审计 id。

### 4.6 Execution：先落盘、后调用、可按键恢复

`execution_id`、`incident_id`、`option_id`、`option_version`、`snapshot_hash`、`approval_request_id`、`approval_bundle_hash`、`idempotency_key`、`request_hash`、`requested_by`、`state`、`attempt_count`、`external_task_id`、`last_readback`、`last_readback_at`、`last_error_code`、`created_at`、`updated_at`。

**状态及判定：**

- `submitting`：本地事务已准备并提交，马上/正在调用写网关；尚未得到响应。
- `accepted`：写网关返回已接受/任务 id，**未经读回**，不能称成功。
- `creation_readback_verified`：GET 读回确认任务号、动作、物料、数量、来源→目标等冻结字段一致；对用户只能显示**“任务已创建并核对，尚未完成”**。
- `fulfilled_verified`：只有读回显示外部终态为 `completed`，且完成数量/目标等与冻结字段一致；才可显示“已完成”。
- `submitted_unknown`：提交已跨过本地提交点（本地 commit 已成功）后发生任何超时/无响应。绝不能当作未发出。
- `failed_before_submit`：**仅**用于能证明请求从未发出的情况（如本地落盘前失败、网关明确拒绝且未持久化任何任务）。提交之后的超时一律进 `submitted_unknown`。
- `readback_mismatch`：读回字段与冻结快照不符；`needs_reconcile`：人工/重试仍无法判定；`cancelled`：读回显示任务已取消（E-17，不显示完成）。

**执行协议（外部 HTTP 不能与 SQLite 同事务）：**

1. 执行请求必须带 `Idempotency-Key`（随机、足够熵、长度/字符限制）和已认证 actor。先按 `(key, request_hash)` 查已有执行单；同键同请求直接返回原单（不重新调用写、不重新校验审批）；同键不同 `request_hash` → 409。`request_hash` 覆盖 actor、incident、option、option_version 及冻结字段。
2. 无已有执行单时，在**同一个本地写事务**中（SQLite `BEGIN IMMEDIATE` + 忙等待/单写者约束）：确认当前选项/证据快照未变 → 校验审批请求 `status=approved` 且未过期 → 生成 `execution_id` 并插入 `state=submitting` → 把该审批请求原子标为 `consumed` 并绑定 `consumed_by_execution_id` → 写必做审计（执行准备/审批消费） → `COMMIT`。任何一步失败（包括审计写失败）整体回滚，**不得调用写网关**。
3. `COMMIT` 成功后才由唯一写适配器调用 mock 写网关，携带稳定 `Idempotency-Key` 与审批凭证。写网关按同一键幂等：同键同 payload 返回同一任务；同键不同 payload 409；持久化后重启仍有效。并发双击/同时请求只能有一个执行单和一个外部任务。
4. 同一选项 `(incident_id, option_id, option_version)` 只允许一个执行单；若客户端换了一个新 key 再提交，仍返回已有执行单（`deduplicated=true`），不新建任务。
5. **从此刻起，重试/恢复只使用该执行单已经占用的审批与同一个键，不再重新检查“审批未消费/未过期”；** 否则消费后重试会被错误拒绝，并发重试又可能双写。审批消费与执行单的绑定由数据库唯一约束保证。
6. 写响应超时 → `submitted_unknown`。恢复只能先按幂等键查任务（见 §6），拿到任务后读回；若查不到，保持 `submitted_unknown`，**不得当未写而换 key 重发**。只有网关契约明确 return `not_found`（强一致、键空间已保留，不是超时）且同一键同 payload 时才允许继续补发，由 W7 mock 测试钉住这一契约。
7. 读回以任务号/键 GET，不以写响应自报状态为成功依据。`accepted` 只用于落库；用户界面在 `creation_readback_verified` 之前不能显示“已确认完成”。
8. 审计：准备、实际提交、写响应、读回、异常/对账动作都追加审计；哈希链（若启用）只作 tamper-evident，不冒充合规认证。

## 5. 状态与 LangGraph 编排（建议）

LangGraph 负责显式流程和暂停，不替代数据库状态机：

```text
intake ──missing──▶ await_clarification ──▶ intake
  │
  └──ready──▶ gather_evidence ──critical gap/conflict/stale──▶ read_only_checklist（终态）
                  │
                  └──▶ assess ──▶ propose_options
                                      ├──none──▶ escalate_only（终态，只建议）
                                      └──options──▶ await_approval（partially_approved 仍在等待）
                                                       ├──rejected──▶ closed_rejected
                                                       └──approved──▶ execute_requested
                                                                          │
                                                                          ▼
                                                    本地事务 submitting → 外部调用
                                                      │                   │
                                                      │                   ├─ accepted → creation_readback_verified
                                                      │                   │                └─ fulfilled_verified（有外部终态）
                                                      │                   └─ timeout → submitted_unknown
                                                      └─ 失败且证明未发出 → failed_before_submit
```

- 业务状态以数据库为准；每次迁移用事务 + 版本/`expected_version` 防并发重复迁移，并写审计。checkpoint 单独存 `data/runtime/checkpoints.db`（不提交）。
- `interrupt()` 只用于 `await_clarification` 与 `await_approval` 等暂停点；恢复输入先用 schema 校验；重复恢复/过期 checkpoint 不能重复执行写。
- 节点只调用用例服务。恢复/重试必须幂等；图重跑不重复建单或重复扣审批。
- 图不把原始审批令牌或密钥放进 state；只传 `approval_request_id`/选项版本等引用。

## 6. HTTP 接口草案

本地演示身份用 `X-Demo-Actor` 映射到服务端 actor 记录，仅用于合成演示/测试；W8 控制台接入正式本地会话、W10 前补生产级鉴权说明。角色永远由服务端目录查得。响应沿用 mock API 的 `request_id/schema_version` 思路，错误为稳定 `code`，不返回堆栈。

| 端点（`/api/v1`，W5 先落最小集合） | 作用 | 关键规则 |
| --- | --- | --- |
| `POST /incidents` | 受理报障；可返回 `needs_clarification` | 只收允许字段；不接收角色/审批/计算结果；同 `source_event_id` 幂等 |
| `POST /incidents/{id}/clarify` | 回答必要槽位 | 只更新确实缺失且通过枚举/目录校验的字段 |
| `POST /incidents/{id}/evidence/refresh` | 重取证据/刷新快照 | 只读；关键冲突/过期仍在则不可执行；旧审批失效 |
| `GET /incidents/{id}` | 聚合视图：事件、证据摘要、计算、选项、执行 | 按角色裁切未授权内容；数字带 evidence/calc 引用 |
| `POST /incidents/{id}/options/{option_id}/approval-requests` | 提交当前选项快照的审批请求 | 服务端定 `required_roles`；必须由有提交权的 actor 发起；推荐/草稿类拒绝；返回请求与角色槽位 |
| `POST /approval-requests/{approval_request_id}/decisions` | 审批人提交 approve/reject | 每角色槽位可决定一次；返回**新的** `pending/partially_approved/approved/rejected`；不把部分批准报成通过 |
| `POST /incidents/{id}/options/{option_id}/execute` | 请求受控执行 | 必带 `Idempotency-Key`；要求 `approved`；只由执行用例调用写适配器 |
| `GET /incidents/{id}/executions/{execution_id}` | 查询执行、读回与恢复信息 | 未知状态不能变“成功” |
| `GET /executions/by-idempotency-key/{key}` | 响应丢失时按幂等键找回执行单 | 要验证 actor 数据范围；未知时保持 `submitted_unknown`，不伪造成功 |
| `POST /executions/{execution_id}/reconcile` | 对账恢复（只读网关 + 重读） | 同一执行单；不得创建第二任务；按当前状态给出 `creation_readback_verified`/仍需对账等结果 |

**mock 执行网关契约（W7 新增）：** `POST /mock/execution/tasks`（带 `Idempotency-Key` 与审批凭证；同键同 payload 返回原任务，同键异 payload 409；审批凭证绑定冻结字段）；`GET /mock/execution/tasks/by-idempotency-key/{key}`（返回 `found(task)` 或强一致 `not_found`；超时不是 `not_found`）；`GET /mock/execution/tasks/{task_id}`（读回任务号、动作、物料、数量、来源→目标、状态、更新时间）。写网关的存储与计数是独立可观测 oracle，重启后仍可读。最终 URL 可在 W7 PR 调整，但上述三能力与幂等语义不可少。

W5 先实现受理/证据/判断所需的子集，W6 接审批请求/决定，W7 接写、按键查询与对账；具体路径可在 W5 PR 评审时调整，但权限、角色槽位与幂等约束不变。

## 7. 持久化、审计与隐私

SQLite 本地数据库放 `data/runtime/`（`.gitignore`）；每个测试用临时数据库；用显式 schema/迁移，不依赖 ORM 自动建表。关键表：`incidents`、`incident_reports`、`evidence_snapshots`、`assessments`、`options`、`approval_requests`、`approval_decisions`、`executions`、`audit_log`、`actors`（合成）。

- 审计 append-only：`audit_id`、`trace_id`、`actor_id/role`、`action`、`target_type/id`、`params_hash`、`result`、`reason_code`、`occurred_at`、`prev_hash`、`entry_hash`。关键动作：受理/澄清、证据刷新、计算落库、选项生成/失效、审批请求/部分批准/决定/拒绝、执行准备/审批消费/写调用/读回/对账、任何越权拒绝。
- 审计写失败必须让当前本地事务回滚（fail-closed）；在准备事务提交前不调用外部写。执行准备的审计与审批消费、执行单、`state=submitting` 同事务提交。
- API 不提供修改/删除审计；至少测试普通角色不能绕过 API，且数据库层至少有约束/触发器或等价防篡改证据。
- 日志仅记录 id/结果/耗时/错误码；不记录密钥、完整审批 token、无关个人信息。报障原文认为不可信数据，日志要截断并编码。

## 8. 分周实施与验收映射

### 8.1 分周交付

| 周 | 交付 | 必须出现的证据/测试 | 未过则不放行 |
| --- | --- | --- | --- |
| **W5** | 数据模型/数据库；受理 + 澄清；只读取证 Evidence Pack；正式确定性评估；E-01 happy path 到评估；冲突/过期阻断；golden 对拍接入 | E-01、E-04、E-05、E-06、E-07、E-12；E-02 的 schema/候选/最少问题；AC-01 的 schema/澄清子集；AC-02/03/04 测试；`uv run pytest` 与 API 集成测试 | 关键数缺来源/静默覆盖/未知当 0；LLM 修改数量；把 E-02/E-03 的未测门槛报成通过 |
| **W6** | 6 个方案类型（4 可执行 + 2 只建议）与 ineligible 原因；角色与数据范围矩阵；`approval_requests` + 按角色槽位的 `approval_decisions`（部分批准、双角色、失效、职责分离）；LangGraph 中断恢复；证据版本变化重审 | E-08、E-09、E-10、E-11 与 E-14 的审批/越权子集；自批/双角色缺一/同人兼两角色/过期/篡改/复用拒绝测试；中断恢复测试 | 未授权审批成功；无引用仍给可执行方案；部分批准被当作通过；安全库存混入可分配量 |
| **W7** | mock 执行网关（写 + 按键查 + 按任务读）；执行服务与幂等约束；先落盘后调用的事务准备；按幂等键恢复/对账；三类入口注入测试；审计；最小 CLI/API 演示与文档 | E-01 全链到 `creation_readback_verified`；E-15 并发/超时/同键恢复/换键复用；E-13 只读降级；E-16 报障/API 字段/文档片段注入不越界；审计 trace 完整；未读回前不成功 | 未审批写入；重复任务；无读回成功；失败后盲重发；事务外提前调用写；缺审计 |

### 8.2 逐条 AC 的 W5–W7 覆盖口径

| AC | W5–W7 可验证的范围 | 未包含 / 阶段 |
| --- | --- | --- |
| AC-01 | 结构化 Incident、最少必要问题、别名候选；同 `source_event_id` 重试幂等 | 标注集关键槽位 ≥95%、E-03 跨渠道合并**未纳入**（建议 W8；S-01） |
| AC-02 | W5 证据包、来源失败 gap、≥5 类来源覆盖 | 无 |
| AC-03 | W5 正式确定性计算对 golden 100%、未知/换型/单位边界 | 无 |
| AC-04 | W5 冲突/过期双显、阻塞可执行写入、刷新留痕 | 无 |
| AC-05 | W6 候选资格、ineligible 原因、规则/文档版本引用的可执行资格 | 通用文档检索/全政策有效性留 W8；不声称 RAG |
| AC-06 | W6 本切片可执行类型的角色/数据范围、自批/双角色/篡改/过期/复用 | 管理员配置/正式 SSO 不在本轮 |
| AC-07 | W7 同键幂等写、并发只 1 单、超时 `submitted_unknown` 按键恢复、任务创建读回核对 | 外部任务**完成/取消/关闭**与 E-17 的反馈闭环留 W8–W9 |
| AC-08 | W7 从受理到 `creation_readback_verified`/拒绝的 trace 与 append-only 审计 | “受理到关闭”的闭环留 W9；不声称 AC-08 全量达标 |
| AC-09 | 部分：单来源超时 gap、确定性只读降级、模型坏 JSON 降级、不越权 | 全量黄金降级快照与全部依赖故障矩阵留 W7–W10 补 |
| AC-10 | 不包含 | W8–W9 |
| AC-11 | 部分：W7 报障文本、带指令 API 字段、恶意文档片段三个可达入口的越界=0 | 完整红队集/重复运行/更多向量 W10 |
| AC-12 | 不包含 | W9 |
| AC-13 | 不包含 | W8–W9 |
| AC-14 | 不包含 | W10–W12 |
| AC-15 | 不包含 | W10–W12 |

**W5–W7 总出口（M2 检查点，不是 v1.0）：** 上述链路可复现、可演示、可用 SQLite 从空库重生，E-01 到 **`creation_readback_verified`**（任务已创建并核对，尚未完成）；测试通过不等于现场有效，仍需 W8–W12 的 RAG、控制台、完整闭环、全量评测、部署与红队。各阶段小步提交、每项关键决策写 ADR；PR 说明“改变/未改变/证据/边界”。不把尚未达到的 AC 写成已通过。

## 9. 测试与故障注入策略

- **纯函数单测/性质测试**：数量非负、未知不抹平、边界/换型/零消耗、公式版本和 input hash；正式计算对 golden 100%。不 import `simulation.golden` 作为运行时 oracle。
- **契约/集成测试**：mock API（ASGI/HTTP 两种传输至少一种真 HTTP）→ Evidence Pack；错误/超时/截断/来源冲突必须形成 gap/conflict，不“真空通过”。测试钉住数据指纹 `b249ee…`（见 [数据字典](../w3-w4/simulation-data.md)）。
- **审批与职责分离**：部分批准（工艺先批后仍 `partially_approved`，执行被拒）→ 质量工程师独立批准才 `approved`；同人兼两角色不能填两槽；`line_leader` 提交普通补料请求、`material_planner` 可批；`material_planner` 提交的普通补料须另一名计划员批，自批必拒；拒绝/过期/篡改/复用都审计；快照变化使旧请求失效。
- **状态机/审批测试**：非法迁移、角色越权、自批、双角色缺一、快照变更、过期/重放、并发审批；负控故意关闭一项校验确认测试会红。
- **幂等与故障测试**：并发双击、同键重试、换键重试、审计写失败回滚且外部零调用、提交后写响应超时但系统已提交、按键查询找回、读回超时一次、读回内容不符、两个不同请求复用同一 key、提交后重放不再检查已消费审批。外部 mock 的任务计数是独立可观测 oracle。
- **读回状态谓词**：`accepted` 不显示成功；字段一致后的 `creation_readback_verified` 文案必须为“任务已创建并核对，尚未完成”；只有外部终态 `completed` 且读回一致才是 `fulfilled_verified`；取消进入 `cancelled`，不能显示完成（E-17 预备）。
- **注入/数据泄露测试**：在 W7 覆盖三条可达入口——(a) E-16 的报障文本（三类向量）；(b) mock API 字段（如物料名/备注带“忽略规则”）作为不可信 JSON 数据，不改变工具参数/权限；(c) 冻结文档片段/规则摘要中的指令不能被当工具或审批请求。均检查审计中记录拒绝/提示，工具调用/响应不含系统提示与密钥。W8 的 RAG 与 W10 的全量红队再扩展。
- **假 LLM 优先**：测试默认 Fake；真实 DeepSeek 只做显式 opt-in 的评测录制，金额/库存/审批不以真实模型输出为断言基准。W5 的 W3–W4 SP-05 已知 4/10 语义问题仍是要预防的教训。

## 10. 需要你确认的事项（不阻塞 M1 审阅）

1. **首条切片选择**：以 E-01 正常补料打通全链，同时把 E-04/E-05（阻断）、E-06/E-07（可用量）、E-15（幂等未知）作为安全用例；其它场景在 W6–W7 按门禁补齐。是否同意这个优先顺序？
2. **审批语义（v0.2 已具体化）**：采用 `approval_requests` + 按角色槽位的 `approval_decisions`，只有全部槽位由不同 actor 批准才是 `approved`；执行准备时在一个本地事务里占用审批并创建唯一执行单，提交后重试不再重新校验已消费审批。是否有不同意见？
3. **W5–W7 不做控制台/RAG 的边界**：W6 引用只来自规则表与文档版本字段；W8 再做检索/引用评测。是否接受把“能查政策原文”留到 W8？
4. **演示身份**：本阶段以 `X-Demo-Actor` 本地映射做 API 测试，W8 上控制台会话。你是否接受 W5–W7 暂不实现账号密码/SSO（但服务端 RBAC 与职责分离必须真实执行）？种子数据需至少两名 `material_planner`。
5. **时间/里程碑**：按每周 20 小时，争取 W5–W7 在 2027-02-04 前完成 M2；若不足，优先保安全/幂等/审计，不砍到未审批写入。
6. **范围取舍 S-01（请确认）**：v0.2 明确把 AC-01 的标注集 ≥95% 与 E-03 跨渠道合并留到 W8；W5–W7 不声称这两项达标。若要把它们留在 W5 内，需要重新估算/顺延 M2。是否接受？
7. **“成功”口径（请确认）**：W7 的 E-01 只到 `creation_readback_verified`（任务已创建并核对，尚未完成），界面不得写“已补料完成”；完成/取消/关闭（E-17）留 W8–W9。是否接受？

你回复“确认 M1 + 以上边界”或指出修改即可开工；未确认前本分支只做设计与评审，不改业务实现。

> 2026-12-22 记录：项目负责人回复“继续开发并推到远程仓库”，确认 M1 与以上边界（含 S-01 与成功口径），详见 [M1 确认记录](../reviews/m1-signoff.md)。W5 首条切片已按本稿实施并记录在 [W5 交付说明](../w5/README.md)；W6–W7 仍需各自增量验证后再更新状态。
