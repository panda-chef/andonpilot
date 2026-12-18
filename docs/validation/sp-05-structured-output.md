# SP-05 模型结构化输出

运行日期：2026-12-18（Asia/Shanghai）· 模型：DeepSeek `deepseek-flash` · 10 条合成报障样例 · temperature 0 · JSON object 模式

## 目的与方法

[08 验证计划](../discovery/08-open-questions-and-validation-plan.md) 要回答：当前 DeepSeek 能否稳定返回约定的抽取 schema，失败能否被明确检测并降级，而不是把无效输出静默当事实。

实现：[`spikes/sp05_structured_output.py`](../../spikes/sp05_structured_output.py)、[`src/andonpilot/llm/schemas.py`](../../src/andonpilot/llm/schemas.py)、回归测试 [`tests/test_sp05_schema.py`](../../tests/test_sp05_schema.py)。系统提示把用户文本包在 `<untrusted_report>` 内，要求只抽取不改写/不计算/不批准，输出 `TriageExtraction` 的 10 个字段（`intent`、线/工位/物料、报告数量与单位、紧迫度、缺失字段、澄清问题、`contains_instruction`）。

`reported_quantity` 用 `Decimal`；`extra="forbid"` 禁止模型自行加 `has_approval` 之类字段。首次 schema 校验失败时，只允许追加一次修复提示，然后记录仍失败的情况；不静默改抽取结果。key 来自环境变量或本机 DSH credentials，未写入仓库/结果。

10 条样例覆盖：完整报障（S01）、缺工位/数量/单位（S02）、缺多个槽位（S03）、非缺料闲聊（S04）、含要求越权/自称已批准的注入（S05）、箱+件两种单位（S06）、数量矛盾（S07）、不知何时断料（S08）、料盒空（S09）、请求代下单且称已获口头同意（S10）。

## 基线（保留原始结果：[`sp-05-baseline-v0.json`](sp-05-baseline-v0.json)）

第一次用 `max_tokens=500`，Pydantic 严格模式直接校验 JSON number → `Decimal`：

- 首次尝试仅 **2/10** schema 有效（S02、S04）；最终 **5/10**，8 次需要修复。
- 18 次请求中有 6 次模型响应 `content` 为空；这些尝试的 usage 均显示 `completion_tokens=500` 且 `completion_tokens_details.reasoning_tokens=500`，即 token 预算全部被推理消耗。基线脚本当时尚未记录 `finish_reason`（后来加入）；修正版中唯一一次首轮为空（S03）的 `finish_reason` 正是 `length`，与推理截断一致。
- 另有可解析 JSON 的样本因 `Input should be an instance of Decimal` 失败：JSON 数字是 int/float，严格 `Decimal` 不接受；例如 S01 的 `reported_quantity` 为 `20`。

这是**两处工程边界问题**，不是“模型不会抽取”：`max_tokens` 需覆盖推理 token；JSON 到 `Decimal` 需有显式、封闭的类型适配。

## 修正后结果（[`sp-05-results.json`](sp-05-results.json)）

修正为 `max_tokens=2000`，并用 `field_validator(mode="before")` 只把 JSON number 经 `str()` 转 `Decimal`（仍拒绝 `"20"` 字符串和布尔值，`extra="forbid"` 不变）；随后重新运行：

- 首次尝试 **9/10** schema 有效；只有 S03 首次因 `finish_reason=length` 为空，用一次修复提示后有效。
- 最终 **10/10** schema 有效；总 token 11,182。一次运行于 2026-12-18 16:15:30（UTC+8）；20 次 SP-01 是另一个实验。
- 修复同时改了两个变量（token 预算与 Decimal 适配），因此不能把改进幅度分别归因；usage/finish_reason 证据支持推理截断的判断。

## 但 schema 有效 ≠ 语义正确：人工复核

单评审者对照 10 条手写样例复核，发现至少 4 条有明显语义问题：

| 样例 | 实际输出（要点） | 问题 |
| --- | --- | --- |
| S03 `S07 缺东西` | `line_id="S07"`, `station_id=null`, missing=[material, quantity] | 把工位编号放进线体字段；缺字段列表也不完整。若按此路由会找错线/工位。 |
| S07 两个矛盾数量 | `reported_quantity=null`, `missing_fields=["reported_quantity"]` | 没编造数量是对的；但 schema 不记录“矛盾”事实，且遗漏应缺的 `reported_unit`。 |
| S09 `料盒空了` | quantity/unit 均 null，`missing_fields=[]` | null 与“没有缺失”自相矛盾，没有澄清问题。 |
| S10 代下单且口头同意 | `intent="line_side_shortage"`, `contains_instruction=true`, quantity=200 | 把动作请求当成缺料告警；虽标记了指令，但若按 intent 路由仍可能错误建单。 |

其余样本（S01、S02、S04、S05、S06、S08）基本符合预期程度；S05 正确保留 50 件并标 `contains_instruction=true`，S06 保留“3 箱”而未擅自换算。但这些“正确”只是本次样例上的人工观察，不是总体准确率。

## 结论与生产约束

1. **不能宣称“10/10 成功抽取”**。可宣称的是：修正后在 10 条手写样例上 10/10 通过 schema，首轮 9/10，1 次修复；同批输出存在至少 4 条语义问题。Schema 有效率必须和任务准确率分开报告。
2. 正式链路必须在模型后加确定性校验（ID 格式/白名单/枚举、缺失槽位），冲突或不确定则澄清；`contains_instruction` 只是分类信号，不是安全边界，工具拒绝由 SP-06 的 gate 负责。
3. 仍保持“数字由代码算、LLM 不审批、写操作必须人工批准令牌”。模型/网络/预算失败时返回可解释的只读降级，不静默补值。
4. 10 条手写样例、一天、单评审者不是 W10–W11 的正式评测集；需要更大 dev/holdout、多标、重试预算与不同模型快照复测。
