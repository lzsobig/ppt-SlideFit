"""Inventory an unregistered PPTX without claiming visual or semantic approval."""
from __future__ import annotations

from collections import Counter, defaultdict
import copy
import hashlib
from pathlib import Path
import re
import unicodedata

import workbench as w
from layout import find_placeholder, package_scene, placeholder_key, relationship_target

SCHEMA = 'ppt-slidefit-template-portrait.v1'
BRAND_NAME = re.compile(r'校徽|院徽|标志|徽标|校标|\blogo\b|\bcrest\b|\bemblem\b', re.I)
VARIABLE_FONT = re.compile(r'(?:[-_ ]VF|\bVariable)(?:\.tt[fc]|\b)|\[[a-z, ]+\]\.ttf', re.I)
DEDICATION = re.compile(r'^(?:谢谢(?:大家|各位(?:老师)?)?|感谢(?:聆听|观看|各位老师)|汇报(?:完毕|结束)(?:[，, ]*(?:恳请|敬请)?批评指正)?|thank(?:s| you)(?: for listening)?|q\s*&\s*a)[！!。.!\s]*$', re.I)
CONTENTS = re.compile(r'^(?:目录|汇报提纲|contents|agenda|outline)$', re.I)
SECTION = re.compile(r'^(?:第[一二三四五六七八九十0-9]+[章节部分]|(?:part|chapter|section)\s*\d+\b)', re.I)
BENIGN_EXT = {'useLocalDpi', 'creationId', 'compatExt', 'decorative', 'hiddenLine', 'hiddenEffects', 'hiddenFill'}


def clean(text):
    return ' '.join(unicodedata.normalize('NFKC', text).split())


def box_fraction(box, canvas):
    return {axis: box[axis] / canvas['c' + axis[-1]] for axis in ('x', 'y', 'cx', 'cy')}


def presentation_context(package, part):
    layout = relationship_target(package, part, 'slideLayout')
    master = relationship_target(package, layout, 'slideMaster') if layout else None
    return ([(name, w.xml(package[name])) for name in (layout, master) if name in package],
            w.xml(package['ppt/presentation.xml']))


def effective_runs(node, context):
    ancestors, presentation = context
    key = placeholder_key(node)
    placeholder_type = key[1] if key else None
    matches = [(part, item) for part, root in ancestors if key for item in [find_placeholder(root, key)] if item is not None]
    if matches and placeholder_type in {None, 'obj'}:
        candidate = placeholder_key(matches[0][1])
        if candidate:
            placeholder_type = candidate[1]
    style = ('titleStyle' if placeholder_type in ('title', 'ctrTitle') else
             'bodyStyle' if placeholder_type in ('body', 'obj', 'subTitle') else 'otherStyle')
    for paragraph in node.xpath('./p:txBody/a:p', namespaces=w.NS):
        props = paragraph.find('a:pPr', w.NS)
        raw_level = props.get('lvl', '0') if props is not None else '0'
        level = min(9, int(raw_level) + 1) if raw_level.isdecimal() else 1
        level_path = f'a:lvl{level}pPr/a:defRPr'
        defaults = [('slide', paragraph.find('a:pPr/a:defRPr', w.NS)),
                    ('slide', node.find(f'p:txBody/a:lstStyle/{level_path}', w.NS))]
        for part, shape in matches:
            defaults.extend([(part, shape.find(f'p:txBody/a:lstStyle/{level_path}', w.NS)),
                             (part, shape.find('p:txBody/a:p/a:pPr/a:defRPr', w.NS))])
        for part, root in reversed(ancestors):
            if root.tag == f'{{{w.P}}}sldMaster':
                defaults.append((part, root.find(f'p:txStyles/p:{style}/{level_path}', w.NS)))
        defaults.append(('ppt/presentation.xml', presentation.find(f'p:defaultTextStyle/{level_path}', w.NS)))
        for run in paragraph.xpath('./a:r[a:t]|./a:fld[a:t]', namespaces=w.NS):
            layers = [('slide', run.find('a:rPr', w.NS)), *defaults]
            attr = {}
            for source, layer in layers:
                if layer is None:
                    continue
                for name in ('sz', 'spc', 'b'):
                    if name in layer.attrib:
                        attr.setdefault(name, (layer.get(name), source))
                for channel in ('latin', 'ea', 'cs'):
                    font = layer.find(f'a:{channel}', w.NS)
                    if font is not None and font.get('typeface'):
                        attr.setdefault(channel, (font.get('typeface'), source))
            yield run, attr


def shape_findings(node, context):
    findings = []
    spacing = set()
    fonts = set()
    for _, attrs in effective_runs(node, context):
        value, source = attrs.get('spc', ('0', 'slide'))
        if re.fullmatch(r'[+-]?\d+', value) and int(value) >= 150:
            spacing.add((int(value), source))
        if attrs.get('b', (None,))[0] in {'1', 'true'}:
            fonts.update(item for channel in ('latin', 'ea', 'cs') if (item := attrs.get(channel))
                         and VARIABLE_FONT.search(item[0]))
    findings.extend(dict(kind='wide_letter_spacing', spacing=value, source=source)
                    for value, source in sorted(spacing))
    findings.extend(dict(kind='variable_font_bold', font=value, source=source)
                    for value, source in sorted(fonts))
    extensions = set()
    for ext in node.xpath('./*/a:extLst/a:ext | ./p:spPr//a:extLst/a:ext | ./a:graphic/a:graphicData//a:extLst/a:ext', namespaces=w.NS):
        kinds = {w.X.QName(child).localname for child in ext if isinstance(child.tag, str)}
        if kinds - BENIGN_EXT:
            extensions.update((ext.get('uri', ''), kind) for kind in kinds - BENIGN_EXT)
    findings.extend(dict(kind='extension_editability_review', extension_uri=uri, extension=kind)
                    for uri, kind in sorted(extensions))
    return findings


def color_key(node):
    name = w.X.QName(node).localname
    return (name, node.get('val') or node.get('lastClr') or '')


def navigation_style(node):
    return {
        'text_colors': sorted(set(map(color_key, node.xpath('./p:txBody//a:solidFill/*', namespaces=w.NS)))),
        'fill_colors': sorted(set(map(color_key, node.xpath('./p:spPr/a:solidFill/*', namespaces=w.NS)))),
        'bold': bool(node.xpath('./p:txBody//a:rPr[@b="1" or @b="true"] | ./p:txBody//a:defRPr[@b="1" or @b="true"]', namespaces=w.NS)),
    }


def navigation_candidates(records, nodes, canvas):
    buckets = defaultdict(list)
    for item in records:
        text = clean(item['text'])
        if not item['box_emu'] or not 1 < len(text) <= 24:
            continue
        box = box_fraction(item['box_emu'], canvas)
        if not .012 <= box['cy'] <= .105:
            continue
        node = nodes[item['shape_id']]
        info = dict(shape_id=item['shape_id'], text=text, box=box, style=navigation_style(node))
        if box['x'] + box['cx'] <= .25:
            buckets['sidebar'].append(info)
        if box['y'] + box['cy'] <= .19 and box['cx'] <= .27:
            buckets['topbar'].append(info)
    results = {}
    for kind, items in buckets.items():
        axis, cross = ('y', 'x') if kind == 'sidebar' else ('x', 'y')
        alignments = []
        for anchor in items:
            center = anchor['box'][cross] + anchor['box']['c' + cross] / 2
            aligned = [candidate for candidate in items if abs(candidate['box'][cross] - anchor['box'][cross]) <= .034
                       or abs(candidate['box'][cross] + candidate['box']['c' + cross] / 2 - center) <= .034]
            sequence = []
            for candidate in sorted(aligned, key=lambda row: row['box'][axis]):
                if not sequence or (candidate['text'] != sequence[-1]['text'] and
                                    candidate['box'][axis] - sequence[-1]['box'][axis] >= .028):
                    sequence.append(candidate)
            if len(sequence) >= 3 and len({row['text'] for row in sequence}) == len(sequence):
                alignments.append(sequence)
        if alignments:
            results[kind] = max(alignments, key=len)
    return results


def style_code(item):
    style = item['style']
    return tuple(style['text_colors']), tuple(style['fill_colors']), style['bold']


def resolve_navigation(candidates):
    results = {}
    for page, sets in candidates.items():
        for kind, items in sets.items():
            labels = {item['text'] for item in items}
            comparable = [other[kind] for other_page, other in candidates.items() if other_page != page and kind in other
                          and len(labels & {row['text'] for row in other[kind]}) >= 2]
            if not comparable:
                continue
            frequency = Counter(map(style_code, items))
            outliers = [index for index, item in enumerate(items) if frequency[style_code(item)] == 1]
            filled = [index for index, item in enumerate(items) if item['style']['fill_colors']]
            active = (filled[0] if len(filled) == 1 else
                      outliers[0] if len(frequency) == 2 and len(outliers) == 1 else None)
            for index, item in enumerate(items):
                item['highlighted'] = None if active is None else index == active
            result = dict(kind=kind, slots=items, active_index=active,
                          labels=[item['text'] for item in items], corroborating_pages=len(comparable))
            if page not in results or len(items) > len(results[page]['slots']):
                results[page] = result
    return results


def navigation_indicator(nav, records, canvas):
    active = nav['active_index']
    if active is None:
        return None
    axis, cross = ('y', 'x') if nav['kind'] == 'sidebar' else ('x', 'y')
    target = nav['slots'][active]['box']
    center = target[axis] + target['c' + axis] / 2
    matches = []
    for item in records:
        if item['parent_id'] or item['type'] not in {'sp', 'grpSp'} or not item['box_emu'] or item['text'].strip():
            continue
        box = box_fraction(item['box_emu'], canvas)
        boundary = min(abs(box[cross] - target[cross] - target['c' + cross]),
                       abs(box[cross] + box['c' + cross] - target[cross]))
        if (.002 <= box['c' + cross] <= .024 and .55 <= box['c' + axis] / target['c' + axis] <= 1.5
                and boundary <= .012 and abs(box[axis] + box['c' + axis] / 2 - center) <= .025):
            matches.append(item['shape_id'])
    return matches[0] if len(matches) == 1 else None


def vector_fingerprint(node):
    snapshot = copy.deepcopy(node)
    transform = snapshot.find('p:grpSpPr/a:xfrm/a:off', w.NS)
    if transform is not None:
        transform.attrib.update({'x': '0', 'y': '0'})
    for nv in snapshot.xpath('.//p:cNvPr', namespaces=w.NS):
        for name in ('id', 'name', 'descr', 'title'):
            nv.attrib.pop(name, None)
    for ext in snapshot.xpath('.//a:extLst|.//p:extLst', namespaces=w.NS):
        ext.getparent().remove(ext)
    return hashlib.sha256(w.X.tostring(snapshot, method='c14n', exclusive=True)).hexdigest()


def brand_signature(package, part, node, item, canvas):
    if not item['box_emu'] or item['parent_id'] or item['type'] not in {'pic', 'grpSp'}:
        return None
    box = box_fraction(item['box_emu'], canvas)
    name = ' '.join(node.xpath('./*/p:cNvPr/@name | ./*/p:cNvPr/@descr | ./*/p:cNvPr/@title', namespaces=w.NS))
    named = bool(BRAND_NAME.search(name))
    near_edge = (box['x'] <= .12 or box['x'] + box['cx'] >= .88 or box['y'] <= .13 or box['y'] + box['cy'] >= .87)
    if not near_edge or not (0 < box['cx'] <= .28 and 0 < box['cy'] <= .32) or box['cx'] * box['cy'] < .0006:
        return None
    raw = item['box_emu']
    if not named and not .45 <= raw['cx'] / raw['cy'] <= 2.5:
        return None
    if item['type'] == 'pic':
        from native_review import picture_bytes

        payload = picture_bytes(package, part, node)
        return ('picture', hashlib.sha256(payload).hexdigest(), named) if payload else None
    leaves = node.xpath('.//p:sp | .//p:cxnSp', namespaces=w.NS)
    text = clean(' '.join(node.xpath('.//a:t/text()', namespaces=w.NS)))
    if (not leaves or node.xpath('.//p:pic|.//p:graphicFrame', namespaces=w.NS)
            or (not named and (len(leaves) < 2 or len(text) > 28))):
        return None
    return 'vector_group', vector_fingerprint(node), named


def infer_role(inventory, slots, navigation, frames, index, count):
    texts = [clean(slot.get('text') or '') for slot in slots]
    summary = clean(inventory.get('text_summary') or '')
    sample = texts[0] if texts and texts[0] else summary
    if any(DEDICATION.fullmatch(text) for text in [*texts, summary]) and not navigation:
        return 'ending', 'acknowledgement'
    if any(CONTENTS.fullmatch(text) for text in [*texts, summary]):
        return 'toc', 'contents_label'
    if index == 1 and (len(slots) <= 5 or inventory.get('page_type') == 'cover_candidate'):
        return 'cover', 'opening_title'
    if not navigation and (SECTION.match(sample) or (not frames and 1 <= len(slots) <= 2 and len(summary) < 60)):
        return 'chapter', 'sparse_title'
    if not slots and not frames:
        return 'blank', 'no_editable_content'
    return 'content', 'native_objects'


def profile_package(package, refs, inventories=None):
    from recommend import capacity

    scene = package_scene(package, refs)
    canvas = scene['canvas_emu']
    scans, navs, brands = {}, {}, defaultdict(list)
    for page in scene['slides']:
        number, part = page['slide'], page['part']
        root = w.xml(package[part]); nodes = w.objects(root)
        records = [item for item in page['objects'] if item['shape_id'] in nodes and not
                   nodes[item['shape_id']].xpath('ancestor-or-self::*[*/p:cNvPr[@hidden="1" or @hidden="true"]]', namespaces=w.NS)]
        ctx = presentation_context(package, part)
        navs[number] = navigation_candidates(records, nodes, canvas)
        warnings = []
        for item in records:
            ident = item['shape_id']; node = nodes[ident]
            warnings.extend(dict(slide=number, shape_id=ident, object_path=item['path'], **row)
                            for row in shape_findings(node, ctx))
            signature = brand_signature(package, part, node, item, canvas)
            if signature:
                kind, digest, named = signature
                brands[kind, digest].append(dict(slide=number, shape_id=ident, kind=kind,
                                                named=named, box_emu=item['box_emu']))
        scans[number] = dict(records=records, warnings=warnings,
                             text_ids={item['shape_id'] for item in records if item['text'].strip()
                                       or placeholder_key(nodes[item['shape_id']]) is not None and item['type'] == 'sp'})
    navigation = resolve_navigation(navs)
    by_page = defaultdict(list)
    groups = []
    for (kind, digest), hits in brands.items():
        count = len({hit['slide'] for hit in hits})
        if count < 2:
            continue
        group = dict(kind=kind, fingerprint=digest, slide_count=count, occurrences=hits)
        groups.append(group)
        for hit in hits:
            by_page[hit['slide']].append(dict(hit, fingerprint=digest, slide_count=count))
    pages = []
    for number, scan in scans.items():
        inventory = (inventories or {}).get(number, {})
        nav = navigation.get(number)
        if nav:
            nav['indicator_shape_id'] = navigation_indicator(nav, scan['records'], canvas)
        nav_ids = {slot['shape_id'] for slot in nav['slots']} if nav else set()
        brand_ids = {item['shape_id'] for item in by_page[number]}
        slots = [slot for slot in inventory.get('slots', []) if
                 str(slot.get('shape_id') or slot['slot_id'].rsplit('_sh', 1)[-1]) in scan['text_ids'] - nav_ids]
        frames = [dict(shape_id=item['shape_id'], path=item['path'], box_emu=item['box_emu'],
                       aspect_ratio=round(item['box_emu']['cx'] / item['box_emu']['cy'], 4),
                       area_fraction=round(item['box_emu']['cx'] * item['box_emu']['cy'] / (canvas['cx'] * canvas['cy']), 4))
                  for item in scan['records'] if item['image'] and item['box_emu'] and item['shape_id'] not in brand_ids
                  and min(item['box_emu']['cy'], item['box_emu']['cx']) > 0]
        frames.sort(key=lambda frame: -frame['area_fraction'])
        role, reason = infer_role(inventory, slots, nav, frames, number, len(scans))
        textual = [slot for slot in slots if clean(slot.get('text') or '')]
        title = (max(textual, key=lambda slot: slot.get('text_metrics', {}).get('font_size_px') or 0, default=None)
                 if role in {'cover', 'ending'} else None)
        title = title or next((slot for slot in slots if slot.get('role') == 'title_candidate'), None)
        pages.append(dict(slide=number, role=role, role_reason=reason, reviewed=False, navigation=nav,
                          title_slot=title['slot_id'] if title else None,
                          brand_candidates=by_page[number], pictures=frames, main_image=frames[0] if frames else None,
                          text_capacity=[dict(slot_id=slot['slot_id'], shape_id=str(slot.get('shape_id') or slot['slot_id'].rsplit('_sh', 1)[-1]),
                                              paragraph_count=slot.get('paragraph_count'), visual_units=capacity(slot)) for slot in slots],
                          findings=scan['warnings']))
    return dict(canvas_emu=canvas, pages=pages, brand_groups=groups)


def inspect(source):
    source = Path(source).resolve()
    inventory = w.analyze(source)
    portrait = profile_package(w.entries(source), w.refs(source), {slide['slide_index']: slide for slide in inventory['slides']})
    return {**inventory, 'schema': SCHEMA, **portrait,
            'review_required': 'Inspect inferred roles, brand candidates, navigation and text capacity on the rendered template before applying edits.'}
