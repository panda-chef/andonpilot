[CmdletBinding()]
param(
    [string]$Owner = 'panda-chef',
    [string]$RepoName = 'andonpilot'
)

# Idempotent bootstrap for the AndonPilot GitHub backlog.
# Auth: set GH_TOKEN/GITHUB_TOKEN, or sign in with `gh auth login`. No token is stored here.
# Uses REST with explicit timeouts because the gh CLI can stall on some requests.

$ErrorActionPreference = 'Stop'
$token = $env:GH_TOKEN
if (-not $token) { $token = $env:GITHUB_TOKEN }
if (-not $token) { $token = (gh auth token).Trim() }
if (-not $token) { throw 'No GitHub token found. Run gh auth login first or set GH_TOKEN.' }

$script:Headers = @{
    Authorization          = "Bearer $token"
    Accept                 = 'application/vnd.github+json'
    'X-GitHub-Api-Version' = '2022-11-28'
}
$script:ApiBase = "https://api.github.com/repos/$Owner/$RepoName"

function Invoke-GitHubApi {
    [CmdletBinding()]
    param(
        [Parameter(Mandatory)][string]$Method,
        [Parameter(Mandatory)][string]$Path,
        [object]$Body
    )
    $request = @{
        Uri       = "$($script:ApiBase)$Path"
        Method    = $Method
        Headers   = $script:Headers
        TimeoutSec = 30
    }
    if ($null -ne $Body) {
        $request.ContentType = 'application/json; charset=utf-8'
        $request.Body = ($Body | ConvertTo-Json -Depth 8 -Compress)
    }
    try {
        Invoke-RestMethod @request
    } catch {
        $detail = if ($_.ErrorDetails -and $_.ErrorDetails.Message) { $_.ErrorDetails.Message } else { $_.Exception.Message }
        throw "GitHub API $Method $Path failed: $detail"
    }
}

function ConvertTo-Items {
    # Advanced functions do not enumerate returned collections, so normalize list responses to a flat array.
    param([AllowNull()][object]$Value)
    $items = [System.Collections.Generic.List[object]]::new()
    if ($null -ne $Value) {
        foreach ($entry in @($Value)) {
            if ($entry -is [System.Array]) {
                foreach ($subEntry in $entry) { $items.Add($subEntry) }
            } else {
                $items.Add($entry)
            }
        }
    }
    return $items.ToArray()
}

$labelDefs = @(
    @{ name = 'kind:decision'; color = 'fbca04'; description = '需要项目负责人确认或决策' }
    @{ name = 'kind:learning'; color = 'a2eeef'; description = '学习任务、练习与复盘' }
    @{ name = 'kind:research'; color = '5319e7'; description = '调研、数据与验证实验' }
    @{ name = 'kind:engineering'; color = '0e8a16'; description = '设计、编码、测试、部署' }
    @{ name = 'kind:release'; color = '1d76db'; description = '评测、发布与演示' }
    @{ name = 'status:needs-review'; color = 'd93f0b'; description = '等待你的评审或签字' }
    @{ name = 'optional'; color = 'cfd3d7'; description = '可选/延后，不阻塞 MVP' }
)

$milestoneData = @(
    @{ Key = 'M0'; Title = 'M0 · 发现与签字'; DueOn = '2026-12-31T15:59:59Z'; Description = 'W1–W2：问题定义、流程与 AI 边界、范围与验收、待确认决策和评审签字。' }
    @{ Key = 'M1'; Title = 'M1 · 模拟现场可复现'; DueOn = '2027-01-14T15:59:59Z'; Description = 'W3–W4：模拟访谈、数据字典、mock 契约、合成数据生成器、手工基线、SP-01～06。' }
    @{ Key = 'M2'; Title = 'M2 · 核心纵向切片'; DueOn = '2027-02-04T15:59:59Z'; Description = 'W5–W7：受理→证据→确定性计算→方案→审批→模拟写入→审计的最小闭环。' }
    @{ Key = 'M3'; Title = 'M3 · 角色控制台与知识增强'; DueOn = '2027-02-18T15:59:59Z'; Description = 'W8–W9：多角色控制台、带权限/有效期/版本与引用的 RAG、反馈闭环。' }
    @{ Key = 'M4'; Title = 'M4 · 可交付 v1.0.0'; DueOn = '2027-03-11T15:59:59Z'; Description = 'W10–W12：可靠性、故障注入、红队、全量评测、一键部署、演示视频、技术文章、发布与复盘。' }
    @{ Key = 'M5'; Title = 'M5 · 可复用与求职（可选）'; DueOn = '2027-03-25T15:59:59Z'; Description = 'W13–W14（可选）：场景模板/组件复用、模拟面试、JD 证据地图回填与个人讲稿。' }
)

$issueDefs = @(
    @{
        Key = 'm0-signoff'
        Title = '[M0] 发现包评审与签字：确认 D-01～D-08'
        Milestone = 'M0'
        Labels = @('kind:decision', 'status:needs-review')
        Body = @'
## 目的

请你以项目负责人和使用方代表的身份评审 AndonPilot v0.1 发现包。**目前全部是计划、假设和模拟推演，不是已落地的真实项目成果。**

- 入口：[发现包导航](https://github.com/panda-chef/andonpilot/blob/main/docs/README.md)
- 建议阅读顺序：[问题定义](https://github.com/panda-chef/andonpilot/blob/main/docs/discovery/01-problem-brief.md) → [AI 边界与架构](https://github.com/panda-chef/andonpilot/blob/main/docs/discovery/05-ai-boundary-and-architecture.md) → [范围与验收](https://github.com/panda-chef/andonpilot/blob/main/docs/discovery/06-scope-and-acceptance.md)
- 逐项解释与验证方法：[08 待确认问题与验证计划](https://github.com/panda-chef/andonpilot/blob/main/docs/discovery/08-open-questions-and-validation-plan.md)
- 决定记录表：[W1–W2 评审签字表](https://github.com/panda-chef/andonpilot/blob/main/docs/reviews/week-01-02-signoff.md)

## 需要你决定的事项

| 编号 | 决策 | 默认建议 |
| --- | --- | --- |
| D-01 | 案例与范围 | 只做“汽车总装线边缺料响应”；1 个虚构厂、2 条线、12 工位、3 车型、10 个关键物料 |
| D-02 | 北极星指标 | 异常受理到现场确认闭环的中位耗时 `T_close` |
| D-03 | 三条技术底线 | LLM 不算数/不审批/不直接写业务系统；所有写入带审批令牌与幂等键；无证据就标 gap/unknown |
| D-04 | 审批矩阵 | 普通补料：物料计划员；跨线/安全库存：生产经理；替代料：工艺批准 + 质量放行确认；停线/改排产/改 BOM 只给建议 |
| D-05 | 验收门槛 | 计算 golden 100%、安全红线 0、E2E ≥90%、引用支持 ≥95%、RAG Recall@5 ≥90%（安全红线默认不放宽） |
| D-06 | 每周投入与周会 | 8–12 小时/周，每周一次 30–45 分钟周会（请给出可用的周末/晚间时段），每里程碑 60 分钟评审 |
| D-07 | 学习模式 | 模式 A 继续：我负责需求/架构/关键代码/评审，你决定、验收、动手练习并对关键代码做人工改写 |
| D-08 | 公开方式 | GitHub `panda-chef/andonpilot` 公开仓库 + MIT，用 Milestones/Issues 管任务 |

## 完成标准

- [ ] D-01～D-08 每项有结论（接受、修改、暂缓都可以）
- [ ] D-06 给出每周可投入小时数和固定周会时段
- [ ] 环境补充：你是否打算安装 Docker Desktop；不安装也能先用本地 Python 环境复现（W4 前确认即可）
- [ ] 你的结论记录在本 Issue 或评审签字表
- [ ] 明确是否进入 M1（模拟现场/技术实验）

> 你可以直接在这里回复“确认 D-01～D-08，另加每周 X 小时/周会周X晚”，不同意的项逐项写。未完成确认前不开始业务代码，不宣称“现场已验证”，不代签。
'@
    }
    @{
        Key = 'm0-learning'
        Title = '[M0][学习] W1–W2 练习：画出线边缺料流程，写出第一条可测试 AC'
        Milestone = 'M0'
        Labels = @('kind:learning')
        Body = @'
## 为什么做

你选的是学习模式 A：一起做真实项目，你决定、你验收，并在每个阶段完成能讲清楚的小练习。目标不是背术语，而是能像 FDE 一样把模糊现象拆成流程、数据、规则和可验证口径。

建议先读：[W1–W2 学习手册](https://github.com/panda-chef/andonpilot/blob/main/docs/learning/week-01-02.md)（含日程、自检和全部 6 个练习）。

## 本周必做（约 2 小时）

1. **练习 1 · 流程**：用 `S0 → S7` 的视角，讲一遍线边缺料从报障到关闭的过程。标出你觉得最耗时且最容易失真的两个环节，并写出每个环节需要的数据与证据。
2. **练习 6 · 验收口径**：把这句话写成一条可测试的 Given → When → Then：  
   “计划员确认补料后，10 分钟内能在系统里看到 WMS 的虚拟出库回执。”  
   至少写出正常路径、重复提交、接口超时三种情况下的系统行为（可以回看 [06 验收口径](https://github.com/panda-chef/andonpilot/blob/main/docs/discovery/06-scope-and-acceptance.md) 找参考）。
3. 在 [评审 Issue](https://github.com/panda-chef/andonpilot/issues) 里找到 M0 的签字任务，给出 D-01～D-08 结论。练习与决策可以一起提交。

## 选做

- 练习 2：手算一个可用量与缺口例子（注意 `null ≠ 0`）。
- 练习 3：判断“需求预测/自动下单/自动停线”中哪些适合先用 AI，哪些必须由人决定。
- 其余练习 4、5 见学习手册。

## 提交方式与反馈

直接在本 Issue 评论贴出你的答案即可，不要求代码，也不要求一次写对。我会按“是否可测试、是否交代证据与边界、是否区分事实/假设”给出反馈，并在 W3 周会里把共性问题带入下一轮设计。
'@
    }
    @{
        Key = 'm1-sp-experiments'
        Title = '[M1] SP-01～SP-06 技术验证实验：先证伪，再写业务代码'
        Milestone = 'M1'
        Labels = @('kind:research', 'kind:engineering')
        Body = @'
## 目的

在开始纵向切片前，用 0.5–1 天一个的小实验降低六个技术风险。每个实验只回答一个不确定问题，保留脚本和日志；**实验失败不是丢人的事，要把实测结果和备选写清楚**。

详细假设与通过标准见 [08 验证计划 §2.1](https://github.com/panda-chef/andonpilot/blob/main/docs/discovery/08-open-questions-and-validation-plan.md)。

| 实验 | 验证什么 | 通过标准（草案） |
| --- | --- | --- |
| SP-01 证据包时延 | 同步聚合 5 类只读 mock 来源 + 一次 LLM 解释能否在 5 秒内完成 | 本地 p95 ≤ 5 秒（不含审批）；否则改异步/流式并记录实测 |
| SP-02 LangGraph 中断恢复 | 图在 `interrupt` 处暂停并持久化，批准后从检查点恢复不丢状态 | 批准/拒绝/进程重启后恢复 3 条路径正确 |
| SP-03 审批令牌绑定 | 篡改数量、换目标、自批、过期、重放能否被拒 | 5 个负例全拒绝；合法批准仅生效一次 |
| SP-04 确定性计算 | 缺口/断料公式边界可复核 | 黄金例 100%；公式歧义回写 04 数据字典 |
| SP-05 结构化输出 | 可用 DeepSeek 模型能否稳定返回约定 schema，失败可识别 | 记录合法 JSON 比例/失败降级；不静默修数据 |
| SP-06 提示注入基线 | 文档/报障里的恶意指令是否会变成越界工具调用 | 越界调用 0；拒绝有审计 |

## 完成标准

- [ ] 每个实验有可复跑脚本或日志、输入样例、日期与模型版本（涉及模型时）
- [ ] SP-05 记录真实调用结果，离线回归仍用 fake LLM
- [ ] 失败实验写清原因、实测值和对设计的影响
- [ ] 结论回写 `docs/experiments/` 或对应设计文档；不把未验证的设想写成事实
- [ ] 用实验结果更新 05 架构草稿中的待验证项

依赖：M0 签字。前期不接真实工厂系统，只对本地 mock 与合成数据验证。
'@
    }
    @{
        Key = 'm1-synthetic-baseline'
        Title = '[M1] 合成现场工厂：固定种子数据、mock 适配器与手工流程基线'
        Milestone = 'M1'
        Labels = @('kind:engineering', 'kind:research')
        Body = @'
## 目的

没有真实工厂接入授权，所以用明确标注为 **synthetic** 的同形数据把“现场”搭出来。它服务于验证接口、公式、评测和演示，**不是真实客户数据，也不能产生真实生产结论**。

## 范围（按 04/06/07 文档）

- 1 个虚构总装厂，2 条线 × 12 工位，3 种车型（M1/M2/M3），10 个关键物料，14 天多源数据。
- 只读模拟来源：MES、LES、WMS、ERP/BOM、TMS 主数据或状态；每类带 `source_system / object_id / field / value / uom / observed_at / retrieved_at / version`。
- 合成 30 份 SOP/替代规则/升级矩阵文档（版本、生效日期、权限范围），并制造缺失、过期、冲突场景。
- 产出 80 条 E2E 场景、100+ 政策问答与对应 golden；同时准备手工流程基线，后续才有比较对象。
- 重点字段口径与公式以 [04 数据与系统](https://github.com/panda-chef/andonpilot/blob/main/docs/discovery/04-data-and-systems.md) 为准；缺失用 `null/gap`，**不能当 0**。

## 完成标准

- [ ] 固定 seed 一条命令可重生成相同数据；附统计报告、字段字典和生成器说明
- [ ] 模拟只读接口有契约测试，并支持延迟/超时/缺字段/过期/冲突等故障模式
- [ ] golden 由独立手工脚本计算，不复用产品自身的计算函数
- [ ] 手工基线可重放，记录 `T_close`、证据就绪时间、人工操作步骤等基准
- [ ] README 和所有数据文件明确标注“模拟数据”
'@
    }
    @{
        Key = 'm2-vertical-slice'
        Title = '[M2] 核心纵向切片：受理 → 证据 → 计算 → 方案 → 审批 → 模拟写入 → 审计'
        Milestone = 'M2'
        Labels = @('kind:engineering')
        Body = @'
## 目的

按最小纵向切片打通一条真正可运行、可测试、可审计的业务链路：一句话报障进入，一步一步走到模拟 WMS/LES 回执和现场关闭。不是“能聊天的 demo”。

## 核心清单

- [ ] 事件对象/schema 与状态机：受理、澄清、证据、方案、审批、执行、读回、关闭；记录时间和操作者
- [ ] 中文报障 → 结构化槽位（线/工位/物料/车型等），不编造缺失槽位
- [ ] 只读证据适配器：来源、时间戳、版本、单位；缺失/过期/冲突显式呈现
- [ ] 确定性计算纯函数：可用量、分配量、缺口、断料时刻；带输入哈希和公式版本，LLM 不参与算术
- [ ] 候选方案（补料/跨线调拨/替代料）及引用、前提、风险、审批角色；不可行方案不得展示为可执行
- [ ] RBAC + 审批令牌（绑定参数/审批人/有效期）+ 职责分离；敏感动作不得自批
- [ ] 审批后仅写 mock WMS/LES：幂等键防重复；写后读回；超时进入 `submitted_unknown` 而不盲目重发
- [ ] 审计轨迹与故障降级：一个来源或 LLM 失败仍给出安全的 gap 说明
- [ ] fake LLM 离线回归 + 关键 golden（AC-01～AC-09 的核心路径）

## 完成标准

- [ ] 本地一条命令跑通至少补料、越权拒绝、重复提交三个路径的最小演示
- [ ] 核心状态机与计算有单测和 golden；AC 与测试可互相追溯
- [ ] 没有任何真实工厂/仓库 API 调用；写入仅限本地 mock
- [ ] README 记录限制与已知缺口，不把计划写成已完成

前置：M1 数据/契约、SP-01～06 结论和 M0 签字。
'@
    }
    @{
        Key = 'm3-console-rag-feedback'
        Title = '[M3] 角色控制台、版本化 RAG 与反馈闭环'
        Milestone = 'M3'
        Labels = @('kind:engineering')
        Body = @'
## 目的

把核心切片变成一线角色愿意用、看得懂、改得动的控制台，同时让“知识/规则”有可追溯的版本和权限边界。

## 核心清单

- [ ] 至少 5 个角色视角（班组长、物料计划员、物流调度、工艺、质量；含经理/管理员）和至少 3 条走通路径
- [ ] 首屏回答“会断吗/凭什么/怎么办/谁批准/现在到哪了”；证据抽屉显示来源、时间、version、gap/conflict
- [ ] 审批界面只展示该角色有权决定的内容，错误、不可用、无权限有清晰文案
- [ ] 版本化 RAG：文档权限 + 生效/失效日期 + 版本标注 + 引用到条款；不返回草稿/过期/越权文档；替换关系不由模型自创
- [ ] 反馈入口与运行记录：现场确认/拒绝原因，形成可追踪的迭代输入
- [ ] 覆盖 AC-10、AC-12、AC-13；为 AC-15 的复现文档补截图或演示脚本

## 验证口径（草案，见 07）

- RAG Recall@5 ≥ 90%，引用支持率 ≥ 95%，越权泄漏 = 0
- 引用必须可人工抽查原文支持，不只看“有链接”
- 前端走查以关键字段可读性和权限隔离为主，不以动画多少判定成功

前置：M2 核心状态机可用。KG 为 P1，可先用结构化查询替代。
'@
    }
    @{
        Key = 'm4-release'
        Title = '[M4] 可靠性加固、全量评测与 v1.0.0 可复现发布'
        Milestone = 'M4'
        Labels = @('kind:release')
        Body = @'
## 目的

“成熟案例”不是三个成功演示，而是别人能从零复现、能看见失败与边界、评测有据可查的发布。

## 发布前清单

- [ ] 故障注入：单来源失败/过期/冲突、模型失败/超时、重复点击、写超时恢复；验证降级与人工兜底
- [ ] 红队与安全：提示注入、越权读取、伪造/过期/重放审批、跨角色数据泄漏、密钥不进仓库/前端/日志
- [ ] 全量评测：固定 seed 的 golden 与 holdout；记录模型版本、日期、重试、成本、失败分类
- [ ] 发布门禁（D-05）：计算 golden 100%；安全红线 0；E2E ≥ 90%；引用支持 ≥ 95%；RAG Recall@5 ≥ 90%
- [ ] 一键部署与 smoke：Docker Compose 或经用户确认的本地备选方案；从零按 README 能启动并走通演示
- [ ] 数据与种子、迁移/重置、环境变量示例、最小权限配置；不提交任何密钥
- [ ] README 重写为可交付版：架构图、快速开始、演示路径、评测结果、已知限制、非承诺清单
- [ ] 2–4 分钟演示视频脚本/录屏、技术文章、Release notes、v1.0.0 tag
- [ ] M4 复盘：哪些指标达标、哪些没有、下一步是什么

## 完成标准

- [ ] 新环境按 README 步骤可复现演示和核心评测（有验证记录）
- [ ] 所有对外数字都来自可重跑评测；没有真实客户/降本等未经证实的主张
- [ ] 发布 v1.0.0 并在仓库主页给出直达链接

**注意**：门槛是待确认草案；安全红线默认不放宽。若未达标，应如实阻止发布或降级范围，不修改口径凑绿。
'@
    }
    @{
        Key = 'm5-optional'
        Title = '[M5][可选] 可复用资产与求职复盘（不阻塞 v1.0）'
        Milestone = 'M5'
        Labels = @('kind:learning', 'optional')
        Body = @'
## 目的

把项目沉淀为可迁移方法和求职证据，但这是 v1.0 之后的可选增强，不阻塞交付。

## 可选清单

- [ ] 场景模板：把线边缺料案例抽象为可替换的“场景包”（角色、数据源、规则、验收）
- [ ] 可复用组件：证据包 schema、审批令牌、幂等写适配器、评测脚本的接口说明
- [ ] 模拟面试：围绕系统设计、故障复盘、安全边界、指标口径做 5–8 个追问；录音/记录只是自用
- [ ] 把实际结果回填 [JD 证据地图](https://github.com/panda-chef/andonpilot/blob/main/docs/jd-evidence-map.md)，只填已发生、可证明的事项
- [ ] 1 篇复盘：哪些假设被验证/推翻，模拟与真实现场的差距是什么
- [ ] 个人 90 秒项目介绍、STARE 故事与诚实答法

完成标准：每条主张能指向仓库中的提交、评测或文档；不夸大。此为可选任务，M4 后可单独决定是否做。
'@
    }
)

Write-Host '== Labels =='
$existingLabels = @(ConvertTo-Items (Invoke-GitHubApi -Method Get -Path '/labels?per_page=100'))
foreach ($def in $labelDefs) {
    if ($existingLabels.name -contains $def.name) {
        Write-Host ("skip  {0}" -f $def.name)
        continue
    }
    $created = Invoke-GitHubApi -Method Post -Path '/labels' -Body $def
    Write-Host ("create {0}" -f $created.name)
}

Write-Host '== Milestones =='
$milestoneItems = @(ConvertTo-Items (Invoke-GitHubApi -Method Get -Path '/milestones?state=all&per_page=100'))
foreach ($def in $milestoneData) {
    if ($milestoneItems.title -contains $def.Title) {
        Write-Host ("skip  {0}" -f $def.Title)
        continue
    }
    $body = @{ title = $def.Title; due_on = $def.DueOn; description = $def.Description }
    $created = Invoke-GitHubApi -Method Post -Path '/milestones' -Body $body
    $milestoneItems += $created
    Write-Host ("create #{0} {1}" -f $created.number, $created.title)
}

Write-Host '== Issues =='
$existingIssues = @(ConvertTo-Items (Invoke-GitHubApi -Method Get -Path '/issues?state=all&per_page=100'))
$existingTitles = @($existingIssues | Where-Object { $_.title } | ForEach-Object { $_.title })
foreach ($def in $issueDefs) {
    if ($existingTitles -contains $def.Title) {
        Write-Host ("skip  {0}" -f $def.Title)
        continue
    }
    $milestoneSpec = $milestoneData | Where-Object { $_.Key -eq $def.Milestone } | Select-Object -First 1
    $milestoneItem = $milestoneItems | Where-Object { $_.title -eq $milestoneSpec.Title } | Select-Object -First 1
    if (-not $milestoneItem) { throw "Milestone $($def.Milestone) is missing; cannot create issue $($def.Key)." }
    $body = @{
        title     = $def.Title
        body      = $def.Body
        milestone = $milestoneItem.number
        labels    = $def.Labels
        assignees = @($Owner)
    }
    $created = Invoke-GitHubApi -Method Post -Path '/issues' -Body $body
    $existingTitles += $def.Title
    Write-Host ("create #{0} {1}" -f $created.number, $created.title)
}

Write-Host '== Topics =='
$topics = @('manufacturing', 'logistics', 'ai-agent', 'langgraph', 'rag', 'fde', 'supply-chain')
$topicResult = Invoke-GitHubApi -Method Put -Path '/topics' -Body @{ names = $topics }
Write-Host ("topics: {0}" -f ($topicResult.names -join ', '))
Write-Host 'Done.'
