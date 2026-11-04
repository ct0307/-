"""付款节点只列价款安排，保留比例计算的保守边界。"""
import pytest

from app.services.report.payment_insights import analyze_payments


def test_report_payment_nodes_exclude_headings_features_and_default_penalties():
    text = """第一条 项目范围
乙方为甲方开发采购管理系统，项目包括采购订单和付款台账。
第二条 合同价款与付款
甲方在签约后三个工作日内支付全部价款100000元。
第三条 违约责任
甲方每逾期付款一日，按合同总价的5%支付违约金。
第四条 税费
税率为13%，税款按规定支付。"""
    result = analyze_payments(text)
    assert [item["quote"] for item in result["events"]] == ["甲方在签约后三个工作日内支付全部价款100000元"]
    assert result["events"][0]["condition"] == "签约后三个工作日内"
    assert result["total_percentage"] is None


@pytest.mark.parametrize("text", [
    "第二条 合同价款与付款", "系统包含付款管理和付款台账功能。",
    "支付功能应支持订单与凭证管理。", "甲方须支付合同总价5%的违约金。",
    "乙方应支付税款，税率为13%。", "合同总价的5%作为逾期付款滞纳金。",
    "甲方应按逾期货款的5%支付违约金。",
])
def test_non_price_records_do_not_become_payment_events(text):
    assert analyze_payments(text)["events"] == []


def test_price_terms_keep_original_clause_and_condition_without_total_guessing():
    result = analyze_payments("第一条 签约后三个工作日内支付合同总价30%。\n第二条 验收合格后支付合同总价70%。")
    assert result["status"] == "balanced"
    assert result["total_percentage"] == "100"
    assert result["events"][0]["clause_id"] == "第一条"
    assert result["events"][0]["condition"] == "签约后三个工作日内"


def test_payment_restriction_is_still_a_node():
    result = analyze_payments("第一条 尾款必须验收合格后支付合同总价80%。\n第二条 未验收也必须支付尾款。")
    assert len(result["events"]) == 2
    assert any(item["kind"] == "acceptance_conflict" for item in result["issues"])


def test_mixed_price_and_tax_or_penalty_never_get_summed_as_clean_price():
    for suffix in ("其中税率13%", "逾期另按合同总价5%支付违约金", "逾期需付滞纳金"):
        result = analyze_payments("签约后支付合同总价30%，" + suffix + "。")
        assert result["status"] == "needs_review"
        assert result["total_percentage"] is None


def test_bare_payment_percentages_are_kept_without_assuming_common_base():
    result = analyze_payments("签订合同后付款30%，验收合格后付款70%。")
    assert len(result["events"]) == 1
    assert result["events"][0]["quote"] == "签订合同后付款30%，验收合格后付款70%"
    assert result["status"] == "needs_review"
    assert result["total_percentage"] is None


@pytest.mark.parametrize("text", [
    "甲方应在合同签订后五日内付款，金额为人民币十万元。",
    "付款方式为银行转账。", "预付款为合同总价30%。",
    "甲方付款。", "验收合格后五个工作日内付款。", "付款人民币十万元。",
])
def test_normal_bare_or_nominal_payment_arrangements_are_preserved(text):
    result = analyze_payments(text)
    assert len(result["events"]) == 1
    assert result["events"][0]["quote"] == text.rstrip("。")


@pytest.mark.parametrize("text", [
    "甲方要求开发付款管理系统，预算人民币十万元。",
    "系统应支持付款30%的自动提醒功能。",
    "付款台账须在签订后五日内开发完成。", "付款方式管理功能应支持银行转账。",
])
def test_payment_feature_descriptions_still_do_not_become_arrangements(text):
    assert analyze_payments(text)["events"] == []
