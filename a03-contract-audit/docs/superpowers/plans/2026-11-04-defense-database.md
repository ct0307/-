# 现场答辩数据库改进实施计划

目标：完成用户已确认的现场稳定性、数据隔离与可恢复演示准备。

架构：沿用 SQLite、FastAPI 与受限线程执行器。以解析领取身份和条件回写保障状态；独立离线工具管理演示快照，不改变生产编排。

技术栈：Python、SQLAlchemy、SQLite、pytest、现有前端与Playwright。

## 文件分工与步骤

### 1. 导入任务并发保护
- [x] 在 backend/tests/test_import_task_claims.py 增加重复领取、迟到成功/失败不能覆盖活动审查、删除和新尝试的失败回归。
- [x] 修改 backend/app/tasks/import_tasks.py，原子领取 queued，解析在锁外执行，条件发布，使用现有 attempts 和审查代次识别过期执行；必要辅助模块仅限导入任务。
- [x] 运行解析、缓存、调度、审查任务相关回归。

### 2. 派发失败与确认接口
- [x] 在 backend/tests/test_defense_import_recovery.py 增加派发失败可重试、重试发布失败仍可重试、活动审查拒绝确认回归。
- [x] 修改 backend/app/api/v1/endpoints/imports.py 与错误映射，失败明确落库，保持幂等，不增加生产扫描设施。
- [x] 修改 backend/app/db/session.py 并增连接级外键回归；不对存量业务库执行结构变更。

### 3. 独立演示数据
- [x] 为 backend/scripts/seed_demo.py、seed_demo_elements.py 增加显式演示库准入和真实记录保护，先补对应测试。
- [x] 保持普通启动不自动灌业务演示数据；initialize-only 不生成业务样例，可选合成数据有明确标识。

### 4. 快照恢复工具
- [x] 新增 scripts/demo_snapshot.py 与 backend/tests/test_demo_snapshot.py。
- [x] 支持显式源目录的SQLite一致性备份、引用文件复制、manifest哈希校验，以及只恢复到不存在的新目录。
- [x] 验证正常往返、空库、引用缺失、篡改、路径逃逸、现有目标拒绝、密钥边界；使用 v2 词法映射基准。

### 5. 集成验收与文档
- [x] 更新 docs/engineering-hardening/finals-demo-runbook.md，增加独立库启动、快照回退及数据库追问口径。
- [x] 先作规格核对，再独立代码审查；修复所有与本轮相关的阻塞问题。
- [x] 执行专项测试、隔离API/浏览器彩排、空库及应用合成数据 CLI 恢复，记录实际边界。
- [x] 完成最终完整质量门禁：评测100、后端2316、前端299项通过，类型和构建通过；跳过项单列。
- [x] 生成 Word 版并完成内容、几何及 OOXML 结构检查；本机渲染受阻，未完成逐页视觉检查，已在验收记录说明。

本轮保留当前工作区已有未跟踪资料；在 codex/defense-database 分支实施，验收阶段未提交或推送，不覆盖真实数据库。验收后用户已授权单独提交本轮文件并快进合并到本地 master；保留功能分支，远程推送另行处理。
