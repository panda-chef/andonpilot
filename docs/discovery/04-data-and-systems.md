# 04 数据、系统与集成假设

- 版本：v0.1（待评审） · 日期：2026-12-18
- 证据等级：本文的**系统边界、字段与接口均为 [假设]**，来自典型制造 IT 架构与 ISA-95 分层 [R3]、JD 和模拟访谈。没有进行真实客户 IT 盘点。
- 目的：在写代码前先定义“每个数字从哪来、什么时候的、算不算数、出错怎么办”。

> **W3–W4 实装说明（2026-12-18）**：假设已落地为合成数据 `sim-v0.1` 与只读 FastAPI mock。实际字段、可重放异常和 18 个路由以 [W3–W4 数据字典](../w3-w4/simulation-data.md) 为准。与本文原假设相比新增了 `/mock/erp/materials`、`/mock/erp/asns`；WMS/LES 写接口仍未实现，所有 POST 返回 405。后续若真实客户接口与假设不同，走适配器与变更记录，不直接改 golden。

## 1. 模拟工厂的最小背景

| 项目 | 假设值（用于 W3–W4 合成数据） |
| --- | --- |
| 工厂范围 | 单一总装车间（虚构），不跨厂、不涉集团主数据治理 |
| 生产线 | 2 条总装线：`L1`、`L2` |
| 工位 | 每线 12 个工位，共 24 个；由 MES 维护 |
| 车型 | 3 个车型配置：`M1`、`M2`、`M3`（差异体现在部分物料与用量） |
| 班次 | 白班 08:00–20:00，夜班 20:00–08:00，Asia/Shanghai；班次边界要参与计算 |
| 关键监控物料 | 先选 10 个线边关键件（如卡扣、密封条、线束等，均为虚构示例） |
| 数据窗口 | 截至 `2026-12-18T08:30+08:00` 的近 14 天；可重放 |
| 数据规模目标 | 约 60 个物料、180 条 BOM 行、240 张工单、2 万条消耗事件、300 行仓库库存、80 个 PO/ASN、40 个运输单、30 份文档、12 条替代规则；可按场景覆盖需要调整 |
| 时间口径 | 事件时间与观测时间分离；数据库可存 UTC，展示统一带时区；不把“今天/昨天”写入规则 |

> 这些规模是合成的。它们只用于构造具有真实约束的场景，不代表任何真实工厂的体量。

## 2. 系统边界与职责

| 领域 | 系统 | 要回答的问题 | 主要对象 | MVP 访问 | 新鲜度假设 |
| --- | --- | --- | --- | --- | --- |
| 制造执行 | **MES** | 现在在做什么车型、哪张工单、下一张是什么、做到哪个工位？ | 工单、排产序列、报工、工位状态、安灯事件 | **只读**（同步/轮询）；不写 MES | 近实时，事件后约秒级–1 分钟 |
| 企业资源 | **ERP** | 物料主数据、BOM 与版本、采购订单、收货、安全库存参数在哪？ | 物料、BOM、PO、库存参数、供应商 | **只读**；不创建真实 PO | 批量更新，可能分钟–班次级；BOM 按生效日期 |
| 仓储 | **WMS** | 仓库有多少、在哪个库位、什么批次/状态、多少被占用？ | 仓库库存、库位、批次、预留、拣货/调拨任务 | **读**；**受控模拟写**：创建拣货/调拨任务 | 事务后约分钟级；需要 as-of |
| 线边 | **LES** | 线边/工位实际有多少、刚消耗了多少、有哪些拉动信号？ | 线边库存、消耗事件、看板/拉动、线边补料任务 | **读**；**受控模拟写**：线边补料任务 | 近实时（扫描/传感器/人工事件），假设 ≤1 分钟 |
| 运输 | **TMS** | 在途货物的当前位置、承诺/预计到达时间及变化？ | 运输单、车辆/承运商、ETA、运输事件 | **只读** | 事件驱动但可能延迟；ETA 更新时间需显示 |
| 工艺与知识 | **PLM / 文档系统** | SOP、替代料规则、审批矩阵的当前有效版本是什么？ | 文档、版本、适用范围、替代规则、责任人 | **只读 + 检索**；知识草案写入内部库，不写 PLM | 以版本/生效日期为准，不以“文件修改时间”代替 |
| 质量（延伸） | QMS/LIMS（MVP 中用合成字段） | 该物料/批次是否冻结、待检、已放行？ | 质量状态、检验/放行记录 | 只读合成；不接真实 QMS | 假设与 WMS/LES 状态同步；以状态+记录为准 |
| 身份与权限 | 本地模拟 RBAC（后续可对接 SSO/OIDC） | 你是谁、能看什么、能批什么？ | 用户、角色、范围、审批额度 | 本地身份 + 角色表 | 即时；审计不可由普通用户修改 |
| Agent 内部 | AndonPilot 数据库 | 异常单、证据、计算、方案、审批、执行状态、审计是什么？ | Incident、Evidence、CalcResult、Option、Approval、Task、Audit | 内部读写 | 事务一致；所有写带 trace_id |

**MVP 明确不直接接入**：SCADA/PLC 控制、真实 APS 自动排产、真实采购/供应商门户、真实 QMS 放行、财务库存核算。它们作为扩展点在架构中留出适配器接口，但不在本期承诺。

### 边界原则

1. **每个系统仍是自己数据的权威来源（Source of Truth, SoT）**；Agent 不重新定义“真相”，只呈现、比对与解释证据。
2. **默认只读**。只有两类受控写：在模拟 WMS 创建/取消仓库任务、在模拟 LES 创建线边补料任务；都必须经过人工审批并具备幂等键。
3. **不直接连接生产数据库**；Agent 只通过适配器调用每个系统的只读 API 与白名单写接口。模拟服务实现相同的接口形状。
4. **权限先于检索**：文档/数据的 ACL 在查询时过滤，不依赖 LLM 生成后再删除。

## 3. 核心实体与字段字典（v0.1 草案）

字段为 MVP 最小集，命名可在 W3 调整，但语义不可变。

### 3.1 物料与 BOM（ERP / PLM）

**Material**

| 字段 | 含义 | 备注 |
| --- | --- | --- |
| `material_id` | 物料唯一编码 | 业务主键；需处理用户口语别名 |
| `name`, `category` | 名称/类别 | 用于展示与模糊匹配 |
| `base_uom` | 基本单位（如 `PCS`、`M`、`KG`） | 所有计算统一换算到基本单位 |
| `uom_conversions[]` | 换算（如 1 箱=100 件） | 缺失/不匹配必须报错，不能默认 |
| `safety_stock` | 安全库存参数 | 可能是工厂/仓库/物料级策略，具体来源待确认 |
| `key_part_flag` | 是否关键监控件 | 用于筛选 demo 物料，不作为计算依据 |

**BOMLine（版本化）**

| 字段 | 含义 | 备注 |
| --- | --- | --- |
| `bom_id`, `version` | BOM/版本 | 必须按车型与生效期选择 |
| `parent_model_id` | 父车型/配置 | `M1`、`M2`、`M3` |
| `child_material_id`, `qty_per` | 组成与单位用量 | 单位同 `base_uom`；带损耗率时显式写字段 |
| `valid_from`, `valid_to` | 生效区间 | `to` 是否包含要定义；过期版本不能检索为当前规则 |
| `option_condition` | 选装条件（如有） | MVP 可只用车型+日期，选装条件进入扩展 |

### 3.2 计划与消耗（MES / LES）

**WorkOrder / PlanSegment**

| 字段 | 含义 |
| --- | --- |
| `work_order_id`, `line_id`, `sequence_no` | 工单标识与在线顺序 |
| `model_id`, `planned_qty`, `completed_qty` | 车型、计划数、已完成数 |
| `planned_start`, `planned_end` | 计划时间（含班次） |
| `status` | `planned` / `running` / `paused` / `done` / `cancelled` |
| `station_sequence` | 经过的工位序列/节拍（可单独表） |
| `source_updated_at` | MES 数据观测/更新时间 |

**ConsumptionEvent**

| 字段 | 含义 |
| --- | --- |
| `event_id`, `occurred_at`, `ingested_at` | 幂等与时间语义 |
| `line_id`, `station_id`, `material_id`, `qty`, `uom` | 谁消耗了什么 |
| `source` | `scan` / `backflush` / `sensor` / `manual` |
| `work_order_id` | 可空；迟到/迟到冲销必须可追溯 |

> 计算未来消耗不能只看历史平均速率：还应结合 MES 的车型序列、BOM 与剩余计划数量。历史消耗用于校验节拍/发现异常，不能代替对当前工单的需求展开。

### 3.3 库存（LES / WMS）

**LineSideStock（LES）**

| 字段 | 含义 | 口径说明 |
| --- | --- | --- |
| `line_id`, `station_id`, `material_id`, `location_id` | 位置 | 线边库位/料架 |
| `on_hand_qty` | 账面在库数量 | 可能是扫描/传感器/人工更新 |
| `blocked_qty` | 冻结/待检/损坏等不可用数量 | 不能为 0 默认值；缺失即未知 |
| `reserved_qty` | 已为其他用途预留的数量 | 由源系统语义决定 |
| `quality_status` | `released` / `hold` / `inspecting` / `unknown` | 关键字段；未知不能当已放行 |
| `last_counted_at`, `source_updated_at` | 盘点时间 / 系统观测时间 | 必须与 retrieval time 分开 |
| `uom` | 单位 | 与物料基本单位做换算 |

**WarehouseStock（WMS）**

| 字段 | 含义 | 口径说明 |
| --- | --- | --- |
| `warehouse_id`, `bin_id`, `material_id`, `lot_id` | 库存位置/批次 | 实际可拣性还受库位与作业能力影响 |
| `on_hand_qty`, `reserved_qty`, `blocked_qty` | 在库/预留/冻结 | 不能把在库当可用 |
| `quality_status` | 质量状态 | 待检/冻结不可用 |
| `safety_stock` | 安全库存（策略字段或外部参数） | **扣除安全库存后**才是可动用量 |
| `snapshot_at` | 库存快照时间 | 与 `retrieved_at` 不同 |

**可用量草案口径**（必须在 W3 用测试固化并由业务确认）：

```text
线边可用量 usable_ls = max(0, on_hand_ls - blocked_ls - reserved_ls)
仓库可动用量 allocatable_wh = max(0, on_hand_wh - reserved_wh - blocked_wh - safety_stock)
```

- `null` 与 `0` 不同：缺失字段 → `unknown`，不能被当作 0 参与计算或显示为“无库存”。
- 还可按“能否在时限内拣货/送到”进一步过滤（`arrival_feasible`）；当搬运能力未知时，将其作为独立不确定性显式标注，不直接扣数。
- `quality_status` 不是 `released` 的库存不能计入可用；除非已有有效的质量放行记录并引用其来源。

### 3.4 供应与在途（ERP / TMS）

**PurchaseOrder / ASN**

| 字段 | 含义 |
| --- | --- |
| `po_id`, `supplier_id`, `material_id`, `qty`, `uom` | 采购需求与供应商 |
| `received_qty`, `promised_date`, `status` | 收货进度与承诺 |
| `asn_id`, `shipment_id` | 关联发货通知/运输单 |
| `source_updated_at` | 采购系统更新时间 |

**Shipment（TMS）**

| 字段 | 含义 |
| --- | --- |
| `shipment_id`, `asn_id`, `carrier` | 运输单 |
| `origin`, `destination`, `eta`, `status` | 起点/目的地/预计到达/状态 |
| `updated_at` | 运输系统更新时间；ETA 是随时间变化的承诺 |
| `eta_confidence` | 可选；源里没有则未知，不用模型编一个 |

> 预计到达时间是供应证据中最容易过期的字段之一。必须同时显示 `eta`、`updated_at`、`retrieved_at`；冲突时给保守估计（更晚的 ETA）并标记未核实。

### 3.5 线边任务、异常、证据与审计（内部）

**ReplenishmentTask（拟写 WMS/LES 的请求对象）**

| 字段 | 含义 |
| --- | --- |
| `task_id`, `type` | `normal_replenishment` / `transfer` / `emergency_replenishment` |
| `material_id`, `qty`, `uom` | 数量已单位换算 |
| `from_location`, `to_location`, `due_at` | 从哪到哪、时限 |
| `source_incident_id`, `approval_id` | 可追溯的来源 |
| `idempotency_key` | 由事件/动作/数量/目标生成；重复点击或重试只产生一个任务 |
| `status` | `draft` / `approved` / `dispatched` / `picking` / `delivered` / `confirmed` / `cancelled` / `failed` |
| `external_task_id` | 写接口返回的任务号 |
| `version` | 乐观锁/状态机版本 |

**Incident / Evidence / Calculation / Option / Approval / Audit**

| 对象 | 关键字段（最小） |
| --- | --- |
| Incident | `incident_id`, `raw_text`, `reporter_id`, `line_id`, `station_id`, `material_id`, `model_id?`, `created_at`, `status`, `duplicate_of?`, `severity` |
| Evidence | `evidence_id`, `incident_id`, `source_system`, `object_type`, `object_id`, `field`, `value`, `uom`, `observed_at`, `retrieved_at`, `version`, `hash`, `status`（ok/missing/stale/conflict） |
| Calculation | `calc_id`, `incident_id`, `inputs_hash`, `formula_version`, `result`（`usable_qty`, `shortage_qty`, `stockout_at`, `horizon` 等）, `computed_at` |
| Option | `option_id`, `incident_id`, `type`, `qty`, `from/to`, `expected_cover_minutes`, `risk`, `required_roles`, `rule_citations[]`, `eligibility` |
| Approval | `approval_id`, `incident_id`, `option_id`, `action_type`, `required_role`, `requested_by`, `decided_by`, `decision`, `decided_at`, `expires_at`, `scope_hash` |
| AuditEvent | `event_id`, `trace_id`, `actor_id`, `action`, `target`, `params_hash`, `result`, `occurred_at`（append-only） |

### 3.6 规则与知识文档（PLM / 文档库）

| 字段 | 含义 |
| --- | --- |
| `doc_id`, `version`, `title` | 文档标识、版本、标题 |
| `effective_from`, `effective_to` | 生效区间；过期版本不可作为当前规则 |
| `applicable_lines`, `applicable_models`, `applicable_materials` | 适用范围过滤 |
| `owner`, `status`（draft/approved/obsolete） | 责任与状态 |
| `acl_scope` | 可见角色/范围（由身份认证后过滤） |
| `content`, `section_anchor` | 检索内容与可引用的段落/条款号 |

**替代料规则**可结构化为：`original_material_id → substitute_material_id`、适用车型/日期、质量要求、所需审批角色、原文档引用。结构化规则用于“可推荐性”判断；RAG 用于解释原文与边界。两者冲突时以最新有效原文 + 人工确认为准，并记录冲突。

## 4. 决策输入的 SoT 与冲突处理

| 要回答的问题 | 主来源（SoT） | 冲突/缺失时怎么办 |
| --- | --- | --- |
| 车型与工单计划 | MES | 缺失或过期 → 断料计算标 `unknown`，不能凭历史平均猜 |
| BOM 与用量 | ERP / PLM（按版本/生效期） | 无有效版本 → 不计算缺口，提示找工艺确认 |
| 线边现有量 | LES（+现场盘点） | LES 与盘点冲突 → 二者同时显示，要求带审批的盘点更新；不静默覆盖 |
| 仓库可用量 | WMS + 安全库存参数 | 预留/冻结/质量状态缺失 → 不计入可用，标未知 |
| 在途与 ETA | TMS（事件）/ERP（PO/ASN） | 时间或 ETA 冲突 → 显示所有来源；用保守（较晚）值，标未核实 |
| 替代料是否可用 | PLM 替代规则 + 质量放行状态 | 任一条件缺失或不满足 → 不推荐为可用，只可标“需人工评估” |
| 审批要谁、需要什么 | 审批矩阵文档 + 身份权限 | 规则缺失 → 不给可执行按钮，走人工升级；管理员不能代批 |
| 数据权限 | 身份与权限系统 | 无法确认 → 拒绝读取，不先查后删 |

**冲突处理原则**：不覆盖、不编造、不平均。先并列显示差异和各自时间；选择“主来源”作为默认口径，但显著标注差异。未解决的冲突要么引导盘点，要么降级为只读建议待确认。

## 5. 时间、新鲜度与版本

- 统一用四个时间：`occurred_at`（事件发生）→ `observed_at` / `source_updated_at`（源系统状态时间）→ `retrieved_at`（我们读到的时间）→ `decided_at`（人工决定）。任何关键数字必须至少能显示后三者。
- ISA-95 中 L3 的运行管理可到秒/分级，而 L4 通常为日/小时/天级 [R3]，所以 ERP 的 BOM/库存参数与 MES/LES 的实时数据不能简单地说“谁对谁错”——要先明确其用途与时间语义。
- 新鲜度阈值是 **[待确认] 的合成策略默认**，用于让系统知道何时应提示“过期”：

| 来源 | 设计预期 | 合成策略的过期阈值（待确认） |
| --- | --- | --- |
| LES 线边库存/消耗 | 扫描/传感器近实时 | `retrieved_at - source_updated_at > 2 分钟` → stale 提示 |
| MES 计划/工单 | 近实时 | > 5 分钟 → stale 提示；仍需结合计划开始/换型时间 |
| WMS 库存 | 事务后分钟级 | > 10 分钟 → stale 提示，写前要求复核 |
| TMS ETA | 事件驱动 | > 30 分钟无更新 → stale 提示（不是错误，但影响信心） |
| ERP BOM/主数据 | 版本 + 生效日期 | 以生效日期为准，不按秒级新鲜度判断 |
| 规则文档 | 版本 + 生效期 | 过期/草案 → 不可作为政策依据 |

- **换型/停线**：不能把当前小时的平均消耗率线性外推到未来；要用 MES 计划序列。若没有计划数据，输出“只能基于历史估计”的标记，并请求计划员确认。
- **版本**：BOM、SOP、替代规则、审批矩阵、计算函数都带版本；每次结果记录输入版本与函数版本，确保过去答案可复算。

## 6. 集成契约（MVP 模拟服务）

W3 将实现一组模拟 HTTP JSON 服务，接口形状与适配器约定在 OpenAPI 中固化。以下为约束草案：

### 只读资源（示例）

```text
GET /mock/mes/work-orders?line_id=L1&from=...&to=...
GET /mock/mes/line-status?line_id=L1
GET /mock/les/line-stock?line_id=L1&station_id=S07&material_id=...
GET /mock/les/consumption?line_id=L1&from=...&to=...
GET /mock/wms/stock?material_id=...
GET /mock/erp/bom-lines?model_id=M2&as_of=...
GET /mock/erp/purchase-orders?material_id=...
GET /mock/tms/shipments?material_id=...
GET /mock/plm/documents/search?...
GET /mock/plm/substitution-rules?material_id=...
```

### 写接口（仅受控白名单）

```text
POST /mock/wms/tasks             # 创建拣货/调拨任务；需审批令牌 + 幂等键
POST /mock/les/replenishment-tasks   # 创建线边补料任务；需审批令牌 + 幂等键
GET  /mock/wms/tasks/{id}        # 写后读回确认
```

- 请求头：`Idempotency-Key`、`X-Approval-Token`、`X-Actor-Id`、`X-Trace-Id`（或 W3C `traceparent`）。
- 所有读响应都带：`source_system`、`source_updated_at`、`served_at`、`request_id`、`schema_version`、数据数组。错误响应统一为 `{code, message, retryable, missing_fields?}`。
- **鉴权**：查询使用只读的服务身份/最小权限；写接口使用独立的最小权限身份。模拟环境用本地密钥/角色表实现，真实环境应使用 OAuth2/OIDC、mTLS 或企业 API 网关。
- **幂等**：服务端按 `(actor, endpoint, idempotency_key)` 去重并返回同一任务；重复提交不会创建第二条。不能只在前端禁用按钮。
- **写后验证**：写调用返回 `external_task_id` 后必须 `GET` 读回并确认状态/数量/目标；写超时时有界重试，仍不确定则标记 `unknown` 并人工处理，不当作成功。
- **超时与降级**：每个只读调用有单独超时和总预算；任一来源失败 → 证据包记录 `gap`，其余仍可用。没有来源时不阻塞读取类的低风险解释，但不能给出可执行写入。
- **审批绑定**：审批令牌绑定 `incident_id + option_id + action_type + qty + target` 的哈希与有效期；数据或选项变化超出阈值后原批准失效，必须重新确认。

## 7. 数据质量风险清单

| 风险 | 例子 | 检测/处理 |
| --- | --- | --- |
| 把缺失当 0 | 未返回 `reserved_qty`，代码默认 0 导致可用量虚高 | 字段缺失 = `unknown`；阻断相关计算并提示 |
| 重复事件 | 重试/重复扫码 | 事件 id 幂等；按 `(material, station, 时间窗, 来源)` 去重/合并 |
| 迟到数据 | 消耗通过倒冲在班后补记 | 同时用计划消耗 vs 实际记录；标出 as-of 与迟到 |
| 时间边界 | 23:59 跨到次日；夜班跨日 | 带时区时间戳；不以日期字符串分组；用班次日历 |
| 单位换算 | 箱/件、米/根，BOM 单位不同 | 显式换算表；无法换算 → 报错并要求确认 |
| 过期快照 | WMS 页面 20 分钟前，仓储刚发生调拨 | `source_updated_at` + 新鲜度阈值；写前二次读/复核 |
| 可用性误判 | 有 on-hand 但已预留/冻结/待检 | 用可用量口径；缺失状态不可当作可用 |
| 质量状态冲突 | WMS 显示 released，QMS 记录 hold | 不覆盖；质量 hold 优先显示并阻止可执行方案 |
| BOM/规则版本错误 | 用了旧版或 M2 的规则给 M3 | 版本 + 生效期 + 车型条件过滤；无匹配不猜 |
| 供需时间不匹配 | 库存够但拣货/送达到线超过 TTS | 用预计到达 vs 断料时刻比较；时间不可知标 unknown |
| 负数/自相矛盾库存 | 系统负数库存、已出库仍在库 | 数据校验失败进入 gap；不用于可执行方案，生成数据质量事件 |
| 歧义名称 | “门板卡扣”可能对应 2 种物料 | 显示候选让用户确认，不静默默认 |

## 8. W3–W4 合成数据与场景生成计划

- **生成方式**：固定随机种子，按计划/BOM/消耗/库存/在途一致地生成；每份合成数据附 `ground_truth.json` 和生成参数。
- **覆盖的场景**（与 [06 验收](06-scope-and-acceptance.md) 的 E-xx 对应）：
  - 正常低库存且能补（有可用库存、能按时到达）；
  - 账面有货但被预留/冻结/待检；
  - LES 与盘点数量冲突、源系统过期；
  - 跨线借料 / 占用安全库存；
  - 替代料（有效 vs 过期 vs 不适用车型 vs 缺审批）；
  - 无库存/ETA 来不及 → 升级；
  - 模糊报障、重复报告、单位换算、换型/停线导致速率变化；
  - 接口超时、模型超时、重复点击/写超时、越权、提示注入。
- **答案来源**：golden 由生成器与确定性函数产生，不用 LLM 生成标准答案；任何人工修改都留记录。
- **数据原则**：不使用真实公司名、人名、手机号、供应商价格等敏感信息；合成物料编码统一用可识别前缀（如 `SYN-`），避免与真实编码混淆。
- **计划产出**：`data/`（生成器与样本）、数据字典（W3）、`baseline_report.md`、评测集 v0、重放说明。

## 9. 待确认 / 需要系统设计验证的问题

1. 线边与仓库“可用量”的业务口径（特别是预留、质量状态、安全库存、搬送能力）。
2. 真实 MES 是否直接提供按工位的计划消耗；是否要接 APS。
3. 替代料的最终审批是工艺 + 质量双方、还是一方？谁能放行质量冻结？
4. 每个来源的真实刷新率；新鲜度阈值是否按物料/班次差异化。
5. 真实工厂是否允许只读 API 以及写接口的审批/回调方式；是否要经过 ESB/API 网关。
6. 数据保留、审计与个人信息要求。

以上不是设计上的装饰问题：**它们决定证据包是否可信、以及哪些按钮可以出现。** 在 W3 模拟中用默认策略落地，并在 [08 待确认清单](08-open-questions-and-validation-plan.md) 标明验证方式与截止周。
