"""Word 报表整改契约：归属、法源版本和同快照摘要。"""
from copy import deepcopy
from io import BytesIO

import pytest
from docx import Document
from docx.oxml.ns import qn

from app.services.report.word_decision import export_decision_docx
from tests.test_decision_reports import sample


def _document(snapshot, **kwargs):
    return Document(BytesIO(export_decision_docx(snapshot, **kwargs)))


def _text(document):
    return "\n".join(document.element.xpath(".//w:t/text()"))


def _source_anchors(document):
    return [item.get(qn("w:name")) for item in document.element.xpath(".//w:bookmarkStart")
            if item.get(qn("w:name"), "").startswith("source_")]


def _assert_links_resolve(document):
    names = [item.get(qn("w:name")) for item in document.element.xpath(".//w:bookmarkStart")]
    anchors = [item.get(qn("w:anchor")) for item in document.element.xpath(".//w:hyperlink")]
    assert len(names) == len(set(names))
    assert all(anchor in names for anchor in anchors)


def test_historical_rectification_keeps_contract_and_risk_on_every_continuation():
    snapshot = sample()
    another = deepcopy(snapshot["contracts"][0])
    another.update(id=202, filename="历史合同乙.docx")
    snapshot["contracts"].append(another)
    snapshot["summary"]["total"] = 2
    task = deepcopy(snapshot["rectifications"][0])
    task.update(id=901, risk_id=902, contract_id=202, contract=another["filename"],
                risk="独有历史风险：服务验收缺项", source_scope="historical", audit_job_id=903,
                audit_generation=1, note="保留历史整改措施。" * 100, events=[])
    snapshot["rectifications"] = [task]
    doc = _document(snapshot)
    sections = [p.text for p in doc.paragraphs if p.text.startswith("整改 901 · R902 · 整改措施")]
    assert len(sections) >= 3
    for part in sections:
        assert "C202" in part
        assert another["filename"] in part
        assert task["risk"] in part
        assert "历史审查整改" in part
        assert "代次 1" in part
    heading = next(p.text for p in doc.paragraphs if p.style.name == "Heading 2" and "整改 901" in p.text)
    for value in ("R902", "C202", another["filename"], task["risk"], "代次 1"):
        assert value in heading
    overview = next(table for table in doc.tables if table.cell(0, 0).text == "风险 / 任务")
    for value in ("C202", another["filename"], task["risk"]):
        assert value in overview.cell(1, 0).text


def test_same_source_text_with_distinct_version_and_validity_is_not_merged():
    snapshot = sample()
    snapshot["risks"][0]["rag_sources"] = [
        {"source": "同名法规", "content": "同一正文。", "source_id": "old-law-marker", "version": "2020版",
         "article_number": "第一百二十三条", "effective_date": "2020-01-01", "expiry_date": "2023-12-31",
         "applicability_status": "expired", "authority": "旧版发布机关", "url": "https://example.test/old", "reliable": True},
        {"source": "同名法规", "content": "同一正文。", "source_id": "new-law-marker", "version": "2024版",
         "article_number": "第一百二十三条", "effective_date": "2024-01-01", "expiry_date": None,
         "applicability_status": "applicable", "authority": "新版发布机关", "url": "https://example.test/new", "reliable": True},
    ]
    doc = _document(snapshot)
    text = _text(doc)
    assert _source_anchors(doc) == ["source_S001", "source_S002"]
    for value in ("old-law-marker", "new-law-marker", "2020版", "2024版", "第一百二十三条",
                  "2020-01-01", "2023-12-31", "2024-01-01", "旧版发布机关", "新版发布机关",
                  "https://example.test/old", "https://example.test/new", "适用性", "失效"):
        assert value in text
    assert "不代表" in text and "核验" in text
    _assert_links_resolve(doc)


def test_source_without_id_deduplicates_stably_and_preserves_nested_unknown_metadata():
    snapshot = sample()
    source = {"title": "无编号来源", "content": "正文一致。", "version": ["甲", "乙"],
              "future_trace": {"scope": ["甲类", {"future_flag": True}], "revision": 7}}
    reordered = {key: source[key] for key in reversed(source)}
    changed = deepcopy(source)
    changed["future_trace"]["revision"] = 8
    snapshot["risks"][0]["rag_sources"] = [source, reordered, changed]
    doc = _document(snapshot)
    assert _source_anchors(doc) == ["source_S001", "source_S002"]
    text = _text(doc)
    for value in ("future_trace", "future_flag", "甲类", "revision", "7", "8"):
        assert value in text
    _assert_links_resolve(doc)


@pytest.mark.parametrize(("field", "changed_value"), [
    ("source_id", "其他来源编号"), ("article_number", "第二条"), ("version", "修订版"),
    ("effective_date", "2026-01-01"), ("expiry_date", "2027-12-31"),
    ("applicability_status", "expired"),
])
def test_each_source_identity_dimension_is_preserved_independently(field, changed_value):
    snapshot = sample()
    source = {"title": "相同法规", "content": "同一正文", "source_id": "法源甲", "article_number": "第一条",
              "version": "原版", "effective_date": "2020-01-01", "expiry_date": None,
              "applicability_status": "applicable"}
    changed = {**source, field: changed_value}
    snapshot["risks"][0]["rag_sources"] = [source, changed]
    assert _source_anchors(_document(snapshot)) == ["source_S001", "source_S002"]


@pytest.mark.parametrize("mode", ["full", "summary"])
def test_unassigned_risks_are_attributed_and_linked_inside_word(mode):
    snapshot = sample()
    snapshot["rectifications"] = []
    risk = snapshot["risks"][0]
    doc = _document(snapshot, mode=mode)
    text = _text(doc)
    assert "具体风险编号见Excel" not in text
    pending = next(p for p in doc.paragraphs if p.text.startswith("待分派："))
    following = pending._p.getnext()
    assert following is not None
    link = next(item for item in following.xpath(".//w:hyperlink") if item.get(qn("w:anchor")) == f"risk_{risk['id']}")
    label = "".join(link.xpath(".//w:t/text()"))
    for value in (f"R{risk['id']}", f"C{risk['contract_id']}", risk["filename"], risk["category"]):
        assert value in label
    _assert_links_resolve(doc)


def test_summary_keeps_management_scope_and_signoff_without_full_evidence_or_dangling_links():
    snapshot = sample()
    snapshot["risks"][0]["original_text"] = "原文完整证据专用标记" * 100
    snapshot["risks"][0]["rag_sources"] = [{"title": "法源专用标记", "content": "法规完整正文专用标记"}]
    snapshot["rectifications"][0]["note"] = "整改完整材料专用标记"
    snapshot["notes"].append("本次授权范围专用说明")
    before = deepcopy(snapshot)
    full = _document(snapshot)
    summary = _document(snapshot, mode="summary")
    text = _text(summary)
    for value in ("材料状态", "优先关注事项", "部门", "风险", "整改", "授权人员填写", "本次授权范围专用说明", snapshot["report_id"]):
        assert value in text
    assert "省略" in text and "完整" in text and "证据" in text
    for value in ("原文完整证据专用标记", "法规完整正文专用标记", "整改完整材料专用标记", "附录：检索来源索引", "附录：核验追溯原值"):
        assert value not in text
    assert not any("来源全文" in "".join(link.xpath(".//w:t/text()")) for link in summary.element.xpath(".//w:hyperlink"))
    assert len(text) < len(_text(full))
    assert not _source_anchors(summary)
    approval = next(table for table in summary.tables if table.cell(0, 0).text == "角色")
    assert all(row.cells[1].text == "" and row.cells[2].text == "" for row in approval.rows[1:])
    _assert_links_resolve(summary)
    assert snapshot == before


def test_summary_empty_scope_has_explicit_boundary_and_valid_navigation():
    snapshot = sample()
    snapshot.update(contracts=[], risks=[], rectifications=[])
    snapshot["summary"].update(total=0, risks=0, high=0, medium=0, low=0, supported=0)
    snapshot.pop("operations", None)
    doc = _document(snapshot, mode="summary")
    assert "无合同可供评阅" in _text(doc)
    assert "省略" in _text(doc)
    _assert_links_resolve(doc)


def test_full_is_default_and_invalid_word_mode_is_rejected():
    snapshot = sample()
    assert _text(_document(snapshot)) == _text(_document(snapshot, mode="full"))
    with pytest.raises(ValueError, match="mode"):
        export_decision_docx(snapshot, mode="invalid")


@pytest.mark.parametrize("mode", ["full", "summary"])
def test_signoff_is_one_page_block_without_joining_the_next_section(mode):
    """签批说明、表头和四个角色必须连续，不能只把表头留在上一页。"""
    doc = _document(sample(), mode=mode)
    title = next(p for p in doc.paragraphs if p.text == "授权人员填写")
    notice = next(p for p in doc.paragraphs if p.text.startswith("以下为空白签批栏"))
    assert (title.paragraph_format.keep_with_next
            if title.paragraph_format.keep_with_next is not None
            else title.style.paragraph_format.keep_with_next) is True
    assert notice.paragraph_format.keep_with_next is True
    assert notice.paragraph_format.keep_together is True
    approval = next(table for table in doc.tables if table.cell(0, 0).text == "角色")
    assert len(approval.rows) == 5
    for index, row in enumerate(approval.rows):
        assert row._tr.xpath("./w:trPr/w:cantSplit")
        for cell in row.cells:
            for paragraph in cell.paragraphs:
                assert paragraph.paragraph_format.keep_together is True
                assert paragraph.paragraph_format.keep_with_next is (index < 4)
    spacer = approval._tbl.getnext()
    assert spacer.tag == qn("w:p")
    assert not spacer.xpath('./w:pPr/w:keepNext[not(@w:val="0")]')


@pytest.mark.parametrize("mode", ["full", "summary"])
def test_business_tables_remain_free_to_continue_across_pages(mode):
    """只约束短签批块，普通业务表不能全部连锁到同一页。"""
    doc = _document(sample(), mode=mode)
    business_tables = [table for table in doc.tables if table.cell(0, 0).text != "角色"]
    assert business_tables
    for table in business_tables:
        assert not table._tbl.xpath('.//w:pPr/w:keepNext[not(@w:val="0")]')
