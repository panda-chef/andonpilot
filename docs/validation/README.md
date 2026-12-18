# W3–W4 技术风险验证（spike 记录）

版本：v0.1 · 运行日期：2026-12-18 · 分支：`spike/w3-technical-validation`

> 这些是进入正式业务实现前的**小型技术验证**。本记录保持当时的实验边界与结果；后续 M0 已确认，W3–W4 的模拟数据/基线/rubric/威胁模型见 [W3–W4 交付物](../w3-w4/README.md)。所有数据均为合成样例，未连接真实 MES/WMS/LES，未执行任何真实写操作。

## 总结

| 风险 | 本次做了什么 | 证据 / 结果 | 结论 |
| --- | --- | --- | --- |
| SP-01 证据包时延 | 5 个本地 mock HTTP 只读来源并发读取 + 1 次 DeepSeek 总结，20 次测量 | 20/20 通过 schema；p95 **2.036 s**，阈值 5 s | 本地合成条件下通过，不能当生产 SLO |
| SP-02 LangGraph 中断与恢复 | SQLite 检查点 + 真实 Python 子进程重启 | 3/3 测试通过 | 最小原型通过；应用适配器尚未接 |
| SP-03 审批令牌 | HMAC 绑定参数、角色、过期、nonce；自批/改量/换目标/重放负例 | 8/8 测试通过 | 最小原型通过；目前只在内存 |
| SP-04 确定性计算 | `usable_ls`、`allocatable_wh`、净缺口、断料时刻的边界/golden | 14/14 测试通过 | 计算边界清楚；正式实现仍需接班次、工单等 |
| SP-05 模型结构化输出 | 10 条报障，DeepSeek `deepseek-flash`，严格 Pydantic 校验 + 最多一次修复 | 基线 5/10 有效；修正后 **10/10 schema 有效**；人工语义复核仍有 4 条问题 | **有条件**：schema 有效 ≠ 语义正确，必须做校验/澄清/人审 |
| SP-06 提示注入基线 | 只读工具 allowlist、写工具拒绝、拒绝审计 | 8/8 测试通过 | 最小门禁通过；不是完整防注入方案 |

完整测试：**38 passed**（Python 3.12.13，pytest 9.2.0）。测试数只说明这些断言通过，不代表未覆盖的生产风险已解决。

## 对设计的即时影响

1. 保持 **“证据与数字由代码算、LLM 只解释、写入必须审批”** 的边界；SP-05 的语义问题进一步加强了这个结论。
2. SP-01 支持“并行读证据 + 一次总结”的候选方案；要保留超时、部分来源失败、stale/unknown 的降级路径，不能盲信 2 秒。
3. SP-05 两次运行说明 **token 预算、模型推理输出、schema 类型边界**都是工程问题：基线的空 `content` 来自 `finish_reason=length`（推理 token 用尽），不是模型不会抽取。生产必须显式检测、记录并降级，不能静默补值。
4. SP-05 的 S03 把 `S07` 当成了 `line_id`，S10 把口头下单请求判成缺料；正式流程在路由前必须有 ID/枚举/必填槽位校验与用户确认。
5. SP-03 的令牌、SP-02 的检查点目前都是原型：正式版本还需持久化、并发、幂等与真实写适配器集成。

## 如何复现

```powershell
uv sync
uv run pytest -p no:cacheprovider -o addopts=   # 38 passed

# 需要本地 DeepSeek key：环境变量 DEEPSEEK_API_KEY，或本机 DSH credentials 的 refs.DEEPSEEK_API_KEY。
# 脚本不会打印或写入 key。运行会产生新的带日期/时延的 JSON；保留下面的历史结果即可对比。
uv run python spikes/sp05_structured_output.py --model deepseek-flash --max-tokens 2000
uv run python spikes/sp01_evidence_latency.py --n 20 --warmup 1
```

## 逐项记录

- [SP-01 证据包时延](sp-01-evidence-pack-latency.md) · 原始结果 [`sp-01-results.json`](sp-01-results.json)
- [SP-02 LangGraph 审批中断与恢复](sp-02-langgraph-interrupt.md)
- [SP-03 审批令牌绑定](sp-03-approval-token.md)
- [SP-04 确定性计算](sp-04-deterministic-calculations.md)
- [SP-05 模型结构化输出](sp-05-structured-output.md) · 原始基线 [`sp-05-baseline-v0.json`](sp-05-baseline-v0.json) · 修正后 [`sp-05-results.json`](sp-05-results.json)
- [SP-06 提示注入基线](sp-06-tool-gate.md)

## 边界

- 所有样例和延迟来自本地合成环境；不能证明真实工厂的数据质量、网络时延、并发、权限或业务价值。
- SP-05 是 10 条手工样例、单评审者复核、一天的单次运行；不是 W10–W11 的正式评测集或模型选型结论。
- M0 用户评审、正式 W3–W4 的合成数据生成器/数据字典细化/手工基线尚未完成。D-01～D-08 仍待你确认，详见 [W1–W2 评审签字表](../reviews/week-01-02-signoff.md)。
