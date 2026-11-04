# 决赛演示操作与现场回退

## 独立演示库与启动

本手册只使用 `outputs/demo/defense/a03_demo.db` 和同目录下的 `storage/`。不使用 `backend/storage/a03_dev.db`，也不读取或改写项目 `.env`。正常应用启动不会自动灌入业务演示数据。

首次初始化必须显式指定演示库，并使用 `--initialize-demo --initialize-only`。脚本只建表、补齐四角色账号和基础字典；不会生成合同、风险、审查工作流或模拟模型调用。未知现有库会被拒绝，已标记的独立演示库可重复执行，已有账号密码不会重置。准入需要数据库旁的 `a03_demo.db.demo.json` 与库内演示身份一致，不能靠手工放一个文件把旧业务库变成演示库。

### 1. 初始化并启动基础彩排

在新的 PowerShell 窗口执行以下命令。示例路径对应本机；换电脑时只修改第一行。所有环境变量只作用于当前终端及其子进程。不要在演示运行目录内创建 `.env`。

```powershell
$projectRoot = 'C:\Users\chentao\Desktop\浙江省外包赛\a03-contract-audit'
$backendRoot = Join-Path $projectRoot 'backend'
$pythonExe = Join-Path $backendRoot '.venv\Scripts\python.exe'
$demoRoot = Join-Path $projectRoot 'outputs\demo\defense'
New-Item -ItemType Directory -Path $demoRoot -Force | Out-Null
if (Test-Path -LiteralPath (Join-Path $demoRoot '.env')) { throw '演示目录含 .env，请改用独立运行目录。' }

$env:PYTHONPATH = $backendRoot
$env:PYTHONUTF8 = '1'
$env:APP_ENV = 'dev'
$env:DEBUG = 'false'
$env:DB_BACKEND = 'sqlite'
$env:SQLITE_PATH = Join-Path $demoRoot 'a03_demo.db'
$env:STORAGE_DIR = Join-Path $demoRoot 'storage'
$env:AUDIT_ASYNC = 'false'
$env:MODEL_PROCESSING_MODE = 'rules_fallback'

# 从没有 .env 的演示目录启动，应用仍通过绝对 PYTHONPATH 找到后端。
Set-Location -LiteralPath $demoRoot
& $pythonExe -X utf8 -m scripts.seed_demo --demo-database $env:SQLITE_PATH --initialize-demo --initialize-only
if ($LASTEXITCODE -ne 0) { throw '演示库初始化失败，停止启动。' }
New-Item -ItemType Directory -Path $env:STORAGE_DIR -Force | Out-Null
& $pythonExe -X utf8 -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

`STORAGE_DIR` 与初始化工具的默认绑定一致，都是数据库父目录下的 `storage/`。`rules_fallback` 用于上传、解析、类型确认、错误提示和失败终审保护的基础彩排；它禁止模型出站，不能完成当前主审查的成功闭环。不要把这一启动方式作为正式审查成功的证据。

另开一个 PowerShell 窗口启动前端；不需要安装新依赖：

```powershell
Set-Location -LiteralPath 'C:\Users\chentao\Desktop\浙江省外包赛\a03-contract-audit\frontend'
npm.cmd run dev -- --host 127.0.0.1 --port 5173
```

浏览器打开前端显示的本地地址，确认初始合同与审查结果为空。后端 `http://127.0.0.1:8000/health/live` 可用于检查进程存活，不能证明模型可用或审查已成功。登录后先验证一次上传、解析和人工类型确认，再核对错误是否明确可见。

### 2. 演示账号与角色

| 账号 | 初始示例密码 | 角色 | 使用安排 |
|---|---|---|---|
| `admin` | `admin123` | 管理员 | 会前检查规则、权限和审计记录 |
| `legal` | `legal123` | 法务主管 | 主讲上传、审查与法务复核 |
| `finance` | `finance123` | 财务主管 | 财务风险与独立专业复核 |
| `business` | `business123` | 业务人员 | 采购中心的业务操作与整改责任人演示 |

这些是公开示例账号，仅供本机独立演示。整改责任人与复核人须为不同用户，并符合页面当前授权；不能仅切换页面就当成另一名复核人。

### 3. 切换到会前真实审查

先停止基础彩排后端，在同一隔离目录和数据库上配置已获授权的真实模型。凭据只从受控终端或既有密钥管理方式传入，不粘贴到本手册、命令截图、录屏或快照。

| 运行方式 | 当前终端须配置的项目 |
|---|---|
| 私有模型 | `MODEL_PROCESSING_MODE=private_model`、`LLM_PROVIDER`、`LLM_BASE_URL`、`LLM_MODEL`，以及服务要求的凭据；地址须符合现有私网/回环 IP 策略 |
| 已授权外部模型 | `MODEL_PROCESSING_MODE=external_model`、`LLM_PROVIDER`、`LLM_BASE_URL`、`LLM_MODEL`、服务要求的 `LLM_API_KEY`；`MODEL_EXTERNAL_ALLOWED_BASE_URLS` 须为 JSON 数组并包含明确获准的完整 HTTPS 基地址 |

配置好后执行以下检查并重新启动。检查只校验配置结构，不代替真实样例审查：

```powershell
if ($env:MODEL_PROCESSING_MODE -notin @('private_model', 'external_model')) { throw '请先在受控终端配置真实模型，不能继续使用 rules_fallback。' }
Set-Location -LiteralPath $demoRoot
& $pythonExe -X utf8 -c "from app.core.config import settings, validate_llm_configuration; validate_llm_configuration(settings); print('模型配置结构检查通过')"
if ($LASTEXITCODE -ne 0) { throw '模型配置检查失败，停止启动。' }
& $pythonExe -X utf8 -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

会前必须再跑一份真实模型样例，保存完成结果和标明时间的录屏。空库初始化不带业务知识样例；如需知识资料，按页面导入经过核对的资料并由专业人员复核，不用预置合成风险替代模型结果。可选的 `seed_demo` 合成页面数据和 `seed_demo_elements` 预设要素不属于本手册主流程，也不计入机器审查、准确率或性能验收。

## 会前准备

1. 使用比赛正式电脑与浏览器，检查前后端、模型连通、字体和投屏比例。预留至少一次真实审查的时间，提前完成演练。
2. 使用可公开的合成合同。上传后核对合同类型、部门与签订日期，明确点击日期确认；不把自动抽取值当作人工核验。
3. 提前启动一份真实审查，保留审查完成的样例和备用录屏。样例与录屏标注为“会前已完成”，不冒充现场生成。
4. 预备两名独立用户：责任人处理整改，另一专业账号复核。材料上传后确认正文可读，填写验收意见再闭环。
5. 打开协作页检查缺项清单：先逐项人工复核，再为需修改的风险补齐整改计划，最后填写终审意见、质量核验说明和冲突裁决。

## 六分钟演示顺序（按比赛实际限时裁剪）

| 用时 | 操作与说明 |
|---|---|
| 0:00—0:45 | 展示合成合同上传、类型与日期人工确认，并启动真实任务 |
| 0:45—1:30 | 说明待确认/空文件失败隔离；展示任务进度与刷新恢复 |
| 1:30—3:15 | 打开明确标记的会前已完成样例，查看风险原文定位、候选依据与待核验说明 |
| 3:15—4:45 | 人工确认一条风险，明确责任人、期限、措施与验收条件；查看已准备的整改材料和独立复核记录 |
| 4:45—5:30 | 展示终审前置条件与组件表单、报表及下载结果 |
| 5:30—6:00 | 若现场任务已结束，返回显示真实结果；否则如实显示仍在处理，并用备用样例完成讲解 |

两次626字合成样本的真实审查分别约285秒和317秒，只作为现场安排依据。第二次确认签订日期后，15条候选风险已读取法规适用时点，但整体仍需人工复核。不要承诺每份合同均在固定时间内完成，也不要为追求速度关闭事实、日期或法规核验。

## 停写快照、校验与恢复

会前真实样例、整改材料和录屏准备好后，再制作基线快照。先等解析和审查任务结束，停止同一库上的后端及其他写入进程，并确认进程已退出；只关浏览器不算停写。本机命令使用 `AUDIT_ASYNC=false`，不要另开指向同一库的 Celery worker。SQLite 备份 API 可保持数据库副本一致，但数据库与附件目录的整体一致仍依赖复制期间停写。

下列命令在前面的后端 PowerShell 窗口执行，沿用 `$projectRoot`、`$pythonExe` 及当前实际使用的环境变量。源库和存储目录必须是一对：初始值分别是 `outputs/demo/defense/a03_demo.db` 与 `outputs/demo/defense/storage`；恢复后则同时改为恢复目录内的对应路径。不要把业务库与演示附件目录混配。

### 1. 制作并校验快照

```powershell
$sourceDatabase = $env:SQLITE_PATH
$sourceStorage = $env:STORAGE_DIR
if (-not (Test-Path -LiteralPath $sourceDatabase -PathType Leaf)) { throw '源数据库不存在。' }
if (-not (Test-Path -LiteralPath $sourceStorage -PathType Container)) { throw '源存储目录不存在。' }
$snapshotTool = Join-Path $projectRoot 'scripts\demo_snapshot.py'
$snapshotParent = Join-Path $projectRoot 'outputs\demo\snapshots'
New-Item -ItemType Directory -Path $snapshotParent -Force | Out-Null
$snapshotPath = Join-Path $snapshotParent ('defense-' + (Get-Date -Format 'yyyyMMdd-HHmmss-fff'))

& $pythonExe -X utf8 $snapshotTool snapshot --database $sourceDatabase --storage $sourceStorage --target $snapshotPath
if ($LASTEXITCODE -ne 0) { throw '快照未通过，保留源数据并停止后续步骤。' }
& $pythonExe -X utf8 $snapshotTool verify --snapshot $snapshotPath
if ($LASTEXITCODE -ne 0) { throw '快照校验失败，不能用作回退基线。' }
```

成功快照包含 `database.sqlite3`、`storage/` 和 `manifest.json`。校验检查完整清单、SHA256、SQLite 完整性、外键及数据库引用与清单是否一致；发现缺失引用、路径逃逸或损坏会失败。它不能证明模型结论正确，也不证明文件内容有权威来源。输出目录必须原本不存在，源目录与目标不得嵌套。

当前快照格式为 v2，记录原存储目录以核对恢复映射；缺少这一基准的 v1 快照会被拒绝，需要用当前工具重新制作。

另行记录 `$snapshotPath` 的绝对路径。若重开终端，先重新定义前面的项目路径、Python 路径和环境变量，再把 `$snapshotPath` 设置为已有快照目录；不要把重新初始化当作恢复。

快照排除 `.env` 等已识别配置/密钥文件，加密附件保持原始字节。若原文件已加密，恢复后仍需由受控渠道提供原 `FILE_ENCRYPT_KEY`；缺少密钥时，完整性校验通过也不能保证附件可解析。不要把密钥放进存储目录或快照中。

### 2. 恢复到新目录并切换启动

现场需要回退时先停写，保留当前演示目录。不要删除旧库或覆盖恢复。以下示例恢复到新的时间戳目录，原快照也保持不变：

```powershell
& $pythonExe -X utf8 $snapshotTool verify --snapshot $snapshotPath
if ($LASTEXITCODE -ne 0) { throw '快照校验失败，停止恢复。' }
$restoreParent = Join-Path $projectRoot 'outputs\demo\restores'
New-Item -ItemType Directory -Path $restoreParent -Force | Out-Null
$restoredRoot = Join-Path $restoreParent ('defense-restored-' + (Get-Date -Format 'yyyyMMdd-HHmmss-fff'))
& $pythonExe -X utf8 $snapshotTool restore --snapshot $snapshotPath --target $restoredRoot
if ($LASTEXITCODE -ne 0) { throw '恢复未通过，不启动目标目录。' }

$env:SQLITE_PATH = Join-Path $restoredRoot 'database.sqlite3'
$env:STORAGE_DIR = Join-Path $restoredRoot 'storage'
$demoRoot = $restoredRoot
Set-Location -LiteralPath $demoRoot
& $pythonExe -X utf8 -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

恢复工具会把合同和整改材料的直接文件引用改到新 `storage/`，并检查恢复后的结构与行数。源库带合法演示双标记时，恢复会保留库内身份并生成匹配新库名的旁路标记。`verify` 针对原快照目录执行，不把恢复运行目录当作快照校验。启动后重新登录，检查合同清单、样例风险和一份附件可读，再继续讲解。模型配置与加密密钥沿用当前受控终端，不从快照取回。

## 现场异常处理

| 现象 | 操作 |
|---|---|
| 模型仍在处理 | 保留任务，不反复点击启动；展示进度后切换已标记的会前样例 |
| 模型接口异常 | 显示真实错误，使用备用录屏；不切换伪结果冒充真实结果 |
| 解析派发失败 | 查看明确的失败提示，点击重试；若再次失败，保留错误并切会前样例，不反复刷新冒充任务已经启动 |
| 演示状态或附件损坏 | 停写，校验已准备的快照，恢复到新目录后同时切换数据库与存储路径；恢复失败时使用录屏 |
| 整改材料无正文 | 在材料原文窗口点击“解析材料正文”；解析失败可重试，无需重新上传 |
| 终审缺整改任务 | 按清单进入合同审查，打开对应风险补齐整改计划，再刷新工作流 |
| 终审提示意见已变化 | 保留填写意见，刷新终审状态后重新核对；不要沿用未经确认的新快照发布 |
| 日期被校正 | 已有审查失效，按页面提示重新审查；当前报告排除旧风险与旧付款分析，历史整改留痕仍保留 |

## 法律结论与展示边界

候选风险、原文定位通过、依据核验通过和人工终审是不同状态。确认日期只补齐适用时点，不代表法律语义正确。待核验依据不能在讲解中写成权威结论；风险接受也不表示风险消除。

## 数据库答辩口径

| 评委追问 | 可准确回答的内容 | 不应扩大的结论 |
|---|---|---|
| 为什么现场用 SQLite？ | 当前是单机答辩，使用本地 SQLite 和受限线程池，减少现场服务依赖；PostgreSQL 是后续生产目标 | 不代表已做生产高并发或 PostgreSQL 实测 |
| 重复任务会重复解析吗？ | 导入项只有 `queued` 可原子领取，同时比较 `attempts`；文件解析在短写事务外执行 | 不承诺所有分布式故障下“严格执行一次” |
| 迟到结果怎样保护？ | 领取和成功/失败发布都检查任务身份、合同审查代次、删除状态与活动审查；导入解析仅处理尚未进入审查的零代次草稿 | 不依赖 SQLite 不支持的行级 `FOR UPDATE` 锁 |
| 失败会留下半份结果吗？ | 解析结果与缓存在同一发布事务内写入；失败后回滚，再验证领取身份后登记明确失败 | 不能据此断言磁盘损坏或突然断电已有完整灾备保证 |
| 如何保证关系和演示隔离？ | SQLite 每条应用连接启用外键；演示库和附件有独立目录，种子入口要求双标记，正常启动不灌业务样例 | 旧业务库没有被本轮自动重建、清理或修复 |
| 出错后怎样恢复？ | 停写后制作数据库与附件快照，校验清单和哈希，只恢复到新目录，再切换两条路径 | 哈希发现损坏，不认证来源；加密文件仍需原受控密钥 |

本手册没有把当前完整质量门禁、真实 52 文件、PostgreSQL、OCR 准确率、OpenClaw/GPU 或能耗测试写成达标。现场完整审查以会前真实模型样例和实际运行记录为准；基础彩排、合成数据和录屏分别标明用途。

## 维护已知知识错误

当前两条旧错误的精确修订记录保存在 `backend/resources/known-rule-corrections.json`，含修改前后内容与法源。没有找到原先上传的TXT源文件，资源文件作为本次修订的受控来源；重新导入资料时应使用修订内容。

在上述隔离运行终端中执行，先预览再应用；数据库沿用当前显式设置，不默认指向旧开发库：

```powershell
& $pythonExe -X utf8 -m scripts.correct_known_knowledge --database $env:SQLITE_PATH
& $pythonExe -X utf8 -m scripts.correct_known_knowledge --database $env:SQLITE_PATH --apply
```

只修改来源、类别、原文完全匹配的两条旧错误；人工改过的内容不会被覆盖。修订保留审计，撤销旧审批并清除旧向量，由知识修订号刷新检索；专业人员仍需复核，重复执行不会重复修改。
