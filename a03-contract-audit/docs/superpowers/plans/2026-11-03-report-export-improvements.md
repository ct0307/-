# 多维报表导出改进实施计划

**目标：** 修复已复现的打印截断、极小字号、付款分类、Word分页和技术原值展示问题，补充部门与风险/整改管理分析。

**架构：** 同一授权快照继续提供Word/Excel。业务阅读层负责中文与时区，原值单独追溯；Excel完整电子台账保持字段位置，另设同表打印区，长文按显示宽度分段；Word使用编号段落和内部书签。

**技术栈：** Python、python-docx、openpyxl、pytest；验收使用现有Office后台接口、pdfplumber与Poppler，不安装依赖。

1. 领域展示：先补付款非节点/签约条件、中文状态/时区、未知快照字段无损回归，再修改payment_insights.py、decision_brief.py、rectification_details.py。
2. Word：先补仅首页分页、长文重组、归属编号及书签测试，再修改word_decision.py并新增word_layout.py；保留签批栏与原始追溯。
3. Excel：新增test_excel_print_readability.py，先复现打印字号/行预算/空表/原值/管理分析缺失，再新增excel_print.py并修改renderers.py、excel_decision.py。保持原有数据列位置及全文分段，打印区独立配置、禁公式注入。
4. 运行报表相关测试；对受新增打印区影响的旧测试，改为限定电子台账auto_filter区域重组，仍精确核对全文。
5. 用前轮相同snapshot重新渲染新文件，后台Office转PDF；按原文片段/整改历史逐段核对，测量实际字体，审查Word分页与空态。
6. 完整quality_gate.ps1，记录实际通过/失败与限制；不自动提交、部署或修改CI。

## 最终执行结果

- 本轮报表代码与回归已实施；最终统一入口scripts/quality_gate.py五步通过：评测100、后端2136、前端291通过/47跳过、类型检查和构建退出0。
- 最终Excel r4五样本66页实际PDF验收：长文、历史、摘要网格与多行宽矩阵通过；打印正文约10.68～11.04pt；源哈希5/5一致，空报表11页降至1页。
- Word目录、续文归属、全文保留及XML结构验证通过；后台转换超时，实际分页与留白未验收，保留该限制。
- 验收证据入口：outputs/report-export-improvements-20261103/acceptance.md。未提交、部署、安装依赖或操作用户Office窗口。
