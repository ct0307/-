"""报表业务文字可读且完整保留逐字段历史事实。"""
from copy import deepcopy

from app.services.report import decision_brief as presentation
from app.services.report.rectification_details import rectification_details


def test_coverage_is_readable_instead_of_json():
    formatter = getattr(presentation, "coverage_text", None)
    assert callable(formatter), "报表缺少覆盖范围中文展示函数"
    assert formatter({"planned": 4, "completed": 3}) == "计划4项，完成3项"
    assert formatter('{"planned": 4, "completed": 4}') == "计划4项，完成4项"
    assert "待确认" in formatter(None)


def test_validation_summary_uses_business_status_and_keeps_version_out_of_body():
    risk = {"support_validation_mode": "manual_only", "support_validator_version": "support-v4",
            "support_validation_failed_stage": "applicability", "support_validation_reason_code": "SOURCE_NOT_APPLICABLE"}
    result = presentation.validation_text(risk)
    assert "人工核验" in result
    assert "来源适用性" in result
    assert "未确认或已失效" in result
    assert not any(value in result for value in ("support-v4", "applicability", "SOURCE_NOT_APPLICABLE"))


def test_unvalidated_and_unknown_validation_are_not_presented_as_success():
    result = presentation.validation_text({"support_validation_mode": "manual_only", "support_validator_version": "unvalidated", "support_validation_failed_stage": "none"})
    assert "尚未" in result or "未记录" in result
    assert "none" not in result and "unvalidated" not in result
    assert "未记录" in presentation.validation_text({"support_validation_failed_stage": "new-stage"})


def test_human_review_uses_report_timezone_and_minute_precision():
    risk = {"decision_trace": {"human_review": {"operator_id": 2, "reviewed_at": "2026-11-03T01:57:11.923850+00:00", "status": "confirmed", "reason": "已核对"}}}
    result = presentation.human_review_text(risk)
    assert "2026-11-03 09:57（北京时间）" in result
    assert "+00:00" not in result and "923850" not in result


def test_rectification_history_is_readable_and_keeps_every_snapshot_leaf():
    snapshot = {"resolution": "第一次提交已退回", "after_text": "修改后完整条款", "review_comment": "前轮缺签章",
                "evidence": [{"filename": "补充协议.docx", "content_sha256": "a" * 64}],
                "unknown_extension": {"reviewer_note": "扩展审计事实", "flag": False, "count": 0, "empty": None},
                "unknown_list": ["保留原值", 7]}
    task = {"submitted_at": "2026-11-03T02:00:21.123456+00:00", "reviewed_at": None,
            "events": [{"occurred_at": "2026-11-03T02:02:57.654834+00:00", "actor": "复核员", "action": "submit", "from_status": "处理中", "to_status": "待复核", "snapshot": snapshot}]}
    original = deepcopy(task)
    rows = rectification_details(task)
    text = "\n".join(f"{label}：{content}" for label, content in rows)
    assert "2026-11-03 10:02（北京时间）" in text
    assert "提交复核" in text
    for phrase in ("第一次提交已退回", "修改后完整条款", "前轮缺签章", "补充协议.docx", "a" * 64, "扩展审计事实", "保留原值", "unknown_extension", "reviewer_note", "0", "7", "否", "未记录"):
        assert phrase in text
    assert '{"resolution"' not in text
    assert task == original
    assert len([label for label, _ in rows if label.startswith("历史快照")]) >= 10


def test_rectification_primary_times_are_local_and_actions_do_not_leak_english():
    rows = rectification_details({"submitted_at": "2026-11-03T02:00:21.123456+00:00", "reviewed_at": "2026-11-03T03:00:00Z"})
    times = dict(rows)["提交 / 复核时间"]
    assert "2026-11-03 10:00（北京时间）" in times
    assert "2026-11-03 11:00（北京时间）" in times
    assert "+00:00" not in times


def test_history_encoded_records_are_unfolded_and_time_values_are_readable():
    task = {"events": [{"action": "approve", "snapshot": {
        "evidence_json": '[{"filename":"历史原件.docx","content_sha256":"hash-123"}]',
        "submitted_at": "2026-11-03T02:00:21.123456+00:00", "contract_stage": "signed",
    }}]}
    text = "\n".join(f"{label}：{value}" for label, value in rectification_details(task))
    assert "历史原件.docx" in text and "hash-123" in text
    assert '[{"filename"' not in text
    assert "2026-11-03 10:00（北京时间）" in text
    assert "已签署" in text


def test_history_keeps_real_workflow_actions_and_unknown_action_identity():
    task = {"events": [
        {"action": "start", "actor": "经办"},
        {"action": "update_plan", "actor": "经办"},
        {"action": "custom_future_action", "actor": "经办"},
    ]}
    history = [content for label, content in rectification_details(task) if label.startswith("处理历史")]
    assert "开始整改" in history[0]
    assert "更新整改计划" in history[1]
    assert "custom_future_action" in history[2]
