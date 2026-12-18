# SP-03 审批令牌绑定

结论：**最小原型通过 8/8 测试**。实现：[`src/andonpilot/security/approval.py`](../../src/andonpilot/security/approval.py)，测试：[`tests/test_sp03_approval_tokens.py`](../../tests/test_sp03_approval_tokens.py)。

## 原型做了什么

- `ApprovalService(secret, required_roles, clock)` 要求至少 32 字节 secret（测试用假 secret），生成绑定 `case_id / option_id / action_type / payload_hash / approver_id / role / issued_at / expires_at / nonce` 的令牌。
- `payload_hash` 为 canonical JSON（排序键、紧凑分隔符、UTF-8、`allow_nan=False`）的 SHA-256；HMAC-SHA256 签名后 base64url 编码。批准时再次比对当前 payload hash，所以数量、目标、单位等任何变化都会失配。
- 默认动作→角色：普通补料 `normal_replenishment → material_planner`；跨线借料 `transfer`、紧急补料 `emergency_replenishment`、动安全库存 `safety_stock_use → production_manager`。
- 默认 TTL 300 s；批准后只能 `consume()` 一次并得到 receipt；重复使用返回 `replayed`。

## 负例与结果

8 个测试全部通过：合法批准只消费一次；修改数量被拒；换目标被拒；申请人不能自批；过期被拒；普通物料计划员不能跨线批准（需生产经理）；篡改签名被拒；跨线由生产经理批准可通过。

期望错误码覆盖：`payload_mismatch`、`forbidden_role`、`self_approval`、`expired`、`replayed`、`bad_signature`、`already_decided`。

## 限制

当前请求/批准/消费状态只在**内存**，重启即失去重放防护；未做数据库事务、并发竞争、密钥轮换/妥善托管、审批理由或完整审计存储。真实实现必须把审批持久化并绑定到幂等写请求；密钥不可放入仓库。这是最小密码学绑定验证，不是安全认证或合规结论。
