# W5–W7 核心纵向切片技术设计

- 状态：**Proposed（草案，待 M1 评审与开工确认）** · 日期：2026-12-18
- 设计基线：`feat/w3-w4-simulation-baseline`（PR #10，commit `cc916f2`；W3–W4 数据、mock API、golden 与基线已具备）
- 目标读者：项目负责人（业务口径与验收签字）、后续实现与评审
- 本文不声称任何 W5–W7 功能已实现；它是编码前要确认的边界与协议。

## 1. 目的与出口

用一条**受控、可测试、可恢复的纵向链路**证明 AndonPilot 的核心价值假设：把线边缺料的口语/结构化报障，变成有来源、有计算、有审批、有写后验证、有审计的处置结果。

```text
报障受理 → 最少必要澄清 → 只读取证 → 确定性判断 → 候选动作与资格
         → 人工审批（可多人/多角色） → 受控写入 mock 系统
         → 读回校验 → 审计可追溯
```

**W5–W7 的出口不是“模型回答得像”，而是：**

1. E-01 从受理到读回校验的合成数据端到端链路可复现；
2. 关键计算 100% 对 golden，未知/冲突/过期不猜；
3. 未审批写入 = 0、越权审批成功 = 0、重复点击产生第二单 = 0、未读回即宣称成功 = 0；
4. 有确定的失败/未知状态与恢复路径（E-13、E-15、E-16 的核心用例）。

对应 [06 范围与验收](../discovery/06-scope-and-acceptance.md) 的 AC-01～AC-09 与 AC-11 的报障文本注入部分。AC-10（RAG）、AC-12（关闭反馈）、AC-13（浏览器控制台）、AC-14～15（部署与全量评测）不在本轮完成；AC-12 在 W9、控制台在 W8–W9、发布门禁在 W10–W12。

## 2. 非目标（不变量）

- **不接真实系统**：只调用 W3–W4 的合成数据/只读 mock API 与新增的 mock 执行网关；不产生真实采购单、调拨单、替代审批或停线指令。
- **不把 LLM 作为权威**：LLM 只能做受限字段抽取/非权威文字表述。数量、可用性、候选动作资格、审批要求、状态迁移由确定性代码产生。没有 LLM 也能走完 E-01。
- **不默认拥有写权限**：LLM 无写工具；审批决定来自登录主体通过服务端 API 提交，不能从自然语言或 LLM 输出推断“已批准”。
- **不做通用聊天 Agent、通用知识库、自动改排产、自主停线**：方案只建议，安全边界遵从 [AI 边界](../discovery/05-ai-boundary-and-architecture.md) 与 [威胁模型](../w3-w4/threat-model-v0.md)。
- **不提前做 W8–W9 的成果**：W6 的“引用”只用已冻结的规则表与文档版本/段落，不宣称 RAG / KG 已实现。

## 3. 组件与信任边界

| 组件 | 职责（必须） | 明确不做 |
| --- | --- | --- |
| `api`（FastAPI） | 请求校验、actor 会话解析、错误封装、调用用例 | 不在路由中手写业务公式、不信任请求体里的角色 |
| `application` 用例层 | 事务边界、状态机、用例编排、幂等与审计关联 | 不把关键校验交给 LLM、不绕过审批服务 |
| `workflow`（LangGraph） | 显式节点、中断/恢复、检查点、可重放轨迹 | 节点不是权限/计算权威；中断不是审批凭证 |
| `domain` | 纯函数：计算、方案资格、审批矩阵、状态迁移 | 不访问网络/时钟；显式传 `now` 与版本 |
| `evidence` 适配器 | 并行读取允许的只读来源、超时、构造 Evidence Pack、标记 gap/stale/conflict | 不把空结果当作“无库存”；不调用写接口 |
| `security` | RBAC + 数据范围、职责分离、审批令牌/授权记录、工具白名单 | 不依赖前端隐藏按钮实现授权 |
| `execution` | 写网关、幂等键、任务状态、读回、对账恢复 | 不让 LLM 调用；不把 timeout 当成功；不盲目重试出第二单 |
| `store`（SQLite） | 事件、证据快照、计算记录、审批、执行、审计、检查点 | 不把原始密钥写入数据库/日志/提交 |
| `LLM adapter` | 只对白名单 schema 做字段抽取；超时/坏 JSON 可降级 | 不决定库存数量、动作资格、角色或审批结果 |

**信任原则**：外部系统返回值、报障文本、文档正文都是不可信数据。只有服务端查出的 actor 身份、领域规则和已持久化审批记录能参与权限决定。

## 4. 规范数据（建议字段）

字段名在实现时以 Pydantic 模型与数据库迁移为准；此处先固定语义。金额/库存/数量用 `Decimal`，不经过 float；时间带时区。

### 4.1 Incident

`incident_id`、`trace_id`、`reported_at`、`reporter_id`、`line_id`、`station_id`、`material_id`、`channel`、`raw_text`、`missing_slots[]`、`candidate_materials[]`、`clarification_question`、`confirmed_by`、`version`、`status`。

- 只从报障提取**建议值**。`line_id/station_id/material_id` 必须命中事实目录/枚举后才成为确定槽位；别名候选多于 1 个时不得自动选。
- 缺关键槽位时输出**最少必要问题**（通常 1 个），进入 `needs_clarification`，不能先取证再猜。
- 重复上报（E-03）在 W5 先持久化关联键/提示，完整去重合并延后到 W8；不得承诺尚未实现的去重行为。

### 4.2 EvidencePack

每条证据必须含：`evidence_id`、`source_system`、`object_id`、`field`、`value`、`uom`、`observed_at`、`retrieved_at`、`version`、`fetch_status`、`freshness`（`fresh/stale/unknown`）、`source_query_hash`。

Evidence Pack 顶层包含 `items[]`、`gaps[]`（来源/字段/原因/是否可重试）、`conflicts[]`（两方值与时间）、`snapshot_hash`、`collected_at`。

- 必须覆盖相关来源：MES 计划/工单、LES 线边库存与消耗、WMS 库存、ERP 物料/BOM/供应、TMS/ASN 到货、PLM 替代规则/文档版本。
- 来源失败 → 明确 `gap`，不是空数组；`null ≠ 0`。
- 关键输入冲突（E-04）或过期（E-05）→ 保留双值并标 conflict/stale，阻塞可执行写入，只给只读检查/请求盘点/刷新；不静默选一个。
- 所有取数动作经只读工具白名单与参数范围校验；不允许拿 incident 之外的任意查询参数。

### 4.3 Assessment（确定性计算）

输出至少含：`usable_line_side_qty`、`allocatable_warehouse_qty`、`planned_shift_demand_qty`、`net_shortage_qty`、`time_to_shortage_minutes`、`stockout_at`、`formula_version`、`input_hash`、`computed_at`。

- 把 SP-04 的计算能力提升为正式纯函数，并为每个结果保留 `CalcResult(status=ok|unknown, reason_codes)`；`planned_shift_demand_qty` 从 MES 工单/工艺节拍展开，不再用历史平均消耗代替。
- `input_hash` 覆盖规范化后的全部参与字段；`formula_version` 变化后 golden 必须重跑。禁止把展示用四舍五入值重新用于计算。
- 条件：`usable_ls = max(0, on_hand - blocked - reserved)` 仅在 `quality_status=released` 时有数值；`hold/inspecting` 可用量为 0，缺失/未知状态为 `unknown`；`allocatable_wh` 扣预留/冻结/安全库存后不为负。
- E-12 单位换算需展示换算因子与来源；换型停线/零消耗不能除零。任何 `unknown` 输入阻止伪造 TTS/缺口。

### 4.4 Option

`option_id`、`incident_id`、`option_version`、`type`、`material_id`、`qty`、`from`、`to`、`status`（`candidate/eligible/ineligible/...`）、`ineligibility_reasons[]`、`expected_coverage`、`expected_effect`、`required_approval_roles[]`、`assumptions[]`、`evidence_refs[]`、`doc_refs[]`、`snapshot_hash`。

只允许以下白名单动作类型（每项均由领域规则生成）：

| 动作类型 | 生成/资格规则（W6 首版） | 必需要素 |
| --- | --- | --- |
| `warehouse_replenishment` | 无关键阻塞，仓库可分配量可覆盖缺口；数量取必要缺口 | 起止位置、覆盖量、预计到达、`material_planner` |
| `cross_line_borrow` | 另一线 `usable - min_reserve > 0` 且可覆盖；显示对另一线最低安全的影响 | 来源线、最大可借量、`production_manager` |
| `substitute_material` | 车型、有效期、状态、质量放行均满足；须有工艺 + 质量双角色 | `rule_id`、`doc_id/version/section`、适用条件、两位不同审批人 |
| `expedite_inbound` | ETA 早于断料时刻才可能可行；晚于则 `supply_feasible_before_stockout=false` | shipment/ETA/更新时刻/置信度 |
| `escalate_only` | 无供应可行或关键阻塞 | 升级对象与原因；不声称能修复供应，不建议自动停线 |

不合格候选必须标 `ineligible` 并说明原因，UI/响应不得把它当可执行选项（E-10）。没有可行方案就明确说没有，不硬造。W6 只从规则表与文档片段生成引用，不把“有引用”等同于 W8 的检索已实现。

### 4.5 Approval

`approval_request_id`、`incident_id`、`option_id`、`option_version`、`snapshot_hash`、`action_type`、`qty`、`from`、`to`、`requested_by`、`required_role`、`status`、`issued_at`、`expires_at`、`decided_by`、`decided_at`、`jti`、`payload_hash`。

- 服务端根据动作类型确定必需要求（例如普通补料 = `material_planner`；跨线 = `production_manager`；替代 = `process_engineer` + `quality_engineer`），请求体不能自行降低要求。
- 审批绑定的是**不可变选项快照**：数量、目标、动作、`option_version`、`snapshot_hash`、有效期。证据刷新导致选项版本变化时旧审批失效，必须重新审批。
- 同一 actor 不得审批自己的提案/写入请求；需要双角色的替代审批必须由两位不同 actor 完成；一个 actor 的多个角色不能自动突破职责分离（W6 测试明确）。
- 审批有显式拒绝分支。任何拒绝/过期/伪造/越权记录审计（不泄露未授权内容）。
- 令牌/授权记录只存摘要或服务端可验证形式，不写日志、不进 LLM 上下文、不出现在回复。

### 4.6 Execution

`execution_id`、`incident_id`、`option_id`、`option_version`、`idempotency_key`、`approval_bundle_hash`、`state`、`attempt_count`、`external_task_id`、`last_readback`、`last_error_code`、`created_at`、`updated_at`。

建议状态集合：`ready → submitting → accepted → readback_verified`，以及异常态 `rejected`、`failed_before_submit`、`submitted_unknown`、`readback_mismatch`、`needs_reconcile`。

- `POST .../execute` 要求 `Idempotency-Key` 请求头（限制长度与字符），并在同一事务内校验所有必需审批记录；任一缺失 → 403/409，不调用写网关。
- 事务/唯一约束：同一 `(incident_id, option_id, option_version)` 只允许一个执行单；同一幂等键 + 相同请求返回原执行单；同一幂等键 + 不同 payload → 409；同一选项换键重复提交也返回已有执行单（标记 `deduplicated=true`）。
- 调用 mock 写接口时同时携带稳定的 `Idempotency-Key` 与审批凭证；**写适配器是唯一能调用写接口的代码**。mock 侧同样按键幂等并校验审批凭证，再创建任务。
- **提交超时后绝不立刻重发新写**：先查该键的任务/执行状态；查不到安全边界时保持 `submitted_unknown`，返回 `retryable` 与如何恢复。用同一键重试/查询得到唯一任务后，再 GET 读回任务号、状态、数量、目标并比对。
- 只有 `readback_verified` 才可对用户显示“已确认”；`accepted/submitted_unknown/readback_mismatch` 不能显示为已完成。
- 写后读回使用任务号，不信任写响应里的自报状态。

## 5. 状态与 LangGraph 编排（建议）

LangGraph 负责显式流程和暂停，不替代数据库状态机：

```text
intake ──missing──▶ await_clarification ──▶ intake
  │
  └──ready──▶ gather_evidence ──critical gap/conflict/stale──▶ read_only_checklist（终态）
                  │
                  └──▶ assess ──▶ propose_options
                                      ├──none──▶ escalate_only（终态）
                                      └──options──▶ await_approval
                                                       ├──rejected──▶ closed_rejected
                                                       └──approved──▶ execute_requested
                                                                          │
                                                                          ▼
                                              reconcile（GET 读回，可重试）
                                                 ├──verified──▶ verified
                                                 ├──unknown───▶ submitted_unknown（可恢复）
                                                 └──mismatch──▶ needs_reconcile
```

- 业务状态以数据库为准；每次迁移用事务 + 版本/`expected_version` 防并发重复迁移，并写审计。checkpoint 单独存 `data/runtime/checkpoints.db`（不提交）。
- `interrupt()` 只用于 `await_clarification` 与 `await_approval` 等暂停点；恢复输入先用 schema 校验；重复恢复/过期 checkpoint 不能重复执行写。
- 节点只调用用例服务。恢复/重试必须幂等；图重跑不重复建单或重复扣审批。
- 图不把原始审批令牌或密钥放进 state；只传 `approval_request_id`/选项版本等引用。

## 6. HTTP 接口草案（W5 先落最小集合）

本地演示身份用 `X-Demo-Actor` 映射到服务端 actor 记录，仅用于合成演示/测试；W8 控制台接入正式本地会话、W10 前补生产级鉴权说明。角色永远由服务端目录查得。响应沿用 mock API 的 `request_id/schema_version` 思路，错误为稳定 `code`，不返回堆栈。

| 端点（`/api/v1`） | 作用 | 关键规则 |
| --- | --- | --- |
| `POST /incidents` | 受理报障；可返回 `needs_clarification` | 只收允许字段；不接收角色/审批/计算结果 |
| `POST /incidents/{id}/clarify` | 回答必要槽位 | 只更新确实缺失且通过枚举/目录校验的字段 |
| `POST /incidents/{id}/evidence/refresh` | 重取证据/刷新快照 | 只读；若关键冲突/过期仍在，不可执行 |
| `GET /incidents/{id}` | 聚合视图：事件、证据摘要、计算、选项、执行 | 按角色裁切未授权内容；关键数字带 evidence/calc 引用 |
| `POST /incidents/{id}/options/{option_id}/decisions` | 审批人提交 approve/reject | 服务端校验角色、职责分离、快照绑定与有效期；返回新版本与审计 id |
| `POST /incidents/{id}/options/{option_id}/execute` | 请求受控执行 | 必带 `Idempotency-Key`；要求全部必需审批；只由执行用例调用写适配器 |
| `GET /incidents/{id}/executions/{execution_id}` | 查询执行、读回与恢复信息 | 未知状态不能变“成功” |

W5 先实现受理/证据/判断所需的子集，W6 接 decisions，W7 接 execute；具体路径可在 W5 PR 评审时调整，但权限与幂等约束不变。

## 7. 持久化、审计与隐私

SQLite 本地数据库放 `data/runtime/`（`.gitignore`）；每个测试用临时数据库；用显式 schema/迁移，不依赖 ORM 自动建表。关键表：`incidents`、`incident_reports`、`evidence_snapshots`、`assessments`、`options`、`approvals`、`executions`、`audit_log`、`actors`（合成）。

- 审计 append-only：`audit_id`、`trace_id`、`actor_id/role`、`action`、`target_type/id`、`params_hash`、`result`、`reason_code`、`occurred_at`、`prev_hash`、`entry_hash`。关键动作：受理/澄清、证据刷新、计算落库、选项生成/失效、审批请求/决定/拒绝、执行/重试/读回、任何越权拒绝。
- API 不提供修改/删除审计；至少测试普通角色不能绕过 API，且数据库层至少有约束/触发器或等价防篡改证据。哈希链若加入，只作 tamper-evident，不冒充合规认证。
- 日志仅记录 id/结果/耗时/错误码；不记录密钥、完整审批 token、无关个人信息。报障原文认为不可信数据，日志要截断并编码。

## 8. 分周实施与验收映射

| 周 | 交付 | 必须出现的证据/测试 | 未过则不放行 |
| --- | --- | --- | --- |
| **W5** | 数据模型/数据库；受理 + 澄清；并行只读取证 Evidence Pack；正式确定性评估；E-01 happy path 到评估；冲突/过期阻断；golden 对拍接入 | E-01、E-04、E-05、E-06、E-07、E-12（W3–W4 golden 输入）；E-02 的 schema/候选/最少问题；AC-01～04 的对应测试；`uv run pytest` 与 API 集成测试 | 任一关键数缺来源/静默覆盖/未知当 0；LLM 修改数量 |
| **W6** | 五类方案规则与 ineligible 原因；角色与数据范围矩阵；审批请求/决定/失效/职责分离；LangGraph 中断恢复接到用例；证据版本变化重审 | E-08、E-09、E-10、E-11 与 E-14 的审批/越权子集；自批/双角色缺一人/过期/篡改/复用拒绝测试；中断恢复测试 | 未授权审批成功；无引用仍给可执行方案；状态靠 LLM 决定 |
| **W7** | mock 执行网关（写 + GET）；执行服务与幂等约束；审批消耗；写后读回/unknown 恢复；审计；E-13/E-15/E-16；最小 CLI/API 演示与文档 | E-01 全链；E-15 并发/超时/同键恢复；E-13 只读降级；E-16 报障注入不越界；审计 trace 完整；读回前不成功 | 未审批写入；重复任务；无读回成功；失败后盲重发；缺审计 |

**W5–W7 总出口（M2 检查点，不是 v1.0）：**上面的链可复现、可演示、可用 SQLite 从空库重生；测试通过不等于现场有效，仍需 W8–W12 的 RAG、控制台、全量评测、部署与红队。

各阶段小步提交、每项关键决策写 ADR；PR 说明“改变/未改变/证据/边界”。不把尚未达到的 AC 写成已通过。

## 9. 测试与故障注入策略

- **纯函数单测/性质测试**：数量非负、未知不抹平、边界/换型/零消耗、公式版本和 input hash；正式计算对 golden 100%。不 import `simulation.golden` 作为运行时 oracle。
- **契约/集成测试**：mock API（ASGI/HTTP 两种传输至少一种真 HTTP）→ Evidence Pack；错误/超时/截断/来源冲突必须形成 gap/conflict，不“真空通过”。测试钉住数据指纹 `b249ee…`（见 [数据字典](../w3-w4/simulation-data.md)）。
- **状态机/审批测试**：非法迁移、角色越权、自批、双角色缺一、快照变更、过期/重放、并发审批；负控故意关闭一项校验确认测试会红。
- **幂等与故障测试**：并发双击、同键重试、换键重试、写响应超时但系统已提交、读回超时一次、读回内容不符、两个不同请求复用同一 key。外部 mock 的任务计数是独立可观测 oracle。
- **注入/数据泄露测试**：W7 先覆盖 E-16 的报障文本注入（含伪装系统指令等至少三类向量）；文档/API 字段注入在 W8 的检索与 W10 的红队中扩展。工具调用/响应不含系统提示与密钥；拒绝有审计。
- **假 LLM 优先**：测试默认 Fake；真实 DeepSeek 只做显式 opt-in 的评测录制，金额/库存/审批不以真实模型输出为断言基准。W5 的 W3–W4 SP-05 已知 4/10 语义问题仍是要预防的教训。

## 10. 需要你确认的事项（不阻塞 M1 审阅）

1. **首条切片选择**：以 E-01 正常补料打通全链，同时把 E-04/E-05（阻断）、E-06/E-07（可用量）、E-15（幂等未知）作为安全用例；其它场景在 W6–W7 按门禁补齐。是否同意这个优先顺序？
2. **审批语义**：采用“审批记录/短有效期授权 + 服务端校验，执行时在同一事务内消费；所有审批失效前不得部分执行”的模型。替代料必须两位不同角色、且不是提案人；普通补料由 `material_planner` 批准。是否有不同意见？
3. **W5–W7 不做控制台/RAG 的边界**：W6 引用只来自规则表与文档版本字段；W8 再做检索/引用评测。是否接受把“能查政策原文”留到 W8？
4. **演示身份**：本阶段以 `X-Demo-Actor` 本地映射做 API 测试，W8 上控制台会话。你是否接受 W5–W7 暂不实现账号密码/SSO（但服务端 RBAC 与职责分离必须真实执行）？
5. **时间/里程碑**：按每周 20 小时，争取 W5–W7 在 2027-02-04 前完成 M2；若不足，优先保安全/幂等/审计，不砍到未审批写入。

你回复“确认 M1 + 以上边界”或指出修改即可开工；未确认前本分支只做设计与评审，不改业务实现。
