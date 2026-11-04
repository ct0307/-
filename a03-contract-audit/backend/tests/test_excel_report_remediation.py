"""Excel整改：原文安全、可分析类型与真正精简的管理摘要。"""
from copy import deepcopy
from datetime import datetime
from io import BytesIO
import re
from zipfile import ZipFile

import pytest
from openpyxl import Workbook, load_workbook
from openpyxl.worksheet.cell_range import CellRange

from app.models.models import Risk
from app.services.audit.protocol import RiskCandidate
from app.services.report.exporter import build_report_snapshot
from app.services.report.renderers import _sheet, export_report_xlsx
from tests.test_decision_reports import sample
from tests.test_evidence_reports import _contract, _database, _job


FORMULA_LIKE = ["=1+1", "+2", "-3", "@来源", " \t=SUM(1,2)", "\n+4", "\r-5", "\t@事项"]


def compact_snapshot():
    snapshot = sample()
    snapshot["risks"][0]["original_text"] = "应于验收后付款。"
    return snapshot


def workbook(snapshot, mode="full"):
    return load_workbook(BytesIO(export_report_xlsx(snapshot, mode=mode)))


@pytest.mark.parametrize("text", FORMULA_LIKE)
def test_all_sheet_headers_and_body_are_literal_without_changing_original(text):
    wb = Workbook()
    ws = _sheet(wb, "安全边界", [text], [[text]])
    data = BytesIO()
    wb.save(data)
    restored = load_workbook(BytesIO(data.getvalue()))[ws.title]
    assert restored["A1"].value == text
    assert restored["A1"].data_type == "s"
    assert restored["A2"].value == text
    assert restored["A2"].data_type == "s"
    assert all(cell.data_type != "f" for row in restored for cell in row)


def test_protocol_database_snapshot_dynamic_matrix_headers_never_create_formulas():
    db, user = _database()
    contract = _contract(db, user, "合成_表头边界.docx")
    job = _job(db, user, contract, "review_required", 1)
    for category in FORMULA_LIKE:
        candidate = RiskCandidate.model_validate({"level": "high", "category": category,
            "quote": "验收后付款", "reason": "付款条件需复核", "suggestion": "明确前置条件"})
        db.add(Risk(contract_id=contract.id, audit_job_id=job.id, level=candidate.level,
            category=candidate.category, original_text=candidate.quote,
            risk_reason=candidate.reason, suggestion=candidate.suggestion, basis="待核验"))
    db.commit()
    snapshot = build_report_snapshot(db)
    data = export_report_xlsx(snapshot)
    wb = load_workbook(BytesIO(data))
    headers = list(wb["风险矩阵"][1])[2:len(FORMULA_LIKE) + 2]
    assert [cell.value for cell in headers] == snapshot["matrix"]["categories"]
    assert all(cell.data_type == "s" for cell in headers)
    assert all(cell.data_type != "f" for ws in wb for row in ws for cell in row)
    with ZipFile(BytesIO(data)) as archive:
        assert all(b"<f>" not in archive.read(name)
                   for name in archive.namelist() if name.startswith("xl/worksheets/") and name.endswith(".xml"))
    db.close()


def test_management_pure_counts_are_numeric_and_combined_ratio_stays_readable():
    ws = workbook(compact_snapshot())["管理分析"]
    counts = {row[1].value: row[2] for row in ws.iter_rows(min_row=2)
              if row[0].value in {"风险等级", "人工复核", "整改状态"}}
    assert counts and counts["高风险记录数"].value == 1
    assert all(isinstance(cell.value, int) and cell.data_type == "n" for cell in counts.values())
    ratios = [row[2].value for row in ws.iter_rows(min_row=2) if row[1].value == "高风险合同占比"]
    assert ratios == ["1/1（100.0%）"]


@pytest.mark.parametrize("due", ["1900-01-01", "2026-10-10", "2024-02-29"])
def test_valid_iso_due_dates_are_excel_dates_and_print_without_midnight(due):
    snapshot = compact_snapshot()
    snapshot["rectifications"][0]["due"] = due
    wb = workbook(snapshot)
    for title, coordinate in [("整改跟踪", "G2"), ("审批重点", "J2")]:
        cell = wb[title][coordinate]
        assert isinstance(cell.value, datetime)
        assert cell.value.date().isoformat() == due
        assert cell.data_type == "d" and cell.number_format == "yyyy-mm-dd"
        ws = wb[title]
        area = CellRange(str(ws.print_area).split("!")[-1])
        text = "\n".join(str(cell.value) for row in ws.iter_rows(
            min_row=area.min_row, max_row=area.max_row, min_col=area.min_col, max_col=area.max_col)
            for cell in row if cell.value is not None)
        assert due in text and "00:00" not in text
    assert wb["整改跟踪"].auto_filter.ref == "A1:I2"
    assert wb["审批重点"].auto_filter.ref == "A1:L2"
    assert snapshot["rectifications"][0]["due"] == due


@pytest.mark.parametrize("due", ["待约定", "2026-02-30", "20261010", "2026-10-10T00:00:00", " 2026-10-10"])
def test_unknown_or_invalid_due_dates_keep_the_original_text(due):
    snapshot = compact_snapshot()
    snapshot["rectifications"][0]["due"] = due
    cell = workbook(snapshot)["整改跟踪"]["G2"]
    assert cell.value == due and cell.data_type == "s"


@pytest.mark.parametrize("due", ["0001-01-01", "1899-12-30", "1899-12-31"])
def test_pre_excel_calendar_dates_keep_original_text_after_save_and_reload(due):
    snapshot = compact_snapshot()
    snapshot["rectifications"][0]["due"] = due
    wb = workbook(snapshot)
    for title, coordinate in [("整改跟踪", "G2"), ("审批重点", "J2")]:
        cell = wb[title][coordinate]
        assert cell.value == due
        assert cell.data_type == "s"


def test_summary_documents_the_excel_calendar_lower_boundary():
    snapshot = compact_snapshot()
    snapshot["rectifications"][0]["due"] = "1899-12-31"
    wb = workbook(snapshot, "summary")
    text = "".join(str(cell.value) for row in wb["口径说明"] for cell in row)
    assert "1900-01-01" in text
    assert wb["审批重点"]["J2"].value == "1899-12-31"


def test_payment_percentage_keeps_zero_to_hundred_scale():
    snapshot = compact_snapshot()
    snapshot["contracts"][0]["payment_analysis"] = {"calculation": "30%预付款", "events": [
        {"quote": "预付款30%", "condition": "签署", "percentage": 30, "base": "合同总价"}]}
    cell = workbook(snapshot)["付款节点"]["D2"]
    assert cell.value == 30 and cell.data_type == "n"
    assert "%" not in cell.number_format


def test_summary_contains_only_management_content_and_valid_navigation():
    snapshot = compact_snapshot()
    risk = snapshot["risks"][0]
    risk["original_text"] = "完整证据原文不应进入摘要" * 200
    risk["rag_sources"] = [{"source": "摘要不得携带来源附件", "content": "完整来源内容"}]
    for offset in range(1, 7):
        additional = deepcopy(risk)
        additional.update(id=risk["id"] + offset, category=f"后续事项{offset}")
        snapshot["risks"].append(additional)
    snapshot["summary"].update(risks=7, high=7)
    original = deepcopy(snapshot)
    wb = workbook(snapshot, "summary")
    assert wb.sheetnames == ["摘要", "管理分析", "审批重点", "口径说明"]
    assert all(ws.sheet_state == "visible" for ws in wb)
    text = "\n".join(str(c.value) for ws in wb for row in ws for c in row if c.value is not None)
    assert "完整证据原文不应进入摘要" not in text
    assert "摘要不得携带来源附件" not in text
    assert "后续事项6" not in text
    assert "共7条风险记录" in text and "列示3条" in text
    assert "完整证据版" in text and "省略" in text
    assert snapshot["report_id"] in text and snapshot == original
    assert wb["审批重点"].auto_filter.ref == "A1:L4"
    for ws in wb:
        for row in ws:
            for cell in row:
                if cell.hyperlink:
                    match = re.fullmatch(r"#'([^']+)'!([A-Z]+\d+)", cell.hyperlink.target)
                    assert match and match[1] in wb.sheetnames
                    assert wb[match[1]].sheet_state == "visible"


def test_empty_summary_has_one_visible_overview_and_no_detail_attachments():
    snapshot = compact_snapshot()
    snapshot.update(contracts=[], risks=[], rectifications=[])
    snapshot["summary"] = {key: 0 for key in snapshot["summary"]}
    snapshot["matrix"] = {"categories": [], "rows": []}
    snapshot.pop("operations", None)
    wb = workbook(snapshot, "summary")
    assert [ws.title for ws in wb if ws.sheet_state == "visible"] == ["摘要"]
    assert set(wb.sheetnames) <= {"摘要", "管理分析", "审批重点", "口径说明"}
    assert wb["摘要"].page_setup.fitToHeight == 1
    assert not any(cell.hyperlink for row in wb["摘要"] for cell in row)


def test_summary_with_only_ignored_risks_never_links_to_hidden_focus():
    snapshot = compact_snapshot()
    snapshot["risks"][0]["review_status"] = "ignored"
    wb = workbook(snapshot, "summary")
    assert wb["摘要"]["A40"].hyperlink is None
    for row in wb["摘要"]:
        for cell in row:
            if cell.hyperlink:
                target = cell.hyperlink.target.split("'")[1]
                assert wb[target].sheet_state == "visible"


def test_default_export_keeps_all_full_evidence_sheets():
    snapshot = compact_snapshot()
    wb = load_workbook(BytesIO(export_report_xlsx(snapshot)))
    assert {"合同清单", "风险台账", "风险详情", "证据索引", "整改验收记录", "追溯原值"} <= set(wb.sheetnames)
    assert workbook(snapshot, "full").sheetnames == wb.sheetnames


def test_unsupported_mode_is_rejected():
    with pytest.raises(ValueError, match="mode"):
        export_report_xlsx(compact_snapshot(), mode="invalid")


def test_word_renderer_wrapper_passes_mode_to_word_renderer(monkeypatch):
    from app.services.report import renderers
    calls = []
    monkeypatch.setattr(renderers, "export_decision_docx", lambda snapshot, *, mode: calls.append((snapshot, mode)) or b"docx")
    snapshot = {"report_id": "same-authorized-snapshot"}
    assert renderers.export_report_docx(snapshot, mode="summary") == b"docx"
    assert calls == [(snapshot, "summary")]
