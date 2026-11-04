"""合成回归：统计日固定为北京时间，导出复用同一快照口径。"""
from datetime import date, datetime, timezone
from io import BytesIO

import pytest
from docx import Document
from openpyxl import load_workbook

from app.services.report.operations import operational_summary
from app.services.report.renderers import export_report_docx, export_report_xlsx
from tests.test_decision_reports import sample


@pytest.mark.parametrize("hour, expected_day, overdue", [
    (15, "2026-11-03", 0), (16, "2026-11-04", 1), (18, "2026-11-04", 1),
])
def test_snapshot_business_date_is_independent_of_host_timezone(monkeypatch, hour, expected_day, overdue):
    from app.services.report import exporter, operations

    instant = datetime(2026, 11, 3, hour, tzinfo=timezone.utc)

    class FrozenDate(date):
        @classmethod
        def today(cls):
            return cls(2026, 11, 3)

    class FrozenDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return instant.astimezone(tz) if tz is not None else instant.replace(tzinfo=None)

    monkeypatch.setattr(operations, "date", FrozenDate)
    monkeypatch.setattr(exporter, "datetime", FrozenDatetime)
    snapshot = sample(due="2026-11-03")
    assert snapshot["generated_at"] == instant.isoformat()
    assert snapshot["operations"]["as_of_date"] == expected_day
    assert snapshot["operations"]["overdue_count"] == overdue


@pytest.mark.parametrize("mode", ["full", "summary"])
def test_exports_keep_the_frozen_preview_statistics_across_midnight(mode):
    snapshot = sample()
    snapshot["risks"][0]["original_text"] = "合成条款：验收后付款。"
    snapshot["generated_at"] = "2026-11-03T18:00:00+00:00"
    snapshot["rectifications"][0].update(status="处理中", due="2026-11-03")
    snapshot["operations"] = operational_summary(snapshot, today=date(2026, 11, 3))
    workbook = load_workbook(BytesIO(export_report_xlsx(snapshot, mode=mode)))
    counts = [row[2].value for row in workbook["管理分析"].iter_rows(min_row=2)
              if row[1].value == "逾期 / 期限未明确"]
    assert counts == ["0 / 0项"]
    document = Document(BytesIO(export_report_docx(snapshot, mode="summary")))
    text = "\n".join(paragraph.text for paragraph in document.paragraphs)
    assert "逾期未结0项" in text
    assert snapshot["operations"]["as_of_date"] == "2026-11-03"
