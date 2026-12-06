#!/usr/bin/env python3
"""Reviewed template-page semantics and observation-based visual acceptance."""
import argparse
import math
import re
from collections import Counter
from itertools import combinations
from io import BytesIO
from pathlib import Path
from statistics import median
from PIL import Image, ImageChops
from zipfile import ZipFile
import workbench as w
from recommend import load_primary
from layout import verified_render

PATTERNS = {
    'hero-explanation': '一张主图与一组解释，主次明确',
    'overview-detail': '完整总览与同一来源的局部细节对应',
    'equal-comparison': '同尺度、同口径的并列比较',
    'image-sequence': '按实验或时间顺序组织图片',
    'evidence-takeaway': '主证据与一句受支持结论',
    'native-process': '原生步骤、关系与必要图例',
    'title-led': '标题或章节判断承担主要视觉',
    'native-data': '原生图表或表格承担主要论证',
}
VISUAL_FAMILIES = {'single-figure-analysis', 'paired-evidence', 'multi-evidence',
                   'process', 'native-data', 'key-numbers', 'text-led'}
REVIEW_CHECKS = ('focus_matches_plan', 'image_text_relationship', 'readable_at_projection',
                 'template_identity_preserved', 'no_tiny_body_text', 'evidence_complete', 'no_unintended_overlap')
GUIDE_CLEARANCE_PT = 5
MAX_GUIDE_MOVE_PT = 18
PROJECTION_BODY_PT_AT_540 = 16


def nonempty(v):
    return isinstance(v, str) and bool(v.strip())


def render_for(source, folder, *, required_pages=None):
    with ZipFile(source) as package:
        size = w.xml(package.read('ppt/presentation.xml')).find(f'{{{w.P}}}sldSz')
    return verified_render(folder, w.sha(source), {'cx': int(size.get('cx')), 'cy': int(size.get('cy'))}, len(w.refs(source)),
                           required_pages=required_pages)


def catalog(analysis, previews, labels, output):
    if Path(output).exists(): raise ValueError('Use a new catalog path')
    primary = load_primary(analysis)
    render_for(primary['path'], previews)
    labels = w.read_json(labels)
    if labels.get('source_sha256') != primary['sha256']:
        raise ValueError('Stale page labels')
    if labels.get('render_report_sha256') != w.sha(Path(previews) / 'render-report.json'):
        raise ValueError('Page labels were not reviewed against this exact render report')
    annotations = {}
    for label in labels.get('pages', []):
        n = label.get('slide')
        if type(n) is not int or not 1 <= n <= len(primary['slides']) or n in annotations:
            raise ValueError('Page labels need distinct existing slide numbers')
        if not isinstance(label.get('pattern'), str) or label['pattern'] not in PATTERNS:
            raise ValueError('Unknown composition pattern')
        if not nonempty(label.get('purpose')) or not nonempty(label.get('review_note')):
            raise ValueError('Reviewed pages need purpose and visual review note')
        if 'layout_group' in label and not nonempty(label['layout_group']):
            raise ValueError('Reviewed layout_group must be a nonempty string')
        if 'page_role' in label and label['page_role'] not in ('cover', 'toc', 'chapter', 'content', 'ending'):
            raise ValueError('Reviewed page_role must be cover, toc, chapter, content or ending')
        uses = label.get('uses', [])
        if not isinstance(uses, list) or any(not nonempty(use) for use in uses) or len(set(uses)) != len(uses):
            raise ValueError('Page uses must be distinct nonempty labels')
        objects = {o['shape_id'] for o in primary['slides'][n - 1]['objects']}
        ids = label.get('primary_shapes')
        if not isinstance(ids, list) or not ids or any(not isinstance(i, str) or i not in objects for i in ids):
            raise ValueError('Primary shapes must exist on the source page')
        annotations[n] = label
    pages = []
    for slide in primary['slides']:
        n = slide['slide_index']
        pages.append({'slide': n, 'reviewed': n in annotations,
                      'semantics': annotations.get(n), 'slots': slide['slots'],
                      'preview': str(Path(previews).resolve() / f'slide-{n:03d}.png')})
    result = {'schema': 'ppt-slidefit-page-design.v1', 'source_pptx': primary['path'],
              'source_sha256': primary['sha256'], 'previews': str(Path(previews).resolve()),
              'render_report_sha256': w.sha(Path(previews) / 'render-report.json'), 'pages': pages}
    w.write_json(output, result)
    return result


def verify_catalog(path):
    result = w.read_json(path)
    for field in ('source_pptx', 'previews'):
        result[field] = str((Path(path).resolve().parent / result[field]).resolve())
    for page in result['pages']:
        page['preview'] = str((Path(path).resolve().parent / page['preview']).resolve())
    if result.get('schema') != 'ppt-slidefit-page-design.v1' or w.sha(result['source_pptx']) != result['source_sha256']:
        raise ValueError('Stale template page catalog')
    if w.sha(Path(result['previews']) / 'render-report.json') != result['render_report_sha256']:
        raise ValueError('Changed template render report')
    render_for(result['source_pptx'], result['previews'])
    return result


def visible_picture_bounds(source, by_slide):
    from native_review import picture_bytes

    package = w.entries(source)
    result = {}
    for ref in w.refs(source):
        nodes = w.objects(w.xml(package[ref.part_name]))
        for obj in by_slide.get(ref.index, []):
            ident = obj['shape_id']
            shape = nodes.get(ident)
            if obj['type'] != 13 or shape is None:
                continue
            fill = shape.find(f'{{{w.P}}}blipFill')
            xf = shape.find(f'{{{w.P}}}spPr/{{{w.A}}}xfrm')
            if fill is None or xf is None or xf.get('flipH') in ('1', 'true') or xf.get('flipV') in ('1', 'true'):
                continue
            boxes = fill.xpath('./a:srcRect | ./a:stretch/a:fillRect', namespaces=w.NS)
            if any(box.get(side, '0') not in ('0', '0.0') for box in boxes for side in ('l', 't', 'r', 'b')):
                continue
            try:
                with Image.open(BytesIO(picture_bytes(package, ref.part_name, shape))) as image:
                    if image.format != 'PNG' or 'A' not in image.getbands():
                        continue
                    limits = image.getchannel('A').getbbox()
                    if not limits or limits == (0, 0, image.width, image.height):
                        continue
                    left, top, right, bottom = limits
                    base = obj['box_points']
                    result[(ref.index, ident)] = {
                        'x': base['x'] + base['cx'] * left / image.width,
                        'y': base['y'] + base['cy'] * top / image.height,
                        'cx': base['cx'] * (right - left) / image.width,
                        'cy': base['cy'] * (bottom - top) / image.height,
                    }
            except (KeyError, IndexError, StopIteration, OSError):
                continue
    return result


def template_guides(source, canvas, by_slide):
    """Recognize wide, thin, visible rules near page edges."""
    width, height = (canvas[k] / 12700 for k in ('width', 'height'))
    package = w.entries(source)
    result = {}
    for ref in w.refs(source):
        root = w.xml(package[ref.part_name])
        shapes = w.objects(root)
        for obj in by_slide.get(ref.index, []):
            box = obj['box_points']
            if (len(obj.get('path', [])) != 1 or obj['type'] not in (1, 9)
                    or obj['text_bounds_status'] != 'no_text' or box['cx'] < width * .55
                    or box['cy'] > 12):
                continue
            y = box['y'] + box['cy'] / 2
            edge = 'header' if y <= height * .18 else 'footer' if y >= height * .8 else None
            if edge is None:
                continue
            node = shapes.get(obj['shape_id'])
            if node is None or node.xpath('./*/p:cNvPr[@hidden="1" or @hidden="true"]', namespaces=w.NS):
                continue
            props = node.find(f'{{{w.P}}}spPr')
            geom = props.find(f'{{{w.A}}}prstGeom') if props is not None else None
            if geom is None or geom.get('prst') not in ('rect', 'roundRect', 'line', 'straightConnector1'):
                continue
            line = props.find(f'{{{w.A}}}ln')
            has_fill = any(props.find(f'{{{w.A}}}{tag}') is not None for tag in ('solidFill', 'gradFill', 'pattFill'))
            has_stroke = line is not None and line.find(f'{{{w.A}}}noFill') is None
            if not (has_fill or has_stroke):
                continue
            stroke = int(line.get('w', '12700')) / 25400 if has_stroke else 0
            result.setdefault(ref.index, []).append((obj['shape_id'], edge, {
                **box, 'y': box['y'] - stroke, 'cy': box['cy'] + stroke * 2,
            }))
    return result


def guide_findings(slide, texts, guides):
    for obj in texts:
        bounds = obj['text_bounds_points']
        bottom = bounds['y'] + bounds['cy']
        for ident, edge, box in guides:
            horizontal = min(bounds['x'] + bounds['cx'], box['x'] + box['cx']) - max(bounds['x'], box['x'])
            guide_bottom = box['y'] + box['cy']
            gap = max(box['y'] - bottom, bounds['y'] - guide_bottom)
            if horizontal <= 0 or gap >= GUIDE_CLEARANCE_PT:
                continue
            yield {'slide': slide, 'kind': 'text_near_template_guide', 'shape_ids': [obj['shape_id'], ident],
                   'edge': edge, 'gap_pt': round(gap, 3), 'required_gap_pt': GUIDE_CLEARANCE_PT,
                   'bounds_points': [bounds, box]}


def pixel_occupancy(image):
    image = image.convert('RGB')
    image.thumbnail((640, 360), Image.Resampling.LANCZOS)
    width, height = image.size
    pixels = image.get_flattened_data() if hasattr(image, 'get_flattened_data') else list(image.getdata())
    edge = [pixels[y*width+x] for y in range(0, height, 3) for x in (0, width-1)]
    edge += [pixels[y*width+x] for x in range(0, width, 3) for y in (0, height-1)]
    estimate = tuple(median(pixel[channel] for pixel in edge) for channel in range(3))
    modal = Counter(edge).most_common(1)[0][0]
    background = modal if max(abs(a-b) for a, b in zip(estimate, modal)) > 28 else estimate
    distances = [max(abs(a-b) for a, b in zip(pixel, background)) for pixel in pixels]
    flags = [value > 27 for value in distances]
    rows = [sum(flags[y*width:(y+1)*width]) for y in range(height)]
    cols = [sum(flags[x::width]) for x in range(width)]
    ys = [y for y, count in enumerate(rows) if count >= max(2, width*.012)]
    xs = [x for x, count in enumerate(cols) if count >= max(2, height*.012)]
    left, right, top, bottom = ((xs[0]/width, 1-(xs[-1]+1)/width, ys[0]/height, 1-(ys[-1]+1)/height)
                                if xs and ys else (.5, .5, .5, .5))
    interior_gap = 0.0
    if ys and ys[-1] > ys[0]:
        thresh_row = max(2, width * .012)
        run = max_run = 0
        for y in range(ys[0], ys[-1] + 1):
            if rows[y] < thresh_row:
                run += 1
                if run > max_run:
                    max_run = run
            else:
                run = 0
        interior_gap = max_run / height
    directions = []
    if min(left, right) > .20:
        directions.append('left_right_empty')
    elif max(left, right) > .30:
        directions.append('left_empty' if left > right else 'right_empty')
    if bottom > .30:
        directions.append('bottom_empty')
    if top > .30:
        directions.append('top_empty')
    if interior_gap > .24:
        directions.append('interior_horizontal_gap')
    return {'ink_ratio': round(sum(flags)/(width*height), 4),
            'content_bbox_ratio': round((1-left-right)*(1-top-bottom), 4),
            'interior_gap_ratio': round(interior_gap, 4),
            'max_empty_band_ratio': round(max(left, right, top, bottom, interior_gap), 4),
            'empty_bands': dict(zip(('left', 'right', 'top', 'bottom'), (round(value, 4) for value in (left, right, top, bottom)))),
            'empty_directions': directions, 'background_rgb': [round(channel) for channel in background]}


def visual_occupancy_report(previews_dir, slide_roles=None, *, slides=None, sidebar_edges=None, picture_frames=(), canvas=None):
    metrics, candidates, frame_metrics = [], [], []
    frames = {}
    for item in picture_frames:
        frames.setdefault(item['slide'], []).append(item)
    for path in sorted(Path(previews_dir).glob('slide-*.png')):
        match = re.fullmatch(r'slide-(\d+)\.png', path.name)
        if match is None:
            continue
        number = int(match[1])
        role = (slide_roles or {}).get(number, (slide_roles or {}).get(str(number), 'content'))
        if (slides is not None and number not in slides or
                role in {'cover', 'agenda', 'toc', 'section', 'transition', 'chapter', 'ending', 'closing', 'blank'}):
            continue
        with Image.open(path) as image:
            width, height = image.size
            edge = (sidebar_edges or {}).get(number, .035)
            bounds = (round(width*edge), round(height*.115), round(width*.97), round(height*.95))
            page = {'slide': number, 'body_box_px': bounds, **pixel_occupancy(image.crop(bounds))}
            metrics.append(page)
            if page['content_bbox_ratio'] < .55 or page['empty_directions']:
                candidates.append({**page, 'kind': 'visual_whitespace', 'scope': 'body', 'severity': 'warning'})
            if canvas is None:
                continue
            for item in frames.get(number, []):
                frame, picture = item['frame_box_points'], item['picture_box_points']
                left = frame['x'] + frame['cx']*.035
                right = frame['x'] + frame['cx']*.965
                top, bottom = frame['y'] + frame['cy']*.025, frame['y'] + frame['cy']*.975
                if item['frame_shape_id'] != item['shape_id']:
                    top, bottom = max(top, picture['y']), min(bottom, picture['y']+picture['cy'])
                box = (max(0, round(left*width/canvas['cx'])), max(0, round(top*height/canvas['cy'])),
                       min(width, round(right*width/canvas['cx'])), min(height, round(bottom*height/canvas['cy'])))
                if box[2]-box[0] < 10 or box[3]-box[1] < 10:
                    continue
                region = pixel_occupancy(image.crop(box))
                evidence = {'slide': number, 'scope': 'picture_frame', 'shape_id': item['shape_id'],
                            'frame_shape_id': item['frame_shape_id'], 'frame_box_px': box, **region}
                frame_metrics.append(evidence)
                if item['underfilled'] and (region['empty_directions'] or region['content_bbox_ratio'] < .55):
                    candidates.append({**evidence, 'kind': 'visual_whitespace', 'severity': 'warning'})
    return {'pages': metrics, 'whitespace_candidates': candidates, 'picture_frames': frame_metrics}


def geometry_report(render, source=None, *, previews=None, slide_roles=None):
    by_slide, unverified = {}, []
    for obj in render.get('object_metrics', []):
        if obj.get('coordinate_space') == 'slide_points':
            by_slide.setdefault(obj['slide'], []).append(obj)
        if obj['text_bounds_status'] not in ('available', 'no_text') or (
                obj['coordinate_space'] != 'slide_points' and obj['text_bounds_status'] != 'no_text'):
            unverified.append({'slide': obj['slide'], 'shape_id': obj['shape_id']})
    picture_bounds = visible_picture_bounds(source, by_slide) if source is not None else {}
    guides = template_guides(source, render['canvas_emu'], by_slide) if source is not None and 'canvas_emu' in render else {}
    candidates = []
    guide_issues = []
    small_text = []
    height = render.get('canvas_emu', {}).get('height', 6858000) / 12700
    floor = round(PROJECTION_BODY_PT_AT_540 * height / 540, 1)
    for number, objects in by_slide.items():
        texts = [o for o in objects if o['text_bounds_status'] == 'available']
        guide_issues.extend(guide_findings(number, texts, guides.get(number, [])))
        for obj in texts:
            y = obj['text_bounds_points']['y']
            small = [r for r in obj.get('font_runs', []) if 0 < r['points'] < floor]
            if height * .16 <= y < height * .91 and sum(r['characters'] for r in small) >= 8:
                small_text.append({'slide': number, 'kind': 'small_projected_text',
                                   'shape_id': obj['shape_id'], 'minimum_points': round(min(r['points'] for r in small), 1),
                                   'reference_floor_points': floor})
        media = [o for o in objects if o['type'] in (11, 13, 19)]
        pairs = [(a, b, 'text_text') for a, b in combinations(texts, 2)]
        pairs.extend((a, b, 'text_media') for a in texts for b in media if a['shape_id'] != b['shape_id'])
        for a, b, kind in pairs:
            first = a['text_bounds_points']
            second = (b['text_bounds_points'] if kind == 'text_text'
                      else picture_bounds.get((number, b['shape_id']), b['box_points']))
            width = min(first['x'] + first['cx'], second['x'] + second['cx']) - max(first['x'], second['x'])
            height = min(first['y'] + first['cy'], second['y'] + second['cy']) - max(first['y'], second['y'])
            if width <= 3 or height <= 3:
                continue
            area = width * height
            first_area = first['cx'] * first['cy']
            second_area = second['cx'] * second['cy']
            if kind == 'text_media' and area >= .96 * first_area and second_area >= 6 * first_area:
                # Common intentional overlays: a small label inside a large photo or background.
                continue
            if area >= .08 * min(first_area, second_area):
                candidates.append({'slide': number, 'kind': kind, 'shape_ids': [a['shape_id'], b['shape_id']],
                                   'bounds_points': [first, second], 'intersection_points': [round(width, 2), round(height, 2)]})
    static = {'findings': [], 'body_occupancy': [], 'slide_roles': slide_roles or {}}
    pixels = {'pages': [], 'whitespace_candidates': [], 'picture_frames': []}
    target = render.get('rendered_slides', list(range(1, render['slides'] + 1)))
    canvas = None
    sidebars = {}
    if source is not None and previews is not None:
        from deck_audit import points, scan
        package, refs = w.entries(source), w.refs(source)
        static = scan(package, refs, deep=True, slide_roles=slide_roles, occupancy_only=True, selected=set(target))
        canvas = points({'cx': render['canvas_emu']['width'], 'cy': render['canvas_emu']['height']})
        sidebars = {row['slide']: min(.26, row['sidebar_right']+.018) for row in static['body_occupancy'] if row['sidebar_right']}
    static_findings = [item for item in static['findings'] if item['kind'] in {'picture_box_underfilled', 'low_canvas_occupancy'}]
    if previews is not None:
        pixels = visual_occupancy_report(previews, static['slide_roles'], slides=set(target), sidebar_edges=sidebars,
                                         picture_frames=static.get('picture_frames', ()),
                                         canvas=canvas)
    return {'source_sha256': render['source_sha256'], 'slides': render['slides'],
            'rendered_slides': render.get('rendered_slides', list(range(1, render['slides'] + 1))),
            'overlap_candidates': candidates, 'guide_clearance_issues': guide_issues,
            'small_text_candidates': small_text,
            'occupancy_findings': static_findings, 'body_occupancy': static['body_occupancy'],
            'visual_occupancy': pixels['pages'], 'visual_picture_frames': pixels['picture_frames'],
            'whitespace_candidates': pixels['whitespace_candidates'],
            'unverified_text_coordinates': unverified,
            'powerpoint_flags': [i for i in render.get('issues', []) if i['kind'] == 'possible_text_overflow'],
            'visual_review_required': True}


def guide_move_plan(source, render, slide, shape_id, guide_id):
    """Plan one explicitly selected, small text move; the caller re-renders before accepting."""
    result = geometry_report(render, source)
    matches = [item for item in result['guide_clearance_issues']
               if item['slide'] == slide and item['shape_ids'] == [shape_id, guide_id]]
    if len(matches) != 1:
        raise ValueError('The selected text and guide need one measurable clearance issue')
    issue = matches[0]
    text, guide = issue['bounds_points']
    wanted = GUIDE_CLEARANCE_PT + 1
    delta = (guide['y'] - wanted - text['y'] - text['cy'] if issue['edge'] == 'footer'
             else guide['y'] + guide['cy'] + wanted - text['y'])
    if abs(delta) > MAX_GUIDE_MOVE_PT:
        raise ValueError('Clearance requires a larger change; select a better slot or rework the page')
    ref = w.refs(source)[slide - 1]
    root = w.xml(w.entries(source)[ref.part_name])
    node = w.objects(root)[shape_id]
    xf = node.find(f'{{{w.P}}}spPr/{{{w.A}}}xfrm')
    off = xf.find(f'{{{w.A}}}off') if xf is not None else None
    if node.tag != f'{{{w.P}}}sp' or node.getparent().tag != f'{{{w.P}}}spTree' or off is None:
        raise ValueError('Select a top-level text shape with explicit coordinates')
    if root.find(f'{{{w.P}}}timing') is not None or root.xpath(
            './p:cSld/p:spTree//a:stCxn[@id=$id] | ./p:cSld/p:spTree//a:endCxn[@id=$id]',
            namespaces=w.NS, id=shape_id):
        raise ValueError('Review movement and animation dependencies manually on this page')
    metrics = [obj for obj in render['object_metrics'] if obj['slide'] == slide
               and obj['coordinate_space'] == 'slide_points' and len(obj.get('path', [])) == 1]
    target = next(obj for obj in metrics if obj['shape_id'] == shape_id)
    box = target['box_points']
    height = render['canvas_emu']['height'] / 12700
    if not 0 <= box['y'] + delta <= height - box['cy']:
        raise ValueError('Move would place the text box outside the slide')
    moved = {**text, 'y': text['y'] + delta}
    for obj in metrics:
        if obj['shape_id'] in (shape_id, guide_id):
            continue
        other = obj.get('text_bounds_points') or (obj['box_points'] if obj['type'] in (11, 13, 19) else None)
        if other and overlap_area(moved, other) > overlap_area(text, other) + 1:
            raise ValueError(f'Move increases overlap with shape {obj["shape_id"]}; review the layout')
    y = int(off.get('y')) + round(delta * 12700)
    return {'source_sha256': render['source_sha256'],
            'shapes': [{'slide': slide, 'shape_id': shape_id, 'box': {'y': y}}]}


def overlap_area(a, b):
    return math.prod(max(0, min(a[k] + a[s], b[k] + b[s]) - max(a[k], b[k]))
                     for k, s in (('x', 'cx'), ('y', 'cy')))


def compare_text_fit(candidates, slide, shape_id):
    """Compare separately rendered variants of a known output text box in preference order."""
    results = []
    for source, previews in candidates:
        render = render_for(source, previews, required_pages={slide})
        matches = [obj for obj in render.get('object_metrics', []) if obj['slide'] == slide
                   and obj['shape_id'] == shape_id and obj['coordinate_space'] == 'slide_points'
                   and obj['text_bounds_status'] == 'available' and obj.get('available_text_size_points')]
        if len(matches) != 1:
            results.append({'source': str(Path(source).resolve()), 'fits': False, 'issues': ['measurement_unavailable']})
            continue
        obj = matches[0]
        bounds, available = obj['text_bounds_points'], obj['available_text_size_points']
        room = {key: round(available[key] - bounds[key], 3) for key in ('cx', 'cy')}
        geometry = geometry_report(render, source)
        issues = ['text_exceeds_frame'] if min(room.values()) < -2 else []
        for key in ('overlap_candidates', 'guide_clearance_issues'):
            issues.extend(issue['kind'] for issue in geometry[key] if issue['slide'] == slide
                          and shape_id in issue['shape_ids'])
        results.append({'source': str(Path(source).resolve()), 'source_sha256': render['source_sha256'],
                        'preview': str((Path(previews) / f'slide-{slide:03d}.png').resolve()),
                        'fits': not issues, 'remaining_text_space_pt': room, 'issues': sorted(set(issues))})
    preferred = next((item['source'] for item in results if item['fits']), None)
    return {'slide': slide, 'shape_id': shape_id, 'candidates': results,
            'first_measured_fit': preferred, 'visual_review_required': True}


def rhythm_issues(pages):
    issues, run = [], []
    last_key = None
    for page in [*sorted(pages, key=lambda p: p['slide']), None]:
        key = None
        if page is not None:
            kind = page.get('page_kind')
            if kind not in ('cover', 'section', 'content', 'closing', 'appendix'):
                raise ValueError('Visual observations require page_kind')
            if kind == 'content':
                layout, density = page.get('layout_group'), page.get('density')
                if not nonempty(layout) or density not in ('low', 'appropriate', 'overloaded') or type(page.get('two_half_images')) is not bool:
                    raise ValueError('Content observations require layout_group, density and two_half_images')
                key = ' '.join(layout.split()).casefold()
                if density == 'low':
                    issues.append({'slide': page['slide'], 'kind': 'low_density_two_half_images' if page['two_half_images'] else 'low_content_density'})
                elif density == 'overloaded':
                    issues.append({'slide': page['slide'], 'kind': 'overloaded_content'})
        if key != last_key or key is None:
            if len(run) >= 3:
                rationale = run[0].get('series_rationale')
                aligned_series = (nonempty(rationale) and all(
                    p.get('series_rationale') == rationale
                    and p['density'] == 'appropriate' for p in run))
                if not aligned_series:
                    issues.append({'slides': [p['slide'] for p in run], 'kind': 'repeated_layout', 'layout_group': last_key})
            run = []
        if key is not None:
            run.append(page)
        last_key = key
    issues.extend(concentrated_rhythm(pages))
    return issues


def concentrated_rhythm(pages):
    """Catch visually equivalent body pages even when interleaved or mirrored."""
    body = []
    emitted, issues = set(), []
    for page in sorted(pages, key=lambda row: row['slide']):
        if page.get('page_kind') != 'content':
            body.clear()
            continue
        body.append(page)
        window = body[-5:]
        if len(window) < 5:
            continue
        families = {}
        for member in window:
            label = member.get('visual_family')
            if nonempty(label):
                families.setdefault(label.strip().casefold(), []).append(member)
        for label, members in families.items():
            if len(members) < 3:
                continue
            ids = tuple(member['slide'] for member in members)
            if ids in emitted:
                continue
            emitted.add(ids)
            reason = members[0].get('series_rationale')
            if not nonempty(reason) or any(m.get('series_rationale') != reason or m.get('density') != 'appropriate'
                                          for m in members):
                issues.append({'kind': 'concentrated_visual_family', 'slides': list(ids), 'layout_group': label})
    return issues


REVISION_ACTIONS = {
    'picture_box_underfilled': '保持原图不裁证据：上下双子图拆成左右各半宽，或换匹配图形比例的原生图框。',
    'low_canvas_occupancy': '检查正文真实留白；优先把同一结论的证据、定量解释和边界放在一起，不填装饰。',
    'visual_whitespace': '核查标出的实渲空白位置，匹配图框比例、放大主图、换高密度网格版式或合并相邻页；严禁靠底边新增孤立句子拉大包围盒过检。',
    'low_content_density': '信息充分性不足：能进一页就进一页。与同论点前后页试合并，或换高承载复合原页补足定量对照、口径与结论。',
    'low_density_two_half_images': '禁止纯双大图水页：能进一页就进一页，同屏补足量化指标、差异解读与边界；仍需双图时共用图例并放大证据。',
    'overloaded_content': '信息必要性不足：保留主结论、核心差值与主证据，删掉重复复述与套话或将次要推导转附录，不靠缩字硬塞。',
    'repeated_layout': '核对这些页是否共享同尺度或读法。其他内容调整主图、图文比例或阅读顺序。',
    'concentrated_visual_family': '检查间隔复用或镜像后仍同构的几页。优先把相同论点和证据合页，换成真正适合内容的阅读方式。',
    'small_projected_text': '在实际放映画面查看小字。先提炼文字或换框，正文不要缩成注脚。',
    'text_text': '检查两个文本的可见边界，精简重叠文字或调整原框位置。',
    'text_media': '保护主图可读范围，把相交文字移到图外或换用适配原页。',
    'possible_text_overflow': '查看实际渲染，先精简换行或换框，仍有需要再局部调整字号。',
    'text_near_template_guide': '将文字移出原生分隔线或页脚区域，重渲并复测间距。',
}


def revision_actions(issues, geometry):
    findings = [*issues, *geometry['overlap_candidates'], *geometry['powerpoint_flags'], *geometry.get('small_text_candidates', []),
                *geometry.get('occupancy_findings', []), *geometry.get('whitespace_candidates', [])]
    result = []
    for issue in findings:
        action = REVISION_ACTIONS.get(issue['kind'])
        if action:
            address = {k: issue[k] for k in ('kind', 'slide', 'slides', 'shape_id', 'shape_ids') if k in issue}
            result.append(dict(address, action=action))
    return result


def review(source, previews, storyboard, observations):
    render = render_for(source, previews)
    board = w.read_json(storyboard)
    obs = w.read_json(observations)
    expected = {'source_sha256': w.sha(source), 'storyboard_sha256': w.sha(storyboard),
                'render_report_sha256': w.sha(Path(previews) / 'render-report.json')}
    if any(obs.get(k) != v for k, v in expected.items()):
        raise ValueError('Visual observations are not bound to this deck, render and storyboard')
    pages = obs.get('pages')
    count = render['slides']
    if (not isinstance(pages, list) or len(board['pages']) != count or len(pages) != count
            or any(not isinstance(p, dict) or type(p.get('slide')) is not int for p in pages)
            or sorted(p['slide'] for p in pages) != list(range(1, count + 1))):
        raise ValueError('Every rendered page needs exactly one observation')
    issues = []
    for page in pages:
        if (not nonempty(page.get('planned_takeaway'))
                or page.get('planned_takeaway') != board['pages'][page['slide'] - 1].get('takeaway')
                or not nonempty(page.get('note'))):
            raise ValueError('Review must quote the planned takeaway and record observed evidence')
        checks = page.get('checks')
        if not isinstance(checks, dict) or set(checks) != set(REVIEW_CHECKS) or any(type(v) is not bool for v in checks.values()):
            raise ValueError('Review requires all explicit boolean checks')
        issues.extend({'slide': page['slide'], 'kind': k, 'note': page['note']} for k, v in checks.items() if not v)
    issues.extend(rhythm_issues(pages))
    geometry = geometry_report(render, source, previews=previews, slide_roles=declared_roles(board['pages']))
    issues.extend(geometry['guide_clearance_issues'])
    return {**expected, 'passed': not issues, 'pages': count, 'issues': issues,
            'geometry': geometry, 'revision_actions': revision_actions(issues, geometry),
            'review_basis': 'model_or_human_observations_of_bound_renders',
            'limits': 'Pixel heuristics identify empty regions, not scientific completeness or animation playback.'}


def declared_roles(pages):
    return {index: page.get('page_role') or page.get('role') or page.get('layout_role')
            for index, page in enumerate(pages, 1) if isinstance(page, dict)}


def verify_revision(baseline, candidate, before_dir, after_dir, *, changed_slides=(),
                    page_map=None, expected_text=()):
    """Bind a scoped revision to its exact input and compare preserved pages."""
    source_pages = w.refs(baseline)
    output_pages = w.refs(candidate)
    if page_map is None:
        if len(source_pages) != len(output_pages):
            raise ValueError('A page map is required when the revision changes the page count')
        if any(type(page) is not int or not 1 <= page <= len(output_pages) for page in changed_slides):
            raise ValueError('Changed page outside the candidate')
        page_map = [None if i in changed_slides else i for i in range(1, len(output_pages) + 1)]
    elif changed_slides:
        raise ValueError('Use either a page map or changed page numbers')
    if (not isinstance(page_map, list) or len(page_map) != len(output_pages)
            or any(page is not None and (type(page) is not int or not 1 <= page <= len(source_pages))
                   for page in page_map)):
        raise ValueError('Page map must have one entry per output page: a source page number or null')
    before = render_for(baseline, before_dir)
    after = render_for(candidate, after_dir)
    if before['renderer'] != after['renderer']:
        raise ValueError('Compare previews made with the same renderer')
    issues = []
    compared = []
    for number, source_page in enumerate(page_map, 1):
        if source_page is None:
            continue
        b = Path(before_dir) / f'slide-{source_page:03d}.png'
        a = Path(after_dir) / f'slide-{number:03d}.png'
        if before['slide_images'][b.name] != after['slide_images'][a.name]:
            with Image.open(b) as old, Image.open(a) as new:
                if old.size != new.size:
                    issues.append({'kind': 'different_render_size', 'before_slide': source_page, 'slide': number})
                else:
                    bounds = ImageChops.difference(old.convert('RGB'), new.convert('RGB')).getbbox()
                    if bounds:
                        issues.append({'kind': 'unplanned_visual_difference', 'before_slide': source_page,
                                       'slide': number, 'difference_bbox_pixels': list(bounds)})
        compared.append({'before_slide': source_page, 'slide': number})
    with ZipFile(candidate) as package:
        for page, phrase in expected_text:
            if not 1 <= page <= len(output_pages) or not phrase.strip():
                raise ValueError('Expected text requires a valid output page and non-empty phrase')
            root = w.xml(package.read(output_pages[page - 1].part_name))
            paragraphs = [''.join(p.xpath('.//a:t/text()', namespaces=w.NS))
                          for p in root.xpath('//a:p', namespaces=w.NS)]
            if not any(phrase in paragraph for paragraph in paragraphs):
                issues.append({'kind': 'missing_expected_text', 'slide': page, 'text': phrase})
    return {'passed': not issues, 'issues': issues, 'baseline': str(Path(baseline).resolve()),
            'baseline_sha256': before['source_sha256'], 'candidate': str(Path(candidate).resolve()),
            'candidate_sha256': after['source_sha256'],
            'before_render_report_sha256': w.sha(Path(before_dir) / 'render-report.json'),
            'after_render_report_sha256': w.sha(Path(after_dir) / 'render-report.json'),
            'compared_pages': compared, 'expected_text_checks': len(expected_text),
            'changed_pages_for_visual_review': [i for i, j in enumerate(page_map, 1) if j is None],
            'limits': 'Compares static rendered pixels and specified native text; edited pages need visual review and animation playback is separate.'}


FIGURE_CHECKS = ('edges', 'legend', 'axes_and_units', 'readable_at_display_size')


def verify_delivery(source, previews, brief, evidence, design, observations, *, pdf=None):
    """Check the final research brief and recorded visual observations against the delivered file."""
    from profile import validate

    render = render_for(source, previews)
    source_hash = render['source_sha256']
    receipt_path = Path(previews) / 'render-report.json'
    receipt_hash = w.sha(receipt_path)
    observed = w.read_json(observations)
    required_hashes = {'source_sha256': source_hash, 'render_report_sha256': receipt_hash,
                       'content_brief_sha256': w.sha(brief), 'evidence_manifest_sha256': w.sha(evidence),
                       'design_brief_sha256': w.sha(design)}
    if any(observed.get(k) != v for k, v in required_hashes.items()):
        raise ValueError('Delivery observations are stale for this deck, render or research inputs')
    if pdf is not None and w.sha(pdf) != render.get('pdf_export', {}).get('sha256'):
        raise ValueError('PDF is not bound to this PowerPoint render; export it again')

    profile = validate(brief, evidence, design)
    messages = w.read_json(brief)['messages']
    pages = observed.get('pages', [])
    count = render['slides']
    if (len(messages) != count or not isinstance(pages, list) or len(pages) != count
            or any(not isinstance(page, dict) or type(page.get('slide')) is not int or page['slide'] != i
                   for i, page in enumerate(pages, 1))):
        raise ValueError('Research messages and observations must follow final slide order')

    issues = []
    figures = 0
    assets = {item['id'] for item in w.read_json(evidence)['items'] if item.get('kind') in
              {'figure', 'image', 'table', 'screenshot'}}
    with ZipFile(source) as package:
        for i, (page, msg, ref) in enumerate(zip(pages, messages, w.refs(source)), 1):
            nodes = w.objects(w.xml(package.read(ref.part_name)))
            shape = nodes.get(str(page.get('title_shape_id')))
            paragraphs = shape.xpath('./p:txBody/a:p', namespaces=w.NS) if shape is not None else []
            title = ' '.join(''.join(para.xpath('.//a:t/text()', namespaces=w.NS)) for para in paragraphs)
            expected = msg.get('title')
            if not nonempty(expected) or title.split() != expected.split():
                issues.append({'slide': i, 'kind': 'title_mismatch', 'expected': expected, 'actual': title})
            narrative = msg.get('narrative')
            if not isinstance(narrative, dict) or not all(
                    nonempty(narrative.get(k)) for k in ('question', 'answer', 'evidence_basis', 'transition')):
                issues.append({'slide': i, 'kind': 'narrative_review_incomplete'})
            required = set(msg.get('evidence_ids', [])) & assets
            seen = set()
            records = page.get('figures', [])
            if not isinstance(records, list) or not all(isinstance(figure, dict) for figure in records):
                raise ValueError(f'Slide {i} figure observations must be a list of objects')
            for figure in records:
                ident = figure.get('evidence_id')
                ids = figure.get('picture_ids')
                note = figure.get('note')
                checks = figure.get('checks')
                if not isinstance(ident, str) or ident in seen or ident not in required or not isinstance(ids, list) or not ids:
                    issues.append({'slide': i, 'kind': 'invalid_figure_binding', 'evidence_id': ident})
                    continue
                seen.add(ident)
                if len({str(n) for n in ids}) != len(ids) or any(
                        str(n) not in nodes or w.blip_fill_node(nodes[str(n)]) is None for n in ids):
                    issues.append({'slide': i, 'kind': 'missing_figure_objects', 'evidence_id': ident})
                if (not nonempty(note) or not isinstance(checks, dict) or set(checks) != set(FIGURE_CHECKS)
                        or any(checks[key] not in ('pass', 'not_applicable') for key in FIGURE_CHECKS)
                        or checks['edges'] != 'pass' or checks['readable_at_display_size'] != 'pass'):
                    issues.append({'slide': i, 'kind': 'figure_review_incomplete', 'evidence_id': ident})
                figures += 1
            for ident in sorted(required - seen):
                issues.append({'slide': i, 'kind': 'missing_figure_review', 'evidence_id': ident})

    passed = profile['profile'] == 'research' and profile['passed'] and not issues
    return {'passed': passed, 'source': str(Path(source).resolve()), **required_hashes,
            'observations_sha256': w.sha(observations), 'pages': count, 'figure_reviews': figures,
            'pdf': {'path': str(Path(pdf).resolve()), 'sha256': w.sha(pdf)} if pdf is not None else None,
            'issues': issues, 'profile_audit': profile,
            'limits': 'Binds recorded human or model observations to the rendered slides; does not judge visuals or scientific claims automatically.'}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    p = sub.add_parser('catalog'); p.add_argument('analysis'); p.add_argument('--previews', required=True); p.add_argument('--labels', required=True); p.add_argument('-o', '--output', required=True)
    p = sub.add_parser('review'); p.add_argument('source'); p.add_argument('--previews', required=True); p.add_argument('--storyboard', required=True); p.add_argument('--observations', required=True); p.add_argument('-o', '--output', required=True)
    p = sub.add_parser('geometry'); p.add_argument('source'); p.add_argument('--previews', required=True); p.add_argument('-o', '--output', required=True)
    p = sub.add_parser('guide-plan'); p.add_argument('source'); p.add_argument('--previews', required=True); p.add_argument('--slide', type=int, required=True); p.add_argument('--text-id', required=True); p.add_argument('--guide-id', required=True); p.add_argument('-o', '--output', required=True)
    p = sub.add_parser('text-fit'); p.add_argument('--candidate', nargs=2, action='append', required=True, metavar=('PPTX', 'PREVIEWS')); p.add_argument('--slide', type=int, required=True); p.add_argument('--text-id', required=True); p.add_argument('-o', '--output', required=True)
    p = sub.add_parser('verify-revision')
    p.add_argument('baseline'); p.add_argument('candidate')
    p.add_argument('--before', required=True); p.add_argument('--after', required=True)
    scope = p.add_mutually_exclusive_group()
    scope.add_argument('--changed-slide', action='append', type=int, default=[])
    scope.add_argument('--page-map')
    p.add_argument('--expect-text', nargs=2, action='append', default=[], metavar=('PAGE', 'TEXT'))
    p.add_argument('-o', '--output', required=True)
    p = sub.add_parser('verify-delivery')
    p.add_argument('source')
    p.add_argument('--previews', required=True)
    p.add_argument('--brief', required=True)
    p.add_argument('--evidence', required=True)
    p.add_argument('--design', required=True)
    p.add_argument('--observations', required=True)
    p.add_argument('--pdf')
    p.add_argument('-o', '--output', required=True)
    args = parser.parse_args()
    if args.command == 'catalog':
        r = catalog(args.analysis, args.previews, args.labels, args.output)
        print('Page catalog created; unlabelled pages remain inventory')
    elif args.command == 'geometry':
        report = geometry_report(render_for(args.source, args.previews, required_pages=set()), args.source, previews=args.previews)
        w.write_json(args.output, report)
        print('Overlap candidates:', len(report['overlap_candidates']))
        print('Template guide clearance issues:', len(report['guide_clearance_issues']))
    elif args.command == 'guide-plan':
        report = render_for(args.source, args.previews, required_pages={args.slide})
        w.write_new_json(args.output, guide_move_plan(args.source, report, args.slide, args.text_id, args.guide_id))
    elif args.command == 'verify-revision':
        report = verify_revision(args.baseline, args.candidate, args.before, args.after,
                                 changed_slides=args.changed_slide,
                                 page_map=w.read_json(args.page_map) if args.page_map else None,
                                 expected_text=[(int(page), text) for page, text in args.expect_text])
        w.write_new_json(args.output, report)
        print('Revision scope passed:', report['passed'])
        raise SystemExit(0 if report['passed'] else 1)
    elif args.command == 'verify-delivery':
        report = verify_delivery(args.source, args.previews, args.brief, args.evidence, args.design,
                                 args.observations, pdf=args.pdf)
        w.write_new_json(args.output, report)
        print('Delivery verification passed:', report['passed'])
        raise SystemExit(0 if report['passed'] else 1)
    elif args.command == 'text-fit':
        w.write_new_json(args.output, compare_text_fit(args.candidate, args.slide, args.text_id))
    else:
        r = review(args.source, args.previews, args.storyboard, args.observations)
        w.write_json(args.output, r); print('Visual review passed:', r['passed'])
        raise SystemExit(0 if r['passed'] else 1)
