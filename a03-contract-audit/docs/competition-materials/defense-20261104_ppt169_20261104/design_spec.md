<!-- ppt-master-schema: design-spec/v1 -->
# 契鉴竞赛答辩 - Design Spec

## I. Project Information

| Item | Value |
| --- | --- |
| Project Name | 契鉴：面向合同履约的法财协同审查 |
| Canvas Format | PPT 16:9，1280 × 720 |
| Page Count | 20 |
| Primary Language | zh-CN |
| Target Audience | 浙江省大学生服务外包创新应用大赛评委，兼顾业务、技术与企业评审 |
| Communication Intent | 解释赛题完成路径，以真实系统和验收证据证明工程价值，再交代未完成验收项 |
| Desired Audience Outcome | 理解核心场景、辨认两项机制创新、核对验证范围与团队交付能力 |
| Core Message / Ask / Action | 每个判断都有来路：把合同风险转化为可定位、可核对、可处理的工作记录 |
| Delivery Context | 现场答辩；PPT、演示、团队共15分钟，问答5分钟 |
| Artifact Afterlife | 可编辑PPTX、逐页讲稿与会后可核查资料 |
| Reading Mode | presentation |
| Content Strategy | 一份合成设备采购合同贯穿，赛题要求为骨架，工程机制为重点；不编造客户和效果 |
| Design Style | 自由设计，墨绿卷宗与米白证据页，少量金色编号 |
| AI Image Acquisition Path | not applicable |
| Generation Mode | continuous |
| Spec Refinement | disabled |
| Speaker Notes | enabled — workflow default，提供中文口语讲稿 |
| Custom Animations | disabled — workflow default |
| Narration Audio | disabled — workflow default |
| Created Date | 2026-11-04 |

## II. Canvas Specification

| Property | Value |
| --- | --- |
| Format | PPT 16:9 |
| Dimensions | 1280 × 720 |
| viewBox | `0 0 1280 720` |
| Margins | 56px，页脚低于652px |
| Content Area | 56 50 1168 588 |

## III. Visual Theme

### Theme Style

- **Mode**: custom
- **Mode Behavior**: 从业务矛盾切入，以系统演示和工程证据解释实现，再收束价值与边界；附录供追问定位。
- **Visual style**: custom
- **Visual Style Behavior**: 墨绿与米白交替，卷宗边界、证据序号、原文摘录为连续母题；大字结论、非均质构图，截图保持真实。
- **Theme**: 合同卷宗与核验记录
- **Tone**: 专业、克制、可信

### Color Scheme

| Role | HEX | Purpose |
| --- | --- | --- |
| Background | #F4F2EB | 米白证据页 |
| Secondary background | #FFFFFF | 截图及局部纸面 |
| Primary | #0B332E | 封面、结论、深色块 |
| Accent | #C39B55 | 证据编号、重点数字 |
| Secondary accent | #B65C47 | 待补证与验证边界 |
| Body text | #183D36 | 正文 |
| Secondary text | #5F706A | 注释与来源 |
| Divider | #D9E1DA | 分组边界 |
| Primary light | #DDE8DF | 深色页面辅助文字 |

## IV. Typography System

### Font Plan

| Role | Character (Reference) | Primary | English if non-English | Fallback tail |
| --- | --- | --- | --- | --- |
| Title | 宋体庄重标题 | SimSun | Georgia | serif |
| Body | 无衬线清晰正文 | Microsoft YaHei | Arial | sans-serif |
| Data | 等宽数据 | Consolas | Consolas | monospace |

- **Title stack**: SimSun
- **Body stack**: Microsoft YaHei
- **Data stack**: Consolas

### Font Size Hierarchy

| Purpose | Anchor Size (px) |
| --- | ---: |
| Body | 28 |
| Title | 46 |
| Subtitle | 32 |
| Annotation | 20 |
| Footnote | 16 |
| Data | 64 |
| Display | 100 |
| Label | 24 |

## V. Layout Principles

### Deck-wide Direction

- **Hierarchy direction**: 先读结论，再看案例、截图或数字，最后读范围注释。
- **Composition tendency**: 不对称分区、原文与推理对读、宽截图、横向履约链交替。
- **Cross-page continuity**: 金色证据编号、墨绿纸面交替；封面卷宗在末页回响。
- **Spacing posture**: 按内容密度变化，关键机制页与结尾保留留白。
- **Spacing anchors**: 页面边距56px、模块间距24px、列间距32px、圆角8px、正文行距42px。

## VI. Icon Usage Specification

- **Primary bundled library**: none

| Icon Path | Suitable Scenarios |
| --- | --- |

## VIII. Image Resource List

| Filename | Dimensions | Ratio | Purpose | Type | Image pattern | Crop Policy | Acquire Via | Status | Reference | text_policy | page_role |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| audit-results.jpg | 1280×720 | 16:9 | 真实审查结果 | Screenshot | 主画面与演示路径并置 | no-crop | user | Existing | 本机真实界面，合成合同C182，会前记录 | preserve | evidence |
| agent-collaboration.jpg | 1280×720 | 16:9 | 协同记录备份 | Screenshot | 完整系统界面供答问定位 | no-crop | user | Existing | 同合同法财审查会前记录 | preserve | evidence |
| risk-evidence.jpg | 1280×720 | 16:9 | 原文与风险复核 | Screenshot | 全图与右侧机制解释并置 | no-crop | user | Existing | C182风险R563，支持关系待核验 | preserve | evidence |
| reports.jpg | 1280×720 | 16:9 | 同范围报表 | Screenshot | 完整看板配右侧范围说明 | no-crop | user | Existing | 勾选1份合成合同C182 | preserve | evidence |

## IX. Content Outline

### Part 1: 主讲十四页

#### Slide 01 - 契鉴
- **Audience move**: 未知产品 → 理解场景定位
- **Relationships**: 合同输入与风险记录之间存在处理关系
- **Composition**: 深绿封面与卷宗纸张相对
- **Title**: 契鉴
- **Core message**: 面向合同履约的法财协同审查
- **Content**: 每个判断，都有来路。杭州师范大学／豪到你了队／浙江省大学生服务外包创新应用大赛。

#### Slide 02 - 条款写在不同地方，风险却发生在同一笔付款
- **Audience move**: 泛泛合同痛点 → 认识跨条款核验难点
- **Relationships**: 预付款与统一验收条件形成适用冲突
- **Composition**: 两段合同摘录和中间冲突标记
- **Title**: 一笔预付款，牵出两处条款
- **Core message**: 读懂单句之后，还要核对履约条件是否相容
- **Content**: 合成设备采购合同386万元；预付款20%；每次付款申请应对应已完成的抽样复检和验收节点；未排除预付款。难点是跨条款关联、法财口径和后续处理。

#### Slide 03 - 把赛题要求串成一条审查工作链
- **Audience move**: 功能清单 → 完整解决方案
- **Relationships**: 导入解析→要素提取→法财审查→人工复核→整改报表为顺序关系
- **Composition**: 一条横向业务链，底部放硬指标
- **Title**: 从文档到处理记录，覆盖审查全流程
- **Core message**: 围绕解析、协作、复核和交付构建系统
- **Content**: PDF／Word与扫描文本；主体金额期限付款等要素；漏项、冲突和法规候选风险；法务Agent与财务Agent；人工确认、整改、Excel／Word与看板。赛题硬要求：要素≥90%、单批≥50份、指定OpenClaw运行且能效显著优于传统GPU（待实测）。

#### Slide 04 - 用四分钟看完一份合同
- **Audience move**: 听描述 → 看到可操作系统
- **Relationships**: 原文→协同→证据→报表为演示顺序
- **Composition**: 宽截图与侧边演示索引
- **Title**: 现场演示：围绕一份合同走到底
- **Core message**: 演示不换案例，跟踪同一份风险的去向
- **Content**: 4分钟；先看原文和要素，再看法财结果与分歧，打开付款风险证据，最后查看同范围报表。展示的是合成合同、本机会前审查记录；现场新任务单独标注。
- **Images**: audit-results.jpg完整显示

#### Slide 05 - 法财交接的是履约事实
- **Audience move**: 两个角色输出 → 认识协作的具体价值
- **Relationships**: 法务期限事实与财务付款条件共同依赖质保起算；分歧进入人工判断
- **Composition**: 法务与财务两侧围绕中间履约事实
- **Title**: 同一个质保缺口，连接两类后果
- **Core message**: 用共享履约事实串起责任期间与尾款到期
- **Content**: 法务R560：质保期限与起算点缺失，合同终点不确定。财务R564：5%尾款依赖质保届满，到期条件不确定。事实交接→规则核算→交叉复核→保留分歧；双Agent是题设，机制价值在交接、核算和可回读。

#### Slide 06 - 让核验状态和风险结论一起出现
- **Audience move**: 系统输出等于确认 → 能区分每层证据状态
- **Relationships**: 风险记录链接原文、资料、支持关系与人工处理，各状态独立
- **Composition**: 左侧真实复核截图，右侧四层状态
- **Title**: 找到原文以后，还要逐层核验
- **Core message**: 引用可定位、资料可回读、判断有支持、处理有人负责
- **Content**: R563：原文已定位；检索资料无可回读资料；支持关系待核验；人工待处理。人工确认独立于机器核验；专业法源支持尚未闭环，不自动形成已确认法律意见。
- **Images**: risk-evidence.jpg完整显示

#### Slide 07 - 报表保留范围，也保留证据
- **Audience move**: 看图表 → 认识一致性与追溯价值
- **Relationships**: 同一合同范围连接看板、明细、付款节点与导出
- **Composition**: 完整报表截图与三个短结论
- **Title**: 从风险卡到报表，始终使用同一范围
- **Core message**: 管理摘要能够回到合同与风险明细
- **Content**: 单合同与批次范围可选；看板下钻与整改关联；Excel／Word沿用同一快照；过期快照409拦截。合同付款节点不是实际收付款，不将未核验金额汇总为风险敞口。
- **Images**: reports.jpg完整显示

#### Slide 08 - 让模型负责理解，让程序负责约束
- **Audience move**: 模型套壳印象 → 理解工程分工
- **Relationships**: 输入层→审查编排→可追溯记录→交付层；模型适配为依赖
- **Composition**: 分层架构，模型与确定性核验并置
- **Title**: 模型给候选，程序守住状态与数据
- **Core message**: 将理解、核算、状态和交付拆成可验证职责
- **Content**: Vue3／TypeScript前端；FastAPI服务；PDF／DOCX解析与OCR；法财Agent与模型适配；金额比例日期规则；原文定位、核验状态、审查版本、人工记录；SQLite开发，PostgreSQL／Redis／Celery为生产目标组合，未完成生产实测。

#### Slide 09 - 三组证据，回答系统做到了什么
- **Audience move**: 主观演示 → 可核对验收结果
- **Relationships**: 三组独立验证分别支持提取、批处理与导出一致性
- **Composition**: 三个大数字，范围紧随数字
- **Title**: 用可复查结果证明工程完成度
- **Core message**: 分开报告要素、机器审查和导出一致性
- **Content**: 91.0%＝273/300，50份合成文档六要素严格匹配，非独立人工金标且未使用LLM；52/52机器审查终态，51待人工复核、1零风险结束；52合同／137风险／167付款节点，同快照预览与Excel／Word一致。来源11月3日验收。

#### Slide 10 - 对照赛题逐项交代完成度
- **Audience move**: 全部达标的模糊印象 → 理解验证边界
- **Relationships**: 软件已验证项与待补验项为分类关系
- **Composition**: 左侧已验证证据，右侧待补验边界
- **Title**: 已有软件验证，质量与硬件验收继续补齐
- **Core message**: 以实测口径逐项对照赛题
- **Content**: 已验证：PDF／Word、六要素合成集91%、52份机器审查、法财结果、看板导出。待补验：真实合同独立金标；专业法源支持；长合同与生产组合；指定OpenClaw和GPU能耗。扫描混合子集83.3%，本批审约44分22秒，不外推生产吞吐或节能比例。

#### Slide 11 - 创新落在交接与核验机制
- **Audience move**: 将题设功能当创新 → 认识两项具体贡献
- **Relationships**: 事实交接机制与证据核验机制互补
- **Composition**: 两个大编号与机制链，避免功能列表
- **Title**: 我们把创新落在两个机制上
- **Core message**: 让协作可检查，让结论可处置
- **Content**: 01 履约事实交接：共享条款事实、确定性核算、交叉复核、保留分歧。02 分层核验与处置：原文／资料／支持／人工分别记录，并链接整改与导出。双Agent、批量导入、报表属于题设功能；尚无独立金标支持的效果增益，不声称准确率提升。

#### Slide 12 - 先服务采购合同会审
- **Audience move**: 功能系统 → 具体应用路径
- **Relationships**: 当前交付→受控试用→补齐验证为阶段关系
- **Composition**: 三阶段路线，突出采购会审场景
- **Title**: 从采购会审切入，逐步扩大验证范围
- **Core message**: 先让法务与财务共用一份可追溯记录
- **Content**: 当前：可运行系统、合成案例、验收工具与可导出记录；下一步：专家金标与错误归因、法源支持闭环；随后：真实合同脱敏试用、指定设备与GPU同口径能效验收。价值目标是减少重复核对、保留决策依据，尚无客户收益实测。

#### Slide 13 - 团队
- **Audience move**: 产品可信 → 交付责任清晰
- **Relationships**: 五名成员与指导老师归属杭州师范大学豪到你了队
- **Composition**: 团队名单与从需求到交付的责任链
- **Title**: 豪到你了队 · 杭州师范大学
- **Core message**: 用明确分工支撑完整交付
- **Content**: 项目经理杨涛；产品经理史笠维；UI设计师杨耀涵；技术经理陈涛；技术经理助理洪嘉豪；指导老师陈翔。展示角色，不虚构个人经历或成果。

#### Slide 14 - 每个判断，都有来路
- **Audience move**: 技术细节 → 记住价值主张并进入提问
- **Relationships**: 原文、核验、处理构成价值递进
- **Composition**: 深绿收束，呼应封面卷宗
- **Title**: 每个判断，都有来路。
- **Core message**: 契鉴让法财共用一份可追溯的审查记录
- **Content**: 找得到原文，分得清状态，接得住处理。杭州师范大学／豪到你了队。欢迎评委提问。

### Part 2: 答问六页

#### Slide 15 - 六要素评测口径
- **Audience move**: 看到91% → 了解分项和薄弱点
- **Relationships**: 总体评测包含字段与文档类型两种拆分
- **Composition**: 左大数字与右侧成组字段文字，不绘制比例图
- **Title**: 91%从哪里来，哪里还不够
- **Core message**: 合成真值严格匹配，期限与扫描是主要短板
- **Content**: 50文档×6字段；甲方50/50、乙方50/50、标的50/50、金额43/50、期限38/50、付款42/50。原生35份94.3%；扫描混合15份83.3%；14DOCX、21文本PDF、15扫描混合PDF。构造真值非人工金标；llm_used=false。

#### Slide 16 - 52份批审到底完成了哪一步
- **Audience move**: 批量成功 → 精确理解终态
- **Relationships**: 上传解析、机器审查、人工终审为不同阶段
- **Composition**: 大数字与三阶段分隔，底部运行条件
- **Title**: 52份进入机器终态，人工终审仍保留
- **Core message**: 任务完成与法律确认分别计数
- **Content**: 52/52终态，法务财务各覆盖52；51review_required、1done。44分22秒，短合成合同、SQLite、并发2。269调用：266有效、1无效、2错误，3次尝试恢复。137风险均部分支持，103精确定位，0完成原文＋法源共同核验。

#### Slide 17 - 为什么保留人工门禁
- **Audience move**: 系统谨慎等于失败 → 理解风险质量边界
- **Relationships**: 原文定位不蕴含法律支持；支持待核验阻止自动法律确认
- **Composition**: 两个大状态与协同截图
- **Title**: 定位成功，不代表法律判断已经成立
- **Core message**: 法源版本、适用条件与支持关系必须继续核对
- **Content**: 本批次137风险均partially_supported；缺少条款不自动等于违法；单模型与双Agent效果须同预算对照；当前保留人工裁决与定向复查。协同实景显示会前记录与待复核状态。
- **Images**: agent-collaboration.jpg完整显示

#### Slide 18 - 异常与工程验证
- **Audience move**: 只看正常路径 → 看到工程防线和未验项
- **Relationships**: 输入异常、模型异常、状态异常分别对应约束
- **Composition**: 三类异常分栏与下方回归记录
- **Title**: 异常要显式，旧结果不能冒充新结果
- **Core message**: 用状态约束与回归证据支撑交付
- **Content**: 解析／OCR异常标记；模型超时／无效输出进入恢复或人工；过期快照409，版本与人工记录可追踪。11月4日已有日志：评测100、后端2316通过1跳过、前端299通过51跳过，类型与构建通过；是历史回归记录，本轮未重跑。PostgreSQL、Celery、真实负载与能耗未由此验收。

#### Slide 19 - 演示切换与备用
- **Audience move**: 担心现场等待 → 掌握演示来源与备用入口
- **Relationships**: 同合同原文、风险、报表为演示顺序；截图为会前结果备用
- **Composition**: 四分钟操作路线与完整结果截图
- **Title**: 演示始终说明：哪一步是现场，哪一步是记录
- **Core message**: 原文、风险、报表使用同一案例
- **Content**: 0:00原文要素；0:45协同；1:45付款冲突；2:50报表整改；3:40收束。现场任务等待时查看同版本会前结果并保留任务状态，不宣称实时生成。C182与R563为真实界面中的合成案例；R561关联RC012，不能混用为同一风险。
- **Images**: audit-results.jpg完整显示

#### Slide 20 - 关键追问与证据索引
- **Audience move**: 口头结论 → 可定位核查材料
- **Relationships**: 评测、批审、导出与回归分别链接证据来源
- **Composition**: 四个短问答与底部文件索引
- **Title**: 把追问落到可核查的证据上
- **Core message**: 已证实的讲清楚，待验证的单列
- **Content**: 91%不是法律审查准确率；52不是52份终审通过；双Agent未证明增益；OpenClaw和GPU无节能实测。证据：elements-summary.json、verification.json、export-verification.json、acceptance-decisions.json；目录outputs/acceptance-three-20261103；回归quality-gate-final2.log。

## X. Speaker Notes Requirements

- **Generation**: enabled
- **Filename**: match each SVG filename under notes/
- **Content**: 每页中文口语讲稿；主讲解释屏幕中的判断和证据，附录提供短答；时间与演示动作单列使用说明。
- **Total duration**: 讲解9分钟，演示4分钟，团队1分钟，机动1分钟；答问5分钟。
- **Notes style**: 专业、简短、自然
- **Presentation purpose**: 展示赛题完成度、两项机制与可核查结果，明确实测边界。
