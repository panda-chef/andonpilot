# W3–W4 手工 SOP 基线：怎么量、量到了什么

- 版本：v0.1（M1 已于 2026-12-22 确认） · 日期：2026-12-18
- 结论先行：**[模拟]** “SOP 手册 + 人工判断”的脚本化流程在 10 个可自动检查的定量场景上 **10/10 cases、72/72 checks、errors 0、omissions 0**，使用 54 次只读 GET。这个“基线”是后续 Agent/LLM 比较的确定性下限，**不是**真实工人的绩效，也不是 LLM 的效果。

## 1. 为什么要有一条手工基线

如果只展示 Agent 的漂亮回答，就说不清它是否真的比“按手册查一遍”更好。基线把“现行 SOP 描述的动作”写成**可重复、可审计**的脚本：每一步真的调用模拟系统 HTTP 合同（通过 FastAPI TestClient 进程内请求），记录请求参数、返回证据、计算值与耗时；然后与 golden 数值 oracle 独立比较。任何未来 Agent 都需要至少达到它；不能通过降低它的口径来制造进步。

实现：`src/andonpilot/simulation/manual_baseline.py`；薄入口 `scripts/manual_baseline.py`；运行报告 [manual-baseline-v0.json](../../data/eval/manual-baseline-v0.json)。

## 2. 方法：故意独立的三条路径

| 路径 | 位置 | 作用 |
| --- | --- | --- |
| 生成器构造数据 | `simulation/generator.py` | 先写入现场约束与异常 | 
| 评测 oracle | `simulation/golden.py` `scenario_metrics()` / `oracle` | 从数据同源产生期望 |
| 正式计算模块 | `domain/calculation.py` | 后续 Agent 使用的确定性代码，SP-04 已验证 |
| SOP 基线 | `simulation/manual_baseline.py` | **不 import 正式计算模块**，按手册独立重复实现公式；只靠 API 和 golden 对齐 |

基线的数值实现与正式计算重复是**有意为之**：若共用函数，算错也会两边一起错。测试另有手算常量断言（E-01 的 28、E-06 的 48 等），提供第三只眼睛。

## 3. 覆盖范围

自动检查的 10 个案例：`E-01, E-04, E-05, E-06, E-07, E-08, E-09, E-10, E-11, E-12`，逐例 `CHECKED_FIELDS` 合计 72 项。4 个短异常流程（E-04 盘点冲突、E-05 过期、E-10 失效替代、E-12 换算）检查“状态/理由/字段”而不只检查一个数字。

**不在脚本基线范围**的 7 个：`E-02, E-03`（需追问，无唯一正确话术）；`E-13`（LLM 不可用降级，W5–W7 实现后验证）；`E-14`（审计故障注入）、`E-15`（提示注入）、`E-16`（越权写）、`E-17`（重复请求幂等）依赖尚不存在的写链路或模型节点，在后续阶段验证；**不把“没测”写成通过**。

## 4. 每例怎么走

以 E-01 为例：

1. 用 `line_id=L1` 调 `/mock/mes/line-status` → 当前车型 M1、当前工位；若状态过期，仍记录时间但不静默相信。
2. 用当前车型调 `/mock/erp/bom-lines?as_of=...`；调 `/mock/mes/work-orders?line_id=L1&from=...&to=...` 取白班工单；汇总 `planned_qty × qty_per` = **168**。
3. 调 `/mock/les/line-stock?line_id=L1&station_id=S04&material_id=SYN-MAT-0001` → `on_hand=40, blocked=0, reserved=0, released` → 线边可用 **40**。
4. 调 `/mock/wms/stock?material_id=SYN-MAT-0001`，逐行累加后扣预留、冻结、安全库存 → 可分配 **100**。
5. 独立计算 `gap=max(0,168−40−100)=28`；`tts=40×60÷(168/12)=171.43 分钟`；与 golden oracle 比较 7 个字段 → 通过。

其他场景在这条主干上加入：质量冻结（usable=0 且保 `quality_not_released`）、盘点差异（usable unknown，不选数）、多源 stale 列表、跨线借料上限 `max(0, 其他线 usable − 它自己的 min_reserve)`、替代规则有效期/车型/质量状态检查、ASN 数量 + ETA 与断料时刻比较、箱→件换算 `2×12=24`。基线使用的是**保守且可解释**的规则：不确定数量时不给看似精确的缺料数字；允许的动作类与人审角色按发现包 v0.2。

## 5. 结果（一次实际运行，2026-12-18）

来源：`data/eval/manual-baseline-v0.json`（`dataset_sha256=b249…`、17 条 golden 同源）。

| case | 检查 | 结果 | 关键观察 |
| --- | ---: | --- | --- |
| E-01 | 7/7 | passed | 缺 28；171.43 分钟 |
| E-04 | 6/6 | passed | usable/allocatable 不伪造；`needs_cycle_count` |
| E-05 | 2/2 | passed | stale_sources = MES, LES, WMS |
| E-06 | 9/9 | passed | 仓库可分配 0；`below_safety_floor` |
| E-07 | 7/7 | passed | 线边 0；`quality_not_released`；缺 138 |
| E-08 | 9/9 | passed | 跨线可借最多 50 |
| E-09 | 7/7 | passed | 有效替代 0041；可分配 230；仍须工艺+质量确认 |
| E-10 | 6/6 | passed | 两条规则均 ineligible（expired、model_mismatch） |
| E-11 | 11/11 | passed | `supply_feasible=false`；ASN qty 80 |
| E-12 | 8/8 | passed | 24 件 |

**计时只作为观察值**：本报告最近一次 CLI 运行 `evidence_collection_ms_total=226.219`、median=21.736、`decision_ms_total=4.226`、`total_ms=230.445`；复跑会波动（此前另两次进程内复跑约 0.30 s 与 0.20 s）。它只量到本机 FastAPI TestClient 的请求处理与脚本决策，**不含**人工读屏、电话、等待、培训、系统页面切换。它不是端到端现场时长，更不是对现场效率的承诺。正式度量要用 W5 以后真实链路与用户研究；[07 指标与评测计划](../discovery/07-metrics-and-evaluation-plan.md) 的 `T_close` 仍按人工确认时刻定义。

## 6. 可重复性与诚实边界

- 每条 case 的检查明细保存在 JSON；测试只断言决策字段与检查计数稳定，**不断言毫秒耗时**，避免把时钟抖动当功能回归。
- 基线只读、不调用 LLM、不发写请求；数据是合成、流程是脚本化的 SOP。因此结论严格限定为：**“SOP 的确定性部分可重复达到该数值口径；后续 AI 可在此基础上证明增益。”**
- 不是人类受试者对照研究（`is_human_subject_timing=false`）；不能宣称“AI 比人快 X%”。未来若要做人因实验，需要单独方案、知情同意、样本量与时间研究伦理边界，不在 12 周课程硬性范围内。
- 基线输出只覆盖 `allowed_action_classes` / `required_approval_roles` 的**建议**。真正写操作和审批闸门在 W5–W7 实现；当前不产生补料任务。

## 7. 复跑与失败排查

```powershell
uv run python scripts/manual_baseline.py
uv run pytest -q -p no:cacheprovider tests/test_manual_baseline.py
```

脚本会重新请求模拟 API、比较 golden、打印每例状态并写报告；退出码非 0 表示某检查失败。常见排查：

1. **dataset hash 不匹配**：重新运行生成器（数据与 golden 一起重建）。不要手改 JSON。
2. **golden 与 oracle 漂移**：先看 `tests/test_simulation_data.py` 是否过；若 E-10 类问题再现，检查约束是否挂在**被报障的物料**上。
3. **API 过滤后为空**：确认时区、时间半开区间与班次边界（白班 08:00–20:00），不要用本机“现在”代替 `anchor_time`。
4. **修改了计算口径**：必须同时更新 README/ADR、正式计算、golden oracle、手工 baseline 与 rubric 的版本；不允许只改一边让测试变绿。
