"""将逐页PDF渲染缩略图编排为联系表，原始PNG仍保留用于逐页复核。"""
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent
REVIEW = ROOT.parents[2] / 'outputs/team-handbook-20261121'
files = sorted((REVIEW / 'pages').glob('page-*.png'))
font = ImageFont.truetype('C:/Windows/Fonts/msyh.ttc', 18)
thumb_w = 420
thumb_h = 594
cell_w = 444
cell_h = 632

for start in range(0, len(files), 8):
    sheet = Image.new('RGB', (cell_w * 4, cell_h * 2), '#dfe7e5')
    draw = ImageDraw.Draw(sheet)
    for idx, file in enumerate(files[start:start + 8]):
        with Image.open(file) as img:
            img.thumbnail((thumb_w, thumb_h))
            x = (idx % 4) * cell_w + 12
            y = (idx // 4) * cell_h + 9
            sheet.paste(img, (x, y))
            draw.text((x + 4, y + thumb_h + 4), file.stem, fill='#173238', font=font)
    target = REVIEW / f'contact-{start // 8 + 1:02}.jpg'
    sheet.save(target, quality=90)
    print(target)
