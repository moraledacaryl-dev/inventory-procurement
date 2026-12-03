"""Reproduce read-only recipe evidence from the owner-supplied R15 ZIP.
Requires PyMuPDF only in this preparation environment, never in production.
"""
import argparse
import hashlib
import json
import re
import zipfile
from pathlib import Path
import pymupdf

parser = argparse.ArgumentParser()
parser.add_argument('package', type=Path)
parser.add_argument('--output', required=True, type=Path, help='Private directory outside the public repository')
args = parser.parse_args()
root = Path(__file__).resolve().parents[2] / 'docs/r15/source'
output = args.output.resolve()
if output.is_relative_to(Path(__file__).resolve().parents[2]):
    parser.error('Original recipe assets must remain outside the public repository')
output.mkdir(exist_ok=True)
graph = json.loads((root / 'inventory_graph.json').read_text())
pages = set()
for row in graph['formulas']:
    for match in re.finditer(r'(?:R14\s+p{1,2}|;\s*p)\s*([\d,;–\-]+)', row['source']):
        for part in re.split(r'[,;]', match[1]):
            if not part:
                continue
            bounds = re.split(r'[–\-]', part)
            pages.update(range(int(bounds[0]), int(bounds[-1]) + 1))
manifest = {'package_sha256': hashlib.sha256(args.package.read_bytes()).hexdigest(), 'files': {}}
with zipfile.ZipFile(args.package) as archive:
    handbook = pymupdf.open(stream=archive.read('sources/Hidden_Oasis_Master_Culinary_Handbook_R14.pdf'), filetype='pdf')
    salad = pymupdf.open(stream=archive.read('sources/Salad.pdf'), filetype='pdf')
    for prefix, document, selected in [('r14', handbook, sorted(pages)), ('salad', salad, range(1, len(salad) + 1))]:
        for page_number in selected:
            page = document[page_number - 1]
            data = page.get_pixmap(matrix=pymupdf.Matrix(1.5, 1.5)).tobytes('jpeg', jpg_quality=82)
            name = f'{prefix}-{page_number}.jpg'
            (output / name).write_bytes(data)
            manifest['files'][name] = {'label': f'{"R14 handbook" if prefix == "r14" else "Salad original"} · PDF page {page_number}',
                                      'sha256': hashlib.sha256(data).hexdigest(), 'text': page.get_text(sort=True)}
    for name in ['IMG_6383.jpeg', 'IMG_6384.jpeg', 'IMG_6385.jpeg', 'IMG_6386.jpeg', 'IMG_6388.jpeg', 'carbonara_preview.jpg']:
        data = archive.read('sources/' + name)
        (output / name).write_bytes(data)
        manifest['files'][name] = {'label': 'Owner-supplied recipe photograph · ' + name.rsplit('.', 1)[0], 'sha256': hashlib.sha256(data).hexdigest(), 'text': ''}
(output / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n')
print(f'Preserved {len(pages)} handbook pages, {len(salad)} salad pages and 6 original photographs')
