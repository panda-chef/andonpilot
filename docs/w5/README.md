# W5：受理 → 澄清 → 只读取证 → 确定性评估

- 版本：v0.1（W5 首条纵向切片，待复核） · 日期：2026-12-22
- 依据：[W5–W7 核心纵向切片技术设计 v0.2](../design/w5-w7-vertical-slice.md)（项目负责人已确认 M1 与设计边界）
- 本阶段只交付**可测试的后端切片**；不包含大模型节点、候选方案、审批、写操作、执行读回、控制台、RAG、知识图谱或 Docker 部署。

## 1. 已实现什么

```text
报障（可带不完整信息）
  → 规则化受理：发现缺槽位、列候选物料、生成最少澄清问题
  → 补齐并确认 线 / 工位 / 物料
  → 只读取证：MES、LES、WMS、ERP、TMS、PLM 六类来源
  → 质量门：缺失、冲突、过期证据显式列入 blocking_issues
  → 复用 SP-04 纯函数评估可用量、可调拨量、缺口与断料时间
  → 保存不可变快照、评估版本与哈希链审计
  → 按角色范围返回事件、证据与评估；不提供写接口
```

**边界先说清楚**：

- W5 **没有 LLM 参与业务判定**。E-01 在无模型调用的情况下完成。提示词、模型抽取、方案生成从 W6 开始；W5 是最小可运行、可对拍的手工确定路径。
- 只读：上游 mock 系统没有 WMS/LES 写接口，本服务也没有补料、调拨、替代或审批的写接口。
- `X-Demo-Actor` 是**本地演示身份**，不是认证系统。服务端执行真实的白名单、角色与线别范围检查，并记录拒绝审计；不要把该接口直接暴露到公网。
- 17 条 golden 场景中，本切片覆盖 E-01、E-04、E-05、E-06、E-07、E-12 的关键路径与 E-02 的受理/澄清路径；E-13～E-17 的完整能力仍在 W6–W7 与 W10 交付。
- 尚未实现落库审批令牌、方案选项、执行单/读回/对账、历史任务恢复、控制台；不得把这些说成已经完成。

## 2. 复现（无需 Docker、无需 API key）

前置：Python 3.12 + uv。数据与 golden 已检入，固定数据集 SHA-256 为 `b249ee08…`。

```powershell
uv sync --frozen
uv run pytest -p no:cacheprovider
```

2026-12-22 本机结果：**78 passed**（原 61 项 + W5 新增 17 项：store 2、intake 4、API 11）。

启动完整 API（默认读取合成长列表；默认数据库在 `data/runtime/andonpilot.db`，已被 git 忽略）：

```powershell
uv run uvicorn andonpilot.api.app:create_app --factory --host 127.0.0.1 --port 8001
# OpenAPI 文档：http://127.0.0.1:8001/docs
# 健康检查：Invoke-RestMethod http://127.0.0.1:8001/health
```

可用环境变量：

| 变量 | 含义 |
| --- | --- |
| `ANDONPILOT_DB_PATH` | 改用另一个本地 SQLite 文件（测试每次使用临时库） |
| `ANDONPILOT_SIM_DATA` | 换用另一个同 schema 的合成数据文件（只在本机演示时使用） |

最小 API 流程（PowerShell 7；使用种子演员中的 L1 班组长）：

```powershell
$headers = @{ "X-Demo-Actor" = "SYN-USER-LINE-LEADER-01" }
$body = @{
  source_event_id = "w5-manual-e01"
  line_id = "L1"; station_id = "S04"; material_id = "SYN-MAT-0001"
  report_text = "L1 工位 S04 的 SYN-MAT-0001 线边料快用完了"
} | ConvertTo-Json
$created = Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8001/api/v1/incidents `
  -Headers $headers -ContentType "application/json; charset=utf-8" `
  -Body ([Text.Encoding]::UTF8.GetBytes($body))
$id = $created.data.incident.incident_id
$refreshed = Invoke-RestMethod -Method Post `
  -Uri "http://127.0.0.1:8001/api/v1/incidents/$id/evidence/refresh" -Headers $headers
$refreshed.data.assessment | ConvertTo-Json -Depth 8
```

预期：创建返回 `201`，`data.incident.status` 为 `ready`；刷新后变为 `assessed`，`assessment.status` 为 `ok`、`blocked_for_write=false`，`net_shortage_qty` 为 `28`，`time_to_shortage_minutes` 约 `171.43`，证据包 67 条、覆盖 MES/LES/WMS/ERP/TMS/PLM 六类来源。

## 3. HTTP 合同

统一响应：成功为 `{"request_id", "schema_version": "w5-v0.1", "data"}`，并回送 `X-Request-ID`；错误为 `{"error": {"code", "message", "retryable", "request_id", "details?"}}`。请求 ID 不用于业务幂等。

| 方法与路径 | 作用 | 关键约束 |
| --- | --- | --- |
| `GET /health` | 服务与数据集指纹 | 返回 dataset_id、content_sha256；不含任何参与者数据 |
| `POST /api/v1/incidents` | 受理报障 | 严格 JSON；未知字段 422；`source_event_id` 在可见范围内幂等；缺槽位时 `needs_clarification` 并给出候选/问题 |
| `GET /api/v1/incidents/{id}` | 读取事件聚合 | 班组长按 `line_scope` 过滤；越权返回 404 并写拒绝审计；返回当前快照、评估、审计及当前允许的只读动作 |
| `POST /api/v1/incidents/{id}/clarify` | 补充缺失槽位 | 仅报障人本人或 `material_planner`；不能覆盖已确认槽位；乐观锁 version；只接受缺失的线/工位/物料，至少一项 |
| `POST /api/v1/incidents/{id}/evidence/refresh` | 重新取证并评估 | 需完整槽位；版本号递增并保留旧快照；不覆盖历史；不做任何外部写操作 |

错误码包括 `AUTH_REQUIRED`（401）、`ROLE_NOT_ALLOWED` / `OUT_OF_SCOPE`（403）、`INCIDENT_NOT_FOUND`（404）、`VALIDATION_ERROR`（422）、`NEEDS_CLARIFICATION` / `NO_PENDING_CLARIFICATION` / `SLOT_ALREADY_CONFIRMED` / `CONCURRENT_UPDATE` / `SOURCE_EVENT_CONFLICT`（409）。错误响应不携带内部状态、轨迹或资料正文。

受理时 `line_id` / `station_id` / `material_id` 可由结构化字段或文本候选提供；候选只供确认，**不把不确定候选写成已确认事实**。可确认的种子演员（`store/db.py`）：

| 身份 ID 示例 | 角色（仅本地演示） |
| --- | --- |
| `SYN-USER-LINE-LEADER-01/02` | 线别班组长，范围分别为 L1/L2 |
| `SYN-USER-MATERIAL-PLANNER-01/02` | 两名物料计划员（供后续审批职责分离使用） |
| `SYN-USER-LOGISTICS-DISPATCHER-01` | 物流调度员 |
| `SYN-USER-PROCESS-ENGINEER-01`、`SYN-USER-QUALITY-ENGINEER-01` | 工艺、质量 |
| `SYN-USER-PRODUCTION-MANAGER-01` | 生产经理 |
| `SYN-USER-ADMIN-01` | 管理员；可看全厂模拟范围，不因此变成业务审批人 |
| `SYN-USER-DUAL-ENGINEER-01` | 工艺+质量兼岗负控账号，供后续双角色审批测试 |

## 4. 代码地图

| 路径 | 责任 |
| --- | --- |
| [api/app.py](../../src/andonpilot/api/app.py) | FastAPI 工厂、请求 ID、错误信封、路由；将进程内只读 mock app 注入采集器 |
| [application/incidents.py](../../src/andonpilot/application/incidents.py) | 受理、澄清、范围检查、版本乐观锁、取证刷新、审计追加、返回裁剪 |
| [domain/models.py](../../src/andonpilot/domain/models.py) | 严格请求模型；数量/时区校验；未知字段拒绝 |
| [domain/intake.py](../../src/andonpilot/domain/intake.py) | 文本归一、候选物料、缺失槽位、澄清问题、班次边界（确定性规则，不调用 LLM） |
| [domain/assessment.py](../../src/andonpilot/domain/assessment.py) | 将证据和纯计算接通，生成 `blocked_for_write`、blocking_issues、input_hash、版本化结果 |
| [domain/calculation.py](../../src/andonpilot/domain/calculation.py) | SP-04 的 Decimal 纯函数；不在本阶段重写口径 |
| [evidence/collector.py](../../src/andonpilot/evidence/collector.py) | 六源只读取证；新鲜度阈值；缺口/冲突/blocking；快照 hash；按角色裁剪可见视图 |
| [store/db.py](../../src/andonpilot/store/db.py) | SQLite 迁移 v1、种子演员、事务、审计哈希链；`INSERT`/`UPDATE` 触发器防止修改删除快照与审计 |
| [tests/test_w5_api.py](../../tests/test_w5_api.py) | 11 个 E-01/E-02/E-04/E-05/E-06/E-07/E-12 等端到端与负控测试 |
| [tests/test_w5_intake.py](../../tests/test_w5_intake.py)、[tests/test_w5_store.py](../../tests/test_w5_store.py) | 规则与存储级单元/回归测试 |
| [ADR-0002](../decisions/0002-w5-intake-evidence-store.md) | 本切片的设计选择与后果 |

## 5. 三种结果必须区分

1. **可评估**：关键数据齐全、未过期、无冲突 → `assessment.status = "ok"`；`blocked_for_write` 仍为 `false` 才表示证据门通过。W5 没有写操作，因此这不是执行授权。
2. **证据阻断**：外部缺口（如 TMS 超时）、LES 盘点冲突、关键来源过期 → `assessment.status` 可为 `unknown`，或者可算部分数但 `blocked_for_write = true`；`blocking_issues` 逐项给出来源、对象、时间与原因，禁止把缺失值静默当 0。
3. **业务未知**：质量状态 `hold/inspecting/unknown` 或关键数为 `None` → 对应数值是 `unknown`（JSON `null`），不能补零后声称缺料确定。

已核对的数值例子（均来自合成 golden 与自动测试）：E-06 线边可用 120、仓内可调 0、班次需求 168、净缺口 48（原因含 `below_safety_floor`）；E-07 线边质量冻结 80 件，可用 0、可调 30、缺口 138；E-12 “2 箱”按 `1 箱=12 件` 归一为 24 件，缺口 114、断料约 102.86 分钟。E-04 保留 `on_hand_qty` 与 `last_counted_qty` 冲突的两组数字；E-05 将 MES/LES/WMS 过期事实列入阻断项。

## 6. 已验证事实与限制

2026-12-22 在本机（Windows、Python 3.12 + uv）实际执行：

- `uv run pytest -p no:cacheprovider` → **78 passed**；新增测试覆盖完整 E-01 链、重复提交与澄清、E-04 冲突、E-05 过期、E-06/E-07/E-12 数值边界、线别数据范围、拒绝审计、TMS 故障注入与恢复、422/404 错误信封、健康检查。
- 真实 uvicorn 冒烟：`uv run uvicorn andonpilot.api.app:create_app --factory --host 127.0.0.1 --port 8001` 启动成功；`GET /health` 返回 200 与数据集 SHA-256；空 `POST /api/v1/incidents` 返回 422（不进入业务用例）；冒烟后进程已停止。数据库默认创建在 `data/runtime/`，该文件不被提交。
- E-01：录入 → 刷新 → 评估 全链；证据 67 条，6 源；快照 SHA-256 为 64 位；管理员未裁剪视图可重算一致；L1 班组长视图不含 L2 的其他线信息；`assessment.status=ok`、`blocked_for_write=false`、缺口 28。
- E-04：冲突可见，`assessment.status=unknown`、`blocked_for_write=true`；不静默选择某个库存值。
- E-05：三种过期来源被识别；阻断项计数 7；关键数值为 `unknown`。
- **故障注入**：将 TMS shipments 调用注入 `TimeoutError` 后，证据记录 `EVIDENCE_GAP` 并 `blocked_for_write=true`；移入工具故障后刷新，缺口消失并重新可评估。
- **范围负控**：L2 班组长读取 L1 事件得 404；同一次越权尝试追加 `result=denied` 的审计记录。
- 审计链：每条审计事件串接前序哈希；`audit_chain_errors` 可核验，篡改尝试被触发器/链校验发现。故障注入与越权拒绝测试通过；并发更新由 `version` 乐观锁实现，尚未做真实并发压力测试。
- 兼容性：本机默认的 SQLite 数据库路径改在 `data/runtime/andonpilot.db`，由 `.gitignore` 的 `*.db` 忽略；测试用 `tmp_path`，不依赖它。

**未验证/未做**：真实外部系统网络延迟与写入；生产认证/SSO；多进程并发容量；HTTP 网络级部署；LLM 抽取准确率；控制台与 RAG；审批令牌与执行。W5 的测试是进程内 ASGI 调用，不等同于生产负载或安全评估。真实用户反馈与长期运行数据仍为空。

## 7. 复核清单

- [ ] 受理契约：三类缺口走 `needs_clarification`；候选不被当作已确认；重复 `source_event_id` 返回同一事件；异常输入拿不到成功字段。
- [ ] 证据门：E-04/E-05 和 TMS 超时都阻断；原始数值仍保留在证据和 `result_details`，未知不补零；管理员与班组长视图边界正确。
- [ ] 审计：越权拒绝也会留痕；快照/审计记录不可被 UPDATE/DELETE；哈希链可重算。
- [ ] 文档与边界：本页如实区分 W5 已做与 W6–W11 未做；不再宣称“W3–W4 待 M1 评审”或“W5–W7 未开始”。
- [ ] 下一步：W6 再实现候选方案资格、审批请求/槽位、LangGraph 中断与恢复；W7 实现写网关、幂等消费、读回对账。

相关入口：[路线图](../roadmap.md) · [M1 确认记录](../reviews/m1-signoff.md) · [W5–W7 设计](../design/w5-w7-vertical-slice.md) · [W3–W4 基线与数据](../w3-w4/README.md) · [JD 证据地图](../jd-evidence-map.md)
