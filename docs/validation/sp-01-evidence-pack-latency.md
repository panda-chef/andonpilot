# SP-01 证据包时延

运行日期：2026-12-18 16:17（Asia/Shanghai）· 模型：`deepseek-flash` · 20 次计次（另有 1 次 warmup，不计入统计）

## 问题与验收

[08 验证计划](../discovery/08-open-questions-and-validation-plan.md) 的 SP-01：同步聚合 5 类 mock 只读来源，再经一次 LLM 解释，p95 是否 ≤5 秒。这里测量的是**本地回环 + 合成固定延迟**，不是客户现场网络或生产 SLO。

## 方法

- `spikes/sp01_evidence_latency.py` 启动真实本地 HTTP 服务（`127.0.0.1` 随机端口），5 个只读端点分别是 MES 工单需求、LES 线边库存、WMS 仓库存、TMS 在途、ERP 参数；固定延迟 MES 80 ms、LES 20 ms、WMS 60 ms、TMS 80 ms、ERP 40 ms。
- 5 个 HTTP GET 并发读取；根据返回的合成事实用代码计算：需求 1200、线边可用 `140-0-20=120`、仓库可分配 `680-100-0-200=380`、净缺口 `max(0,1200-120-380)=700` 件。在途 300 件不直接抵扣；TMS 的 ETA 被标为未核实。
- 把**已算好的事实包**交给 `deepseek-flash`，temperature 0、max_tokens 1200、`response_format={"type":"json_object"}`，要求输出严格 schema（`EvidenceBrief`：ID、两个数量、风险等级、摘要、unknowns）。不要求模型做算术。
- 连续 20 次，每次重新读 5 个来源并调用 LLM；以 `time.perf_counter()` 记从发起来源请求到 schema 校验通过/失败为止的 wall time。

## 结果（原始数据：[`sp-01-results.json`](sp-01-results.json)）

| 指标 | p50 | p95 | mean | max |
| --- | ---: | ---: | ---: | ---: |
| 端到端总时延 ms | 1424.5 | **2035.8** | 1472.4 | 2354.6 |
| 5 个来源并发 wall time ms | 85.0 | 86.7 | 85.9 | 101.0 |
| 其中 LLM 调用 ms | 1339.9 | 1934.5 | 1386.3 | 2268.6 |

- 20/20 次返回 schema 有效；20 次均抽出 `usable_line_side_qty=120`、`net_shortage_qty=700`、`risk_level=high`；20 次合计 13,116 个报告 token（不含那次 warmup）。
- p95 采用 nearest-rank（n=20 时取排序后第 19 个）；阈值 5000 ms。本次 p95 约 2.04 s，比阈值低约 2.96 s。
- 来源并发 wall 的 p50 约 85 ms，低于串行固定延迟之和 280 ms；LLM 占端到端 mean 的 94% 左右，是主要优化目标。

## 结论与限制

**合成条件下通过。** 这支持候选架构“并行读证据 + 单次 LLM 总结”，不足以承诺真实客户环境 ≤5 s。

- 延迟是固定的、来源永远成功、无鉴权/数据库/审批、无多用户竞争、无 DNS/TLS 抖动；只测了一台机器、一个模型、一天。
- 这里 LLM 只做总结；正式流程还需澄清、工具选择、审批等调用，不能直接外推。
- 仍需在正式 W5–W9 加来源超时、部分失败、stale 显示、重试预算、流式/后台任务降级与运行监控。
- D-01～D-08 未因本实验变更；原 5 s 是 SP-01 实验门槛，不是生产 SLA。
