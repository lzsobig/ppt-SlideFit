#!/usr/bin/env python3
"""Preserve native template objects while substituting content. Python 3.10+."""
from __future__ import annotations

import argparse
import copy
import hashlib
import io
import importlib.metadata
import json
import os
import posixpath
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path

from lxml import etree as X
from PIL import Image, ImageOps

sys.path.insert(0, str(Path(__file__).resolve().parent / 'vendor'))
from template_fill_pptx.analyzer import analyze_pptx
from template_fill_pptx.applier import apply_plan
from template_fill_pptx.checker import check_plan
from template_fill_pptx.ooxml import NS, _parse_slide_refs

R = NS['r']
P = NS['p']
A = NS['a']
REL = 'http://schemas.openxmlformats.org/package/2006/relationships'
CT = 'http://schemas.openxmlformats.org/package/2006/content-types'
PARSER = X.XMLParser(resolve_entities=False, no_network=True)


def xml(data):
    return X.fromstring(data, PARSER)


def dump_xml(root):
    return X.tostring(root, encoding='UTF-8', xml_declaration=True, standalone=True)


def read_json(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def write_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def entries(path):
    with zipfile.ZipFile(path) as z:
        if z.testzip():
            raise ValueError('PPTX ZIP checksum failed')
        return {n: z.read(n) for n in z.namelist() if not n.endswith('/')}


def save_package(path, data):
    """Atomic output, without extracting untrusted archive paths."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(suffix='.pptx', dir=path.parent)
    os.close(fd)
    try:
        with zipfile.ZipFile(tmp, 'w', zipfile.ZIP_DEFLATED) as z:
            for name, payload in data.items():
                z.writestr(name, payload)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def refs(path):
    with zipfile.ZipFile(path) as z:
        return list(_parse_slide_refs(z))


def objects(root):
    result = {}
    for node in root.xpath('//p:sp | //p:pic | //p:graphicFrame | //p:cxnSp | //p:grpSp', namespaces=NS):
        ident = node.xpath('./*/p:cNvPr', namespaces=NS)
        if ident:
            result[ident[0].get('id')] = node
    return result


def geometry(node):
    transforms = node.xpath('./p:spPr/a:xfrm | ./p:xfrm | ./p:grpSpPr/a:xfrm', namespaces=NS)
    return X.tostring(transforms[0]).decode() if transforms else None


def rels_name(part):
    return posixpath.join(posixpath.dirname(part), '_rels', posixpath.basename(part) + '.rels')


def resolve(part, target):
    return target.lstrip('/') if target.startswith('/') else posixpath.normpath(posixpath.join(posixpath.dirname(part), target))


def analyze(path):
    path = Path(path).resolve()
    data = entries(path)
    result = analyze_pptx(path)
    result['source_sha256'] = sha(path)
    for slide, ref in zip(result['slides'], refs(path)):
        root = xml(data[ref.part_name])
        slide['objects'] = []
        for ident, node in objects(root).items():
            nv = node.xpath('./*/p:cNvPr', namespaces=NS)[0]
            text_nodes = node.xpath('./p:txBody//a:t', namespaces=NS)
            paragraphs = node.xpath('./p:txBody/a:p', namespaces=NS)
            slide['objects'].append({
                'shape_id': ident, 'name': nv.get('name'),
                'type': X.QName(node).localname, 'geometry_xml': geometry(node),
                'text_nodes': [t.text or '' for t in text_nodes],
                'paragraphs': [[t.text or '' for t in p.xpath('.//a:t', namespaces=NS)] for p in paragraphs],
                'run_properties': [X.tostring(t.getparent().find(f'{{{A}}}rPr')).decode() if t.getparent().find(f'{{{A}}}rPr') is not None else None for t in text_nodes],
                'image': bool(node.xpath('./p:blipFill/a:blip', namespaces=NS)),
                'grouped': X.QName(node.getparent()).localname == 'grpSp',
            })
        slide['transition_xml'] = [X.tostring(n).decode() for n in root.xpath('//p:transition', namespaces=NS)]
        slide['has_object_animations'] = bool(root.xpath('//p:timing', namespaces=NS))
    return result


def target_object(root, edit, slide_number):
    ident = edit.get('shape_id')
    if ident is None and edit.get('slot_id'):
        prefix = f's{slide_number:02d}_sh'
        if not edit['slot_id'].startswith(prefix):
            raise ValueError('slot_id does not match source slide')
        ident = edit['slot_id'][len(prefix):]
    if ident is None:
        raise ValueError('Every edit needs a shape_id or slot_id')
    try:
        return objects(root)[str(ident)]
    except KeyError as exc:
        raise ValueError(f'Unknown shape_id {ident} on source slide {slide_number}') from exc


def replace_text(node, edit):
    """Never flatten rich runs. Explicit node_texts preserve exact formatting."""
    bodies = node.xpath('./p:txBody | ./a:txBody', namespaces=NS)
    if not bodies:
        raise ValueError('Target is not an ordinary text shape')
    body = bodies[0]
    nodes = body.xpath('.//a:t', namespaces=NS)
    if body.xpath('.//a:fld', namespaces=NS):
        raise ValueError('Dynamic fields require explicit PowerPoint handling')
    if 'node_texts' in edit:
        values = edit['node_texts']
        if not isinstance(values, list) or len(values) != len(nodes) or not all(isinstance(v, str) for v in values):
            raise ValueError('node_texts must have exactly one string per original a:t node')
        for n, value in zip(nodes, values):
            n.text = value
        return
    value = edit.get('text')
    if not isinstance(value, str):
        raise ValueError('Provide text or node_texts')
    paragraphs = body.findall(f'{{{A}}}p')
    active = [p for p in paragraphs if p.xpath('.//a:t', namespaces=NS)]
    if not active:
        raise ValueError('Empty template text box: use an existing populated text box instead')
    lines = value.split('\n')
    if len(lines) != len(active):
        raise ValueError('Paragraph count would change; choose another slot or use node_texts explicitly')
    for p, line in zip(active, lines):
        ts = p.xpath('.//a:t', namespaces=NS)
        if len(ts) != 1:
            raise ValueError('Rich text requires node_texts; automatic replacement would lose emphasis')
        if ts[0].getparent().tag != f'{{{A}}}r':
            raise ValueError('Dynamic fields cannot be replaced as ordinary text')
        ts[0].text = line


def replace_image(data, part, root, edit, plan_dir):
    node = target_object(root, edit, edit['_source_slide'])
    blips = node.xpath('./p:blipFill/a:blip', namespaces=NS)
    if len(blips) != 1 or blips[0].get(f'{{{R}}}link'):
        raise ValueError('Only ordinary embedded pictures can be replaced')
    if blips[0].xpath('./a:extLst', namespaces=NS):
        raise ValueError('Picture has alternate image representations; replace explicitly in PowerPoint')
    image_path = (plan_dir / edit['path']).resolve()
    image_bytes = image_path.read_bytes()
    if edit.get('image_sha256') and hashlib.sha256(image_bytes).hexdigest() != edit['image_sha256']:
        raise ValueError('Replacement image changed after planning')
    with Image.open(io.BytesIO(image_bytes)) as im:
        if getattr(im, 'is_animated', False):
            raise ValueError('Animated picture requires explicit manual handling')
        im = ImageOps.exif_transpose(im).convert('RGBA')
        source = im.copy()
    relroot = xml(data[rels_name(part)])
    old_id = blips[0].get(f'{{{R}}}embed')
    rel = next((r for r in relroot if r.get('Id') == old_id), None)
    if rel is None or not rel.get('Type', '').endswith('/image'):
        raise ValueError('Missing picture relationship')
    old_part = resolve(part, rel.get('Target'))
    # Fit into original source bitmap dimensions, preserving srcRect and frame XML.
    with Image.open(io.BytesIO(data[old_part])) as original:
        size = original.size
    crop = edit.get('crop_center', [0.5, 0.5])
    if len(crop) != 2 or any(not isinstance(c, (int, float)) or not 0 <= c <= 1 for c in crop):
        raise ValueError('crop_center must contain two numbers between zero and one')
    fitted = ImageOps.fit(source, size, method=Image.Resampling.LANCZOS, centering=tuple(crop))
    buffer = io.BytesIO()
    fitted.save(buffer, format='PNG')
    payload = buffer.getvalue()
    name = f'ppt/media/workbench_{hashlib.sha256(payload).hexdigest()[:24]}.png'
    data[name] = payload
    new_id = 'rIdWorkbench1'
    used = {r.get('Id') for r in relroot}
    index = 1
    while new_id in used:
        index += 1
        new_id = f'rIdWorkbench{index}'
    fresh = X.SubElement(relroot, f'{{{REL}}}Relationship')
    fresh.attrib.update({'Id': new_id, 'Type': rel.get('Type'), 'Target': posixpath.relpath(name, posixpath.dirname(part))})
    blips[0].set(f'{{{R}}}embed', new_id)
    data[rels_name(part)] = dump_xml(relroot)
    ct = xml(data['[Content_Types].xml'])
    if not any(n.get('Extension', '').lower() == 'png' for n in ct):
        X.SubElement(ct, f'{{{CT}}}Default', Extension='png', ContentType='image/png')
    data['[Content_Types].xml'] = dump_xml(ct)


def borrow_reasons(source_root, node, package=None, part=None):
    """Return structural reasons why a same-deck component cannot be borrowed."""
    reasons = []
    if node.getparent().tag != f'{{{P}}}spTree':
        reasons.append('not_top_level_component')
    if X.QName(node).localname not in {'sp', 'pic', 'grpSp'}:
        reasons.append('unsupported_object_type')
    if node.xpath('.//p:graphicFrame|.//p:cxnSp|.//p:contentPart|.//mc:AlternateContent', namespaces=dict(NS, mc='http://schemas.openxmlformats.org/markup-compatibility/2006')):
        reasons.append('complex_dependency_graph')
    if node.xpath('.//p:ph|.//a:fld|.//a:hlinkClick|.//a:hlinkMouseOver', namespaces=NS):
        reasons.append('placeholder_field_or_hyperlink')
    ids = set(node.xpath('.//p:cNvPr/@id', namespaces=NS))
    targets = set(source_root.xpath('.//p:timing//@spid', namespaces=NS))
    if ids & targets:
        reasons.append('animated_component_reuse_full_page')
    if package is not None and part is not None:
        rels = xml(package[rels_name(part)]) if rels_name(part) in package else []
        for attrnode in node.iter():
            for key, value in attrnode.attrib.items():
                if not key.startswith(f'{{{R}}}'):
                    continue
                rel = next((r for r in rels if r.get('Id') == value), None)
                if rel is None or not rel.get('Type', '').endswith('/image') or rel.get('TargetMode') == 'External':
                    reasons.append('unsupported_or_external_relationship')
                elif resolve(part, rel.get('Target')) not in package:
                    reasons.append('missing_image_resource')
    return reasons


def borrow_object(data, source_data, source_refs, root, part, edit, plan_dir=None):
    """Borrow native same-deck groups without rebuilding the destination page."""
    source_number = int(edit['source_slide'])
    if not 1 <= source_number <= len(source_refs):
        raise ValueError('Borrow source_slide is outside the template')
    source_root = xml(source_data[source_refs[source_number - 1].part_name])
    node = target_object(source_root, edit, int(edit['source_slide']))
    srcpart = source_refs[source_number - 1].part_name
    reasons = borrow_reasons(source_root, node, source_data, srcpart)
    if reasons:
        raise ValueError('Cannot borrow component: ' + ', '.join(reasons))
    from import_objects import inheritance_signature
    if inheritance_signature(source_data, srcpart) != inheritance_signature(data, part):
        raise ValueError('Component inherits different theme/layout text styles; reuse a full source page')
    new = copy.deepcopy(node)
    if 'text' in edit or 'node_texts' in edit:
        replace_text(new, edit)
    children = edit.get('replacements', [])
    if children and X.QName(new).localname != 'grpSp':
        raise ValueError('Child replacements require a grouped component')
    for child_edit in children:
        replace_text(target_object(new, child_edit, source_number), child_edit)
    next_id = max((int(k) for k in objects(root)), default=1) + 1
    new_id = str(next_id)
    id_map = {}
    for nv in new.xpath('.//p:cNvPr', namespaces=NS):
        id_map[nv.get('id')] = str(next_id)
        nv.set('id', str(next_id))
        nv.set('name', f"Workbench {next_id} {nv.get('name', '')}")
        next_id += 1
    if 'position_emu' in edit:
        position = edit['position_emu']
        if not isinstance(position, dict) or set(position) != {'x', 'y'} or any(type(v) is not int or v < 0 for v in position.values()):
            raise ValueError('position_emu must contain nonnegative integer x/y only; scaling is not supported')
        xforms = new.xpath('./p:spPr/a:xfrm|./p:grpSpPr/a:xfrm', namespaces=NS)
        if len(xforms) != 1:
            raise ValueError('Component requires an explicit transform for translation')
        if int(xforms[0].get('rot', '0')) % 21600000:
            raise ValueError('Rotated component translation requires a visual placement workflow')
        off, ext = xforms[0].find(f'{{{A}}}off'), xforms[0].find(f'{{{A}}}ext')
        if off is None or ext is None:
            raise ValueError('Component transform is incomplete')
        size = xml(data['ppt/presentation.xml']).find(f'{{{P}}}sldSz')
        if position['x'] + int(ext.get('cx')) > int(size.get('cx')) or position['y'] + int(ext.get('cy')) > int(size.get('cy')):
            raise ValueError('Translated component extends beyond the page')
        off.set('x', str(position['x'])); off.set('y', str(position['y']))
    # Copy image relationships, leaving original media immutable.
    src_rels = xml(source_data[rels_name(srcpart)]) if rels_name(srcpart) in source_data else X.Element(f'{{{REL}}}Relationships')
    dst_rels = xml(data[rels_name(part)])
    for attrnode in new.iter():
        for key, value in list(attrnode.attrib.items()):
            if key.startswith(f'{{{R}}}'):
                sr = next((r for r in src_rels if r.get('Id') == value), None)
                if sr is None or not sr.get('Type', '').endswith('/image') or sr.get('TargetMode') == 'External':
                    raise ValueError('Borrow supports embedded image relationships only')
                media = resolve(srcpart, sr.get('Target'))
                source_ct = xml(source_data['[Content_Types].xml'])
                override = next((c for c in source_ct if c.tag == f'{{{CT}}}Override' and c.get('PartName') == '/' + media), None)
                default = next((c for c in source_ct if c.tag == f'{{{CT}}}Default' and c.get('Extension', '').lower() == posixpath.splitext(media)[1][1:].lower()), None)
                content_type = override.get('ContentType') if override is not None else default.get('ContentType') if default is not None else None
                if not content_type:
                    raise ValueError('Borrowed image has no source content type')
                if media in data and data[media] != source_data[media]:
                    stem, suffix = posixpath.splitext(media)
                    counter = 0
                    alternative = f'{stem}_borrow{new_id}{suffix}'
                    while alternative in data:
                        counter += 1
                        alternative = f'{stem}_borrow{new_id}_{counter}{suffix}'
                    target_media = alternative
                else:
                    target_media = media
                target_ct = xml(data['[Content_Types].xml'])
                target_override = next((c for c in target_ct if c.tag == f'{{{CT}}}Override' and c.get('PartName') == '/' + target_media), None)
                if target_override is not None and target_override.get('ContentType') != content_type:
                    raise ValueError('Borrowed image content type conflicts with target')
                if target_override is None:
                    X.SubElement(target_ct, f'{{{CT}}}Override', PartName='/' + target_media, ContentType=content_type)
                data['[Content_Types].xml'] = dump_xml(target_ct)
                data[target_media] = source_data[media]
                rid = f'rIdBorrow{new_id}_{len(dst_rels)}'
                rr = X.SubElement(dst_rels, f'{{{REL}}}Relationship')
                rr.attrib.update({'Id': rid, 'Type': sr.get('Type'), 'Target': posixpath.relpath(target_media, posixpath.dirname(part))})
                attrnode.set(key, rid)
    data[rels_name(part)] = dump_xml(dst_rels)
    seen_images = set()
    for image_edit in edit.get('image_edits', []):
        old_id = str(image_edit.get('shape_id', ''))
        if old_id not in id_map or old_id in seen_images:
            raise ValueError('Borrowed image edits require distinct source child shape IDs')
        seen_images.add(old_id)
        replace_image(data, part, new, dict(image_edit, shape_id=id_map[old_id], _source_slide=source_number),
                      Path(plan_dir) if plan_dir is not None else Path.cwd())
    tree = root.find(f'{{{P}}}cSld/{{{P}}}spTree')
    ext = tree.find(f'{{{P}}}extLst')
    tree.insert(list(tree).index(ext) if ext is not None else len(tree), new)
    return new_id


def fingerprint(node, image_ids=False):
    node = copy.deepcopy(node)
    for text in node.xpath('.//a:t', namespaces=NS):
        text.text = ''
    if image_ids:
        for blip in node.xpath('.//a:blip', namespaces=NS):
            blip.attrib.pop(f'{{{R}}}embed', None)
    # Expanded names avoid namespace prefix differences introduced by serializers.
    def shape(n):
        return (n.tag, tuple(sorted(n.attrib.items())), n.text or '', tuple(shape(c) for c in n))
    return shape(node)


def validate(path):
    data = entries(path)
    errors = []
    presentation = xml(data['ppt/presentation.xml'])
    global_ids = [n.get('id') for n in presentation.findall(f'{{{P}}}sldMasterIdLst/{{{P}}}sldMasterId')]
    for name, payload in data.items():
        if name.startswith('ppt/slideMasters/') and name.endswith('.xml'):
            global_ids.extend(n.get('id') for n in xml(payload).findall(f'{{{P}}}sldLayoutIdLst/{{{P}}}sldLayoutId'))
    if len(global_ids) != len(set(global_ids)):
        errors.append('Duplicate IDs in shared slide-master/layout ID space')
    for name, payload in data.items():
        if name.endswith(('.xml', '.rels')) or name == '[Content_Types].xml':
            xml(payload)
        if name.endswith('.rels'):
            owner = '' if name == '_rels/.rels' else posixpath.join(posixpath.dirname(posixpath.dirname(name)), posixpath.basename(name)[:-5])
            ids = set()
            for rel in xml(payload):
                if rel.get('Id') in ids:
                    errors.append(f'Duplicate relationship ID: {name}')
                ids.add(rel.get('Id'))
                if rel.get('TargetMode') != 'External':
                    target = resolve(owner, rel.get('Target', '').split('#')[0])
                    if target not in data:
                        errors.append(f'Missing relationship target: {name} -> {target}')
    for ref in refs(path):
        root = xml(data[ref.part_name])
        ids = root.xpath('//p:cNvPr/@id', namespaces=NS)
        if len(ids) != len(set(ids)):
            errors.append(f'Duplicate shape IDs on slide {ref.index}')
    return {'pptx': str(Path(path).resolve()), 'slides': len(refs(path)), 'errors': errors, 'passed': not errors, 'visual_review': 'not_performed'}


def apply(source, plan_path, output):
    source, plan_path, output = Path(source).resolve(), Path(plan_path).resolve(), Path(output).resolve()
    if output == source or output.exists():
        raise ValueError('Output must be a new file; source and existing outputs are protected')
    plan = read_json(plan_path)
    if 'registry_binding' in plan:
        from registry import verify_plan_binding
        verify_plan_binding(plan)
    if plan.get('source_sha256') != sha(source):
        raise ValueError('Missing or stale source_sha256; analyze the current template first')
    if not plan.get('slides'):
        raise ValueError('Plan must contain slides')
    library = analyze(source)
    basic = copy.deepcopy(plan)
    # Custom replacements operate on exact runs after native slide cloning.
    for item in basic['slides']:
        item['replacements'] = []
        if not 1 <= int(item['source_slide']) <= len(library['slides']):
            raise ValueError('source_slide is outside the template')
        if item.get('transition', 'keep') != 'keep' or item.get('notes') or item.get('speaker_notes'):
            raise ValueError('This adapter preserves transitions/notes; use a separate explicit enhancement workflow')
    report = check_plan(library, basic)
    if report['summary']['error']:
        raise ValueError('Template plan failed checks: ' + json.dumps(report['results'], ensure_ascii=False))
    src_data, source_refs = entries(source), refs(source)
    pres = xml(src_data['ppt/presentation.xml'])
    sequence_changed = [int(s['source_slide']) for s in plan['slides']] != list(range(1, len(source_refs) + 1))
    if sequence_changed and (pres.find(f'{{{P}}}custShowLst') is not None or pres.xpath('.//*[local-name()="sectionLst"]')):
        raise ValueError('Custom shows/sections depend on slide IDs; use PowerPoint for this sequence change')
    for item in plan['slides']:
        source_root = xml(src_data[source_refs[int(item['source_slide']) - 1].part_name])
        for table_edit in item.get('table_edits', []):
            table_id = str(table_edit.get('table_id', '')).split('_tbl')[-1]
            frame = target_object(source_root, {'shape_id': table_edit.get('shape_id', table_id)}, int(item['source_slide']))
            table = frame.find(f'.//{{{A}}}tbl')
            if table is None:
                raise ValueError('Table target does not contain a table')
            for cell_edit in table_edit.get('cells', []):
                cell = table.findall(f'{{{A}}}tr')[int(cell_edit['row'])].findall(f'{{{A}}}tc')[int(cell_edit['col'])]
                if cell.xpath('.//a:fld', namespaces=NS) or any(len(p.xpath('.//a:t', namespaces=NS)) > 1 for p in cell.findall(f'{{{A}}}txBody/{{{A}}}p')):
                    raise ValueError('Rich-text or dynamic table cells require explicit handling')
    with tempfile.TemporaryDirectory(prefix='ppt-workbench-') as tmp:
        clone = Path(tmp) / 'clone.pptx'
        apply_plan(source, basic, clone, transition='keep')
        data, outrefs = entries(clone), refs(clone)
        if not sequence_changed:
            # Engine allocates new presentation IDs even for an identity sequence.
            # Remap global custom-show and section references rather than leaving stale IDs.
            target_pres = xml(data['ppt/presentation.xml'])
            old_ids = list(pres.find(f'{{{P}}}sldIdLst'))
            new_ids = list(target_pres.find(f'{{{P}}}sldIdLst'))
            id_map = {old.get('id'): new.get('id') for old, new in zip(old_ids, new_ids)}
            rid_map = {old.get(f'{{{R}}}id'): new.get(f'{{{R}}}id') for old, new in zip(old_ids, new_ids)}
            for n in target_pres.xpath('.//p:custShowLst//p:sld', namespaces=NS):
                n.set(f'{{{R}}}id', rid_map[n.get(f'{{{R}}}id')])
            for n in target_pres.xpath('.//*[local-name()="sectionLst"]//*[local-name()="sldId"]'):
                n.set('id', id_map[n.get('id')])
            data['ppt/presentation.xml'] = dump_xml(target_pres)
        audit = []
        for index, (item, ref) in enumerate(zip(plan['slides'], outrefs), 1):
            source_index = int(item['source_slide'])
            root = xml(data[ref.part_name])
            original = xml(src_data[source_refs[source_index - 1].part_name])
            for edit in item.get('replacements', []):
                replace_text(target_object(root, edit, source_index), edit)
            for edit in item.get('image_edits', []):
                replace_image(data, ref.part_name, root, dict(edit, _source_slide=source_index), plan_path.parent)
            borrowed = [borrow_object(data, src_data, source_refs, root, ref.part_name, edit, plan_path.parent) for edit in item.get('borrow_objects', [])]
            image_ids = {str(e.get('shape_id') or e['slot_id'].split('_sh')[-1]) for e in item.get('image_edits', [])}
            # Chart frame IDs can change because dependencies are cloned; their frame styling stays checked.
            for ident, old in objects(original).items():
                current = objects(root).get(ident)
                contains_replaced_image = bool(
                    set(old.xpath('.//p:pic/p:nvPicPr/p:cNvPr/@id', namespaces=NS)) & image_ids
                ) or ident in image_ids
                if current is None or fingerprint(old, contains_replaced_image) != fingerprint(current, contains_replaced_image):
                    # Table text is ignored by fingerprint; chart rIds can legitimately change.
                    if current is not None and old.tag == f'{{{P}}}graphicFrame':
                        oc, cc = copy.deepcopy(old), copy.deepcopy(current)
                        for n in [oc, cc]:
                            for chart in n.xpath('.//c:chart', namespaces=NS):
                                chart.attrib.pop(f'{{{R}}}id', None)
                        if fingerprint(oc, contains_replaced_image) == fingerprint(cc, contains_replaced_image):
                            continue
                    raise ValueError(f'Unexpected style/object change: slide {index}, shape {ident}')
            data[ref.part_name] = dump_xml(root)
            audit.append({'output_slide': index, 'source_slide': source_index, 'purpose': item.get('purpose'), 'borrowed_shape_ids': borrowed, 'styles_preserved': True})
        candidate = Path(tmp) / 'candidate.pptx'
        save_package(candidate, data)
        validation = validate(candidate)
        if not validation['passed']:
            raise ValueError(json.dumps(validation, ensure_ascii=False))
        save_package(output, data)
    result = {'output': str(output), 'source_sha256': sha(source), 'output_sha256': sha(output), 'mapping': audit, 'validation': validate(output), 'capacity': 'Requires rendered PowerPoint inspection; no automatic shrinking applied'}
    write_json(output.with_suffix('.audit.json'), result)
    return result


def doctor():
    result = {'python': sys.executable, 'pillow': Image.__version__, 'commands': {c: shutil.which(c) for c in ['soffice', 'pdftoppm', 'pandoc', 'dot']}}
    automizer_package = Path(__file__).resolve().parents[1] / 'backends/automizer/node_modules/pptx-automizer/package.json'
    result['object_import_backend'] = {'node': shutil.which('node'), 'pptx_automizer': read_json(automizer_package)['version'] if automizer_package.is_file() else None,
                                      'scope': 'optional compatible-object import; core fill does not depend on Node'}
    try:
        registry_validator = importlib.metadata.version('jsonschema')
    except importlib.metadata.PackageNotFoundError:
        registry_validator = None
    result['component_registry'] = {'jsonschema': registry_validator, 'tested_version': '4.26.0',
                                    'scope': 'optional local template cache and parameter contracts; install requirements-registry.txt'}
    if sys.platform == 'win32':
        import winreg
        for hive in [winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER]:
            try:
                with winreg.OpenKey(hive, r'SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\POWERPNT.EXE') as key:
                    result['powerpoint'] = winreg.QueryValue(key, None)
                    break
            except FileNotFoundError:
                pass
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest='cmd', required=True)
    sub.add_parser('doctor')
    a = sub.add_parser('analyze'); a.add_argument('pptx'); a.add_argument('-o', '--output', required=True)
    a = sub.add_parser('apply'); a.add_argument('pptx'); a.add_argument('plan'); a.add_argument('-o', '--output', required=True)
    a = sub.add_parser('validate'); a.add_argument('pptx'); a.add_argument('-o', '--output')
    a = sub.add_parser('index'); a.add_argument('directory'); a.add_argument('-o', '--output', required=True)
    args = p.parse_args()
    if args.cmd == 'doctor': result = doctor()
    elif args.cmd == 'analyze': result = analyze(args.pptx); write_json(args.output, result)
    elif args.cmd == 'apply': result = apply(args.pptx, args.plan, args.output)
    elif args.cmd == 'validate':
        result = validate(args.pptx)
        if args.output: write_json(args.output, result)
    else:
        # Explicitly named library root only; index contains metadata, no mutation of templates.
        root = Path(args.directory).resolve()
        if not root.is_dir(): raise ValueError('Template library must be an existing directory')
        result = {'root': str(root), 'templates': [], 'errors': []}
        for path in sorted(root.rglob('*.pptx')):
            if path.name.startswith('~$'): continue
            try:
                lib = analyze(path)
                result['templates'].append({'path': str(path), 'sha256': lib['source_sha256'], 'slides': lib['slides']})
            except (ValueError, RuntimeError, OSError, zipfile.BadZipFile, X.XMLSyntaxError) as exc:
                result['errors'].append({'path': str(path), 'error': str(exc)})
        write_json(args.output, result)
    if args.cmd in {'analyze', 'index'}:
        print(json.dumps({'output': str(Path(args.output).resolve()), 'slides': len(result.get('slides', [])), 'templates': len(result.get('templates', [])), 'errors': result.get('errors', [])}, ensure_ascii=False))
    else: print(json.dumps(result, ensure_ascii=False, indent=2))
    return 1 if result.get('passed') is False else 0


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except (ValueError, RuntimeError, OSError, KeyError, IndexError, zipfile.BadZipFile, X.XMLSyntaxError) as exc:
        print(f'ERROR: {exc}', file=sys.stderr)
        raise SystemExit(1)
