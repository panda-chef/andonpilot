# SP-02 LangGraph 审批中断与恢复

结论：**最小原型通过 3/3 测试**。实现位于 [`src/andonpilot/agent/approval_graph.py`](../../src/andonpilot/agent/approval_graph.py)，入口脚本 [`spikes/sp02_langgraph_interrupt.py`](../../spikes/sp02_langgraph_interrupt.py)，测试 [`tests/test_sp02_interrupt_resume.py`](../../tests/test_sp02_interrupt_resume.py)。

## 目标

验证图在审批点用 `interrupt` 停下、把状态持久化到 SQLite、在**独立 Python 进程重启后**仍能从检查点恢复；批准后只产生合成标记，拒绝路径绝不产生 `applied_task_id`。

## 图与验证方式

`prepare → approval → (apply | reject)`。`_approval_gate` 调 `interrupt({...})`，恢复时只接受带布尔 `approved` 和非空 `approver_id` 的 payload。`build_approval_graph(checkpointer)` 使用 `SqliteSaver`。`apply` 仅返回 `SYNTHETIC-<case_id>` 的虚拟标记，没有真实生产写。

3 个测试：

1. `test_interrupt_approve_after_real_process_restart`：进程 A 跑到中断后退出；进程 B 从同一个 SQLite 检查点恢复并批准。中断后 `next == ["approval"]`，批准前无 `applied_task_id`，恢复后状态为 applied，标记存在。
2. `test_interrupt_reject_path_never_applies`：拒绝后终态为 rejected，无 `applied_task_id`。
3. `test_in_process_approval_stops_before_apply`：同进程路径也在 apply 前暂停。

## 限制

这是 LangGraph 行为验证，不是生产审批系统：还没有真实写适配器、跨用户并发、幂等键落库、审批人与角色绑定（SP-03 的独立原型尚未接到这张图）、超时/取消/补偿或运行监控。正式实现需把图状态与数据库事务、受控写接口及审计关联起来。
