# SP-04 确定性计算

结论：**最小公式原型通过 14/14 测试**（含参数化用例共 14 项收集）。实现：[`src/andonpilot/domain/calculation.py`](../../src/andonpilot/domain/calculation.py)，测试：[`tests/test_sp04_calculations.py`](../../tests/test_sp04_calculations.py)。公式版本标记 `sp04-v0.1`。

## 公式与边界

| 函数 | 规则 |
| --- | --- |
| `usable_line_side(on_hand_qty, blocked_qty, reserved_qty, quality_status)` | `max(0, on_hand - blocked - reserved)`；只有 `released` 全算；`hold/inspecting` 计 0 并标 `quality_not_released`；质量状态未知或任一数值为 `None` 返回 `unknown`（不填 0）；负数输入抛 `ValueError`，结果小于 0 时 clamp 到 0 并标 `over_allocated`。 |
| `allocatable_warehouse(on_hand_qty, reserved_qty, blocked_qty, safety_stock)` | `max(0, on_hand - reserved - blocked - safety_stock)`；缺字段 → `unknown`；可分配为 0 且库存低于安全库存时标 `below_safety_floor`。 |
| `net_shortage(demand_qty, usable_ls, allocatable_wh)` | `max(0, demand_qty - usable_ls - allocatable_wh)`。 |
| `time_to_shortage_minutes(usable_qty, hourly_consumption)` | 固定速率；可用 0 → 0 分钟；消耗率 0 且库存 >0 → 结果值 `None`（不是“永不缺料”）；负输入拒绝。 |

返回值统一为 `CalcResult(status='ok'|'unknown', value: Decimal|None, reason_codes, formula_version)`。所有数量用 `Decimal`，不用 float。

## 覆盖

14 tests 覆盖：线边/仓库/净缺口/断料时刻 golden；负库存 clamp；质量 hold/inspecting/unknown；缺字段 unknown 不变成 0；仓库安全库存；负数拒绝；参数化状态；性质网格（随机/枚举边界）；Decimal 精度。命令：`uv run pytest tests/test_sp04_calculations.py -p no:cacheprovider -o addopts=`。

## 限制与待正式实现

- “当前库存 ÷ 当前小时消耗”只是实验用的固定速率；正式需求必须按 MES 有效工单/BOM 展开、班次日历与未来时点计算，不能拿历史平均替代计划需求。
- 未纳入在途 ETA 的可用性判断、共享库存优先级/预留、替代料规则、质量批次粒度、并发事务和库存写入回执。SP-01 中在途 300 件没有直接抵扣缺口，正体现这一保守口径。
- 原型没有改变 [04 数据与系统](../discovery/04-data-and-systems.md) 的字段定义；如正式实现发现歧义，要先回写数据字典和验收口径再改代码。
