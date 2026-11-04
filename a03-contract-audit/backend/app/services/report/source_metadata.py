"""检索来源的稳定身份与原始元数据展示；不重新判定法源效力。"""
import hashlib
import json

from .decision_brief import value_text


_LABELS = {
    "source_id": "来源编号", "source": "来源名称", "title": "来源标题", "article_number": "条款",
    "version": "版本", "effective_date": "生效日期", "expiry_date": "失效日期",
    "publication_date": "公布日期", "version_status": "版本状态（原记录）",
    "applicability_status": "适用性（原记录）", "applicability_reason_code": "适用性原因码（原记录）",
    "applicable_contract_types": "适用合同类型", "applicable_dimensions": "适用维度", "scope_mode": "适用范围口径",
    "authority": "权威来源（原记录）", "issuing_authority": "发布机关", "official_url": "官方来源URL",
    "source_url": "来源URL", "url": "来源URL", "reliable": "来源可靠性标记（原记录）",
    "trust_status": "来源信任状态（原记录）", "provenance_type": "来源类型（原记录）",
    "approval_version": "来源审批版本（原记录）", "retrieved_at": "来源获取时间（原记录）", "quote": "来源引文",
}
_APPLICABILITY = {
    "applicable": "记录为适用（仍需核对审查时点与具体事项）", "expired": "记录为已失效",
    "not_yet_effective": "记录为尚未生效", "unknown_as_of": "审查时点未确认", "unresolved": "适用性未确认",
    "not_applicable": "记录为不适用", "out_of_scope": "记录为超出适用范围",
}


def _structured_text(value):
    """完整保留嵌套值，字典键顺序不影响来源身份。"""
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)


def source_identity(source: dict) -> str:
    """无编号来源同样按完整元数据去重，版本或未知字段变化均保留。"""
    return hashlib.sha256(_structured_text(source).encode("utf-8")).hexdigest()


def source_metadata_rows(source: dict) -> list[tuple[str, str]]:
    rows = []
    ordered_keys = [key for key in _LABELS if key in source]
    ordered_keys.extend(sorted(key for key in source if key not in _LABELS and key != "content"))
    for key in ordered_keys:
        value = source[key]
        if isinstance(value, (dict, list, tuple)):
            text = _structured_text(value)
        elif isinstance(value, bool):
            text = "是" if value else "否"
        else:
            text = value_text(value, "未记录")
        if key == "applicability_status" and isinstance(value, str):
            text = _APPLICABILITY.get(value, text) + f" [{value}]"
        rows.append((_LABELS.get(key, f"其他来源元数据（{key}）"), text))
    return rows
