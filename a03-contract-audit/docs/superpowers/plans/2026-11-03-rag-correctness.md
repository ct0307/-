# RAG 正确性改进实施计划

目标：落实已确认的七项 RAG 改进，在现有 FastAPI、SQLAlchemy、Vue 架构内保证知识版本一致、召回完整、导入状态真实和失败可恢复。

## 接口与职责

- snapshot.py：快照身份与对象的锁内读取和发布；新增不可变 RetrievalContext(snapshot, legal_as_of)，revision 从 snapshot 取得。
- retriever.py：retrieve 新增可选 snapshot 参数；无参兼容已有调用；增加捕获一致快照的入口 capture_retrieval_snapshot(db=None)，使用调用方数据库绑定，不保留跨模型调用的数据库锁。统一 BM25 正 IDF 与命中判断；每批向量校验配置维度。
- query_planner.py：每个显式法源/条号生成一条查询，复用现有执行器。
- auditor.py、workflow.py、runner.py、finalization.py、revision.py：显式传递固定快照与法规日期；同事务内执行知识修订、合同代次及任务状态校验。过期结果保留但不可终审。所有知识写入口统一修订锁顺序。
- knowledge.py、新增 embedding_repair.py：返回实际导入状态；管理员显式回填缺失/不兼容向量，正文指纹与旧向量状态条件更新；不改变正文、知识 ID 或审批。
- frontend/src/api/knowledge.ts、KnowledgeView.vue：显示降级/重复未更新，提供管理员修复向量入口。
- 测试：每个职责增加正确行为回归；单条/两条资料、多引用、并发身份、回填重试、配置错误、正文变化竞争和旧终审覆盖。

## 任务步骤

1. 为快照线程交错写失败回归，确认请求 revision=2 不允许返回 revision=1；锁内读取、构建和发布后复测。
2. 检索任务先复现小语料真实词项漏召回及多引用遗漏；统一正 IDF，明确排除无命中，拆分精确查询；验证排序与原有检索测试。
3. 导入任务先复现响应与持久化作用域不一致、空向量恢复缺口和配置维度错误；实现真实状态、管理员受控回填及稳定错误码；验证幂等与失败不损坏已有向量。
4. 审查任务先验证固定快照、更新期间过期和终审事务；持久化修订及适用日期，补齐 seed 写入口修订。数据库锁外执行模型和向量生成。
5. 前端补行为回归再修改提示与修复入口；正常、空、错误、窄屏均检查。
6. 分别复核规格与实现；运行定向测试，再运行 scripts/quality_gate.ps1，执行浏览器验证；更新唯一 RAG 台账并保存本次验收报告。

## 验证命令

在 backend 目录使用 .venv/Scripts/python.exe -m pytest 运行各任务的专属测试文件，再运行 RAG、法源、审查工作流及回填专项。

在项目目录运行 powershell -NoProfile -ExecutionPolicy Bypass -File scripts/quality_gate.ps1。

在 frontend 目录运行 npm.cmd run type-check、npm.cmd run build 和相关 Playwright 测试。

## 范围约束

不安装/升级依赖，不改 CI/CD，不提交或部署，不执行真实库回填；真实模型和生产 PostgreSQL 的验证情况如实记录。已有 manual_only 信任门禁保持保守，补向量不提升来源可信状态。
