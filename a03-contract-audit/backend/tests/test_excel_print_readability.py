"""电子台账保持无损，打印正文按可读字号和换行预算独立生成。"""
from io import BytesIO
import re
import pytest
from openpyxl import load_workbook
from openpyxl.worksheet.cell_range import CellRange
from app.services.report.renderers import export_report_xlsx
from tests.test_decision_reports import sample


def test_wide_ledger_keeps_data_and_prints_a_separate_readable_range():
    snapshot = sample()
    wb = load_workbook(BytesIO(export_report_xlsx(snapshot)))
    ws = wb["合同清单"]
    area = CellRange(str(ws.print_area).split("!")[-1])
    assert area.min_col > 17
    assert area.max_col - area.min_col <= 6
    assert area.max_row - area.min_row <= 5
    assert ws["P2"].value == "乙公司"
    assert ws["Q2"].value == "一年"
    assert ws.auto_filter.ref == "A1:Q2"
    assert str(ws.page_setup.paperSize) == ws.PAPERSIZE_A4
    assert all(ws.cell(row, area.min_col + 2).font.sz >= 10
               for row in range(area.min_row + 1, area.max_row + 1))


def test_detail_fragments_fit_conservative_width_budget_and_preserve_original():
    from app.services.report.excel_print import wrapped_lines
    snapshot = sample()
    snapshot["risks"][0]["original_text"] = ("含中文、English以及明确换行\n" * 90) + "末尾不得丢失。"
    ws = load_workbook(BytesIO(export_report_xlsx(snapshot)))["风险详情"]
    fragments = [row[2].value for row in ws.iter_rows(min_row=2)
                 if re.fullmatch(r"原文(?:（续\d+）)?", str(row[1].value))]
    assert "".join(fragments) == snapshot["risks"][0]["original_text"]
    width = ws.column_dimensions["C"].width
    for row in ws.iter_rows(min_row=2):
        assert wrapped_lines(str(row[2].value), width) <= 5
        assert ws.row_dimensions[row[0].row].height >= wrapped_lines(str(row[2].value), width) * 17
    assert sum(ws.column_dimensions[c].width for c in "ABC") <= 100


def test_empty_snapshot_prints_only_the_overview():
    snapshot = sample()
    snapshot.update(contracts=[], risks=[], rectifications=[])
    snapshot["summary"] = {key: 0 for key in snapshot["summary"]}
    snapshot["matrix"] = {"categories": [], "rows": []}
    snapshot.pop("operations", None)
    wb = load_workbook(BytesIO(export_report_xlsx(snapshot)))
    assert [ws.title for ws in wb if ws.sheet_state == "visible"] == ["摘要"]
    assert all(not cell.hyperlink for row in wb["摘要"] for cell in row)


def test_management_analysis_and_original_trace_keep_separate_count_bases():
    snapshot = sample()
    snapshot["risks"][0].update(support_validator_version="support-original-v1")
    snapshot["rectifications"][0]["events"] = [{"action": "submit", "snapshot": {"unknown": "必须保留"}}]
    wb = load_workbook(BytesIO(export_report_xlsx(snapshot)))
    assert "管理分析" in wb.sheetnames
    text = "\n".join(str(c.value) for row in wb["管理分析"] for c in row)
    assert "高风险合同占比" in text and "风险记录" in text and "整改" in text
    trace = "\n".join(str(c.value) for row in wb["追溯原值"] for c in row)
    assert "support-original-v1" in trace
    assert '"unknown": "必须保留"' in trace
    assert wb["追溯原值"].sheet_state == "hidden"


def test_nonempty_contract_overview_never_links_to_hidden_empty_sheets():
    snapshot = sample()
    snapshot.update(risks=[], rectifications=[])
    wb = load_workbook(BytesIO(export_report_xlsx(snapshot)))
    for row in wb["摘要"]:
        for cell in row:
            if cell.hyperlink and cell.hyperlink.target.startswith("#'"):
                target = cell.hyperlink.target.split("'")[1]
                assert wb[target].sheet_state == "visible"


def test_formula_like_fragment_is_literal_without_changing_evidence():
    snapshot = sample()
    snapshot["risks"][0]["original_text"] = "中文" * 52 + "-保留正文"
    wb = load_workbook(BytesIO(export_report_xlsx(snapshot)))
    fragments = [row[2].value for row in wb["风险详情"].iter_rows(min_row=2)
                 if re.fullmatch(r"原文(?:（续\d+）)?", str(row[1].value))]
    assert "".join(fragments) == snapshot["risks"][0]["original_text"]
    assert all(c.data_type != "f" for sheet in wb for row in sheet for c in row)


def test_legacy_analysis_overdue_uses_the_same_beijing_date_as_the_report():
    snapshot = sample()
    snapshot.pop("operations")
    snapshot["generated_at"] = "2026-11-03T18:00:00+00:00"
    snapshot["rectifications"][0].update(status="处理中", due="2026-11-03")
    ws = load_workbook(BytesIO(export_report_xlsx(snapshot)))["管理分析"]
    counts = [row[2].value for row in ws.iter_rows(min_row=2) if row[1].value == "逾期 / 期限未明确"]
    assert counts == ["1 / 0项"]


def test_reading_parts_do_not_leave_punctuation_as_a_separate_row():
    from app.services.report.excel_print import reading_parts
    original = "文" * 104 + "。"
    parts = reading_parts(original)
    assert "".join(parts) == original
    assert not any(part in "。，、；！？" for part in parts)


def test_print_summary_bounds_malformed_long_fields_without_altering_the_ledger():
    snapshot = sample()
    snapshot["contracts"][0]["amount"] = "待核对的超长原始金额说明" * 150
    ws = load_workbook(BytesIO(export_report_xlsx(snapshot)))["合同清单"]
    assert ws["H2"].value == snapshot["contracts"][0]["amount"]
    area = CellRange(str(ws.print_area).split("!")[-1])
    assert all(ws.row_dimensions[row].height <= 160 for row in range(area.min_row, area.max_row + 1))


@pytest.mark.parametrize("category_count", [1, 2, 6])
def test_matrix_print_labels_bound_multiline_category_without_losing_original(category_count):
    snapshot = sample()
    category = "类\n" * 31 + "别"
    snapshot["matrix"]["categories"] = [category] + ["其他"] * (category_count - 1)
    snapshot["matrix"]["rows"] = [{"contract_id": 1, "filename": "合同", "counts": [1] + [0] * (category_count - 1)}]
    ws = load_workbook(BytesIO(export_report_xlsx(snapshot)))["风险矩阵"]
    assert ws["C1"].value == category
    area = CellRange(str(ws.print_area).split("!")[-1])
    assert area.min_col > category_count + 2
    assert all(ws.row_dimensions[row].height <= 100
               for row in range(area.min_row, area.max_row + 1))
