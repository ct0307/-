"""已知敏感字段识别。不是完整的个人信息识别器，不替代企业出站审批。"""
import re
from dataclasses import dataclass
from collections.abc import Iterator

_PATTERNS = (
    re.compile(r'(?<!\d)(?:\+?86[- ]?)?1[3-9](?:[- ]?\d){9}(?!\d)'),
    re.compile(r'(?<!\d)\d{17}[\dXx](?!\d)'),
    re.compile(r'(?<!\d)\d(?:[- ]?\d){12,18}(?!\d)'),
    re.compile(r'(?<![A-Za-z0-9_.+\-])[A-Za-z0-9_.+\-]{1,64}@[A-Za-z0-9.\-]{1,253}\.[A-Za-z]{2,63}(?![A-Za-z])'),
)

_LABEL_START = re.compile(r'(联系人|姓名|联系地址|通讯地址|住所地|开户行|甲方|乙方)\s*[:：][ \t]*')
_VALUE_BOUNDARY = re.compile(r'[\r\n，,。；;"<>]')
_MODAL_DUTY = r'(?:应|须)(?=当|在|于|按|自|向|将|先|对|支付|付款|承担|负责|提供|交付|履行|保证|保密)'
_PARTY_DUTY = re.compile(
    _MODAL_DUTY + r'|必须|不得|有权|无权|负责|承担|支付|付款|保证|同意|承诺|提供|交付|履行'
)
_DUTY_START = re.compile(r'^(?:' + _MODAL_DUTY + r'|必须|不得|有权|无权)')
_CONDITION_START = re.compile(
    r'^(?:(?:在|于|自)(?=验收|交付|收到|合同|签订|签署|\d)|'
    r'收到|验收(?=合格|完成|后)|交付(?=完成|后)|合同(?=签订|签署|生效)|'
    r'签订|签署|每(?=月|年|季|周|日)|\d)'
)
_CONDITION_CONTEXT = re.compile(r'验收|交付|收到|签订|签署|合同|\d|之前|之后|日前|日内|以后|以前')
_PARTY_REFERENCE = re.compile(
    r'^(?:(?:应当|应|须|必须)(?:向|由|与)|'
    r'(?:应当|应|须|必须)?(?:在|于|自)(?:验收|交付|收到|合同|签订|签署|\d)'
    r'[^\r\n，,。；;"<>]{0,80}?(?:向|由|与))'
)
_ORGANIZATION_END = re.compile(r'公司|集团|事务所|研究院|合作社|中心|大学|医院|银行')


@dataclass(frozen=True)
class SensitiveSpan:
    start: int
    end: int
    value_start: int
    label: str


def party_identity_value(value: str) -> str:
    """只取主体身份片段；条件、义务及误抽取的责任尾部不进入替换字典。"""
    value = value.strip()
    # 先识别机构名，避免“须弥”“无权”等真实名称被误判为责任起句而泄漏。
    for ending in _ORGANIZATION_END.finditer(value):
        tail = value[ending.end():].lstrip()
        if not tail or _PARTY_DUTY.match(tail) or _CONDITION_START.match(tail):
            identity = value[:ending.end()]
            # “应向某公司付款”中的介词仍是业务正文，只遮蔽其后的机构名称。
            reference = _PARTY_REFERENCE.match(identity)
            if reference:
                identity = identity[reference.end():].lstrip()
            return identity
    if _DUTY_START.match(value) or _CONDITION_START.match(value):
        return ''
    duty = _PARTY_DUTY.search(value)
    identity = value[:duty.start()].rstrip() if duty else value
    if duty and _CONDITION_CONTEXT.search(identity):
        return ''
    return identity


def iter_sensitive_spans(text: str) -> Iterator[SensitiveSpan]:
    """出站拦截、响应脱敏及审查包装器共用字段边界，避免整句责任被遮蔽。"""
    for pattern in _PATTERNS:
        for match in pattern.finditer(text):
            yield SensitiveSpan(match.start(), match.end(), match.start(), '字段')
    labels = list(_LABEL_START.finditer(text))
    for index, match in enumerate(labels):
        limit = labels[index + 1].start() if index + 1 < len(labels) else len(text)
        start = match.end()
        while start < limit and text[start].isspace():
            start += 1
        end = min(start + 80, limit)
        boundary = _VALUE_BOUNDARY.search(text, start, end)
        if boundary:
            end = boundary.start()
        value = text[start:end].rstrip()
        if match[1] in {'甲方', '乙方'}:
            identity = party_identity_value(value)
            if identity:
                offset = value.index(identity)
                value_start = start + offset
                # 机构位于责任句中时保留标签及条件前缀，不把它们一起遮蔽。
                span_start = match.start() if offset == 0 else value_start
                yield SensitiveSpan(span_start, value_start + len(identity), value_start, match[1])
            continue
        if value:
            yield SensitiveSpan(match.start(), start + len(value), start, match[1])


def redact_sensitive_text(text: str) -> str:
    spans = sorted(iter_sensitive_spans(text), key=lambda span: (span.start, -span.end))
    result = []
    cursor = 0
    for span in spans:
        if span.end <= cursor:
            continue
        if span.start >= cursor:
            result.extend((text[cursor:span.start], '[已脱敏]'))
        cursor = span.end
    result.append(text[cursor:])
    return ''.join(result)


def contains_sensitive_data(value: object) -> bool:
    if isinstance(value, str):
        return next(iter_sensitive_spans(value), None) is not None
    if isinstance(value, dict):
        return any(contains_sensitive_data(item) for item in value.values())
    if isinstance(value, (list, tuple)):
        return any(contains_sensitive_data(item) for item in value)
    return False


def redact_sensitive_values(value):
    if isinstance(value, str):
        return redact_sensitive_text(value)
    if isinstance(value, dict):
        return {key: redact_sensitive_values(item) for key, item in value.items()}
    if isinstance(value, list):
        return [redact_sensitive_values(item) for item in value]
    return value
