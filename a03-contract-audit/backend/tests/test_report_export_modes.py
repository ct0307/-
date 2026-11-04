"""两种报表阅读范围必须保持同一快照与部门授权。"""
from io import BytesIO
from urllib.parse import unquote

import pytest
from docx import Document
from fastapi import FastAPI
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.api.deps import get_current_user
from app.api.v1.endpoints.reports import router
from app.db.session import Base, get_db
from app.models.models import Contract, Risk, User


@pytest.fixture
def report_api():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        user = User(username="report-mode-owner", password_hash="unused", role="business", department="采购中心")
        db.add(user)
        db.flush()
        own = Contract(filename="摘要授权合同.docx", storage_path="unused-own", department="采购中心", uploaded_by=user.id)
        hidden = Contract(filename="不可见财务合同.docx", storage_path="unused-hidden", department="财务部", uploaded_by=user.id)
        db.add_all([own, hidden])
        db.flush()
        for contract in (own, hidden):
            db.add(Risk(contract_id=contract.id, level="high", category="付款条件", original_text="ONLY_FULL_EVIDENCE_独有原文标记", basis="待人工核对", suggestion="补充验收条件"))
        db.commit()
        app = FastAPI()
        app.include_router(router, prefix="/reports")
        app.dependency_overrides[get_db] = lambda: db
        app.dependency_overrides[get_current_user] = lambda: user
        with TestClient(app) as client:
            yield client, db, own, hidden
    engine.dispose()


def content_text(data, format):
    if format == "xlsx":
        workbook = load_workbook(BytesIO(data))
        return "\n".join(str(cell.value or "") for sheet in workbook for row in sheet for cell in row)
    document = Document(BytesIO(data))
    return "\n".join([p.text for p in document.paragraphs] + [cell.text for table in document.tables for row in table.rows for cell in row.cells])


@pytest.mark.parametrize("format", ["xlsx", "docx"])
def test_summary_mode_has_clear_name_and_no_full_evidence(report_api, format):
    client, _db, own, _hidden = report_api
    preview = client.post("/reports/preview", json={"contract_ids": [own.id]}).json()
    response = client.get("/reports/export", params={"contract_ids": own.id, "format": format, "mode": "summary", "report_id": preview["report_id"]})
    assert response.status_code == 200
    assert "管理摘要" in unquote(response.headers["content-disposition"])
    text = content_text(response.content, format)
    assert "ONLY_FULL_EVIDENCE_独有原文标记" not in text
    assert "不可见财务合同" not in text
    assert "摘要" in text
    assert preview["report_id"] in text
    if format == "xlsx":
        assert "风险台账" not in load_workbook(BytesIO(response.content)).sheetnames


@pytest.mark.parametrize("format", ["xlsx", "docx"])
def test_default_full_mode_preserves_complete_evidence(report_api, format):
    client, _db, own, _hidden = report_api
    response = client.get("/reports/export", params={"contract_ids": own.id, "format": format})
    assert response.status_code == 200
    text = content_text(response.content, format)
    assert "ONLY_FULL_EVIDENCE_独有原文标记" in text
    assert "不可见财务合同" not in text


@pytest.mark.parametrize("format", ["xlsx", "docx"])
def test_summary_explicit_forbidden_scope_still_rejected(report_api, format):
    client, _db, _own, hidden = report_api
    response = client.get("/reports/export", params={"contract_ids": hidden.id, "format": format, "mode": "summary"})
    assert response.status_code == 403


@pytest.mark.parametrize("format", ["xlsx", "docx"])
def test_summary_stale_report_id_still_rejected(report_api, format):
    client, db, own, _hidden = report_api
    preview = client.post("/reports/preview", json={"contract_ids": [own.id]}).json()
    own.filename = "已变更的授权合同.docx"
    db.commit()
    response = client.get("/reports/export", params={"contract_ids": own.id, "format": format, "mode": "summary", "report_id": preview["report_id"]})
    assert response.status_code == 409


def test_invalid_export_mode_is_rejected(report_api):
    client, _db, own, _hidden = report_api
    response = client.get("/reports/export", params={"contract_ids": own.id, "mode": "unknown"})
    assert response.status_code == 422
