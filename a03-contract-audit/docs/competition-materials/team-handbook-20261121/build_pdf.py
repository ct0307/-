"""构建组员学习手册：使用现有ReportLab与系统中文字体，不安装依赖。"""
from __future__ import annotations

import io
import json
import re
from pathlib import Path
from xml.sax.saxutils import escape

from PIL import Image as PILImage
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas
from reportlab.platypus import Flowable, Image, Paragraph, Spacer, Table, TableStyle

ROOT = Path(__file__).resolve().parent
PROJECT = ROOT.parents[2]
OUT = ROOT / '契鉴_组员项目理解与答辩学习手册.pdf'
W, H = A4
MARGIN = 43
CONTENT = W - 2 * MARGIN
INK = colors.HexColor('#173238')
TEAL = colors.HexColor('#176C70')
GOLD = colors.HexColor('#A77C35')
GRAY = colors.HexColor('#54666A')
LIGHT = colors.HexColor('#F0F5F4')
LINE = colors.HexColor('#D7E2DF')


def setup_fonts():
    pdfmetrics.registerFont(TTFont('YaHei', 'C:/Windows/Fonts/msyh.ttc'))
    pdfmetrics.registerFont(TTFont('YaHeiBold', 'C:/Windows/Fonts/msyhbd.ttc'))
    pdfmetrics.registerFontFamily('YaHei', normal='YaHei', bold='YaHeiBold')


def style(name='body', size=10.3, leading=17, **kw):
    return ParagraphStyle(name, fontName='YaHei', fontSize=size, leading=leading,
                          textColor=INK, wordWrap='CJK', **kw)


def rich(text):
    text = str(text).replace('—', '-').replace('–', '-').replace('\u2011', '-')
    text = escape(text).replace('\n', '<br/>')
    return re.sub(r'\*\*(.*?)\*\*', r'<b>\1</b>', text)


def p(text, size=10.3, leading=17, color=None, bold=False):
    ps = style(size=size, leading=leading)
    if color is not None:
        ps.textColor = color
    if bold:
        ps.fontName = 'YaHeiBold'
    return Paragraph(rich(text), ps)


class FlowDiagram(Flowable):
    """竖向流程图，强调输入、机制、输出的对应关系。"""
    def __init__(self, nodes):
        super().__init__()
        self.nodes = nodes
        self.width = CONTENT
        self.height = len(nodes) * 51 - 10

    def draw(self):
        c = self.canv
        for idx, node in enumerate(self.nodes):
            y = self.height - 41 - idx * 51
            c.setFillColor(LIGHT if idx % 2 == 0 else colors.HexColor('#FAF8F1'))
            c.setStrokeColor(LINE)
            c.roundRect(0, y, CONTENT, 41, 5, fill=1, stroke=1)
            c.setFillColor(TEAL)
            c.setFont('YaHeiBold', 10)
            c.drawString(12, y + 24, node[0])
            body = p(node[1], 9.2, 13, GRAY)
            _, bh = body.wrap(CONTENT - 24, 20)
            body.drawOn(c, 12, y + 6)
            if idx < len(self.nodes) - 1:
                c.setStrokeColor(TEAL)
                c.line(CONTENT / 2, y - 1, CONTENT / 2, y - 9)
                c.line(CONTENT / 2, y - 9, CONTENT / 2 - 3, y - 6)
                c.line(CONTENT / 2, y - 9, CONTENT / 2 + 3, y - 6)


def make_table(block):
    widths = block.get('widths')
    widths = [CONTENT * w / sum(widths) for w in widths] if widths else None
    rows = [block['headers']] + block['rows']
    size = block.get('size', 9.4)
    data = [[p(cell, size, size * 1.55, colors.white if i == 0 else INK,
               bold=(i == 0)) for cell in row] for i, row in enumerate(rows)]
    table = Table(data, colWidths=widths, hAlign='LEFT')
    table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), TEAL),
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('LEFTPADDING', (0, 0), (-1, -1), 9),
        ('RIGHTPADDING', (0, 0), (-1, -1), 9),
        ('TOPPADDING', (0, 0), (-1, -1), 8),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 8),
        ('ROWBACKGROUNDS', (0, 1), (-1, -1), [LIGHT, colors.white]),
        ('LINEBELOW', (0, 0), (-1, 0), 0.6, TEAL),
        ('LINEBELOW', (0, 1), (-1, -1), 0.35, LINE),
    ]))
    return table


def callout(block):
    tone = block.get('tone', 'normal')
    bg = '#FAF5E8' if tone == 'caution' else '#EAF3F1'
    items = []
    if block.get('title'):
        items += [p(block['title'], 10.2, 16, GOLD if tone == 'caution' else TEAL, True), Spacer(1, 3)]
    items.append(p(block['text'], 10, 16.5))
    table = Table([[items]], colWidths=[CONTENT])
    table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, -1), colors.HexColor(bg)),
        ('LINEBEFORE', (0, 0), (0, 0), 3, GOLD if tone == 'caution' else TEAL),
        ('LEFTPADDING', (0, 0), (-1, -1), 12),
        ('RIGHTPADDING', (0, 0), (-1, -1), 12),
        ('TOPPADDING', (0, 0), (-1, -1), 10),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 10),
    ]))
    return table


def build_blocks(page, page_numbers):
    output = []
    for block in page.get('blocks', []):
        kind = block['type']
        if kind == 'p':
            output.append(p(block['text']))
        elif kind == 'h2':
            output.append(p(block['text'], 12, 19, TEAL, True))
        elif kind == 'callout':
            output.append(callout(block))
        elif kind == 'table':
            output.append(make_table(block))
        elif kind == 'flow':
            output.append(FlowDiagram(block['nodes']))
        elif kind == 'image':
            path = (ROOT / block['path']).resolve()
            with PILImage.open(path) as img:
                iw, ih = img.size
            output.append(Image(str(path), width=CONTENT, height=CONTENT * ih / iw))
            output.append(Spacer(1, 2))
            output.append(p(block['caption'], 8.4, 13, GRAY))
        elif kind == 'qa':
            output.append(p(f"{block['priority']}  {block['question']}", 11, 18, TEAL, True))
            output.append(Spacer(1, 4))
            output.append(p(block['answer'], 10, 16))
            if block.get('followup'):
                output.append(Spacer(1, 3))
                output.append(p('继续追问：' + block['followup'], 9.1, 14.2, GRAY))
        elif kind == 'toc':
            rows = []
            for label, target in block['items']:
                rows.append([
                    Paragraph(f'<link href="#{target}" color="#176C70">{escape(label)}</link>', style(size=10, leading=16)),
                    p(str(page_numbers[target]), 10, 16, TEAL, True),
                ])
            table = Table(rows, colWidths=[CONTENT - 43, 43])
            table.setStyle(TableStyle([
                ('VALIGN', (0, 0), (-1, -1), 'TOP'),
                ('LINEBELOW', (0, 0), (-1, -1), 0.3, LINE),
                ('TOPPADDING', (0, 0), (-1, -1), 6),
                ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
                ('LEFTPADDING', (0, 0), (-1, -1), 0),
                ('ALIGN', (1, 0), (1, -1), 'RIGHT'),
            ]))
            output.append(table)
        else:
            raise ValueError(f'未知内容块：{kind}')
        output.append(Spacer(1, block.get('gap', 9)))
    return output


def cover(c, page, total):
    c.setFillColor(INK)
    c.rect(0, 0, W, H, fill=1, stroke=0)
    c.setFillColor(colors.HexColor('#245056'))
    c.circle(W + 10, H - 150, 210, fill=1, stroke=0)
    c.setFillColor(colors.HexColor('#D8BB7B'))
    c.setFont('YaHeiBold', 12)
    c.drawString(48, H - 68, 'A03  /  豪到你了队  /  杭州师范大学')
    c.setFillColor(colors.white)
    c.setFont('YaHeiBold', 44)
    c.drawString(46, H - 180, '契鉴')
    c.setFont('YaHeiBold', 25)
    c.drawString(48, H - 232, '组员项目理解与答辩学习手册')
    c.setFont('YaHei', 12)
    c.setFillColor(colors.HexColor('#D2E2DE'))
    c.drawString(48, H - 267, '从命题要求到系统演示，从工程创新到现场追问')
    c.setStrokeColor(colors.HexColor('#658585'))
    c.line(48, H - 306, W - 48, H - 306)
    learning = [
        ('读懂项目', '说清用户、问题、完整流程和技术分工'),
        ('讲清重点', '围绕一个付款冲突案例展示三项机制'),
        ('守住证据', '知道91%、52份、双Agent各自证明什么'),
        ('练到能答', '28道追问、角色分工、分阶段自测与排练'),
    ]
    for i, (title, body) in enumerate(learning):
        y = H - 355 - 59 * i
        c.setFillColor(colors.HexColor('#D8BB7B'))
        c.setFont('YaHeiBold', 12)
        c.drawString(48, y, f'0{i+1}  {title}')
        c.setFillColor(colors.white)
        c.setFont('YaHei', 10.5)
        c.drawString(80, y - 22, body)
    c.setFillColor(colors.HexColor('#D8BB7B'))
    c.setFont('YaHeiBold', 15)
    c.drawString(48, 150, '学习目标日期  2026.11.21')
    c.setFillColor(colors.white)
    c.setFont('YaHei', 11)
    c.drawString(48, 120, '展示15分钟  +  提问5分钟  |  本次备赛安排')
    c.setFont('YaHei', 8.5)
    c.setFillColor(colors.HexColor('#C0D4D0'))
    c.drawString(48, 65, '编制：2026.11.04  |  实现与数据口径截至2026.11.04  |  团队内部学习资料')
    c.drawRightString(W - 48, 38, f'01 / {total:02}')


def draw_standard(c, page, page_no, total, page_numbers):
    c.setFillColor(colors.white)
    c.rect(0, 0, W, H, fill=1, stroke=0)
    c.setFillColor(TEAL)
    c.rect(MARGIN, H - 39, 26, 3, fill=1, stroke=0)
    c.setFont('YaHei', 8)
    c.setFillColor(GRAY)
    c.drawString(MARGIN + 35, H - 40, '契鉴  /  组员答辩学习手册')
    c.drawRightString(W - MARGIN, H - 40, page.get('part', '学习手册'))
    c.setStrokeColor(LINE)
    c.line(MARGIN, 43, W - MARGIN, 43)
    c.setFont('YaHei', 7.8)
    c.drawString(MARGIN, 27, '11.21前：理解 → 复述 → 演示 → 应答')
    c.drawRightString(W - MARGIN, 27, f'{page_no:02} / {total:02}')
    sources = '来源：' + '、'.join(page.get('sources', [])) + '  |  编号释义见末页'
    c.setFont('YaHei', 7.2)
    c.drawString(MARGIN, 53, sources)
    c.bookmarkPage(page['id'])
    c.addOutlineEntry(page['title'], page['id'], 0)
    title = p(page['title'], 21, 29, INK, True)
    y = H - 67
    _, th = title.wrap(CONTENT, H)
    y -= th
    title.drawOn(c, MARGIN, y)
    y -= 10
    if page.get('lead'):
        lead = p(page['lead'], 10.3, 17, GRAY)
        _, lh = lead.wrap(CONTENT, H)
        y -= lh
        lead.drawOn(c, MARGIN, y)
        y -= 17
    else:
        y -= 5
    blocks = build_blocks(page, page_numbers)
    measured = []
    for flow in blocks:
        fw, fh = flow.wrapOn(c, CONTENT, H)
        measured.append((flow, fh))
    needed = sum(h for _, h in measured)
    available = y - 70
    if needed > available + 0.1:
        raise ValueError(f"第{page_no}页 {page['id']} 超高 {needed - available:.1f}pt（需要{needed:.1f}，可用{available:.1f}）")
    for flow, fh in measured:
        y -= fh
        flow.drawOn(c, MARGIN, y)
    return round(y, 2)


def markdown(pages):
    out = ['# 契鉴：组员项目理解与答辩学习手册', '',
           '编制日期：2026-11-04；学习目标：2026-11-21；展示15分钟、问答5分钟。',
           '本文件由handbook.json与questions.json生成，与PDF内容对应。', '']
    for num, page in enumerate(pages, 1):
        out += [f"# 第{num}页 {page['title']}", '', page.get('lead', ''), '']
        for b in page.get('blocks', []):
            t = b['type']
            if t in ('p', 'h2'):
                out += [('## ' if t == 'h2' else '') + b['text'], '']
            elif t == 'callout':
                out += ['> **' + b.get('title', '提示') + '**  ' + b['text'], '']
            elif t == 'table':
                out += ['| ' + ' | '.join(b['headers']) + ' |',
                        '| ' + ' | '.join(['---'] * len(b['headers'])) + ' |']
                out += ['| ' + ' | '.join(row).replace('\n', '<br>') + ' |' for row in b['rows']]
                out += ['']
            elif t == 'flow':
                out += [f"{i+1}. **{n[0]}**：{n[1]}" for i, n in enumerate(b['nodes'])]
                out += ['']
            elif t == 'image':
                out += [f"![{b['caption']}]({b['path']})", '']
            elif t == 'qa':
                out += [f"## {b['priority']} {b['question']}", '', b['answer'], '',
                        '继续追问：' + b.get('followup', ''), '']
            elif t == 'toc':
                out += [f'- {label}' for label, _ in b['items']]
                out += ['']
        out += ['来源：' + '、'.join(page.get('sources', [])), '', '---', '']
    (ROOT / 'handbook.md').write_text('\n'.join(out), encoding='utf-8')


def main():
    setup_fonts()
    data = json.loads((ROOT / 'handbook.json').read_text(encoding='utf-8-sig'))
    qa = json.loads((ROOT / 'questions.json').read_text(encoding='utf-8-sig'))
    pages = []
    for page in data['pages']:
        if page.get('type') == 'questions':
            pages.extend(qa)
        else:
            pages.append(page)
    ids = [page['id'] for page in pages]
    if len(ids) != len(set(ids)):
        raise ValueError('页面id重复')
    page_numbers = {page['id']: idx for idx, page in enumerate(pages, 1)}
    buffer = io.BytesIO()
    c = canvas.Canvas(buffer, pagesize=A4, pageCompression=1)
    c.setTitle('契鉴｜组员项目理解与答辩学习手册')
    c.setAuthor('豪到你了队')
    c.setSubject('A03命题要求、系统流程、工程创新、15+5分钟答辩与28道追问')
    positions = []
    for num, page in enumerate(pages, 1):
        if page.get('type') == 'cover':
            cover(c, page, len(pages))
            c.bookmarkPage(page['id'])
            c.addOutlineEntry(page['title'], page['id'], 0)
            y = 65
        else:
            y = draw_standard(c, page, num, len(pages), page_numbers)
        positions.append({'page': num, 'id': page['id'], 'title': page['title'], 'content_bottom': y})
        c.showPage()
    c.save()
    OUT.write_bytes(buffer.getvalue())
    markdown(pages)
    (ROOT / 'layout.json').write_text(json.dumps(positions, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({'pdf': str(OUT), 'pages': len(pages), 'min_content_bottom': min(x['content_bottom'] for x in positions)}, ensure_ascii=False))


if __name__ == '__main__':
    main()
