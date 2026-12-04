# P5 法财协作页结构优化实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 仅优化第 5 页的共享事实与法财双栏对齐，使协作关系更清楚，同时保持现有内容和品牌视觉。

**Architecture:** 以已确认设计规格和现有独立精修版为依据，使用 artifact-tool 导入并编辑第 5 页对象，渲染预览。将通过验证的第 5 页几何与文字变更合并回原生 PPTX 对象，输出新的独立 PPTX/PDF；其余页面、备注、链接、表格与播放状态按原包保留。

**Tech Stack:** `@oai/artifact-tool`（JavaScript ES modules）、PowerPoint COM 原生渲染、Python `zipfile`/`lxml` 做 OOXML 定点合并与包完整性检查。

---

### Task 1: 建立源稿证据与副本

**Files:**
- Read: `a03-contract-audit/outputs/ppt-refinement-20261105/契鉴_答辩PPT_精修版.pptx`
- Read: `a03-contract-audit/docs/superpowers/specs/2026-11-06-p5-collaboration-layout-design.md`
- Create: `a03-contract-audit/outputs/ppt-p5-structure-20261106/契鉴_答辩PPT_P5结构优化版.pptx`

- [ ] 记录源 PPTX 哈希、19 页顺序、隐藏备答页数量、第 5 页对象位置和内部跳转数量。
- [ ] 从源 PPTX 建立工作区副本；不得覆盖源版或其他已交付文件。

### Task 2: 对齐第 5 页结构

**Files:**
- Modify: 工作区中的第 5 页对象；源文件只读。
- Create: 临时 artifact-tool 编辑脚本及第 5 页 PNG 预览。

- [ ] 将共享事实带调整至内容左右边界约 x=74–1528，保持暖白底、深色信息带和原字号体系。
- [ ] 移除红色括号式分叉及两段垂直支线；共享事实到双栏的关联用空间和中线表达。
- [ ] 将法务/财务调整为等宽双栏，两栏标签、标题、正文对齐到相同边距和基线；财务 5% 保持朱红强调。
- [ ] 在两栏之间加低对比细分隔线；底部流程、来源、页眉页脚及事实文本保持原样。
- [ ] artifact-tool 渲染后逐张检查第 5 页；修复任何重叠、裁切或不平衡后再合并。

### Task 3: 原生合并与验收

**Files:**
- Modify: `a03-contract-audit/outputs/ppt-p5-structure-20261106/契鉴_答辩PPT_P5结构优化版.pptx`
- Create: `a03-contract-audit/outputs/ppt-p5-structure-20261106/契鉴_答辩PPT_P5结构优化版.pdf`

- [ ] 仅合并第 5 页目标对象的几何属性；第 1–4、6–19 页 slide XML、所有备注与包关系保持源字节一致。
- [ ] 校验 PPTX ZIP 完整性、所有 XML 可解析、内部链接数量不变，PowerPoint COM 能打开且页数为 19。
- [ ] 导出包含隐藏备答页的完整 19 页 PDF，逐页检查无越界文字；重点检查第 5 页完整尺寸版式。
- [ ] 校验第 5 页事实与来源内容不变、交付目录仅含新的 PPTX/PDF，并输出两个文件的 SHA-256。
