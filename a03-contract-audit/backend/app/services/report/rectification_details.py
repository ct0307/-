"""整改验收报告阅读项；只展示已留存事实，不生成验收决定。"""
import json

from .decision_brief import value_text, report_time


_FIELDS = {
    "acceptance_criteria": "验收条件", "acceptance_reason": "风险接受理由", "accepted_at": "风险接受时间",
    "after_text": "修改后条款", "before_text": "修改前条款", "closed_at": "闭环时间", "collaborators": "协作人员",
    "collaborators_json": "协作人员原记录", "contract": "合同", "contract_id": "合同编号", "contract_stage": "合同阶段",
    "created": "建立日期", "created_at": "建立时间", "department": "部门", "due": "截止日", "escalated_at": "升级时间",
    "escalated_by": "升级操作人编号", "escalation_reason": "升级原因", "evidence": "整改材料", "evidence_json": "整改材料原记录",
    "content_sha256": "SHA-256", "description": "材料说明", "filename": "材料名称", "handling_method": "处理方式",
    "id": "记录编号", "level": "风险等级", "note": "整改措施", "original_text_verified": "原文已核验", "owner": "责任人",
    "residual_risk": "剩余风险", "resolution": "整改结果", "review_comment": "复核意见", "reviewed_at": "复核时间",
    "reviewed_by": "复核人编号", "risk": "风险事项", "risk_id": "风险编号", "status": "状态", "submitted_at": "提交时间",
    "submitted_by": "提交人编号", "version": "记录版本",
}
_ACTIONS = {"create": "建立任务", "start": "开始整改", "update": "更新记录", "update_plan": "更新整改计划", "submit": "提交复核", "approve": "通过验收", "reject": "退回整改",
            "reopen": "重新开启", "escalate": "升级处理", "request_acceptance": "申请风险接受", "accept": "批准风险接受",
            "reject_acceptance": "退回风险接受", "assign": "分派责任"}
_ENUMS = {"contract_stage": {"unsigned": "未签署", "signed": "已签署", "unknown": "签署阶段待确认"},
          "handling_method": {"revision": "草稿修订", "supplement": "补充协议", "performance": "履约措施"},
          "level": {"high": "高风险", "medium": "中风险", "low": "低风险"}}


def _snapshot_rows(value, path="", field=""):
    """把任意历史快照展开成可读字段，未知字段和值也保留。"""
    if field.endswith("_json") and isinstance(value, str):
        try:
            parsed = json.loads(value)
        except ValueError:
            parsed = None
        if isinstance(parsed, (dict, list)):
            yield from _snapshot_rows(parsed, path)
            return
    if isinstance(value, dict) and value:
        for key, item in value.items():
            label = _FIELDS.get(key, f"其他字段（{key}）")
            yield from _snapshot_rows(item, f"{path} / {label}" if path else label, key)
    elif isinstance(value, list) and value:
        for index, item in enumerate(value, 1):
            yield from _snapshot_rows(item, f"{path} / 第{index}项")
    else:
        if isinstance(value, bool):
            text = "是" if value else "否"
        elif value == {}:
            text = "空记录"
        elif value == []:
            text = "空列表"
        elif field.endswith("_at"):
            text = report_time(value)
        elif field in _ENUMS:
            text = _ENUMS[field].get(value, value_text(value, "未记录"))
        else:
            text = value_text(value, "未记录")
        yield path or "快照内容", text


def rectification_source(task: dict) -> str:
    scope = {"current": "当前审查整改", "historical": "历史审查整改（不计入当前风险发现）"}
    return (scope.get(task.get("source_scope"), "来源审查未记录")
            + " / 审查任务 " + value_text(task.get("audit_job_id"), "未记录")
            + " / 代次 " + value_text(task.get("audit_generation"), "未记录"))


def rectification_details(task: dict) -> list[tuple[str, str]]:
    stage = {"unsigned": "未签署", "signed": "已签署", "unknown": "签署阶段待确认"}
    method = {"revision": "草稿修订", "supplement": "补充协议", "performance": "履约措施"}
    rows = [
        ("来源审查", rectification_source(task)),
        ("整改措施", value_text(task.get("note"))),
        ("验收条件", value_text(task.get("acceptance_criteria"))),
        ("合同阶段 / 处理方式", stage.get(task.get("contract_stage"), "待确认") + " / " + method.get(task.get("handling_method"), "待确认")),
        ("整改结果", value_text(task.get("resolution"))),
        ("提交人 / 复核人ID", value_text(task.get("submitted_by"), "未记录") + " / " + value_text(task.get("reviewed_by"), "未记录")),
        ("提交 / 复核时间", report_time(task.get("submitted_at")) + " / " + report_time(task.get("reviewed_at"))),
        ("复核意见", value_text(task.get("review_comment"))),
    ]
    evidence = task.get("evidence") or []
    rows.append(("整改材料（提交时快照）", "\n".join(
        f"材料 {item.get('contract_id')}：{value_text(item.get('filename'))}；SHA-256：{value_text(item.get('content_sha256'), '未记录')}；{value_text(item.get('description'), '说明未记录')}"
        for item in evidence if isinstance(item, dict)
    ) or "未留存材料，不能视为已验收"))
    if task.get("after_text"):
        rows.append(("修改后条款（人工填写）", value_text(task["after_text"])))
    if task.get("acceptance_reason") or task.get("residual_risk"):
        rows.extend([
            ("风险接受理由", value_text(task.get("acceptance_reason"))),
            ("剩余风险（未消除）", value_text(task.get("residual_risk"))),
            ("风险接受说明", "授权接受不等于整改消除；具体批准状态以实际任务状态为准。"),
        ])
    if task.get("escalation_reason"):
        rows.append(("升级处理记录", value_text(task["escalation_reason"]) + " / " + report_time(task.get("escalated_at"), "时间未记录")))
    for index, event in enumerate(task.get("events") or [], 1):
        if not isinstance(event, dict):
            continue
        action = _ACTIONS.get(event.get("action"), "其他处理（动作码：" + value_text(event.get("action"), "未记录") + "）")
        rows.append((f"处理历史 {index}", f"{report_time(event.get('occurred_at'))} / {value_text(event.get('actor'))} / {action} / {value_text(event.get('from_status'))} → {value_text(event.get('to_status'))}"))
        rows.extend((f"历史快照 {index} · {label}", content) for label, content in _snapshot_rows(event.get("snapshot") or {}))
    return rows
