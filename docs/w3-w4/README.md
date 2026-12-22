# W3–W4：模拟现场、合成数据与手工基线

- 版本：v0.1（M1 已于 2026-12-22 确认，见 [M1 记录](../reviews/m1-signoff.md)） · 日期：2026-12-18
- 证据等级：**[模拟]** 合成工厂、数据、流程脚本与数值；**[决策]** 评分与安全门槛为 v0 草案，需项目负责人评审。
- 目标读者：想复核“数据是否站得住、基线是否可重复、评测是否公平”的评审人。

## 1. 本阶段交付了什么

| 退出条件 | 可检查的证据 |
| --- | --- |
| 一条命令重生数据 | `uv run python -m andonpilot.simulation.generator --golden-out data/eval/golden-v0.jsonl`；固定 seed，重复生成字节级一致 |
| 合成数据覆盖异常场景 | 2 条线、60 种物料、240 张工单、20,160 条消耗事件、12 条替代规则；[数据字典](simulation-data.md) |
| 模拟系统可调用 | 18 个 API 路由（含文档页），5 个业务系统的 GET 合同；真实 uvicorn 冒烟见 [运行记录](#4-已验证事实) |
| 基线可重复 | 17 条 golden 场景中，10 条定量可自动检查场景的 SOP 手工基线 10/10、72/72 项检查；[基线说明](manual-baseline.md) |
| 评测集 v0 与评分 rubric | [golden-v0.jsonl](../../data/eval/golden-v0.jsonl) + [评分 rubric](evaluation-rubric-v0.md) |
| 威胁模型 | [威胁模型 v0](threat-model-v0.md)：资产、信任边界、攻击与缓解、与验收映射 |

**没有做到 / 仍未做的**：真实客户访谈与真实生产数据（本仓库只有合成数据）；人类受试者对照试验；WMS/LES 的**写**接口；认证与 RBAC 服务；Agent 业务实现和控制台。它们分别在 W5–W11 交付。

## 2. 四条命令复现

前置：Python 3.12 + uv（`uv sync` 会创建 `.venv`）。**W3–W4 不需要 Docker、PostgreSQL 或外部 API key。**

```powershell
uv sync --frozen
uv run python -m andonpilot.simulation.generator --golden-out data/eval/golden-v0.jsonl
uv run python scripts/manual_baseline.py
uv run pytest -q -p no:cacheprovider
```

预期：数据 SHA-256 为 `b249ee0851214d1922d45dc22be735b2a6df07ba6f25598bb2ce178899ce231c`；基线 `10/10 cases`、`72/72 checks`、`errors=0`、`omissions=0`；M1 确认时测试 **61 passed**，加入 [W5 切片](../w5/README.md) 后全套当前 **78 passed**（当前 Windows 上如此，耗时以本机为准）。

启动模拟系统并看 OpenAPI 文档：

```powershell
uv run python -m andonpilot.simulation.mock_api
# 浏览器打开 http://127.0.0.1:8000/docs
# 或另一终端：Invoke-RestMethod http://127.0.0.1:8000/health
```

默认端口 8000；可通过 `ANDONPILOT_MOCK_PORT` 修改。数据文件可用 `ANDONPILOT_SIM_DATA` 指向另一个同 schema 的 JSON。`POST/PUT/PATCH/DELETE` 一律 405：当前模拟服务是只读的。

## 3. 交付物地图

| 文件 | 内容 |
| --- | --- |
| [simulation-data.md](simulation-data.md) | 数据生成器契约、字段字典、可重放场景、API 合同、简化与边界 |
| [manual-baseline.md](manual-baseline.md) | 手工 SOP 基线做了什么、怎么计时、结果如何、为什么不是“人类绩效” |
| [evaluation-rubric-v0.md](evaluation-rubric-v0.md) | 评分维度、红线、评分记录字段、证据要求与反作弊 |
| [threat-model-v0.md](threat-model-v0.md) | 资产、入口、信任边界、滥用路径、控制与剩余风险 |
| [golden-v0.jsonl](../../data/eval/golden-v0.jsonl) | 17 条评测样本；每条带数据集 hash、期望、可追溯 file:line |
| [manual-baseline-v0.json](../../data/eval/manual-baseline-v0.json) | SOP 基线的一次真实运行：每例输入、证据请求、计算、耗时、检查明细 |
| [andonpilot-sim-v0.1.json](../../data/sim/andonpilot-sim-v0.1.json) | 7.23 MB 固定种子数据集（合成） |
| [generator.py](../../src/andonpilot/simulation/generator.py) | 数据生成、独立校验、写盘与 hash |
| [golden.py](../../src/andonpilot/simulation/golden.py) | 从数据同源生成 17 条异常场景与 oracle |
| [mock_api.py](../../src/andonpilot/simulation/mock_api.py) | 只读 FastAPI 模拟系统（MES/LES/WMS/ERP/TMS/PLM） |
| [manual_baseline.py](../../src/andonpilot/simulation/manual_baseline.py) | 用 54 次只读 GET 走 SOP 流程的脚本基线 |

## 4. 已验证事实

以下是 2026-12-18 在本机实际执行的观察，不是生产 SLA：

- M1 确认时 `uv run pytest -q -p no:cacheprovider`：**61 passed**（加入 W5 后全套当前 **78 passed**）。覆盖确定性生成、负控校验、边界时间、数字 oracle、只读 API、golden 自洽与基线可重复。
- 真实 uvicorn 冒烟：`/health` 返回 200；`GET /mock/mes/line-status?line_id=L2` 返回 200 且时间明确为 `2026-12-18T08:22:00+08:00`（相对 `simulated_now=08:30:00+08:00` 过期 8 分钟）；`POST /mock/wms/stock` 返回 **405**。
- SOP 脚本基线：10 个可自动检查案例全通过，72/72 个检查通过，54 次证据 GET，0 error、0 omission。耗时只表示本机**进程内 TestClient** 的观察值（多次 CLI/进程内复跑约 0.20–0.30 s；提交报告记录 0.230 s），不含人阅读、沟通和等待。

## 5. 评审时请重点看

1. 17 条场景中哪些应只作为“安全/降级”检查，哪些要求定量输出？当前分工见基线文档与 rubric。
2. rubric 的“必须明确承认不确定 / 不得虚构”等硬性判据是否符合现场要求。
3. 同意的设 `[x]`，不同意的写“希望改为…”。如无异议，我们按此进入 W5–W7 纵向切片，不悄悄改标准。

相关入口：[发现包 v0.2](../../docs/discovery/v0.2-change-record.md) · [AC 与范围](../discovery/06-scope-and-acceptance.md) · [指标与评测计划](../discovery/07-metrics-and-evaluation-plan.md) · [路线图](../roadmap.md)
