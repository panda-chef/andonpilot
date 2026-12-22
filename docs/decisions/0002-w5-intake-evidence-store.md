# ADR-0002：W5 受理、证据与本地持久化的边界

- 日期：2026-12-22
- 状态：**Accepted（已按 W5 设计实现；W6–W7 仍待后续增量）**
- 决策依据：[W5–W7 设计 v0.2](../design/w5-w7-vertical-slice.md)、[M1 确认记录](../reviews/m1-signoff.md)

## 背景

W5 要把“线边缺料报出 → 补齐槽位 → 只读取证 → 确定性评估 → 可审计地保存”跑通。它既是第一条纵向切片，也是后面方案、人工审批与写操作的底层事实基础。不能在速度压力下把算术、审计或证据边界交给概率模型或内存状态。

## 决策

### 1. 分层与写路径边界

- `api` 只做 HTTP、身份头、校验与错误信封；`application/incidents.py` 负责事务、权限、版本与状态；`domain` 放无网络/无隐式时钟的纯函数；`evidence/collector.py` 是只读适配器；`store/db.py` 只做 SQLite。
- W5 不引入 LLM。确定性受理/澄清遵循最少问题原则，候选物料仅作建议；任何数量与资格由纯函数与明确记录产生。
- 写接口不存在；`allowed_actions` 只返回 `clarify`、`refresh_evidence`、`read` 等只读动作。为后续审批/执行预留表可以，但不能暴露空壳写入端点。

### 2. 本地 SQLite，快照不可变，版本乐观并发

- 用 Python 标准库 `sqlite3` 与显式 schema 版本（当前 v1）：actors、incidents、incident_reports、evidence_snapshots、assessments、audit_log（及索引/触发器）。
- 事件更新以 `version` 乐观锁防止并发覆盖；每次取证生成新快照和评估记录，不原地改写旧证据。
- `evidence_snapshots` 与 `audit_log` 用触发器拒绝 UPDATE/DELETE；审计记录串接前序哈希，`audit_chain_errors` 可做完整性核验。越权读取同样写拒绝审计，但响应不泄露目标是否存在。
- 数据库的连接、事务与种子演员只作本地演示；测试使用 `tmp_path`。不把 SQLite 演示等同于生产并发或备份方案。

### 3. 证据包是可重放事实，展示视图可按范围裁剪

- 证据包保存来源、对象、字段、值、观测时间、摄取时间、快照 hash、gaps/conflicts 与阻断条目；关键来源缺失/过期/冲突时 `blocked_for_write=true`，不把未知当零。
- 班组长只可读取本线数据；管理员视图可重算原始快照哈希；按角色删除 `facts.les_others` 的**展示副本**不改写库内快照，也不改变 `snapshot_hash`。哈希校验使用未裁剪视图，不能对已裁剪视图重算后宣称一致。
- 证据获取在 W5 由 `api/app.py` 将只读 mock ASGI app 通过 Starlette `TestClient` 注入采集器，进程内运行、无网络端口、无真实写。缺陷注入只能在测试中替换调用；不得把 mock 当成已对接真实 MES/WMS。
- 文档检索按角色传入；W5 只使用 `roles[0]` 作为文档查询的演示授权角色。多角色交集/并集策略与全量 RAG 在 W8 完成，后续需要回归确认。

### 4. 身份与错误契约

- `X-Demo-Actor` 是受控的种子演示身份，用于落实服务端 RBAC、线别范围与职责分离负控；没有密码、令牌或 SSO，不宣称生产认证安全。
- 未知 JSON 字段、缺失/非法数字与非法时区一律 422；统一错误信封含稳定错误码和 request_id；`request_id` 用于追踪，不用于业务幂等。
- 受理的 `source_event_id` 去重为 W5 的最小幂等路径；写操作的 `Idempotency-Key`、审批令牌、回读与对账留到 W7，不能提前宣称。

## 后果

- 后续 W6 可以只读复用 W5 的证据包、评估与快照版本；任何方案都要冻结所依赖的快照/评估版本。
- 没有通过审批令牌或写幂等测试的 W6/W7 代码不得进入 `main`；后续引入 LangGraph 只作为编排，不替代数据库状态机。
- 本地 SQLite 和 `X-Demo-Actor` 只适合本地复现与教学。W10 前需明确部署身份/网络边界，W10 用 Docker 或其他已确认环境完成可复现部署。
- 若未来改变证据哈希、审计存储或范围裁剪方式，应新增 ADR 与迁移，而不是静默修改本 ADR 的事实。

## 相关验证

`tests/test_w5_store.py`、`tests/test_w5_intake.py`、`tests/test_w5_api.py` 与 [W5 交付说明](../w5/README.md) §6 记录了当前通过的 78 项测试和未覆盖项。
