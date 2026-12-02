#!/usr/bin/env python3
"""Preview local PDFs and render explicitly selected material regions."""
import argparse
from contextlib import contextmanager
import hashlib
import math
from pathlib import Path
import re

import workbench as w


CROP_SPACE = 'displayed_pdf_page'
DEFAULT_CROP_DPI = 300
CAPTION = re.compile(
    r'^\s*(?P<kind>fig(?:ure)?s?\.?|tables?|图表|圖表|图|圖|表)\s*'
    r'(?P<number>(?:[A-Z][.\-]?)?\d+(?:[.\-]\d+)*[a-z]?|[IVXLCDM]+|[一二三四五六七八九十]+)'
    r'(?=$|\s|[.:：．、—–(（\u3400-\u9fff])',
    re.IGNORECASE,
)


@contextmanager
def open_pdf(payload, source):
    try:
        import pymupdf
    except ImportError as exc:
        raise ValueError('PDF inspection and cropping require local PyMuPDF (python -m pip install PyMuPDF)') from exc
    try:
        document = pymupdf.open(stream=payload, filetype='pdf')
    except (RuntimeError, ValueError) as exc:
        raise ValueError(f'Unable to open PDF: {source}') from exc
    with document:
        if not document.is_pdf or document.needs_pass or not document.page_count:
            raise ValueError(f'Expected a readable, nonempty PDF without password protection: {source}')
        yield pymupdf, document


def validate_region(region, where):
    page, crop = region.get('page'), region.get('crop')
    if type(page) is not int or page < 1:
        raise ValueError(f'{where}: page must be a positive 1-based integer')
    if (not isinstance(crop, list) or len(crop) != 4
            or any(type(value) not in {int, float} or not 0 <= value <= 1 for value in crop)
            or not crop[2] or not crop[3] or crop[0] + crop[2] > 1 or crop[1] + crop[3] > 1):
        raise ValueError(f'{where}: crop must be [x,y,width,height] inside the displayed page')
    for key in ('source', 'figure', 'label'):
        if key in region and (not isinstance(region[key], str) or not region[key].strip()):
            raise ValueError(f'{where}: {key} must be nonempty text')
    if 'source_sha256' in region:
        digest = region['source_sha256']
        if not isinstance(digest, str) or not re.fullmatch(r'[0-9a-f]{64}', digest):
            raise ValueError(f'{where}: source_sha256 must be a lowercase SHA256')
    panels = region.get('panels', [])
    if (not isinstance(panels, list) or any(not isinstance(panel, str) or not panel.strip() for panel in panels)
            or len({panel.strip() for panel in panels}) != len(panels)):
        raise ValueError(f'{where}: panels must be an array of distinct nonempty labels')


def load_regions(path, pdf_sources):
    if path is None:
        return {}
    path = Path(path).resolve()
    spec = w.read_json(path)
    if not isinstance(spec, dict) or set(spec) != {'regions'} or not isinstance(spec['regions'], list):
        raise ValueError('PDF regions JSON needs a regions array')
    if not pdf_sources:
        raise ValueError('--pdf-regions requires at least one PDF material source')
    pdf_sources = set(pdf_sources)
    regions = {}
    for index, region in enumerate(spec['regions'], 1):
        where = f'PDF region {index}'
        if not isinstance(region, dict) or set(region) - {'source', 'source_sha256', 'page', 'crop', 'figure', 'panels', 'label'}:
            raise ValueError(f'{where}: expected a region object with page and crop and optional source, source_sha256, figure, panels and label')
        validate_region(region, where)
        selector = region.get('source')
        matches = pdf_sources
        if selector is not None:
            target = Path(selector)
            if target.name == selector:
                matches = {source for source in pdf_sources if Path(source.name) == target}
            else:
                matches = pdf_sources & {(path.parent / target).resolve()}
        if len(matches) != 1:
            raise ValueError(f'{where}: source must identify exactly one input PDF')
        source = next(iter(matches))
        regions.setdefault(source, []).append(region)
    return regions


def render(page, api, clip, dpi, max_edge):
    if clip.is_empty or not clip.is_valid or clip.is_infinite:
        raise ValueError(f'Empty or invalid displayed region on PDF page {page.number + 1}')
    scale = min(dpi / 72, max_edge / max(clip.width, clip.height),
                4000 / math.sqrt(clip.width) / math.sqrt(clip.height))
    pixmap = page.get_pixmap(matrix=api.Matrix(scale, scale), clip=clip, alpha=False, annots=False)
    if not pixmap.width or not pixmap.height:
        raise ValueError(f'Displayed region is smaller than one pixel on PDF page {page.number + 1}')
    effective_dpi = max(1, round(72 * scale))
    pixmap.set_dpi(effective_dpi, effective_dpi)
    return pixmap, effective_dpi


def render_regions(payload, source, source_hash, regions):
    with open_pdf(payload, source) as (api, document):
        for region in regions:
            if 'source_sha256' in region and region['source_sha256'] != source_hash:
                raise ValueError(f'PDF region source_sha256 does not match the current PDF: {source}')
            if region['page'] > document.page_count:
                raise ValueError(f"PDF page {region['page']} is outside the {document.page_count}-page source: {source}")
        for region in regions:
            page = document[region['page'] - 1]
            x, y, width, height = region['crop']
            bounds = page.rect
            clip = api.Rect(bounds.x0 + x * bounds.width, bounds.y0 + y * bounds.height,
                            bounds.x0 + (x + width) * bounds.width, bounds.y0 + (y + height) * bounds.height)
            pixmap, dpi = render(page, api, clip, DEFAULT_CROP_DPI, 6000)
            context = {'page': region['page'], 'page_rotation': page.rotation, 'crop': region['crop'],
                       'crop_space': CROP_SPACE, 'render_dpi': dpi, 'redrawn': False,
                       'panels': region.get('panels', [])}
            for key in ('figure', 'label'):
                if key in region:
                    context[key] = region[key]
            yield pixmap.tobytes('png'), context


def captions(page, api):
    bounds = page.rect
    candidates = []
    has_text = False
    text = page.get_text('dict', flags=api.TEXTFLAGS_DICT & ~api.TEXT_PRESERVE_IMAGES)
    for block in text['blocks']:
        for line in block.get('lines', []):
            content = ''.join(span['text'] for span in line['spans']).strip()
            has_text |= bool(content)
            match = CAPTION.match(content)
            if not match:
                continue
            box = (api.Rect(line['bbox']) * page.rotation_matrix) & bounds
            if box.is_empty:
                continue
            label = match['kind'].casefold()
            kind = 'table' if label.startswith('table') or label == '表' else 'figure'
            candidates.append({'kind': kind, 'label': match[0].strip(), 'text': content,
                               'caption_bbox': [(box.x0 - bounds.x0) / bounds.width,
                                                (box.y0 - bounds.y0) / bounds.height,
                                                box.width / bounds.width, box.height / bounds.height]})
    candidates.sort(key=lambda candidate: (candidate['caption_bbox'][1], candidate['caption_bbox'][0]))
    return candidates, has_text


def inspect(source, output_dir):
    source = Path(source).resolve()
    output_dir = Path(output_dir).resolve()
    if output_dir.exists():
        raise ValueError('Use a new PDF inspection directory')
    payload = source.read_bytes()
    pages = []
    with open_pdf(payload, source) as (api, document):
        output_dir.mkdir(parents=True)
        for number, page in enumerate(document, 1):
            pixmap, _ = render(page, api, page.rect, 96, 1600)
            path = output_dir / f'page-{number:04d}.png'
            preview = pixmap.tobytes('png')
            path.write_bytes(preview)
            candidates, has_text = captions(page, api)
            status = 'caption_candidates' if candidates else 'no_caption_candidates' if has_text else 'no_extractable_text'
            pages.append({'page': number, 'rotation': page.rotation, 'status': status,
                          'preview': {'path': str(path), 'sha256': hashlib.sha256(preview).hexdigest(),
                                      'width': pixmap.width, 'height': pixmap.height},
                          'caption_candidates': candidates})
    result = {'schema': 'ppt-slidefit-pdf-inspection.v1', 'source': str(source),
              'source_sha256': hashlib.sha256(payload).hexdigest(), 'page_count': len(pages),
              'crop_space': CROP_SPACE, 'pages': pages,
              'limits': 'Review previews manually. Caption candidates are text locations only. '
                        'Pages without text may be scanned, outlined or blank. No OCR or automatic figure crops.'}
    w.write_json(output_dir / 'inspection.json', result)
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    command = commands.add_parser('inspect', help='render page previews and find caption candidates')
    command.add_argument('pdf')
    command.add_argument('-o', '--output', required=True, help='new inspection directory')
    args = parser.parse_args()
    try:
        result = inspect(args.pdf, args.output)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(f"Rendered {result['page_count']} PDF pages. Review previews and inspect candidate captions.")
