"""验证 Word 阅读导航、长文连续性与局部分页约束。"""
from io import BytesIO
import re

from docx import Document
from docx.oxml.ns import qn

from app.services.report.renderers import export_report_docx
from tests.test_decision_reports import sample


def document(snapshot=None):
    return Document(BytesIO(export_report_docx(snapshot or sample())))


def test_only_management_summary_forces_a_new_page():
    doc = document()
    breaks = doc.element.xpath('.//w:br[@w:type="page"]')
    assert len(breaks) == 1
    assert not doc.element.xpath('.//w:pPr/w:pageBreakBefore[@w:val="1"]')


def test_long_risk_segments_keep_identity_and_reconstruct_original_exactly():
    snapshot = sample()
    risk = snapshot["risks"][0]
    risk["original_text"] = "第一段需确认。\n" + "验收后保留全部凭证。" * 100 + "\n最后不得继续使用业务数据。"
    doc = document(snapshot)
    pattern = re.compile(rf"^{re.escape('R' + str(risk['id']))} · C\d+ · 原文(?:（续\d+）)?：")
    segments = [p for p in doc.paragraphs if pattern.match(p.text)]
    assert len(segments) >= 3
    assert "".join(pattern.sub("", p.text) for p in segments) == risk["original_text"]
    assert all(p.paragraph_format.keep_together is True for p in segments)
    assert all(len(pattern.sub("", p.text)) <= 280 for p in segments)


def test_risk_responsibility_and_rectification_tail_have_explicit_owners():
    snapshot = sample()
    doc = document(snapshot)
    risk_id = snapshot["risks"][0]["id"]
    task_id = snapshot["rectifications"][0]["id"]
    risk_index = next(i for i, p in enumerate(doc.paragraphs)
                      if re.match(rf"R{risk_id} · C\d+ · 责任 / 期限 / 整改：", p.text))
    assert doc.paragraphs[risk_index - 1].paragraph_format.keep_with_next is True
    materials = [p for p in doc.paragraphs if p.text.startswith(f"整改 {task_id} · R{risk_id} · 整改材料")]
    assert len(materials) == 1


def test_reading_navigation_and_risk_links_resolve_to_unique_bookmarks():
    doc = document()
    bookmarks = doc.element.xpath(".//w:bookmarkStart")
    names = [item.get(qn("w:name")) for item in bookmarks]
    assert len(names) == len(set(names))
    anchors = [item.get(qn("w:anchor")) for item in doc.element.xpath(".//w:hyperlink")]
    for required in ("report_contents", "report_overview", "report_contracts", "report_risks", "report_actions", "report_trace", "risk_1"):
        assert required in names
        assert required in anchors
    assert all(anchor in names for anchor in anchors)


def test_source_segments_preserve_full_text_and_resolve_risk_links():
    snapshot = sample()
    source = "来源说明。\n" + "验收记录用于核对双方约定。" * 100 + "来源结束。"
    snapshot["risks"][0]["rag_sources"] = [{"title": "样例来源", "content": source}]
    doc = document(snapshot)
    pattern = re.compile(r"^S001 · 来源全文(?:（续\d+）)?：")
    source_text = "".join(pattern.sub("", p.text) for p in doc.paragraphs if pattern.match(p.text))
    assert source_text == "样例来源：" + source
    bookmarks = [b.get(qn("w:name")) for b in doc.element.xpath(".//w:bookmarkStart")]
    anchors = [link.get(qn("w:anchor")) for link in doc.element.xpath(".//w:hyperlink")]
    assert "source_S001" in bookmarks and "source_S001" in anchors


def test_business_coverage_and_management_metrics_are_readable():
    snapshot = sample()
    snapshot["contracts"][0]["coverage"] = {"planned": 4, "completed": 4}
    doc = document(snapshot)
    text = "\n".join(p.text for p in doc.paragraphs)
    business_text = text.split("附录：核验追溯原值")[0]
    table_text = "\n".join(cell.text for table in doc.tables for row in table.rows for cell in row.cells)
    assert '"planned"' not in business_text
    assert '"completed"' not in business_text
    assert "部门" in table_text and "高风险合同占比" in table_text
    assert not re.search(r"(?:同比|环比)\s*[+-]?\d", text)


def test_technical_values_remain_in_identified_trace_appendix():
    snapshot = sample()
    snapshot["contracts"][0]["coverage"] = {"planned": 4, "completed": 3, "extra": "未来新增覆盖信息"}
    snapshot["risks"][0].update(support_validator_version="support-deterministic-v1",
                                 support_validation_reason_code="DETERMINISTIC_RULE_NOT_PROVEN")
    text = "\n".join(p.text for p in document(snapshot).paragraphs)
    business_text, trace_text = text.split("附录：核验追溯原值", 1)
    assert "support-deterministic-v1" not in business_text
    assert "support-deterministic-v1" in trace_text
    assert "DETERMINISTIC_RULE_NOT_PROVEN" in trace_text
    assert "未来新增覆盖信息" in trace_text
