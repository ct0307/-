"""在完整问题库到位前，单独预检正文页面高度。"""
import io
import json
from reportlab.pdfgen import canvas
from build_pdf import ROOT, A4, setup_fonts, draw_standard

setup_fonts()
data = json.loads((ROOT / 'handbook.json').read_text(encoding='utf-8'))
pages = [page for page in data['pages'] if page.get('type') != 'questions']
numbers = {page['id']: index for index, page in enumerate(pages, 1)}
numbers['qa-1'] = 24
c = canvas.Canvas(io.BytesIO(), pagesize=A4)
failures = []
for index, page in enumerate(pages, 1):
    if page.get('type') == 'cover':
        continue
    try:
        bottom = draw_standard(c, page, index, 33, numbers)
        print(f'{index:02} {page["id"]}: 底部{bottom}pt')
    except ValueError as exc:
        failures.append(str(exc))
        print(str(exc))
print(json.dumps({'overflow_count': len(failures), 'failures': failures}, ensure_ascii=False))
