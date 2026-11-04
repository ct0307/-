# UI评审整改实施计划

用户已要求按2026-11-04评审发现执行整改、提交与合并。沿用现有契鉴配色与组件系统，围绕法务任务优先级、可信证据、可恢复交互整改，不增加审批产品或依赖。

## 文件与执行单元

1. `backend/app/api/v1/endpoints/contracts.py`、`services/audit/finalization.py`、`frontend/src/views/CollaborationView.vue`：会审仅登记协作需求，不改变审查有效性；兼容历史three_review并保留知识/代次校验；工作流前置，失效显示原因与恢复入口；移除重复技术诊断。先扩展`test_workflow_finalization.py`和协同页面回归，再实现并验证。
2. `frontend/src/stores/import-inbox.ts`、`stores/batch.ts`、`views/AuditView.vue`、`components/audit/HandoffQueue.vue`、`ContractInbox.vue`、`RiskReviewDrawer.vue`：同步中断常显并能重连，最后成功时间可见，交接空态及进入时刷新，草稿与审前核对入口、输入法保护。扩展store和审查页回归。
3. `views/KnowledgeView.vue`、`RulesView.vue`、`AdminView.vue`、`LoginView.vue`及必要工具：完整正文加载状态独立于摘要；错误重试与复制门禁；条次标题/日期/键盘入口；规则表单窄屏和提交锁；日志本地日期边界；登录持久标签与准确错误。关键逻辑先失败回归，再修复。
4. `components/rectify/RectificationPlanDialog.vue`、`views/ReportsView.vue`、`HistoryView.vue`：关闭计划保护草稿；全部范围显式选择，选中模式零份禁导出；证据到风险直达；历史原因/原文定位状态一致。更新报表选择与整改流程回归。

## 验收与集成

- 各单元运行现有相关Playwright/pytest测试；必要行为新增实际交互回归，纯文案和样式不写镜像测试。
- `npm.cmd run type-check`、`npm.cmd run build`，执行`powershell -NoProfile -ExecutionPolicy Bypass -File scripts/quality_gate.ps1`。
- 使用隔离数据/接口替身覆盖正常、空、错误和390/1024窄屏状态；另在本地实际页面只读复核。不得将未实际执行的真实合同全链路、外部模型或生产数据库宣称通过。
- 独立审查差异；只按本轮文件提交，合并本地master，检查合并提交与工作区状态。保留原有其他改动及本轮工作树，不执行删除或强推。
