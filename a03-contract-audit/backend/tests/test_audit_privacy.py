"""审查外部模型边界：已知敏感字段不出站，原文引用仍可验证。"""
import json
from concurrent.futures import ThreadPoolExecutor

import pytest

from app.llm.base import LLMError, LLMResponse
from app.services.sensitive_data import contains_sensitive_data


def privacy_adapter(adapter):
    from app.services.audit.privacy import AuditPrivacyAdapter
    return AuditPrivacyAdapter(adapter)


def test_redacts_nested_input_and_repeated_party_before_network_and_restores_quote():
    quote = '甲方：演示采购公司，联系人：张测试，电话13812345678，演示采购公司须先付全款。'
    request = {'contract_text': quote, 'elements': {'party': '演示采购公司'}, 'candidates': [quote]}

    class Echo:
        def chat(self, system, user, **kwargs):
            assert not contains_sensitive_data([system, user])
            assert '演示采购公司' not in user
            assert '13812345678' not in user
            assert '张测试' not in user
            data = json.loads(user)
            return LLMResponse(text=json.dumps({'quote': data['contract_text'], 'more': [data['elements']['party']]}, ensure_ascii=False), model='fake', prompt_tokens=17)

    response = privacy_adapter(Echo()).chat('仅返回JSON', json.dumps(request, ensure_ascii=False))
    result = json.loads(response.text)
    assert result == {'quote': quote, 'more': ['演示采购公司']}
    assert response.prompt_tokens == 17
    from app.services.audit.auditor import _verify_original_text
    assert _verify_original_text(result['quote'], quote) is True


def test_json_escaping_and_unknown_tokens_are_not_reinterpreted():
    quote = '邮箱test@example.com，联系人：测试\\账户，必须付款。'

    class Echo:
        def chat(self, system, user, **kwargs):
            return LLMResponse(text=json.dumps({'quote': user, 'unknown': '【隐私_其他请求_甲方】'}), model='fake')

    result = json.loads(privacy_adapter(Echo()).chat('JSON', quote).text)
    assert result['quote'] == quote
    assert result['unknown'] == '【隐私_其他请求_甲方】'
    from app.services.audit.auditor import _verify_original_text
    assert _verify_original_text(result['unknown'], quote) is False


def test_mapping_is_isolated_per_request_and_invalid_json_stays_invalid():
    seen = []

    class Echo:
        def chat(self, system, user, **kwargs):
            seen.append(user)
            return LLMResponse(text=json.dumps({'quote': user}), model='fake')

    adapter = privacy_adapter(Echo())
    texts = ['甲方：测试公司甲，须付款。', '甲方：测试公司乙，须付款。']
    with ThreadPoolExecutor(max_workers=2) as pool:
        outputs = list(pool.map(lambda text: json.loads(adapter.chat('JSON', text).text)['quote'], texts))
    assert outputs == texts
    assert seen[0] != seen[1]

    class Invalid:
        def chat(self, *args, **kwargs):
            return LLMResponse(text='```json\n{}\n```', model='fake')
    assert privacy_adapter(Invalid()).chat('JSON', texts[0]).text == '```json\n{}\n```'


def test_wrapped_adapter_keeps_endpoint_guard(monkeypatch):
    from app.llm.adapters.openai_compatible import OpenAICompatibleAdapter, settings
    monkeypatch.setattr(settings, 'MODEL_PROCESSING_MODE', 'external_model')
    monkeypatch.setattr(settings, 'MODEL_EXTERNAL_ALLOWED_BASE_URLS', ['https://approved.example/v1'])
    with pytest.raises(LLMError) as caught:
        privacy_adapter(OpenAICompatibleAdapter(base_url='https://unapproved.example/v1')).chat('JSON', '甲方：测试公司，须付款。')
    assert caught.value.code == 'MODEL_OUTBOUND_BLOCKED'


def test_later_window_masks_known_party_without_repeating_the_label():
    from app.services.audit.privacy import AuditPrivacyAdapter
    class Echo:
        def chat(self, system, user, **kwargs):
            assert '演示采购公司' not in user
            return LLMResponse(text=json.dumps({'quote': user}), model='fake')
    adapter = AuditPrivacyAdapter(Echo(), context='甲方：演示采购公司\n乙方：演示供货公司', elements={'party_a': '演示采购公司'})
    quote = '演示采购公司须付款。'
    assert json.loads(adapter.chat('JSON', quote).text)['quote'] == quote


def test_blank_party_labels_do_not_create_empty_replacement_or_expand_plain_text():
    class Echo:
        def chat(self, system, user, **kwargs):
            assert user == '请检查付款条款。'
            return LLMResponse(text='{"risks": [], "has_more": false}', model='fake')
    from app.services.audit.privacy import AuditPrivacyAdapter
    adapter = AuditPrivacyAdapter(Echo(), context='甲方：     ，乙方：示例公司。')
    adapter.chat('JSON', '请检查付款条款。')


@pytest.mark.parametrize('separator', [' ', ''])
def test_inline_labels_mask_each_atomic_value_and_unlabelled_repetition(separator):
    from app.services.audit.privacy import AuditPrivacyAdapter
    text = f'甲方：演示公司{separator}联系人：张测试\n演示公司代表张测试须付款。'
    class Echo:
        def chat(self, system, user, **kwargs):
            assert '演示公司' not in user
            assert '张测试' not in user
            return LLMResponse(text=json.dumps({'quote': user}), model='fake')
    result = AuditPrivacyAdapter(Echo(), context=text, elements={'party_a': '演示公司'}).chat('JSON', text)
    assert json.loads(result.text)['quote'] == text


@pytest.mark.parametrize('separator', ['\n', '\r\n  ', '\t'])
def test_multiline_labels_seed_unlabelled_later_windows(separator):
    from app.services.audit.privacy import AuditPrivacyAdapter
    context = f'甲方：{separator}演示公司\n联系人：{separator}张测试'
    quote = '演示公司代表张测试须付款。'
    class Echo:
        def chat(self, system, user, **kwargs):
            assert '演示公司' not in user
            assert '张测试' not in user
            return LLMResponse(text=json.dumps({'quote': user}), model='fake')
    result = AuditPrivacyAdapter(Echo(), context=context, elements={'party_a': '演示公司'}).chat('JSON', quote)
    assert json.loads(result.text)['quote'] == quote


@pytest.mark.parametrize('quote', [
    '甲方：应在交付后90日付款并承担全部运输风险。',
    '乙方：应在收到全款后交付货物。',
    '甲方：承担付款和运输义务。',
    '甲方：负责验收并于30日内付款。',
    '乙方：不得在验收前要求支付尾款。',
    '甲方：须先付全款。',
    '甲方：须在验收后30日内付款。',
    '甲方：须提供完整交付资料。',
    '甲方：须保密。',
    '甲方：须对合同内容保密。',
    '甲方：支付合同总价的30%。',
    '甲方：有权拒绝不合格货物。',
    '甲方：在验收后30日内付款。',
    '甲方：验收合格后30日内支付货款。',
    '甲方：验收后付款。',
    '甲方：于2026年12月1日前支付1000元。',
    '甲方：收到发票后支付合同总价的30%。',
    '甲方：合同签订后30日内付款。',
])
def test_party_duties_are_visible_before_model_call(quote):
    """责任标签不等于身份字段；直接核对模型实际可见内容。"""
    class Echo:
        def chat(self, system, user, **kwargs):
            assert user == quote
            assert not contains_sensitive_data(user)
            return LLMResponse(text=json.dumps({'quote': user}), model='fake')

    assert json.loads(privacy_adapter(Echo()).chat('JSON', quote).text)['quote'] == quote


@pytest.mark.parametrize('party,obligation', [
    ('演示采购公司', '应在验收后30日内支付全部款项'),
    ('浙江应付科技有限公司', '应在验收后30日内支付全部款项'),
    ('支付科技有限公司', '须先付全款'),
    ('演示采购公司', '负责验收并承担运输风险'),
    ('张测试', '应在验收后30日内支付全部款项'),
    ('须弥科技有限公司', '应在验收后30日内支付全部款项'),
    ('无权科技有限公司', '应在验收后30日内支付全部款项'),
    ('在水一方科技有限公司', '应在验收后30日内支付全部款项'),
    ('北京自由科技有限公司', '应在验收后30日内支付全部款项'),
    ('浙江向阳科技有限公司', '应在验收后30日内支付全部款项'),
    ('和与科技有限公司', '应在验收后30日内支付全部款项'),
    ('于晓明', '应在验收后30日内支付全部款项'),
    ('向阳', '应在验收后30日内支付全部款项'),
    ('须建明', '应在验收后30日内支付全部款项'),
])
def test_identity_is_masked_while_following_duties_remain_visible(party, obligation):
    quote = f'甲方：{party}{obligation}。{party}承担相应责任。'

    class Echo:
        def chat(self, system, user, **kwargs):
            assert party not in user
            assert party.removesuffix('有限公司').removesuffix('公司') not in user
            assert obligation in user
            assert not contains_sensitive_data(user)
            return LLMResponse(text=json.dumps({'quote': user}), model='fake')

    result = privacy_adapter(Echo()).chat('JSON', quote)
    assert json.loads(result.text)['quote'] == quote


@pytest.mark.parametrize('party', ['应在交付后90日付款', '演示采购公司应在验收后30日内付款'])
def test_misparsed_party_element_cannot_hide_the_whole_obligation(party):
    from app.services.audit.privacy import AuditPrivacyAdapter
    quote = f'甲方：{party}。'

    class Echo:
        def chat(self, system, user, **kwargs):
            assert '付款' in user
            assert '演示采购公司' not in user
            assert not contains_sensitive_data(user)
            return LLMResponse(text=json.dumps({'quote': user}), model='fake')

    response = AuditPrivacyAdapter(Echo(), context=quote, elements={'party_a': party}).chat('JSON', quote)
    assert json.loads(response.text)['quote'] == quote


def test_conditional_duty_preserves_its_prefix_while_known_counterparty_is_masked():
    from app.services.audit.privacy import AuditPrivacyAdapter
    quote = '甲方：应向演示供货公司支付货款。'

    class Echo:
        def chat(self, system, user, **kwargs):
            assert '应向' in user and '支付货款' in user
            assert '演示供货公司' not in user
            assert not contains_sensitive_data(user)
            return LLMResponse(text=json.dumps({'quote': user}), model='fake')

    adapter = AuditPrivacyAdapter(Echo(), context='乙方：演示供货公司\n' + quote)
    assert json.loads(adapter.chat('JSON', quote).text)['quote'] == quote


@pytest.mark.parametrize('company', ['北京自由科技有限公司', '浙江向阳科技有限公司', '和与科技有限公司'])
@pytest.mark.parametrize('prefix', ['应向', '应在验收后30日内向', '在验收后30日内向'])
def test_duty_reference_never_exposes_the_identifying_company_prefix(company, prefix):
    quote = f'甲方：{prefix}{company}支付货款。'

    class Echo:
        def chat(self, system, user, **kwargs):
            assert prefix in user and '支付货款' in user
            assert company.removesuffix('有限公司') not in user
            assert company.removesuffix('科技有限公司') not in user
            assert not contains_sensitive_data(user)
            return LLMResponse(text=json.dumps({'quote': user}), model='fake')

    assert json.loads(privacy_adapter(Echo()).chat('JSON', quote).text)['quote'] == quote


def test_external_adapter_guard_accepts_preserved_duties_and_receives_no_identity(monkeypatch):
    from app.services.audit.privacy import AuditPrivacyAdapter
    from app.llm.adapters import openai_compatible
    import httpx

    monkeypatch.setattr(openai_compatible.settings, 'MODEL_PROCESSING_MODE', 'external_model')
    monkeypatch.setattr(openai_compatible.settings, 'MODEL_EXTERNAL_ALLOWED_BASE_URLS', ['https://approved.example/v1'])
    quote = '甲方：演示采购公司应在验收后30日内付款。乙方：应在收到全款后交付货物。'
    calls = []

    def capture_post(url, **kwargs):
        payload = kwargs['json']
        user = payload['messages'][1]['content']
        calls.append(user)
        assert '演示采购公司' not in user
        assert '应在验收后30日内付款' in user
        assert '应在收到全款后交付货物' in user
        return httpx.Response(200, request=httpx.Request('POST', url), json={
            'model': 'fake', 'choices': [{'message': {'content': json.dumps({'quote': user})}}],
        })

    monkeypatch.setattr(openai_compatible.httpx, 'post', capture_post)
    adapter = AuditPrivacyAdapter(openai_compatible.OpenAICompatibleAdapter(base_url='https://approved.example/v1'), context=quote)
    response = adapter.chat('JSON', quote)
    assert len(calls) == 1
    assert json.loads(response.text)['quote'] == quote
