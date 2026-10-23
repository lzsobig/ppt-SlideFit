#!/usr/bin/env python3
"""Inspect transparent title PNGs and insert one into an explicitly selected template region."""
from __future__ import annotations

import argparse
import copy
import hashlib
import io
import json
import os
import posixpath
import tempfile
from pathlib import Path

from PIL import Image
import workbench as w


def publish_new(path, payload):
    """Publish complete bytes with an exclusive hard link; never replace another output."""
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix='.slidefit-art-', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as handle:
            handle.write(payload); handle.flush(); os.fsync(handle.fileno())
        try:
            os.link(temporary, path)
        except FileExistsError as exc:
            raise ValueError('Output path already exists; use a new path') from exc
    finally:
        os.unlink(temporary)


def inspect_bytes(payload):
    with Image.open(io.BytesIO(payload)) as image:
        if image.format != 'PNG' or getattr(image, 'is_animated', False) or 'A' not in image.getbands():
            raise ValueError('Use a static PNG with a real alpha channel')
        alpha = image.getchannel('A')
        low, high = alpha.getextrema()
        if high == 0 or low == 255:
            raise ValueError('Title must contain visible pixels and transparent pixels')
        bounds = alpha.getbbox()
        width, height = image.size
        return {'image_sha256': hashlib.sha256(payload).hexdigest(), 'size_px': [width, height],
                'alpha_extrema': [low, high], 'visible_bbox_px': list(bounds),
                'edge_contact': bounds[0] == 0 or bounds[1] == 0 or bounds[2] == width or bounds[3] == height,
                'visual_review_required': ['Exact characters and strokes', 'Reference style',
                                           'No baked checkerboard or halo', 'Contrast on the real slide']}


def apply(source, plan_path, output):
    source, plan_path, output = map(lambda p: Path(p).resolve(), (source, plan_path, output))
    audit = Path(str(output) + '.art.json')
    if output.exists() or audit.exists() or output in {source, plan_path}:
        raise ValueError('Use a new output and audit path')
    snapshot = source.read_bytes(); plan = w.read_json(plan_path)
    keys = {'source_sha256', 'slide', 'title_text', 'image', 'box_emu', 'replace_shape_ids'}
    if set(plan) != keys or plan['source_sha256'] != hashlib.sha256(snapshot).hexdigest():
        raise ValueError('Invalid or stale cover-art plan')
    if not isinstance(plan['title_text'], str) or not plan['title_text'].strip():
        raise ValueError('Exact title text required for the audit; this is not OCR verification')
    data = w.entries(io.BytesIO(snapshot)); refs = w.refs(io.BytesIO(snapshot))
    number = plan['slide']
    if type(number) is not int or not 1 <= number <= len(refs):
        raise ValueError('Invalid slide number')
    box = plan['box_emu']
    if not isinstance(box, dict) or set(box) != {'x', 'y', 'cx', 'cy'} or any(type(v) is not int for v in box.values()):
        raise ValueError('Explicit integer EMU box required')
    size = w.xml(data['ppt/presentation.xml']).find(f'{{{w.P}}}sldSz')
    if min(box['x'], box['y']) < 0 or min(box['cx'], box['cy']) <= 0 or box['x'] + box['cx'] > int(size.get('cx')) or box['y'] + box['cy'] > int(size.get('cy')):
        raise ValueError('Title box is outside the slide')
    image_spec = plan['image']
    if not isinstance(image_spec, dict) or set(image_spec) != {'path', 'sha256'} or not isinstance(image_spec['path'], str):
        raise ValueError('Image path and SHA256 required')
    image_path = (plan_path.parent / image_spec['path']).resolve()
    if output == image_path or audit == image_path:
        raise ValueError('Output would overwrite the title asset')
    payload = image_path.read_bytes(); inspection = inspect_bytes(payload)
    if image_spec['sha256'] != inspection['image_sha256']:
        raise ValueError('Title image changed after planning')
    part = refs[number - 1].part_name
    root = w.xml(data[part]); before = copy.deepcopy(root)
    tree = root.find(f'{{{w.P}}}cSld/{{{w.P}}}spTree'); objects = w.objects(root)
    raw_ids = plan['replace_shape_ids']
    if not isinstance(raw_ids, list) or not raw_ids or any(type(i) not in (int, str) for i in raw_ids):
        raise ValueError('Explicit original title shape IDs required')
    ids = [str(i) for i in raw_ids]
    if len(ids) != len(set(ids)):
        raise ValueError('Duplicate original title shape IDs')
    removed, positions = [], []
    for ident in ids:
        node = objects.get(ident)
        if node is None or node.tag not in {f'{{{w.P}}}sp', f'{{{w.P}}}pic', f'{{{w.P}}}grpSp'}:
            raise ValueError('Only explicit top-level title text, pictures or simple groups can be replaced')
        reasons = w.borrow_reasons(root, node)
        target_ids = node.xpath('.//p:cNvPr/@id', namespaces=w.NS)
        for target_id in target_ids:
            if root.xpath('.//a:stCxn[@id=$id] | .//a:endCxn[@id=$id]', namespaces=w.NS, id=target_id):
                reasons.append('connected_shape')
        old_rels = w.xml(data[w.rels_name(part)]) if w.rels_name(part) in data else []
        for element in node.iter():
            for key, value in element.attrib.items():
                if not key.startswith(f'{{{w.R}}}'):
                    continue
                rel = next((r for r in old_rels if r.get('Id') == value), None)
                # Local shape tags are inert metadata, not copied to the new picture.
                allowed = rel is not None and (rel.get('Type') == w.R + '/image' or
                          (element.tag == f'{{{w.P}}}tags' and rel.get('Type') == w.R + '/tags'))
                if not allowed or rel.get('TargetMode') == 'External' or w.resolve(part, rel.get('Target', '')) not in data:
                    reasons.append('unsupported_or_external_relationship')
        if reasons:
            raise ValueError('Unsafe title replacement: ' + ', '.join(reasons))
        positions.append(tree.index(node))
        removed.append({'shape_id': ident, 'xml': w.X.tostring(node, encoding='unicode')})
    fresh_id = str(max(int(n) for n in root.xpath('//p:cNvPr/@id', namespaces=w.NS)) + 1)
    relpart = w.rels_name(part)
    rels = w.xml(data[relpart]) if relpart in data else w.X.Element(f'{{{w.REL}}}Relationships')
    used = {r.get('Id') for r in rels}; index = 1
    while f'rIdSlideFitArt{index}' in used:
        index += 1
    rid = f'rIdSlideFitArt{index}'
    media = f'ppt/media/slidefit_art_{inspection["image_sha256"]}.png'
    if media in data and data[media] != payload:
        raise ValueError('Title media hash collision')
    w.X.SubElement(rels, f'{{{w.REL}}}Relationship', Id=rid, Type=w.R + '/image',
                   Target=posixpath.relpath(media, posixpath.dirname(part)))
    width, height = inspection['size_px']; scale = min(box['cx'] / width, box['cy'] / height)
    cx, cy = max(1, round(width * scale)), max(1, round(height * scale))
    x, y = box['x'] + (box['cx'] - cx) // 2, box['y'] + (box['cy'] - cy) // 2
    picture = w.X.Element(f'{{{w.P}}}pic')
    nv = w.X.SubElement(picture, f'{{{w.P}}}nvPicPr')
    w.X.SubElement(nv, f'{{{w.P}}}cNvPr', id=fresh_id, name='SlideFit cover title', descr=plan['title_text'])
    locks = w.X.SubElement(nv, f'{{{w.P}}}cNvPicPr')
    w.X.SubElement(locks, f'{{{w.A}}}picLocks', noChangeAspect='1')
    w.X.SubElement(nv, f'{{{w.P}}}nvPr')
    fill = w.X.SubElement(picture, f'{{{w.P}}}blipFill')
    w.X.SubElement(fill, f'{{{w.A}}}blip', {f'{{{w.R}}}embed': rid})
    w.X.SubElement(w.X.SubElement(fill, f'{{{w.A}}}stretch'), f'{{{w.A}}}fillRect')
    props = w.X.SubElement(picture, f'{{{w.P}}}spPr'); xf = w.X.SubElement(props, f'{{{w.A}}}xfrm')
    w.X.SubElement(xf, f'{{{w.A}}}off', x=str(x), y=str(y)); w.X.SubElement(xf, f'{{{w.A}}}ext', cx=str(cx), cy=str(cy))
    w.X.SubElement(w.X.SubElement(props, f'{{{w.A}}}prstGeom', prst='rect'), f'{{{w.A}}}avLst')
    for ident in ids:
        tree.remove(objects[ident])
    tree.insert(min(positions), picture)
    # Compare complete remaining XML, including text, styling, animation and layer order.
    check = copy.deepcopy(root); check.find(f'{{{w.P}}}cSld/{{{w.P}}}spTree').remove(w.objects(check)[fresh_id])
    old_objects = w.objects(before)
    for ident in ids:
        old_objects[ident].getparent().remove(old_objects[ident])
    if w.X.tostring(check, method='c14n') != w.X.tostring(before, method='c14n'):
        raise ValueError('Unexpected change outside selected title objects')
    data[part] = w.dump_xml(root); data[relpart] = w.dump_xml(rels); data[media] = payload
    ct = w.xml(data['[Content_Types].xml'])
    overrides = [n for n in ct if n.get('PartName') == '/' + media]
    if any(n.get('ContentType') != 'image/png' for n in overrides):
        raise ValueError('Conflicting title PNG content type')
    if not overrides:
        w.X.SubElement(ct, f'{{{w.CT}}}Override', PartName='/' + media, ContentType='image/png')
        data['[Content_Types].xml'] = w.dump_xml(ct)
    result = {'source_sha256': hashlib.sha256(snapshot).hexdigest(),
              'slide': number, 'title_text': plan['title_text'], 'image': inspection,
              'picture_shape_id': fresh_id, 'actual_box_emu': dict(x=x, y=y, cx=cx, cy=cy),
              'removed_title_shapes': removed, 'other_slide_objects_unchanged': True,
              'fit': 'contain, no crop or bitmap resampling', 'visual_review': 'pending',
              'text_editability': 'Title is a PNG picture; changing characters requires regeneration'}
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.slidefit-art-', dir=output.parent) as directory:
        temporary = Path(directory) / 'result.pptx'; w.save_package(temporary, data)
        result['output_sha256'] = w.sha(temporary)
        try:
            os.link(temporary, output)
        except FileExistsError as exc:
            raise ValueError('Output path already exists; use a new path') from exc
        try:
            publish_new(audit, json.dumps(result, ensure_ascii=False, indent=2).encode('utf-8'))
        except Exception:
            # Roll back only the inode published by this invocation.
            if output.exists() and os.path.samefile(output, temporary):
                output.unlink()
            raise
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__); sub = parser.add_subparsers(dest='command', required=True)
    check = sub.add_parser('inspect'); check.add_argument('image'); check.add_argument('-o', '--output', required=True)
    insert = sub.add_parser('apply'); insert.add_argument('source'); insert.add_argument('plan'); insert.add_argument('-o', '--output', required=True)
    args = parser.parse_args()
    if args.command == 'inspect':
        if Path(args.output).exists() or Path(args.output).resolve() == Path(args.image).resolve():
            raise ValueError('Use a new report path')
        result = inspect_bytes(Path(args.image).read_bytes())
        publish_new(Path(args.output).resolve(), json.dumps(result, ensure_ascii=False, indent=2).encode('utf-8'))
    else:
        result = apply(args.source, args.plan, args.output)
    print({'visual_review': result.get('visual_review', 'required'), 'image_sha256': result.get('image_sha256', result.get('image', {}).get('image_sha256'))})
