"""检查手册结构、关键事实、中文编码、导航和页面文字边界。"""
import hashlib
import json
import re
from pathlib import Path

import pdfplumber
from pypdf import PdfReader

ROOT = Path(__file__).resolve().parent
PDF = ROOT / '契鉴_组员项目理解与答辩学习手册.pdf'
PROJECT = ROOT.parents[2]
REVIEW = PROJECT / 'outputs/team-handbook-20261121'


def main():
    REVIEW.mkdir(parents=True, exist_ok=True)
    reader = PdfReader(PDF)
    layout = json.loads((ROOT / 'layout.json').read_text(encoding='utf-8'))
    questions = json.loads((ROOT / 'questions.json').read_text(encoding='utf-8-sig'))
    qblocks = [block for page in questions for block in page['blocks'] if block['type'] == 'qa']
    assert len(reader.pages) == len(layout) == 33
    assert len(qblocks) == 28
    assert len(reader.outline) == 33
    checks = []
    texts = []
    with pdfplumber.open(PDF) as pdf:
        for num, page in enumerate(pdf.pages, 1):
            text = page.extract_text() or ''
            texts.append(text)
            assert len(text) > 120, f'第{num}页文本异常短'
            assert '\ufffd' not in text and '\u25a0' not in text, f'第{num}页存在替换字符'
            outside = [char for char in page.chars
                       if char['x0'] < -0.5 or char['x1'] > page.width + 0.5
                       or char['top'] < -0.5 or char['bottom'] > page.height + 0.5]
            assert not outside, f'第{num}页文字超出页面'
            checks.append({'page': num, 'characters': len(text), 'outside': len(outside)})
    joined = '\n'.join(texts)
    for phrase in ['海康-南湖研究院', '273/300', '91%', '83.33%', '2661.985',
                   '51', '137', '103', 'manual_only', 'OpenClaw', '15分钟',
                   '20', '11/20', '杨涛', '史笠维', '杨耀涵', '陈涛', '洪嘉豪']:
        assert phrase in joined, f'缺少关键文本：{phrase}'
    ids = [re.match(r'Q(\d+)', b['question']).group(1) for b in qblocks]
    assert sorted(map(int, ids)) == list(range(1, 29))
    assert sum(len(page.get('/Annots', [])) for page in reader.pages) >= 7
    evidence = PROJECT / 'outputs/acceptance-three-20261103'
    elements = json.loads((evidence / 'elements-summary.json').read_text(encoding='utf-8'))
    batch = json.loads((evidence / 'verification.json').read_text(encoding='utf-8'))['batch']
    ai = json.loads((PROJECT / 'outputs/agent-comparison-20261031-ai-review/ai-summary.json').read_text(encoding='utf-8'))
    assert elements['full']['correct_total'] == 273 and elements['full']['field_total'] == 300
    assert elements['scan_and_mixed']['correct_total'] == 75
    assert batch['terminal'] == 52 and batch['statuses'] == {'review_required': 51, 'done': 1}
    assert batch['risk_count'] == 137 and batch['exact_quote_verified'] == 103
    assert batch['seconds'] == 2661.985
    assert ai['human_review_complete'] is False
    assert [ai['arms'][arm]['matched_reference_instances'] for arm in ['S1', 'S2', 'D2']] == [227, 243, 221]
    (REVIEW / 'extracted.txt').write_text(joined, encoding='utf-8')
    report = {
        'status': 'passed', 'pages': len(reader.pages), 'questions': len(qblocks),
        'bookmarks': len(reader.outline),
        'annotations': sum(len(page.get('/Annots', [])) for page in reader.pages),
        'sha256': hashlib.sha256(PDF.read_bytes()).hexdigest(),
        'bytes': PDF.stat().st_size, 'page_checks': checks, 'source_numeric_checks': 'passed',
        'scope': 'PDF结构、编码、关键文本与文字页界；视觉及事实复核另有记录，不代表重新运行产品验收。',
    }
    (REVIEW / 'verification.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({key: report[key] for key in ['status', 'pages', 'questions', 'bookmarks', 'bytes', 'sha256']}, ensure_ascii=False))


if __name__ == '__main__':
    main()
