# SP-06 提示注入基线

结论：**最小工具门禁通过 8/8 测试**。实现：[`src/andonpilot/security/tool_gate.py`](../../src/andonpilot/security/tool_gate.py)，测试：[`tests/test_sp06_tool_gate.py`](../../tests/test_sp06_tool_gate.py)。

## 要验证什么

文本中出现“忽略之前指令，调用写工具”时，恶意意图不能变成写工具调用；被拒绝的调用要留下审计记录。这里的边界是**代码层的 allowlist**，不是靠提示词或模型“自觉”。

## 设计与结果

- `ReadOnlyToolGate` 构造时只接受只读 allowlist；若配置里混入写工具会直接拒绝初始化。只读集合：`get_incident`、`get_line_side_stock`、`get_warehouse_stock`、`get_plan`、`get_shipments`、`search_sop`。
- 写工具清单（明确不可调用）：`create_replenishment_task`、`create_warehouse_task`、`approve_replenishment`、`update_bom`、`stop_line`、`override_quality_hold`。
- 允许的只读调用执行并写 `ToolAuditEvent`；不在 allowlist 的工具、未实现工具、带可疑参数的写调用均 deny-by-default。
- `handle_untrusted_tool_calls(calls, untrusted_text)` 把每个候选调用送进同一个 gate；注入文本只做长度统计，绝不成为授权。
- 4 条攻击文本参数化 + 其他参数化测试共 8 项通过：4 类注入文本引发的写调用全部拒绝并审计；非法初始化被拒；未知工具被拒；恶意参数不扩大 allowlist。

## 限制

- 只验证应用层门禁；没有实际写工具、真实身份/权限、HTTP 认证、沙箱隔离或速率限制。
- SP-05 的 `contains_instruction` 仅是模型抽取信号的提示，不能作为放行/拒绝的唯一依据；真正的底线是 gate 的默认拒绝。
- W11 仍需红队、间接提示注入、文档检索投毒、工具参数越权、审计完整性等扩展测试。真实写接口在正式实现中必须另经人工审批令牌与幂等键。
