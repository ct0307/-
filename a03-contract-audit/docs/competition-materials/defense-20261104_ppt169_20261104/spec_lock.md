<!-- ppt-master-schema: spec-lock/v1 -->
# Execution Lock

## canvas
- viewBox: 0 0 1280 720
- format: PPT 16:9

## communication
- primary_language: zh-CN
- audience: 浙江省大学生服务外包创新应用大赛业务、技术与企业评委
- objective: 用真实系统与验收证据解释赛题完成度、两项机制价值和验证边界。
- core_message: 每个判断都有来路，把合同风险转化为可定位、可核对、可处理的记录。
- consumption_mode: presentation

## mode
- mode: custom
- mode_behavior: 具体合同矛盾切入，现场演示，解释机制和验收证据，交代边界与应用。

## visual_style
- visual_style: custom
- visual_style_behavior: 墨绿与米白交替的合同卷宗语言，以证据编号、原文摘录和真实截图建立可信感，构图随页面任务变化。

## colors
- background: #F4F2EB
- secondary_background: #FFFFFF
- primary: #0B332E
- accent: #C39B55
- secondary_accent: #B65C47
- body_text: #183D36
- secondary_text: #5F706A
- divider: #D9E1DA
- primary_light: #DDE8DF

## typography
- font_family: Microsoft YaHei
- title_family: SimSun
- body_family: Microsoft YaHei
- data_family: Consolas
- body: 28
- title: 46
- subtitle: 32
- annotation: 20
- footnote: 16
- data: 64
- display: 100
- label: 24

## icons
- library: none
- inventory: none

## images
- audit: images/audit-results.jpg | source=user | crop=no-crop
- collaboration: images/agent-collaboration.jpg | source=user | crop=no-crop
- evidence: images/risk-evidence.jpg | source=user | crop=no-crop
- reports: images/reports.jpg | source=user | crop=no-crop

## page_rhythm
- P01: anchor
- P02: dense
- P03: dense
- P04: breathing
- P05: dense
- P06: dense
- P07: dense
- P08: dense
- P09: anchor
- P10: dense
- P11: breathing
- P12: dense
- P13: breathing
- P14: anchor
- P15: dense
- P16: dense
- P17: dense
- P18: dense
- P19: dense
- P20: dense

## pptx_structure
- mode: flat

## forbidden
- `mask`, `<style>`, `class`, external CSS, `<foreignObject>`, `textPath`, `@font-face`, `<animate*>`, `<set>`, `<script>` / event attributes, `<iframe>`
- HTML named entities in text; write typography as raw Unicode and escape XML reserved characters
