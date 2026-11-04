"""Word 报告的内部导航与可辨识连续阅读段。"""
from docx.oxml import OxmlElement
from docx.oxml.ns import qn


def bookmark(paragraph, name):
    """给现有标题加书签，供目录和风险索引直接跳转。"""
    identifier = str(len(paragraph.part.element.xpath(".//w:bookmarkStart")) + 1)
    start = OxmlElement("w:bookmarkStart")
    start.set(qn("w:id"), identifier)
    start.set(qn("w:name"), name)
    end = OxmlElement("w:bookmarkEnd")
    end.set(qn("w:id"), identifier)
    paragraph._p.insert(1 if paragraph._p.pPr is not None else 0, start)
    paragraph._p.append(end)


def internal_link(paragraph, label, anchor):
    """生成无需更新域即可使用的文内链接。"""
    link = OxmlElement("w:hyperlink")
    link.set(qn("w:anchor"), anchor)
    link.set(qn("w:history"), "1")
    run = OxmlElement("w:r")
    props = OxmlElement("w:rPr")
    color = OxmlElement("w:color")
    color.set(qn("w:val"), "AD321B")
    props.append(color)
    underline = OxmlElement("w:u")
    underline.set(qn("w:val"), "single")
    props.append(underline)
    run.append(props)
    text = OxmlElement("w:t")
    text.text = label
    run.append(text)
    link.append(run)
    paragraph._p.append(link)


def continuous_parts(text, max_chars=280):
    """按可控段长拆分，保留全部字符、空白与原有顺序。"""
    remaining = text
    while remaining:
        end = min(max_chars, len(remaining))
        line_breaks = [index for index, char in enumerate(remaining[:end]) if char == "\n"]
        if len(line_breaks) >= 8:
            end = line_breaks[7] + 1
        yield remaining[:end]
        remaining = remaining[end:]


def reading_item(document, identity, label, text):
    """每段携带归属，允许整项跨页，避免段内失去阅读身份。"""
    paragraphs = []
    for index, part in enumerate(continuous_parts(text), 1):
        paragraph = document.add_paragraph()
        suffix = f"（续{index}）" if index > 1 else ""
        paragraph.add_run(f"{identity} · {label}{suffix}：").bold = True
        paragraph.add_run(part)
        paragraph.paragraph_format.keep_together = True
        paragraph.paragraph_format.widow_control = True
        paragraphs.append(paragraph)
    return paragraphs
