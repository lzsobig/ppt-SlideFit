#!/usr/bin/env python3
"""Preserve native template objects while substituting content. Python 3.10+."""
from __future__ import annotations

import argparse
import copy
import hashlib
import io
import importlib.metadata
import json
import math
import os
import posixpath
import re
import shutil
import sys
import tempfile
import time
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
MC = 'http://schemas.openxmlformats.org/markup-compatibility/2006'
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


def component_library_root(path=None):
    return Path(path).expanduser().resolve() if path else (Path(os.environ.get('LOCALAPPDATA', Path.home() / '.local/share')) / 'ppt-SlideFit/library').resolve()


def finite_number(value):
    if type(value) not in {int, float}:
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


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
        for attempt in range(6):
            try:
                os.replace(tmp, path)
                break
            except PermissionError:
                if attempt == 5:
                    raise
                time.sleep(0.05 * (2 ** attempt))
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def publish_package(path, data):
    """Publish a complete ZIP exclusively; never replace a concurrent writer."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent, prefix='.publish-') as folder:
        candidate = Path(folder) / 'complete.pptx'
        save_package(candidate, data)
        os.link(candidate, path)


def write_new_json(path, value):
    with Path(path).open('x', encoding='utf-8') as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2)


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


def removal_ids(root, item):
    requested = item.get('remove_shapes', [])
    if not isinstance(requested, list) or any(not isinstance(i, str) for i in requested):
        raise ValueError('remove_shapes must be a list of shape IDs')
    nodes = objects(root)
    protected = {str(item.get('title_shape_id', ''))}
    protected.update(str(i) for i in item.get('protected_shape_ids', []))
    protected.update(str(i) for field in ('retained_images', 'retained_data_objects') for i in item.get(field, {}))
    from binding_audit import EDIT_TARGETS, shape_id
    for field, (selector, marker, _) in EDIT_TARGETS.items():
        protected.update(shape_id(edit, int(item['source_slide']), selector, marker)
                         for edit in item.get(field, []))
    protected.update(root.xpath('.//p:spTgt/@spid | .//a:stCxn/@id | .//a:endCxn/@id', namespaces=NS))
    removed = set()
    for ident in requested:
        if ident not in nodes:
            raise ValueError(f'Unknown remove_shapes ID {ident}')
        node = nodes[ident]
        descendants = set(node.xpath('.//p:cNvPr/@id', namespaces=NS))
        parents = set(node.xpath('ancestor::p:grpSp/p:nvGrpSpPr/p:cNvPr/@id', namespaces=NS))
        if parents & protected or descendants & (removed | protected) or node.xpath('.//p:ph[@type="title" or @type="ctrTitle"]', namespaces=NS):
            raise ValueError(f'Cannot remove protected, edited or overlapping object {ident}')
        removed.update(descendants)
    return removed


def geometry(node):
    transforms = node.xpath('./p:spPr/a:xfrm | ./p:xfrm | ./p:grpSpPr/a:xfrm', namespaces=NS)
    return X.tostring(transforms[0]).decode() if transforms else None


def rels_name(part):
    return posixpath.join(posixpath.dirname(part), '_rels', posixpath.basename(part) + '.rels')


def resolve(part, target):
    return target.lstrip('/') if target.startswith('/') else posixpath.normpath(posixpath.join(posixpath.dirname(part), target))


def blip_fill_node(node):
    if node.tag == f'{{{P}}}pic':
        return node.find(f'{{{P}}}blipFill')
    if node.tag == f'{{{P}}}sp':
        return node.find(f'{{{P}}}spPr/{{{A}}}blipFill')
    return None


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
            fill = blip_fill_node(node)
            has_image = fill is not None and fill.find(f'{{{A}}}blip') is not None
            slide['objects'].append({
                'shape_id': ident, 'name': nv.get('name'),
                'type': X.QName(node).localname, 'geometry_xml': geometry(node),
                'text_nodes': [t.text or '' for t in text_nodes],
                'paragraphs': [[t.text or '' for t in p.xpath('.//a:t', namespaces=NS)] for p in paragraphs],
                'run_properties': [X.tostring(t.getparent().find(f'{{{A}}}rPr')).decode() if t.getparent().find(f'{{{A}}}rPr') is not None else None for t in text_nodes],
                'image': has_image,
                'image_fill_kind': ('pic' if node.tag == f'{{{P}}}pic' else 'shape_fill') if has_image else None,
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


SAFE_BLIP_EXT_URIS = {'{28A0092B-C50C-407E-A947-70E740481C1C}'}  # a14:useLocalDpi


def has_unsupported_blip_ext(blip):
    exts = blip.xpath('./a:extLst/a:ext', namespaces=NS)
    if not exts:
        return bool(blip.xpath('./a:extLst', namespaces=NS))
    return any((ext.get('uri') or '').upper() not in SAFE_BLIP_EXT_URIS for ext in exts)


def replace_image(data, part, root, edit, plan_dir):
    node = target_object(root, edit, edit['_source_slide'])
    fill = blip_fill_node(node)
    blips = fill.findall(f'{{{A}}}blip') if fill is not None else []
    if len(blips) != 1 or blips[0].get(f'{{{R}}}link'):
        raise ValueError('Only ordinary embedded pictures can be replaced')
    if has_unsupported_blip_ext(blips[0]):
        raise ValueError('Picture has alternate image representations; replace explicitly in PowerPoint')
    if fill.find(f'{{{A}}}tile') is not None:
        raise ValueError('Tiled picture fills require explicit manual handling')
    frame = node.find(f'{{{P}}}spPr')
    shape_fill = node.tag == f'{{{P}}}sp'
    if shape_fill and frame.find(f'{{{A}}}custGeom') is not None:
        raise ValueError('Custom-geometry picture fills require explicit manual handling')
    image_path = (plan_dir / edit['path']).resolve()
    image_bytes = image_path.read_bytes()
    if edit.get('image_sha256') and hashlib.sha256(image_bytes).hexdigest() != edit['image_sha256']:
        raise ValueError('Replacement image changed after planning')
    with Image.open(io.BytesIO(image_bytes)) as im:
        if getattr(im, 'is_animated', False) or im.format in {'GIF', 'WMF', 'EMF'}:
            raise ValueError('Animated or unsupported picture requires explicit manual handling')
        im = ImageOps.exif_transpose(im).convert('RGBA')
        source = im.copy()
    relroot = xml(data[rels_name(part)])
    old_id = blips[0].get(f'{{{R}}}embed')
    rel = next((r for r in relroot if r.get('Id') == old_id), None)
    if rel is None or not rel.get('Type', '').endswith('/image'):
        raise ValueError('Missing picture relationship')
    old_part = resolve(part, rel.get('Target'))
    mode = edit.get('fit', 'cover')
    if mode not in ('contain', 'cover', 'stretch'):
        raise ValueError('Picture fit must be contain, cover or stretch')
    padding = edit.get('pad_color', 'transparent')
    if ('pad_color' in edit and mode != 'contain') or not (
        padding == 'transparent' or isinstance(padding, str) and re.fullmatch(r'#[0-9A-Fa-f]{6}', padding)
    ):
        raise ValueError('pad_color requires contain and must be transparent or #RRGGBB')
    crop = edit.get('crop_center', [0.5, 0.5])
    if not isinstance(crop, (list, tuple)) or len(crop) != 2 or any(not finite_number(c) or not 0 <= c <= 1 for c in crop):
        raise ValueError('crop_center must contain two numbers between zero and one')
    if mode == 'contain':
        fitted = contain_picture(node, source, padding)
    elif shape_fill or mode == 'stretch':
        size = picture_fit_size(node, source, preserve_aspect=mode == 'cover')
        reset_picture_crop(fill)
        fitted = (ImageOps.fit(source, size, method=Image.Resampling.LANCZOS, centering=tuple(crop))
                  if mode == 'cover' else source.resize(size, Image.Resampling.LANCZOS))
    else:
        # Legacy cover works in source bitmap pixels and retains the template crop.
        with Image.open(io.BytesIO(data[old_part])) as original:
            size = original.size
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


def picture_fit_size(node, image, *, preserve_aspect=True):
    frame = node.find(f'{{{P}}}spPr')
    extent = frame.find(f'{{{A}}}xfrm/{{{A}}}ext') if frame is not None else None
    if extent is None:
        raise ValueError('Picture fitting needs explicit frame dimensions')
    if preserve_aspect:
        for group in node.iterancestors(f'{{{P}}}grpSp'):
            transform = group.find(f'{{{P}}}grpSpPr/{{{A}}}xfrm')
            outer = transform.find(f'{{{A}}}ext') if transform is not None else None
            inner = transform.find(f'{{{A}}}chExt') if transform is not None else None
            if outer is None or inner is None or int(outer.get('cx')) * int(inner.get('cy')) != int(outer.get('cy')) * int(inner.get('cx')):
                raise ValueError('Aspect-preserving fit needs a group without nonuniform scaling')
    width, height = int(extent.get('cx')), int(extent.get('cy'))
    if min(width, height) <= 0:
        raise ValueError('Picture fitting needs positive frame dimensions')
    longest = min(4096, max(image.size))
    return tuple(max(1, round(longest * side / max(width, height))) for side in (width, height))


def reset_picture_crop(fill):
    stretch = fill.find(f'{{{A}}}stretch')
    if stretch is None:
        stretch = X.SubElement(fill, f'{{{A}}}stretch')
        X.SubElement(stretch, f'{{{A}}}fillRect')
    for box in (fill.find(f'{{{A}}}srcRect'), stretch.find(f'{{{A}}}fillRect')):
        if box is not None:
            for key in ('l', 't', 'r', 'b'):
                box.attrib.pop(key, None)


def contain_picture(node, image, pad_color='transparent'):
    """Fit the entire image into a rectangular, undistorted frame."""
    frame = node.find(f'{{{P}}}spPr')
    fill = blip_fill_node(node)
    preset = frame.find(f'{{{A}}}prstGeom')
    allowed = {'rect', 'roundRect'} if node.tag == f'{{{P}}}sp' else {'rect'}
    if (frame.find(f'{{{A}}}custGeom') is not None
            or (preset is not None and preset.get('prst') not in allowed)
            or (node.tag == f'{{{P}}}pic' and fill.find(f'{{{A}}}stretch') is None)):
        raise ValueError('Contain needs an ordinary rectangular picture frame')
    size = picture_fit_size(node, image)
    scale = min(size[0] / image.width, size[1] / image.height)
    dimensions = tuple(max(1, round(side * scale)) for side in image.size)
    resized = image.resize(dimensions, Image.Resampling.LANCZOS)
    canvas = Image.new('RGBA', size, (0, 0, 0, 0) if pad_color == 'transparent' else pad_color)
    origin = ((size[0] - resized.width) // 2, (size[1] - resized.height) // 2)
    if pad_color == 'transparent':
        canvas.paste(resized, origin)
    else:
        canvas.alpha_composite(resized, origin)
    reset_picture_crop(fill)
    return canvas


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


def translate_object(new, data, position):
    """Translate an original object at native size and return its slide-space box."""
    if not isinstance(position, dict) or set(position) != {'x', 'y'} or any(type(v) is not int or v < 0 for v in position.values()):
        raise ValueError('position_emu must contain nonnegative integer x/y only; scaling is not supported')
    xforms = new.xpath('./p:spPr/a:xfrm|./p:grpSpPr/a:xfrm|./p:xfrm', namespaces=NS)
    if len(xforms) != 1:
        raise ValueError('Component requires an explicit transform for translation')
    if int(xforms[0].get('rot', '0')) % 21600000:
        raise ValueError('Rotated component translation requires a visual placement workflow')
    off, ext = xforms[0].find(f'{{{A}}}off'), xforms[0].find(f'{{{A}}}ext')
    if off is None or ext is None or any(int(ext.get(k, '0')) <= 0 for k in ('cx', 'cy')):
        raise ValueError('Component transform is incomplete')
    size = xml(data['ppt/presentation.xml']).find(f'{{{P}}}sldSz')
    if position['x'] + int(ext.get('cx')) > int(size.get('cx')) or position['y'] + int(ext.get('cy')) > int(size.get('cy')):
        raise ValueError('Translated component extends beyond the page')
    off.set('x', str(position['x'])); off.set('y', str(position['y']))
    return dict(x=position['x'], y=position['y'], cx=int(ext.get('cx')), cy=int(ext.get('cy')))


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
        translate_object(new, data, edit['position_emu'])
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


def fingerprint(node, image_ids=False, contain_ids=()):
    node = copy.deepcopy(node)
    for text in node.xpath('.//a:t', namespaces=NS):
        text.text = ''
    if image_ids:
        for blip in node.xpath('.//a:blip', namespaces=NS):
            blip.attrib.pop(f'{{{R}}}embed', None)
    for ident, picture in objects(node).items():
        fill = blip_fill_node(picture)
        if ident not in contain_ids or fill is None:
            continue
        stretch = fill.find(f'{{{A}}}stretch')
        for box in fill.xpath('./a:srcRect | ./a:stretch/a:fillRect', namespaces=NS):
            for key in ('l', 't', 'r', 'b'):
                box.attrib.pop(key, None)
            if not box.attrib and not len(box):
                box.getparent().remove(box)
        if stretch is not None and not stretch.attrib and not len(stretch):
            fill.remove(stretch)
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
    slide_refs = refs(path)
    for ref in slide_refs:
        root = xml(data[ref.part_name])
        if duplicates := duplicate_shape_ids(root):
            errors.append(f'Duplicate shape IDs on slide {ref.index}: {", ".join(duplicates)}')
    warnings = []
    if not errors:
        from deck_audit import scan
        try:
            warnings = scan(data, slide_refs)['findings']
        except (ValueError, KeyError, TypeError, AttributeError, OverflowError) as exc:
            warnings = [{'kind': 'static_preflight_unavailable', 'severity': 'warning', 'detail': str(exc)}]
    return {'pptx': str(Path(path).resolve()), 'slides': len(slide_refs), 'errors': errors, 'warnings': warnings,
            'passed': not errors, 'visual_review': 'not_performed'}


def duplicate_shape_ids(root):
    contexts = {}
    duplicates = set()
    for node in root.iter(f'{{{P}}}cNvPr'):
        ident = node.get('id')
        if ident is None:
            continue
        branches = {ancestor.getparent(): ancestor for ancestor in node.iterancestors()
                    if ancestor.tag in (f'{{{MC}}}Choice', f'{{{MC}}}Fallback')
                    and ancestor.getparent().tag == f'{{{MC}}}AlternateContent'}
        previous = contexts.setdefault(ident, [])
        if any(not any(block in seen and seen[block] != branch for block, branch in branches.items())
               for seen in previous):
            duplicates.add(ident)
        previous.append(branches)
    return sorted(duplicates)


def apply(source, plan_path, output):
    from binding_audit import audit as audit_bindings
    from deck_consistency import apply_page as apply_consistency, prepare as prepare_consistency
    from native_review import apply_navigation, apply_notes, navigation_plan, prune, readback

    source, plan_path, output = Path(source).resolve(), Path(plan_path).resolve(), Path(output).resolve()
    if output == source or output.exists():
        raise ValueError('Output must be a new file; source and existing outputs are protected')
    plan_bytes = plan_path.read_bytes()
    plan = json.loads(plan_bytes.decode('utf-8-sig'))
    if 'storyboard_binding' in plan:
        from storyboard import verify_binding
        verify_binding(plan)
    if 'registry_binding' in plan:
        from registry import verify_plan_binding
        verify_plan_binding(plan)
    if plan.get('source_sha256') != sha(source):
        raise ValueError('Missing or stale source_sha256; analyze the current template first')
    if not plan.get('slides'):
        raise ValueError('Plan must contain slides')
    src_data, source_refs = entries(source), refs(source)
    consistency = prepare_consistency(src_data, source_refs, plan, plan_path.parent)
    binding_report = audit_bindings(source, plan, plan_path.parent, package=src_data, references=source_refs)
    for page in plan['slides']:
        for edit in page.get('chart_edits', []):
            categories, series = edit.get('categories'), edit.get('series')
            if not isinstance(categories, list) or not categories or not isinstance(series, list) or not series:
                raise ValueError('Chart edits require categories and series')
            for item in series:
                values = item.get('values') if isinstance(item, dict) else None
                if not isinstance(values, list) or len(values) != len(categories) or any(not finite_number(v) for v in values):
                    raise ValueError('Chart values must be finite numbers matching categories')
    library = analyze(source)
    basic = copy.deepcopy(plan)
    # Custom replacements operate on exact runs after native slide cloning.
    for item in basic['slides']:
        item['replacements'] = []
        if not 1 <= int(item['source_slide']) <= len(library['slides']):
            raise ValueError('source_slide is outside the template')
        if item.get('transition', 'keep') != 'keep':
            raise ValueError('This adapter preserves transitions; use a separate explicit enhancement workflow')
        if 'notes' in item and not isinstance(item['notes'], str):
            raise ValueError('notes must be a string')
        if item.get('speaker_notes'):
            raise ValueError('Use the notes field for speaker notes')
        item.pop('notes', None)
    report = check_plan(library, basic)
    if report['summary']['error']:
        raise ValueError('Template plan failed checks: ' + json.dumps(report['results'], ensure_ascii=False))
    navigation = navigation_plan(src_data, source_refs, plan['slides'])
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
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent, prefix='.ppt-workbench-') as tmp:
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
            removed = removal_ids(original, item)
            for edit in item.get('replacements', []):
                replace_text(target_object(root, edit, source_index), edit)
            for edit in item.get('image_edits', []):
                replace_image(data, ref.part_name, root, dict(edit, _source_slide=source_index), plan_path.parent)
            borrowed = [borrow_object(data, src_data, source_refs, root, ref.part_name, edit, plan_path.parent) for edit in item.get('borrow_objects', [])]
            for ident in item.get('remove_shapes', []):
                for tree in (original, root):
                    node = objects(tree)[ident]
                    node.getparent().remove(node)
            image_ids = {str(e.get('shape_id') or e['slot_id'].split('_sh')[-1]) for e in item.get('image_edits', [])}
            contain_ids = {str(e.get('shape_id') or e['slot_id'].split('_sh')[-1])
                           for e in item.get('image_edits', []) if (e.get('fit') in ('contain', 'stretch')
                               or target_object(root, e, source_index).tag == f'{{{P}}}sp')}
            # Chart frame IDs can change because dependencies are cloned; their frame styling stays checked.
            for ident, old in objects(original).items():
                current = objects(root).get(ident)
                contains_replaced_image = bool(
                    set(objects(old)) & image_ids
                ) or ident in image_ids
                if current is None or fingerprint(old, contains_replaced_image, contain_ids) != fingerprint(current, contains_replaced_image, contain_ids):
                    # Table text is ignored by fingerprint; chart rIds can legitimately change.
                    if current is not None and old.tag == f'{{{P}}}graphicFrame':
                        oc, cc = copy.deepcopy(old), copy.deepcopy(current)
                        for n in [oc, cc]:
                            for chart in n.xpath('.//c:chart', namespaces=NS):
                                chart.attrib.pop(f'{{{R}}}id', None)
                        if fingerprint(oc, contains_replaced_image) == fingerprint(cc, contains_replaced_image):
                            continue
                    raise ValueError(f'Unexpected style/object change: slide {index}, shape {ident}')
            apply_consistency(data, ref.part_name, root, consistency[index - 1], source_index)
            if navigation[index - 1]:
                apply_navigation(data, root, ref.part_name, outrefs, navigation[index - 1])
            if 'notes' in item:
                apply_notes(data, ref.part_name, item['notes'])
            data[ref.part_name] = dump_xml(root)
            audit.append({'output_slide': index, 'source_slide': source_index, 'purpose': item.get('purpose'), 'borrowed_shape_ids': borrowed, 'removed_shape_ids': sorted(removed), 'styles_preserved': True})
        candidate = Path(tmp) / 'candidate.pptx'
        if any(navigation) or any('notes' in item for item in plan['slides']):
            prune(data)
        save_package(candidate, data)
        validation = validate(candidate)
        if not validation['passed']:
            raise ValueError(json.dumps(validation, ensure_ascii=False))
        readback_report = readback(candidate, plan, source, scan_placeholders=False, plan_dir=plan_path.parent)
        if not readback_report['passed']:
            raise ValueError(json.dumps(readback_report['errors'], ensure_ascii=False))
        readback_report['pptx'] = str(output)
        if sha(source) != plan['source_sha256'] or plan_path.read_bytes() != plan_bytes:
            raise ValueError('Source or fill plan changed during apply')
        if output.with_suffix('.audit.json').exists():
            raise ValueError('Audit output already exists')
        os.link(candidate, output)
    validation['pptx'] = str(output)
    result = {'output': str(output), 'source_sha256': sha(source), 'output_sha256': sha(output), 'mapping': audit, 'plan_sha256': hashlib.sha256(plan_bytes).hexdigest(), 'source_slide_count': len(source_refs), 'validation': validation, 'readback': readback_report, 'capacity': 'Requires rendered PowerPoint inspection; no automatic shrinking applied'}
    result['binding_audit'] = binding_report
    write_new_json(output.with_suffix('.audit.json'), result)
    return result


def install_health(root=None):
    root = Path(root).resolve() if root is not None else Path(__file__).resolve().parents[1]
    required = [
        'SKILL.md',
        'references/design-brief.md',
        'references/layout.md',
        'references/page-planning.md',
        'references/upstream-planning/ppt-master-plan-core.md',
        'references/upstream-planning/ppt-master-LICENSE',
        'references/upstream-planning/humanize-ppt-SKILL.md',
        'references/upstream-planning/humanize-ppt-ast-outline.md',
        'references/upstream-planning/humanize-ppt-LICENSE',
        'references/upstream-planning/bluewhite-research-outline.md',
        'references/upstream-planning/scientific-slides-research-lookup.md',
        'references/upstream-planning/scientific-slides-LICENSE.md',
        'references/composition-and-review.md',
        'references/roadshow.md',
        'references/career-defense.md',
        'references/scientific-template.md',
        'references/pdf-assets.md',
        'references/visual-critic.md',
        'scripts/layout.py',
        'scripts/preflight.py',
        'scripts/auto_polish.py',
        'scripts/asset_finder.py',
        'scripts/profile.py',
        'scripts/media_assets.py',
        'scripts/pdf_assets.py',
        'scripts/native_review.py',
        'scripts/storyboard.py',
        'scripts/page_design.py',
        'scripts/reflow.py',
        'scripts/render_powerpoint.py',
        'scripts/workbench.py',
        'scripts/page_selection.py',
        'scripts/binding_audit.py',
        'scripts/delivery.py',
        'scripts/media_gc.py',
        'scripts/workspace.py',
        'scripts/deck_audit.py',
        'scripts/template_portrait.py',
        'scripts/deck_consistency.py',
        'tests/test_layout.py',
        'tests/test_profile.py',
        'tests/test_storyboard.py',
        'tests/test_page_design.py',
        'tests/test_quality_loop.py',
        'tests/test_asset_finder.py',
    ]
    missing = [name for name in required if not (root / name).is_file()]
    result = {'ok': not missing, 'root': str(root), 'missing': missing, 'manifest_verified': None}
    manifest_path = root / '.install-manifest.json'
    if manifest_path.is_file():
        try:
            manifest = read_json(manifest_path)
            if (not isinstance(manifest, dict) or manifest.get('schema') != 'ppt-slidefit-install.v1'
                    or not isinstance(manifest.get('files'), list) or not manifest['files']):
                raise ValueError('Install manifest must contain a files list')
            errors = []
            seen = set()
            for item in manifest.get('files', []):
                if not isinstance(item, dict):
                    raise ValueError('Invalid install manifest entry')
                name = item.get('path')
                expected = item.get('sha256')
                if isinstance(name, str):
                    name = name.replace('\\', '/')
                if (not isinstance(name, str) or not name or Path(name).anchor or ':' in name or '..' in Path(name).parts
                        or name in seen):
                    raise ValueError('Invalid or duplicate install path')
                seen.add(name)
                path = root / name if isinstance(name, str) else None
                if path is not None and not path.resolve().is_relative_to(root.resolve()):
                    errors.append({'path': name, 'kind': 'outside_install'})
                elif path is None or not path.is_file():
                    errors.append({'path': name, 'kind': 'missing'})
                elif not isinstance(expected, str) or sha(path) != expected:
                    errors.append({'path': name, 'kind': 'changed'})
            for name in required:
                if name not in seen:
                    errors.append({'path': name, 'kind': 'not_in_manifest'})
            result['manifest_verified'] = not errors
            result['manifest_errors'] = errors
            result['ok'] = result['ok'] and not errors
        except (ValueError, OSError, json.JSONDecodeError) as exc:
            result['manifest_verified'] = False
            result['manifest_errors'] = [{'kind': 'invalid_manifest', 'detail': str(exc)}]
            result['ok'] = False
    return result


def compare_install(source, installed):
    source, installed = Path(source).resolve(), Path(installed).resolve()
    health = install_health(installed)
    differences = []
    if health.get('manifest_verified'):
        for item in read_json(installed / '.install-manifest.json')['files']:
            name = item['path'].replace('\\', '/')
            current = source / name
            if not current.is_file():
                differences.append({'path': name, 'kind': 'absent_from_source'})
            elif sha(current) != item['sha256']:
                differences.append({'path': name, 'kind': 'different_from_source'})
    return {'source': str(source), 'installation': health, 'differences': differences,
            'passed': health.get('manifest_verified') is True and not differences}


def doctor():
    result = {'python': sys.executable, 'pillow': Image.__version__, 'commands': {c: shutil.which(c) for c in ['soffice', 'pdftoppm', 'pandoc', 'dot']}}
    result['skill_install'] = install_health()
    automizer_package = Path(__file__).resolve().parents[1] / 'backends/automizer/node_modules/pptx-automizer/package.json'
    result['object_import_backend'] = {'node': shutil.which('node'), 'pptx_automizer': read_json(automizer_package)['version'] if automizer_package.is_file() else None,
                                      'scope': 'optional compatible-object import; core fill does not depend on Node'}
    try:
        registry_validator = importlib.metadata.version('jsonschema')
    except importlib.metadata.PackageNotFoundError:
        registry_validator = None
    result['component_registry'] = {'jsonschema': registry_validator, 'tested_version': '4.26.0',
                                    'scope': 'optional local template cache and parameter contracts; install requirements-registry.txt'}
    try:
        result['pdf_assets'] = {'pymupdf': importlib.metadata.version('PyMuPDF')}
    except importlib.metadata.PackageNotFoundError:
        result['pdf_assets'] = {'pymupdf': None, 'scope': 'optional local PDF preview and cropping'}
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
    a = sub.add_parser('doctor'); a.add_argument('--against-install'); a.add_argument('--check-library', action='store_true'); a.add_argument('--library')
    a = sub.add_parser('analyze'); a.add_argument('pptx'); a.add_argument('-o', '--output', required=True)
    a = sub.add_parser('portrait', help='Profile an unregistered PPTX'); a.add_argument('pptx'); a.add_argument('-o', '--output', required=True)
    a = sub.add_parser('apply'); a.add_argument('pptx'); a.add_argument('plan'); a.add_argument('-o', '--output', required=True)
    a.add_argument('--preflight', action='store_true', help='Run preflight capacity/hygiene/image gate before apply')
    a = sub.add_parser('preflight', help='Check slot capacity, text hygiene, and image fit before apply')
    a.add_argument('pptx'); a.add_argument('plan'); a.add_argument('-o', '--output')
    a.add_argument('--stale-term', action='append', default=[])
    a.add_argument('--auto-trim-dir'); a.add_argument('--strict', action='store_true')
    a = sub.add_parser('auto-polish', help='Apply bounded deterministic CJK, spacing, and overflow scale micro-repairs')
    a.add_argument('pptx'); a.add_argument('-o', '--output', required=True)
    a.add_argument('--delivery'); a.add_argument('--plan')
    a.add_argument('--min-body-pt', type=float, default=11.0)
    a.add_argument('--min-title-pt', type=float, default=18.0)
    a = sub.add_parser('import-objects', help='Borrow native components from one or more presentations')
    a.add_argument('pptx'); a.add_argument('plan'); a.add_argument('-o', '--output', required=True)
    a = sub.add_parser('recommend', help='Plan an outline or query reviewed pages and components')
    a.add_argument('analysis'); a.add_argument('--brief', required=True)
    a.add_argument('--page-catalog'); a.add_argument('--pool', nargs='?', const='', metavar='LIBRARY')
    a.add_argument('--template-id', action='append', default=[])
    a.add_argument('--template', action='append', default=[]); a.add_argument('--components')
    a.add_argument('-o', '--output', required=True)
    a = sub.add_parser('check-bindings', help='Audit native targets before writing a deck')
    a.add_argument('pptx'); a.add_argument('plan'); a.add_argument('-o', '--output', required=True)
    a = sub.add_parser('find-assets', help='Fast-search local main templates and donor libraries with contact sheet')
    a.add_argument('--query', default=''); a.add_argument('--profile', default='general')
    a.add_argument('--shape'); a.add_argument('--items', type=int)
    a.add_argument('--tolerance', type=int, default=1)
    a.add_argument('--kind', choices=['both', 'pages', 'components'], default='both')
    a.add_argument('--target'); a.add_argument('--region-pt')
    a.add_argument('--donor-only', action='store_true')
    a.add_argument('--mode', choices=['default', 'paper-figure'], default='default')
    a.add_argument('--top-k', type=int, default=6)
    a.add_argument('--contact-sheet'); a.add_argument('-o', '--output'); a.add_argument('--library')
    a = sub.add_parser('deliver', help='Check the exact deck and collect its final visual evidence')
    a.add_argument('pptx'); a.add_argument('--template', required=True); a.add_argument('--plan', required=True)
    a.add_argument('--previews'); a.add_argument('--observations'); a.add_argument('--slides')
    a.add_argument('--check-only', action='store_true'); a.add_argument('--stale-term', action='append', default=[])
    a.add_argument('--strict-whitespace', action='store_true')
    a.add_argument('--aesthetic-gate', action='store_true')
    a.add_argument('--brief'); a.add_argument('--evidence'); a.add_argument('--design')
    a.add_argument('--research-observations'); a.add_argument('-o', '--output', required=True)
    a = sub.add_parser('validate'); a.add_argument('pptx'); a.add_argument('-o', '--output')
    a = sub.add_parser('readback')
    a.add_argument('pptx'); a.add_argument('--plan', required=True); a.add_argument('--template', required=True)
    a.add_argument('--stale-term', action='append', default=[]); a.add_argument('-o', '--output', required=True)
    a = sub.add_parser('index'); a.add_argument('directory'); a.add_argument('-o', '--output', required=True)
    a = sub.add_parser('trim-margins', help='Trim white margins around figures without cropping labels')
    a.add_argument('targets', nargs='+'); a.add_argument('--out', required=True)
    a.add_argument('--thresh', type=int, default=10); a.add_argument('--pad', type=float, default=0.012)
    a.add_argument('--max-w', type=int, default=None); a.add_argument('--quality', type=int, default=93)
    a.add_argument('--dry-run', action='store_true')
    from trim_margins import split_arguments

    split_arguments(a)
    a = sub.add_parser('export-notes', help='Export speaker notes with timing to a Word rehearsal script')
    a.add_argument('pptx'); a.add_argument('-o', '--output', required=True)
    a.add_argument('--rate', type=int, default=240)
    a = sub.add_parser('build-research-deck', help='Build a high-density 16-page-type blue-white research PPTX')
    a.add_argument('content_json'); a.add_argument('-o', '--output', required=True)
    a.add_argument('--theme', default='blue'); a.add_argument('--base-dir')
    a = sub.add_parser('select-template', help='Recommend top templates from the local library by profile, tone, and figure ratios')
    a.add_argument('--profile', default='general')
    a.add_argument('--query', default='')
    a.add_argument('--tone')
    a.add_argument('--density', choices=('high', 'standard'))
    a.add_argument('--brief')
    a.add_argument('--images', nargs='*', default=[])
    a.add_argument('--library')
    a.add_argument('--include-unlabeled', action='store_true')
    a.add_argument('--top-k', type=int, default=3)
    a.add_argument('--allow-third-party-crest', action='store_true')
    a.add_argument('-o', '--output')
    for name in ('gc', 'export', 'audit-deck'):
        a = sub.add_parser(name)
        a.add_argument('pptx')
        a.add_argument('-o', '--output', required=True)
        if name == 'export':
            a.add_argument('--max-mb', type=float, default=50)
            a.add_argument('--mode', choices=('editable', 'rasterized-4k'), default='editable')
            a.add_argument('--dpi', type=int, default=220)
        elif name == 'audit-deck':
            a.add_argument('--markdown')
            a.add_argument('--target-minutes', type=float)
            a.add_argument('--academic', action='store_true', help='Also check manuscript footnotes and academic placeholders')
    workspace_parser = sub.add_parser('workspace').add_subparsers(dest='action', required=True)
    a = workspace_parser.add_parser('init'); a.add_argument('pptx'); a.add_argument('--dir', required=True)
    a = workspace_parser.add_parser('revise'); a.add_argument('dir'); a.add_argument('plan')
    a.add_argument('--from', dest='parent'); a.add_argument('--render', action='store_true')
    a = workspace_parser.add_parser('publish'); a.add_argument('dir'); a.add_argument('-o', '--output', required=True)
    a.add_argument('--rev'); a.add_argument('--gc', action='store_true'); a.add_argument('--max-mb', type=float)
    a = workspace_parser.add_parser('archive'); a.add_argument('dir'); a.add_argument('--keep', nargs='+', required=True)
    a.add_argument('--archive-dir', default='_过程归档')
    args = p.parse_args()
    if args.cmd == 'doctor':
        result = doctor()
        if args.check_library:
            from library_discovery import library_health
            result['library'] = library_health(args.library)
        if args.against_install:
            result['source_comparison'] = compare_install(Path(__file__).resolve().parents[1], args.against_install)
            result['passed'] = result['source_comparison']['passed']
    elif args.cmd == 'analyze': result = analyze(args.pptx); write_json(args.output, result)
    elif args.cmd == 'portrait':
        from template_portrait import inspect

        result = inspect(args.pptx)
        write_new_json(Path(args.output), result)
        print(f"Profiled {len(result['pages'])} slides; visual review required")
        return 0
    elif args.cmd == 'apply':
        if args.preflight:
            from preflight import run_preflight
            pre = run_preflight(args.pptx, args.plan, strict=False)
            if not pre['passed']:
                raise ValueError('Preflight failed: ' + json.dumps(pre['findings'], ensure_ascii=False))
        result = apply(args.pptx, args.plan, args.output)
    elif args.cmd == 'preflight':
        from preflight import run_preflight
        result = run_preflight(args.pptx, args.plan, stale_terms=args.stale_term,
                               auto_trim_dir=args.auto_trim_dir, strict=args.strict)
        if args.output:
            write_new_json(Path(args.output), result)
    elif args.cmd == 'auto-polish':
        from auto_polish import auto_polish
        result = auto_polish(args.pptx, args.output, delivery_report=args.delivery, plan_path=args.plan,
                             min_body_pt=args.min_body_pt, min_title_pt=args.min_title_pt)
    elif args.cmd == 'import-objects':
        from import_objects import import_objects

        result = import_objects(args.pptx, args.plan, args.output)
    elif args.cmd == 'recommend':
        from page_selection import base_outline, pool

        if args.pool is None and (args.template_id or args.template or args.components):
            p.error('--template-id, --template and --components require --pool')
        if args.pool is None:
            result = base_outline(args.analysis, args.brief, args.page_catalog)
        else:
            requests = read_json(args.components) if args.components else []
            result = pool(args.analysis, args.brief, page_catalog=args.page_catalog, library=args.pool,
                          template_ids=args.template_id, templates=args.template, component_requests=requests)
        write_new_json(Path(args.output), result)
    elif args.cmd == 'check-bindings':
        from binding_audit import audit as audit_bindings

        plan_path = Path(args.plan).resolve()
        try:
            result = audit_bindings(args.pptx, read_json(plan_path), plan_path.parent)
        except (ValueError, OSError, KeyError, TypeError) as exc:
            result = {'passed': False, 'errors': [str(exc)]}
        write_new_json(Path(args.output), result)
    elif args.cmd == 'find-assets':
        from asset_finder import find_assets

        region_pt = [float(x) for x in args.region_pt.split(',')] if args.region_pt else None
        if region_pt is not None and len(region_pt) != 4:
            p.error('--region-pt must be x,y,w,h')
        result = find_assets(
            query=args.query, profile=args.profile, content_shape=args.shape,
            item_count=args.items, item_tolerance=args.tolerance, kind=args.kind,
            target_pptx=args.target, target_region_pt=region_pt, library=args.library,
            top_k=args.top_k, contact_sheet=args.contact_sheet, donor_only=args.donor_only, mode=args.mode,
        )
        if args.output:
            write_new_json(Path(args.output), result)
    elif args.cmd == 'deliver':
        from delivery import assess

        result = assess(args.pptx, args.template, args.plan, args.output, previews=args.previews,
                        observations=args.observations, slides=args.slides, stale_terms=args.stale_term,
                        check_only=args.check_only, brief=args.brief, evidence=args.evidence,
                        design_brief=args.design, research_observations=args.research_observations,
                        strict_whitespace=args.strict_whitespace, aesthetic_gate=args.aesthetic_gate)
        print(json.dumps({'report': str(Path(args.output).resolve() / 'delivery.json'),
                          'passed': result['passed'], 'stages': result['stages']}, ensure_ascii=False, indent=2))
        return 0 if result['passed'] else 1
    elif args.cmd == 'validate':
        result = validate(args.pptx)
        if args.output: write_json(args.output, result)
    elif args.cmd == 'gc':
        from media_gc import gc_package
        result = gc_package(args.pptx, args.output)
    elif args.cmd == 'export':
        from media_gc import export_delivery
        result = export_delivery(args.pptx, args.output, max_mb=args.max_mb, mode=args.mode, target_dpi=args.dpi)
    elif args.cmd == 'audit-deck':
        from deck_audit import audit, markdown
        output = Path(args.output).resolve()
        md = Path(args.markdown).resolve() if args.markdown else None
        if output.exists() or (md is not None and (md == output or md.exists())):
            raise ValueError('Use new audit output paths')
        result = audit(args.pptx, args.target_minutes, academic=args.academic)
        write_new_json(output, result)
        if md is not None:
            with md.open('x', encoding='utf-8') as stream:
                stream.write(markdown(result))
    elif args.cmd == 'workspace':
        import workspace
        if args.action == 'init':
            result = workspace.init(args.pptx, args.dir)
        elif args.action == 'revise':
            result = workspace.revise(args.dir, args.plan, parent=args.parent, render_preview=args.render)
        elif args.action == 'publish':
            result = workspace.publish(args.dir, args.output, revision=args.rev, gc=args.gc, max_mb=args.max_mb)
        else:
            result = workspace.archive(args.dir, keep=args.keep, archive_dir=args.archive_dir)
    elif args.cmd == 'readback':
        from native_review import readback
        result = readback(args.pptx, read_json(args.plan), args.template, args.stale_term,
                          plan_dir=Path(args.plan).resolve().parent)
        write_new_json(Path(args.output), result)
    elif args.cmd == 'trim-margins':
        import trim_margins
        files = trim_margins.collect(args.targets)
        if not files:
            raise ValueError('No image files found for trim-margins')
        items = trim_margins.process(files, args)
        result = {'count': len(items), 'dry_run': args.dry_run, 'items': items,
                  'passed': not any('error' in item for item in items)}
    elif args.cmd == 'export-notes':
        from notes_docx import export_notes
        result = export_notes(args.pptx, args.output, rate=args.rate)
    elif args.cmd == 'build-research-deck':
        from research_deck.dense_deck import build_deck
        result = build_deck(args.content_json, args.output, theme_name=args.theme, base_dir=args.base_dir)
    elif args.cmd == 'select-template':
        from PIL import Image
        from library_discovery import select_template
        profile = args.profile
        if args.brief:
            brief_data = read_json(args.brief)
            if profile == 'general' and isinstance(brief_data.get('profile'), str) and brief_data['profile'].strip():
                profile = brief_data['profile'].strip()
        ratios = []
        for img_path in args.images:
            with Image.open(img_path) as im:
                if im.height > 0:
                    ratios.append(im.width / im.height)
        result = select_template(args.library, profile=profile, query=args.query, tone=args.tone,
                                 density=args.density, image_ratios=ratios,
                                 allow_third_party_crest=args.allow_third_party_crest, top_k=args.top_k, include_unlabeled=args.include_unlabeled)
        if args.output:
            write_json(args.output, result)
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
    return 1 if result.get('passed') is False or result.get('limit_not_met') else 0


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except (ValueError, RuntimeError, OSError, KeyError, IndexError, zipfile.BadZipFile, X.XMLSyntaxError) as exc:
        print(f'ERROR: {exc}', file=sys.stderr)
        raise SystemExit(1)
