"""Apply and verify opt-in, template-bound deck-wide visual consistency."""
from __future__ import annotations

import copy
import hashlib
import io
from pathlib import Path
import posixpath
import re

from PIL import Image, ImageOps

import template_portrait as portrait
import typography
import workbench as w


def prepare(package, refs, plan, plan_dir):
    config = plan.get('consistency')
    if config is None:
        return [None] * len(plan['slides'])
    if not isinstance(config, dict) or set(config) - {'navigation', 'brand', 'typography'}:
        raise ValueError('Unknown deck consistency setting')
    pages = portrait.profile_package(package, refs)['pages']
    nav, brands, fonts = config.get('navigation'), config.get('brand', []), config.get('typography')
    if nav is not None:
        labels, active = nav['labels'], nav['active_by_slide']
        if (not isinstance(labels, list) or not 3 <= len(labels) <= 12
                or any(not isinstance(x, str) or not x or portrait.clean(x) != x for x in labels)
                or len(set(labels)) != len(labels) or len(active) != len(plan['slides'])
                or any(x is not None and (type(x) is not int or not 0 <= x < len(labels)) for x in active)):
            raise ValueError('Navigation needs unique plain labels and a zero-based active index or null for each output page')
    font_names = {'latin_font', 'ea_font'}
    if fonts is not None and (not isinstance(fonts, dict) or not font_names <= set(fonts)
            or set(fonts) - font_names - {'color_overrides'}
            or any(not isinstance(fonts[key], str) or not fonts[key].strip() or portrait.VARIABLE_FONT.search(fonts[key])
                   for key in font_names)):
        raise ValueError('Typography needs explicit static latin_font and ea_font families')
    colors = {}
    for override in fonts.get('color_overrides', []) if fonts else ():
        page, shape, rgb = override['slide'], str(override['shape_id']), override['rgb']
        if (type(page) is not int or not 1 <= page <= len(plan['slides']) or (page, shape) in colors
                or not re.fullmatch('[0-9a-fA-F]{6}', rgb)):
            raise ValueError('Text color overrides need a unique output slide, shape ID and six-digit RGB')
        colors[page, shape] = rgb.upper()
    result = []
    matched = set()
    for index, item in enumerate(plan['slides'], 1):
        page = pages[int(item['source_slide']) - 1]
        part = refs[int(item['source_slide']) - 1].part_name
        root = w.xml(package[part]); nodes = w.objects(root)
        work = dict(nav=None, brand={}, fonts={key: fonts[key] for key in font_names} if fonts else None,
                    colors={shape: rgb for (slide, shape), rgb in colors.items() if slide == index})
        brand_members = set()
        if nav is not None and active[index - 1] is not None:
            detected = page['navigation']
            if detected is None or len(detected['slots']) != len(labels) or detected['active_index'] is None:
                raise ValueError(f'Output slide {index}: compatible native navigation with one visible highlight is required')
            work['nav'] = dict(ids=[slot['shape_id'] for slot in detected['slots']], labels=labels,
                               source_active=detected['active_index'], active=active[index - 1])
            if detected['indicator_shape_id']:
                axis = 'y' if detected['kind'] == 'sidebar' else 'x'
                positions = [slot['box'][axis] + slot['box']['c' + axis] / 2 for slot in detected['slots']]
                canvas_axis = 'cy' if axis == 'y' else 'cx'
                extent = int(w.xml(package['ppt/presentation.xml']).find('p:sldSz', w.NS).get(canvas_axis))
                work['nav']['indicator'] = (detected['indicator_shape_id'], axis,
                                            round((positions[active[index - 1]] - positions[detected['active_index']]) * extent))
        for number, rule in enumerate(brands):
            if 'pages' in rule and index not in rule['pages']:
                continue
            targets = [hit['shape_id'] for hit in page['brand_candidates'] if hit['fingerprint'] == rule.get('fingerprint')]
            targets.extend(str(target['shape_id']) for target in rule.get('targets', []) if target['slide'] == index)
            for ident in dict.fromkeys(targets):
                node = nodes.get(ident)
                if ident in work['brand'] or node is None or node.getparent().tag != f'{{{w.P}}}spTree' or node.tag not in {f'{{{w.P}}}pic', f'{{{w.P}}}grpSp'}:
                    raise ValueError(f'Output slide {index}: brand target {ident} is ambiguous, missing or not a top-level bitmap/vector group')
                if node.tag == f'{{{w.P}}}grpSp' and node.xpath('.//p:pic|.//p:graphicFrame|.//a:hlinkClick|.//a:t[normalize-space()]', namespaces=w.NS):
                    raise ValueError(f'Output slide {index}: brand group {ident} has native text, embedded objects or links')
                ids = {ident, *node.xpath('.//p:cNvPr/@id', namespaces=w.NS)}
                brand_members.update(ids)
                if ids.intersection(root.xpath('.//p:timing//@spid | .//a:stCxn/@id | .//a:endCxn/@id', namespaces=w.NS)):
                    raise ValueError(f'Output slide {index}: connected/animated brand cannot be replaced')
                path = (Path(plan_dir) / rule['image']).resolve()
                checksum = rule.get('image_sha256', '')
                if not re.fullmatch('[0-9a-f]{64}', checksum) or w.sha(path) != checksum:
                    raise ValueError('Brand image must be bound to the current SHA-256')
                work['brand'][ident] = dict(path=path, digest=checksum, vector=node.tag == f'{{{w.P}}}grpSp')
                matched.add(number)
        targets = brand_members | set(work['nav']['ids'] if work['nav'] else [])
        if work['nav'] and work['nav'].get('indicator'):
            targets.add(work['nav']['indicator'][0])
        for field in ('replacements', 'image_edits'):
            for edit in item.get(field, []):
                ident = str(edit.get('shape_id') or edit.get('slot_id', '').rsplit('_sh', 1)[-1])
                if ident in targets:
                    raise ValueError(f'Output slide {index}: shape {ident} has two edit instructions')
        if targets.intersection(map(str, item.get('remove_shapes', []))):
            raise ValueError(f'Output slide {index}: a consistency target is also marked for removal')
        for ident in work['colors']:
            if (ident in targets or ident in map(str, item.get('remove_shapes', [])) or ident not in nodes
                    or not nodes[ident].xpath('./p:txBody//a:r/a:t', namespaces=w.NS)):
                raise ValueError(f'Output slide {index}: color override {ident} needs an ordinary, retained text shape')
        result.append(work)
    if len(matched) != len(brands):
        raise ValueError('One or more configured brand selectors did not match an output slide')
    return result


def run_style(node):
    paragraph = node.xpath('./p:txBody/a:p[a:r/a:t]', namespaces=w.NS)[0]
    level = paragraph.find('a:pPr', w.NS)
    level = int(level.get('lvl', '0')) + 1 if level is not None else 1
    properties = [*paragraph.xpath('./a:r[a:t]/a:rPr', namespaces=w.NS), paragraph.find('a:pPr/a:defRPr', w.NS),
                  node.find(f'p:txBody/a:lstStyle/a:lvl{level}pPr/a:defRPr', w.NS),
                  node.find('p:txBody/a:lstStyle/a:defPPr/a:defRPr', w.NS)]
    properties = [row for row in properties if row is not None]
    fill = next((row.find('a:solidFill', w.NS) for row in properties if row.find('a:solidFill', w.NS) is not None), None)
    if fill is None:
        fill = w.X.Element(f'{{{w.A}}}solidFill')
        theme = node.xpath('./p:style/a:fontRef/*', namespaces=w.NS)
        fill.append(copy.deepcopy(theme[0]) if theme else w.X.Element(f'{{{w.A}}}schemeClr', val='tx1'))
    return (next((row.get('b') for row in properties if row.get('b') is not None), '0'),
            next((row.get('sz') for row in properties if row.get('sz') is not None), None), copy.deepcopy(fill))


def set_text_fill(prop, fill):
    for element in prop.xpath('./a:noFill|./a:solidFill|./a:gradFill|./a:blipFill|./a:pattFill|./a:grpFill', namespaces=w.NS):
        prop.remove(element)
    prop.insert(int(prop.find('a:ln', w.NS) is not None), copy.deepcopy(fill))


def set_navigation_style(node, appearance, text_style):
    old = node.find('p:spPr', w.NS)
    updated = copy.deepcopy(appearance)
    prior_transform = old.find('a:xfrm', w.NS)
    incoming_transform = updated.find('a:xfrm', w.NS)
    if incoming_transform is not None:
        updated.remove(incoming_transform)
    if prior_transform is not None:
        updated.insert(0, copy.deepcopy(prior_transform))
    node.replace(old, updated)
    bold, size, fill = text_style
    for paragraph in node.xpath('./p:txBody/a:p', namespaces=w.NS):
        props = [typography.child(typography.child(paragraph, 'pPr', first=True), 'defRPr')]
        props.extend(typography.child(run, 'rPr', first=True) for run in paragraph.xpath('./a:r[a:t]', namespaces=w.NS))
        for prop in props:
            prop.set('b', bold)
            if size is not None:
                prop.set('sz', size)
            set_text_fill(prop, fill)


def indicator_offset(node):
    offsets = node.xpath('./p:grpSpPr/a:xfrm/a:off | ./p:spPr/a:xfrm/a:off', namespaces=w.NS)
    return offsets[0] if len(offsets) == 1 else None


def apply_navigation(root, nav):
    nodes = w.objects(root)
    old, new = nav['source_active'], nav['active']
    if old != new:
        first, second = [nodes[nav['ids'][index]] for index in (old, new)]
        if any(node.find('p:spPr', w.NS) is None or node.xpath('./p:spPr//@r:embed|./p:spPr//@r:link', namespaces=w.NS)
               for node in (first, second)):
            raise ValueError('Unsupported navigation highlight styling')
        normal, highlighted = [copy.deepcopy(node.find('p:spPr', w.NS)) for node in (second, first)]
        ordinary_text, highlight_text = run_style(second), run_style(first)
        set_navigation_style(first, normal, ordinary_text)
        set_navigation_style(second, highlighted, highlight_text)
        if nav.get('indicator'):
            ident, axis, shift = nav['indicator']
            offset = indicator_offset(nodes[ident])
            if offset is None:
                raise ValueError('Unsupported navigation indicator geometry')
            offset.set(axis, str(int(offset.get(axis)) + shift))
    for ident, label in zip(nav['ids'], nav['labels']):
        node = nodes[ident]
        runs = node.xpath('./p:txBody/a:p/a:r/a:t', namespaces=w.NS)
        if not runs or node.xpath('./p:txBody//a:fld', namespaces=w.NS):
            raise ValueError('Navigation label is not normal native text')
        w.replace_text(node, {'node_texts': [label, *([''] * (len(runs) - 1))]})


def vector_picture(package, part, node, ident, image):
    xf = node.find('p:grpSpPr/a:xfrm', w.NS)
    if xf is None or xf.get('rot', '0') != '0' or any(xf.get(key, '0') not in {'0', 'false'} for key in ('flipH', 'flipV')):
        raise ValueError('Brand group needs an unrotated, unflipped frame')
    pic = w.X.Element(f'{{{w.P}}}pic')
    nonvisual = w.X.SubElement(pic, f'{{{w.P}}}nvPicPr')
    w.X.SubElement(nonvisual, f'{{{w.P}}}cNvPr', id=ident, name='SlideFit brand')
    w.X.SubElement(nonvisual, f'{{{w.P}}}cNvPicPr')
    w.X.SubElement(nonvisual, f'{{{w.P}}}nvPr')
    fill = w.X.SubElement(pic, f'{{{w.P}}}blipFill')
    blip = w.X.SubElement(fill, f'{{{w.A}}}blip')
    w.X.SubElement(w.X.SubElement(fill, f'{{{w.A}}}stretch'), f'{{{w.A}}}fillRect')
    props = w.X.SubElement(pic, f'{{{w.P}}}spPr')
    transform = w.X.SubElement(props, f'{{{w.A}}}xfrm')
    for name in ('off', 'ext'):
        child = xf.find(f'a:{name}', w.NS)
        if child is None:
            raise ValueError('Brand group frame is incomplete')
        transform.append(copy.deepcopy(child))
    w.X.SubElement(w.X.SubElement(props, f'{{{w.A}}}prstGeom', prst='rect'), f'{{{w.A}}}avLst')
    with Image.open(image) as opened:
        if getattr(opened, 'is_animated', False):
            raise ValueError('Animated brand image is not supported')
        bitmap = w.contain_picture(pic, ImageOps.exif_transpose(opened).convert('RGBA'), 'transparent')
    buffer = io.BytesIO(); bitmap.save(buffer, format='PNG'); payload = buffer.getvalue()
    media = 'ppt/media/slidefit_brand_' + hashlib.sha256(payload).hexdigest() + '.png'
    relpart = w.rels_name(part); rels = w.xml(package[relpart]); used = {row.get('Id') for row in rels}
    rid = next(f'rIdSlideFitBrand{counter}' for counter in range(1, len(used) + 2) if f'rIdSlideFitBrand{counter}' not in used)
    w.X.SubElement(rels, f'{{{w.REL}}}Relationship', Id=rid, Type=w.R + '/image',
                   Target=posixpath.relpath(media, posixpath.dirname(part)))
    blip.set(f'{{{w.R}}}embed', rid)
    node.getparent().replace(node, pic)
    package[media] = payload; package[relpart] = w.dump_xml(rels)
    types = w.xml(package['[Content_Types].xml'])
    if not any(row.get('Extension', '').lower() == 'png' for row in types):
        w.X.SubElement(types, f'{{{w.CT}}}Default', Extension='png', ContentType='image/png')
        package['[Content_Types].xml'] = w.dump_xml(types)


def apply_page(package, part, root, rule, source_slide):
    if rule is None:
        return
    if rule['nav']:
        apply_navigation(root, rule['nav'])
    for ident, brand in rule['brand'].items():
        if w.sha(brand['path']) != brand['digest']:
            raise ValueError('Brand image changed before apply')
        if brand['vector']:
            vector_picture(package, part, w.objects(root)[ident], ident, brand['path'])
        else:
            w.replace_image(package, part, root, dict(shape_id=ident, _source_slide=source_slide,
                            path=str(brand['path']), image_sha256=brand['digest'], fit='contain'), brand['path'].parent)
    if rule['fonts']:
        context = portrait.presentation_context(package, part)
        for ident, node in w.objects(root).items():
            attrs = [values for _, values in portrait.effective_runs(node, context)]
            if not attrs:
                continue
            normalize = dict(rule['fonts'])
            if any(re.fullmatch(r'[+-]?\d+', values.get('spc', ('0',))[0]) and
                   int(values.get('spc', ('0',))[0]) >= 150 for values in attrs):
                normalize['spacing'] = 0
            typography.style_shape(node, normalize)
            if ident in rule['colors']:
                fill = w.X.Element(f'{{{w.A}}}solidFill')
                w.X.SubElement(fill, f'{{{w.A}}}srgbClr', val=rule['colors'][ident])
                for prop in node.xpath('./p:txBody/a:p/a:r[a:t]/a:rPr | ./p:txBody/a:p/a:pPr/a:defRPr', namespaces=w.NS):
                    set_text_fill(prop, fill)


def verify_page(package, part, root, source, source_part, source_slide, rule):
    if rule is None:
        return []
    from native_review import picture_bytes

    expected_package = dict(source)
    expected = w.xml(source[source_part])
    apply_page(expected_package, source_part, expected, dict(rule, fonts=None), source_slide)
    expected_nodes, actual = w.objects(expected), w.objects(root)
    failures = []
    for ident in rule['nav']['ids'] if rule['nav'] else ():
        node = actual.get(ident)
        text = lambda shape: ''.join(shape.xpath('./p:txBody//a:t/text()', namespaces=w.NS))
        if (node is None or text(node) != text(expected_nodes[ident])
                or portrait.navigation_style(node) != portrait.navigation_style(expected_nodes[ident])):
            failures.append(dict(kind='deck_navigation_mismatch', shape_id=ident))
    if rule['nav'] and rule['nav'].get('indicator'):
        ident, axis, _ = rule['nav']['indicator']
        offset = indicator_offset(actual[ident]) if ident in actual else None
        if offset is None or offset.get(axis) != indicator_offset(expected_nodes[ident]).get(axis):
            failures.append(dict(kind='deck_navigation_indicator_mismatch', shape_id=ident))
    for ident in rule['brand']:
        node = actual.get(ident)
        expected_node = expected_nodes[ident]
        transform = lambda shape: shape.xpath('./p:spPr/a:xfrm/a:off/@* | ./p:spPr/a:xfrm/a:ext/@*', namespaces=w.NS)
        if (node is None or node.tag != f'{{{w.P}}}pic' or transform(node) != transform(expected_node)
                or picture_bytes(package, part, node) != picture_bytes(expected_package, source_part, expected_node)):
            failures.append(dict(kind='deck_brand_mismatch', shape_id=ident))
    if rule['fonts']:
        context = portrait.presentation_context(package, part)
        for ident, node in actual.items():
            if any(attrs.get('latin', (None,))[0] != rule['fonts']['latin_font']
                   or attrs.get('ea', (None,))[0] != rule['fonts']['ea_font']
                   or int(attrs.get('spc', ('0',))[0]) >= 150
                   for _, attrs in portrait.effective_runs(node, context)):
                failures.append(dict(kind='deck_typography_mismatch', shape_id=ident))
        for ident, rgb in rule['colors'].items():
            values = actual[ident].xpath('./p:txBody/a:p/a:r[a:t]/a:rPr/a:solidFill/a:srgbClr/@val', namespaces=w.NS) if ident in actual else []
            if not values or set(values) != {rgb}:
                failures.append(dict(kind='deck_typography_color_mismatch', shape_id=ident))
    return failures
