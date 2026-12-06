"""Read-only geometry and image checks to prioritize PowerPoint visual review."""
import io
import math
import re
import statistics
import unicodedata
from collections import Counter
from pathlib import Path

from PIL import Image

import workbench as w
from layout import package_scene
from media_gc import crop_factors
from native_review import read_notes

PT = 12700
PLACEHOLDER = re.compile(r'点击此处添加|Lorem ipsum|待补充|\b(?:TODO|FIXME|XXX)\b', re.I)
ACADEMIC_PLACEHOLDER = re.compile(r'^(?:输入|填写|替换)(?:标题|正文|图名|姓名|内容)(?:文字|占位)?[：:\s]*$|选择模板中的文字|粘贴选项里面选择', re.I)
INTERNAL_NOTE = re.compile(r'来源\s*[：:]\s*(?:稿件|内部(?:稿|材料))|(?:稿件|内部章节|本稿)\s*§\s*\d|^\s*§\s*\d+(?:\.\d+)*\s*$', re.I)
QUANTITATIVE = re.compile(r'\d+(?:\.\d+)?\s*(?:%|％|倍|组|例|个|次|pp\b|mm\b|mpa\b|kn\b|ms\b|km\b)', re.I)
CHECKLIST = {
    '内容与逻辑': '核对逐页论点、证据及讲述顺序。',
    '视觉与排版': '逐页看实际渲染，核对换行、对齐、重叠、留白和版式节奏。',
    '图片与图表': '核对实际投影的轴、单位、图例、子图和数据来源。',
    '工程与交付': '用 PowerPoint 打开，核对可编辑性、残留文字与最终交付版。',
}


def points(box):
    return {key: value / PT for key, value in box.items()}


def paragraph_lines(paragraph, available, wrap):
    properties = paragraph.find(f'{{{w.A}}}pPr')
    default = properties.find(f'{{{w.A}}}defRPr') if properties is not None else None
    sizes = []
    text_lines = [[]]
    for run in paragraph:
        if run.tag == f'{{{w.A}}}br':
            text_lines.append([])
        text = run.find(f'{{{w.A}}}t')
        if text is None or not text.text:
            continue
        run_properties = run.find(f'{{{w.A}}}rPr')
        size = (run_properties.get('sz') if run_properties is not None else None) or (
            default.get('sz') if default is not None else None)
        size = int(size) / 100 if size else 18.0
        sizes.append(size)
        for char in text.text:
            text_lines[-1].append(size * (1.0 if unicodedata.east_asian_width(char) in 'FW' else 0.55))
    height = max(sizes or [18.0]) * 1.15
    if properties is not None:
        spacing = properties.find(f'{{{w.A}}}lnSpc')
        if spacing is not None and len(spacing):
            size = int(spacing[0].get('val'))
            height = size / 100 if spacing[0].tag.endswith('spcPts') else height * size / 100000
        available -= max(0, (int(properties.get('marL', 0)) + int(properties.get('marR', 0))) / PT)
    widths = [sum(line) for line in text_lines]
    lines = sum(max(1, math.ceil(width / max(1, available))) if wrap else 1 for width in widths)
    widest = max(widths)
    return height * lines, max(sizes, default=18), widest, max(0, available)


def text_estimate(node, box):
    body = node.find(f'{{{w.P}}}txBody')
    props = body.find(f'{{{w.A}}}bodyPr')
    if props is None or props.get('vert', 'horz') != 'horz' or int(props.get('numCol', 1)) != 1:
        return None
    if props.find(f'{{{w.A}}}normAutofit') is not None or props.find(f'{{{w.A}}}spAutoFit') is not None:
        return None
    left, right, top, bottom = (int(props.get(key, value)) / PT
                                for key, value in [('lIns', 91440), ('rIns', 91440), ('tIns', 45720), ('bIns', 45720)])
    estimates = [paragraph_lines(p, box['cx'] - left - right, props.get('wrap') != 'none')
                 for p in body.findall(f'{{{w.A}}}p')]
    total = sum(value[0] for value in estimates)
    widest_overflow = max(((width, available) for _, _, width, available in estimates
                           if props.get('wrap') == 'none' and width > available * 1.08),
                          key=lambda value: value[0] - value[1], default=None)
    return (total, max(0, box['cy'] - top - bottom), top,
            max((value[1] for value in estimates), default=18), widest_overflow)


def add(findings, kind, slide=None, shape_id=None, **details):
    findings.append({'kind': kind, 'severity': 'info' if kind in {'repeated_card_layout', 'sparse_two_image_layout'} else 'warning',
                     **({'slide': slide} if slide is not None else {}),
                     **({'shape_id': shape_id} if shape_id is not None else {}), **details})


def inspect_image(data, fill, links, box, page, ident, findings, dimensions):
    blip = fill.find(f'{{{w.A}}}blip')
    if blip is None or fill.find(f'{{{w.A}}}tile') is not None:
        return
    asset = links.get(blip.get(f'{{{w.R}}}embed'))
    if not asset or asset not in data:
        return
    if asset not in dimensions:
        try:
            with Image.open(io.BytesIO(data[asset])) as bitmap:
                dimensions[asset] = bitmap.size if bitmap.format in {'PNG', 'JPEG', 'BMP', 'TIFF', 'GIF', 'WEBP'} else None
        except (OSError, ValueError, Image.DecompressionBombError):
            dimensions[asset] = None
    if dimensions[asset] is None:
        return
    try:
        crop = crop_factors(fill)
    except (ValueError, TypeError):
        return
    if min(crop) <= 0:
        return
    pixels = [n * fraction for n, fraction in zip(dimensions[asset], crop)]
    dpi = min(pixels[0] * 72 / box['cx'], pixels[1] * 72 / box['cy'])
    if min(box['cx'], box['cy']) >= 108 and dpi < 120:
        add(findings, 'low_resolution_image', page, ident, effective_dpi=round(dpi, 1))
    stretch = fill.find(f'{{{w.A}}}stretch/{{{w.A}}}fillRect')
    if crop == (1.0, 1.0) and (stretch is None or not any(v not in {'0', '0%'} for v in stretch.attrib.values())):
        distortion = abs((pixels[0] / pixels[1]) / (box['cx'] / box['cy']) - 1)
        if distortion > 0.08:
            add(findings, 'aspect_ratio_distortion', page, ident, relative_error=round(distortion, 3))


def scan(data, refs, *, deep=False, target_minutes=None):
    native = package_scene(data, refs)
    canvas = points(native['canvas_emu'])
    findings, headings, font_sizes, colors, card_pages, dimensions = [], [], Counter(), Counter(), [], {}
    notes = 0
    for slide in native['slides']:
        page, part = slide['slide'], slide['part']
        root = w.xml(data[part])
        nodes = w.objects(root)
        objects = [(obj, points(obj['box_emu'])) for obj in slide['objects']
                   if obj['box_emu'] and not obj['limits'] and obj['type'] != 'grpSp']
        heading_candidates, cards, figures = [], [], []
        body_characters = 0
        links = {rel.get('Id'): w.resolve(part, rel.get('Target', '')) for rel in w.xml(data[w.rels_name(part)])
                 if rel.get('TargetMode') != 'External'} if deep and w.rels_name(part) in data else {}
        content_page = 1 < page < len(refs)
        for obj, box in objects:
            ident, text = obj['shape_id'], obj['text']
            node = nodes[ident]
            body = node.find(f'{{{w.P}}}txBody')
            if text.strip() and body is not None:
                if box['y'] > canvas['cy'] * 0.20:
                    body_characters += len(re.sub(r'\s+', '', text))
                estimate = text_estimate(node, box)
                if match := PLACEHOLDER.search(text):
                    add(findings, 'stale_placeholder_text', page, ident, match=match[0])
                if estimate is not None:
                    total, available, top, font, width_overflow = estimate
                    if width_overflow:
                        add(findings, 'potential_text_width_overflow', page, ident,
                            estimated_width_pt=round(width_overflow[0], 1), available_width_pt=round(width_overflow[1], 1))
                    if total > available * 1.08:
                        add(findings, 'potential_text_overflow', page, ident,
                            estimated_height_pt=round(total, 1), available_height_pt=round(available, 1))
                        estimated_bottom = box['y'] + top + total
                        for other, below in objects:
                            if other['parent_id'] != obj['parent_id'] or other['type'] not in {'sp', 'pic', 'graphicFrame'}:
                                continue
                            shared = min(box['x'] + box['cx'], below['x'] + below['cx']) - max(box['x'], below['x'])
                            if box['y'] + box['cy'] - 2 <= below['y'] < estimated_bottom and shared > 10:
                                add(findings, 'potential_sibling_overlap', page, ident, other_shape_id=other['shape_id'])
                if deep and content_page and not obj['parent_id'] and box['y'] < canvas['cy'] * 0.20:
                    ph = node.find(f'{{{w.P}}}nvSpPr/{{{w.P}}}nvPr/{{{w.P}}}ph')
                    real_title = ph is not None and ph.get('type') in {'title', 'ctrTitle'}
                    font = estimate[3] if estimate else max(
                        (int(size) / 100 for size in body.xpath('.//a:rPr/@sz | .//a:defRPr/@sz', namespaces=w.NS)),
                        default=0)
                    if real_title or font >= 22:
                        heading_candidates.append((real_title, font, ident, box))
                if deep and content_page and canvas['cy'] * 0.12 < box['y'] < canvas['cy'] * 0.88:
                    for run in body.xpath('.//a:r[a:t]/a:rPr[@sz]', namespaces=w.NS):
                        size = int(run.get('sz')) / 100
                        if run.get('baseline', '0') != '0':
                            continue
                        font_sizes[size] += 1
                        if size < 10 and len(text.strip()) >= 12:
                            add(findings, 'small_body_text', page, ident, size_pt=size)
                            break
            if deep:
                fill = w.blip_fill_node(node)
                if fill is not None:
                    inspect_image(data, fill, links, box, page, ident, findings, dimensions)
                    if not obj['parent_id'] and box['cx'] >= canvas['cx'] * .24 and box['cy'] >= canvas['cy'] * .20:
                        figures.append((ident, box))
                preset = node.find(f'{{{w.P}}}spPr/{{{w.A}}}prstGeom')
                if (preset is not None and preset.get('prst') == 'roundRect' and obj['parent_id'] is None
                        and box['cx'] > 45 and box['cy'] > 35 and box['cx'] * box['cy'] < canvas['cx'] * canvas['cy'] * 0.30):
                    cards.append(tuple(box[key] for key in ('x', 'y', 'cx', 'cy')))
        if deep:
            if heading_candidates:
                _, _, ident, box = max(heading_candidates, key=lambda t: (t[0], t[1], -t[3]['y']))
                headings.append((page, ident, box))
            if content_page and len(cards) >= 3:
                card_pages.append((page, sorted(cards)))
            if content_page and len(figures) == 2 and body_characters < 65:
                (left_id, left), (right_id, right) = sorted(figures, key=lambda item: item[1]['x'])
                if (left['x'] + left['cx'] <= right['x']
                        and abs(left['y'] - right['y']) < canvas['cy'] * .10
                        and .8 <= left['cx'] / right['cx'] <= 1.25
                        and .8 <= left['cy'] / right['cy'] <= 1.25):
                    add(findings, 'sparse_two_image_layout', page, shape_ids=[left_id, right_id],
                        body_characters=body_characters)
            palette = {value.upper() for value in root.xpath('//a:srgbClr/@val', namespaces=w.NS)
                       if re.fullmatch('[0-9A-Fa-f]{6}', value) and len({value[i:i+2].lower() for i in (0, 2, 4)}) > 1}
            colors.update(palette)
            if len(palette) >= 6:
                add(findings, 'excessive_srgb_colors', page, colors=sorted(palette))
        if target_minutes is not None:
            notes += len(re.sub(r'\s+', '', read_notes(data, part)))
    if deep and len(headings) >= 3:
        center = {axis: statistics.median(box[axis] for _, _, box in headings) for axis in ('x', 'y')}
        for page, ident, box in headings:
            drift = {axis: round(box[axis] - center[axis], 1) for axis in center}
            if max(map(abs, drift.values())) > 12:
                add(findings, 'anchor_drift', page, ident, offset_pt=drift)
    if len(font_sizes) > 8:
        add(findings, 'font_size_fragmentation', sizes_pt=sorted(font_sizes))
    for first, second, third in zip(card_pages, card_pages[1:], card_pages[2:]):
        if first[0] + 2 != third[0] or not len(first[1]) == len(second[1]) == len(third[1]):
            continue
        if all(abs(a - b) <= 12 and abs(a - c) <= 12
               for first_box, second_box, third_box in zip(first[1], second[1], third[1])
               for a, b, c in zip(first_box, second_box, third_box)):
            add(findings, 'repeated_card_layout', third[0], pages=[first[0], second[0], third[0]],
                cards_per_page=len(first[1]))
    if target_minutes is not None and notes / 320 > target_minutes * 1.15:
        add(findings, 'speaker_notes_pacing', estimated_minutes=round(notes / 320, 2), target_minutes=target_minutes)
    return {'findings': findings, 'font_sizes_pt': dict(sorted(font_sizes.items())), 'hardcoded_colors': dict(colors),
            'speaker_notes': None if target_minutes is None else {'characters': notes, 'estimated_minutes': round(notes / 320, 2)}}


def academic_findings(path, *, profile=None, slides=(), strict=False):
    from template_portrait import clean, effective_runs, inspect, presentation_context

    path = Path(path).resolve()
    portrait = inspect(path)
    package, refs = w.entries(path), w.refs(path)
    findings = []
    previous = None
    for page, inventory, ref in zip(portrait['pages'], portrait['slides'], refs):
        number = page['slide']
        item = slides[number - 1] if number <= len(slides) else {}
        academic = strict or (item.get('profile') or profile) in {'research', 'roadshow', 'defense'}
        role = item.get('role') or page['role']
        root = w.xml(package[ref.part_name]); nodes = w.objects(root)
        ctx = presentation_context(package, ref.part_name)
        navigator = page['navigation']
        nav_ids = {slot['shape_id'] for slot in navigator['slots']} if navigator else set()
        title_id = str(item.get('title_shape_id') or (page['title_slot'] or '').rsplit('_sh', 1)[-1])
        body = []
        for ident, node in nodes.items():
            if node.xpath('ancestor-or-self::*[*/p:cNvPr[@hidden="1" or @hidden="true"]]', namespaces=w.NS):
                continue
            paragraphs = [clean(''.join(part.xpath('.//a:t/text()', namespaces=w.NS)))
                          for part in node.xpath('./p:txBody/a:p|.//a:tc/a:txBody/a:p', namespaces=w.NS)]
            relevant = [text for text in paragraphs if text]
            for text in relevant:
                if INTERNAL_NOTE.search(text) and academic:
                    add(findings, 'academic_internal_note', number, ident, text=text[:120], severity='error')
                elif academic and (ACADEMIC_PLACEHOLDER.search(text) or PLACEHOLDER.fullmatch(text)):
                    add(findings, 'academic_placeholder', number, ident, text=text[:120], severity='error')
            if ident == title_id and len(''.join(relevant)) >= 12:
                spacing = [(int(values['spc'][0]), values['spc'][1]) for _, values in effective_runs(node, ctx)
                           if 'spc' in values and re.fullmatch(r'[+-]?\d+', values['spc'][0]) and int(values['spc'][0]) >= 150]
                if spacing:
                    value, source = max(spacing)
                    add(findings, 'long_heading_wide_spacing', number, ident, spacing=value, inherited_from=source, severity='warning')
            if ident != title_id and ident not in nav_ids:
                body.extend(text for text in relevant if len(text) >= 5)
        for hit in page['findings']:
            if hit['kind'] == 'variable_font_bold':
                findings.append(dict(hit, severity='warning'))
        content = role not in {'cover', 'toc', 'chapter', 'section', 'ending', 'closing', 'blank'}
        if content and navigator:
            if (previous and previous[0] + 1 == number and previous[1]['kind'] == navigator['kind'] and
                    previous[1]['labels'] != navigator['labels']):
                add(findings, 'consecutive_navigation_mismatch', number, slot_ids=[slot['shape_id'] for slot in navigator['slots']],
                    previous_slide=previous[0], previous_labels=previous[1]['labels'], current_labels=navigator['labels'], severity='warning')
            previous = number, navigator
        else:
            previous = None
        if content:
            figures = [asset for asset in page['pictures'] if len(asset['path']) == 1 and asset['area_fraction'] >= .095]
            if len(figures) >= 2 and not any(QUANTITATIVE.search(text) for text in body):
                add(findings, 'two_large_figures_without_quantitative_reading', number,
                    shape_ids=[asset['shape_id'] for asset in figures], severity='warning')
            if (not figures and not inventory.get('charts') and not inventory.get('tables')
                    and len(body) <= 1 and sum(map(len, body)) < 38 and (navigator or academic)):
                add(findings, 'low_density_single_point', number, title_id or None, body_units=len(body), severity='warning')
    return findings


def audit(path, target_minutes=None, *, academic=False):
    if target_minutes is not None and (not w.finite_number(target_minutes) or target_minutes <= 0):
        raise ValueError('Target minutes must be positive')
    path = Path(path).resolve()
    report = scan(w.entries(path), w.refs(path), deep=True, target_minutes=target_minutes)
    report['findings'].extend(academic_findings(path, strict=academic))
    return {'source': str(path), 'source_sha256': w.sha(path), 'review': 'static_heuristics',
            'manual_checklist': CHECKLIST, **report}


def markdown(report):
    descriptions = {
        'academic_internal_note': '残留内部稿件注脚',
        'academic_placeholder': '残留学术模板占位词',
        'long_heading_wide_spacing': '长标题字距异常',
        'variable_font_bold': '可变字体和粗体组合需确认',
        'consecutive_navigation_mismatch': '相邻正文页导航词条不一致',
        'two_large_figures_without_quantitative_reading': '多图未配定量解读',
        'low_density_single_point': '正文页只有一个短要点',
        'speaker_notes_pacing': '备注预计超时',
        'potential_text_overflow': '文字可能超出框高',
        'potential_text_width_overflow': '未折行文字可能超出框宽',
        'potential_sibling_overlap': '溢出的文字可能遮挡下方对象',
        'anchor_drift': '主标题位置偏离正文页基准',
        'small_body_text': '正文疑似过小',
        'font_size_fragmentation': '正文明显使用多级字号',
        'excessive_srgb_colors': '页面存在多种硬编码颜色',
        'repeated_card_layout': '连续正文页出现同位置卡片',
        'sparse_two_image_layout': '双图均分且配文较少，复核对照价值',
        'low_resolution_image': '图片有效分辨率偏低',
        'aspect_ratio_distortion': '图片疑似拉伸',
        'stale_placeholder_text': '疑似残留占位词',
    }
    labels = {
        '内容与逻辑': {'speaker_notes_pacing'},
        '视觉与排版': {'potential_text_overflow', 'potential_text_width_overflow', 'potential_sibling_overlap', 'anchor_drift', 'small_body_text',
                   'font_size_fragmentation', 'excessive_srgb_colors', 'repeated_card_layout', 'sparse_two_image_layout'},
        '图片与图表': {'low_resolution_image', 'aspect_ratio_distortion'},
        '工程与交付': {'stale_placeholder_text'},
    }
    lines = ['# SlideFit 静态审计', '', '静态结果用于定位待复核项。实际观感以 PowerPoint 渲染为准。']
    for section, note in CHECKLIST.items():
        lines.extend(['', f'## {section}', '', note, ''])
        findings = [item for item in report['findings'] if item['kind'] in labels[section]]
        if not findings:
            lines.append('本项没有触发静态规则。')
        for item in findings:
            location = f"第 {item['slide']} 页 " if 'slide' in item else ''
            ident = f"对象 {item['shape_id']} " if 'shape_id' in item else ''
            kind = item['kind']
            detail = ''
            if 'estimated_height_pt' in item:
                detail = f"（预计 {item['estimated_height_pt']} pt，框内 {item['available_height_pt']} pt）"
            elif 'estimated_width_pt' in item:
                detail = f"（预计 {item['estimated_width_pt']} pt，框内 {item['available_width_pt']} pt）"
            elif 'effective_dpi' in item:
                detail = f"（{item['effective_dpi']} DPI）"
            elif 'other_shape_id' in item:
                detail = f"（检查下方对象 {item['other_shape_id']}）"
            lines.append(f"- {location}{ident}{descriptions[kind]}{detail}")
    return '\n'.join(lines) + '\n'
