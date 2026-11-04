"""付款节点的保守规则分析：只有明确同基数时才执行比例求和。"""
import re
from decimal import Decimal

from app.services.rag.contract_structure import build_contract_chunks

_PERCENT = re.compile(r"(?<![\d.])(\d+(?:\.\d+)?)\s*[%％]")
_BASE = re.compile(r"合同(?:总价款|总价|总金额|总额|金额)")
_AMBIGUOUS = re.compile(r"累计|已付|剩余|余额|另行|或者|或支付|也可|任选|若|如果|每批|每月|每期|税率|违约金|不低于|不超过|最多|至少|上限|下限")
_PRICE_ACTION = re.compile(r"支付(?!功能|模块|接口|系统|平台|管理|台账)|付清|结算(?!功能|模块|系统|管理)|(?:预付款|进度款|尾款|首付款|货款|价款|付款)(?:为|按|应|须|需|在|于|[:：])|付款(?:方式|安排|期限|时间|条件)(?:为|是|[:：])")
_NON_PRICE = re.compile(r"违约金|滞纳金|罚款|罚金|赔偿金")
_PRICE_OBJECT = re.compile(r"货款|价款|预付款|尾款|进度款|首付款")
_CONDITION = re.compile(r"(?:未验收|验收合格|验收|交付|签订|签约|开票)(?:后|前)?(?:[一二三四五六七八九十百零两\d]+个?(?:工作)?日(?:内|后|前)?)?")
_BARE_PAYMENT = re.compile(r"付款(?!(?:方式)?(?:功能|模块|接口|系统|平台|管理|台账|提醒))")
_AMOUNT = re.compile(r"(?:人民币|[¥￥$€])\s*[一二三四五六七八九十百千万亿零两\d]|[一二三四五六七八九十百千万亿零两\d]+(?:\.\d+)?(?:万元|元|美元|欧元)")
_TERM = re.compile(r"[一二三四五六七八九十百零两\d]+个?(?:工作)?(?:日|天|月)(?:内|后|前)")
_PAYER = re.compile(r"(?:甲方|乙方|买方|卖方|采购方|购货方|委托方|需方|发包方|付款方)[^，,。；;]{0,30}付款")
_FEATURE_DESCRIPTION = re.compile(r"(?:系统|平台|软件|模块|功能)[^，,。；;]{0,20}(?:支持|实现|用于|包括|包含|展示|记录)[^，,。；;]*(?:付款|支付|结算)")


def _has_price_action(quote: str) -> bool:
    """同时接纳动词式和名词式价款安排，避免将功能说明当成付款义务。"""
    for part in re.split(r"[，,]", quote):
        if _FEATURE_DESCRIPTION.search(part):
            continue
        if _PRICE_ACTION.search(part):
            return True
        if _BARE_PAYMENT.search(part) and any(pattern.search(part) for pattern in (_PERCENT, _AMOUNT, _TERM, _CONDITION, _PAYER)):
            return True
    return False


def analyze_payments(text: str) -> dict:
    events, issues = [], []
    seen, ambiguous = set(), False
    for chunk in build_contract_chunks(text):
        for sentence in re.split(r"[。；;\n]+", chunk.text):
            quote = sentence.strip()
            if not quote or not _has_price_action(quote):
                continue
            # 违约责任、独立税费和功能描述不属于合同价款支付阶段。
            # 同句另有明确价款安排时仍保守保留，并由歧义规则阻止比例求和。
            first_part = re.split(r"[，,]", quote, maxsplit=1)[0]
            mixed_price = (_has_price_action(first_part) and (_BASE.search(first_part) or _PRICE_OBJECT.search(first_part) or _PERCENT.search(first_part))
                           and not re.search(r"违约金|滞纳金|罚款|罚金|赔偿金|税款|税费|税率", first_part))
            if (_NON_PRICE.search(quote) or re.search(r"税款|税费|税率", quote)) and not mixed_price:
                continue
            percentages = _PERCENT.findall(quote)
            normalized = re.sub(r"\s|^第[一二三四五六七八九十\d]+条", "", quote)
            ambiguous |= normalized in seen or bool(_AMBIGUOUS.search(quote)) or bool(_NON_PRICE.search(quote)) or len(percentages) > 1
            seen.add(normalized)
            base = "合同总价" if _BASE.search(quote) else "基数未明确"
            if percentages and base != "合同总价":
                ambiguous = True
            condition_match = _CONDITION.search(quote)
            condition = condition_match.group(0) if condition_match else "条件待确认"
            events.append({"quote": quote, "clause_id": chunk.clause_id, "condition": condition, "percentage": percentages[0] if len(percentages) == 1 else None, "base": base})
    positive = next((e for e in events if "尾款" in e["quote"] and re.search(r"必须.*验收合格|验收合格.*方可|仅.*验收合格", e["quote"])), None)
    negative = next((e for e in events if "尾款" in e["quote"] and re.search(r"未验收.*(?:仍|也|必须).*支付", e["quote"])), None)
    if positive and negative:
        issues.append({"kind": "acceptance_conflict", "message": "尾款的验收前置条件存在候选冲突，需核对适用范围后确认。", "quotes": [positive["quote"], negative["quote"]], "clause_ids": [positive["clause_id"], negative["clause_id"]]})
    values = [Decimal(e["percentage"]) for e in events if e["percentage"] is not None]
    total = None
    if not text.strip():
        status, calculation = "unavailable", "暂无当前代次条款原文，无法分析付款节点。"
    elif ambiguous:
        status, calculation = "needs_review", "存在不同或不明基数、重复、累计或条件比例，未直接相加，请人工确认付款口径。"
    elif not values:
        status, calculation = "not_applicable", "当前条款未检出可计算的付款比例；不能据此推断合同遗漏。"
    else:
        total = sum(values, Decimal("0"))
        status = "balanced" if total == 100 else "excessive" if total > 100 else "incomplete"
        calculation = " + ".join(f"{v:f}%" for v in values) + f" = {total:f}%（明确合同总价基数；仅核对所识别节点）"
        if status != "balanced":
            issues.append({"kind": "percentage", "message": "所识别阶段比例不等于100%，请复核是否存在遗漏、重复或特殊付款安排。", "quotes": [e["quote"] for e in events if e["percentage"]], "clause_ids": [e["clause_id"] for e in events if e["percentage"]]})
    return {"status": status, "total_percentage": f"{total:f}" if total is not None else None, "calculation": calculation, "events": events, "issues": issues}
