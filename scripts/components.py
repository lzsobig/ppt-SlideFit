#!/usr/bin/env python3
"""Build a same-deck native component atlas; shortlist without redesigning pages."""
from __future__ import annotations

import argparse
import copy
import hashlib
import io
import re
from pathlib import Path

from PIL import Image, ImageDraw
import workbench as w
from import_objects import inheritance_signature
from native_table import table_element
from template_fill_pptx.checker import _visual_width

CONTENT_SHAPES = {'parallel_points', 'comparison', 'sequence', 'single_metric',
                  'image_caption', 'quotation', 'method', 'result', 'equation', 'citation', 'other'}


def bounding_box(node):
    xfs = node.xpath('./p:spPr/a:xfrm|./p:grpSpPr/a:xfrm|./p:xfrm', namespaces=w.NS)
    if len(xfs) != 1:
        return None
    off = xfs[0].find(f'{{{w.A}}}off'); ext = xfs[0].find(f'{{{w.A}}}ext')
    if off is None or ext is None:
        return None
    return dict(x=int(off.get('x')), y=int(off.get('y')), width=int(ext.get('cx')), height=int(ext.get('cy')))


def build(source, output, previews=None, annotation_path=None):
    source, output = Path(source).resolve(), Path(output).resolve()
    if output.exists() or output == source:
        raise ValueError('Use a new catalog output path')
    snapshot = source.read_bytes()
    package, refs = w.entries(io.BytesIO(snapshot)), w.refs(io.BytesIO(snapshot))
    source_hash = hashlib.sha256(snapshot).hexdigest()
    size = w.xml(package['ppt/presentation.xml']).find(f'{{{w.P}}}sldSz')
    canvas = {'width': int(size.get('cx')), 'height': int(size.get('cy'))}
    annotations = {}
    if annotation_path:
        annotated = w.read_json(annotation_path)
        if annotated.get('source_sha256') != source_hash:
            raise ValueError('Stale component annotations')
        for item in annotated.get('components', []):
            ident = item.get('component_id')
            if not isinstance(ident, str) or ident in annotations:
                raise ValueError('Each annotation needs a unique component_id')
            if not isinstance(item.get('review_note'), str) or not item['review_note'].strip():
                raise ValueError('Semantic labels need a visual review_note')
            shapes = item.get('content_shapes', [])
            if not isinstance(shapes, list) or not shapes or not all(s in CONTENT_SHAPES for s in shapes):
                raise ValueError('Invalid semantic content_shapes')
            if type(item.get('item_count')) is not int or item['item_count'] < 1:
                raise ValueError('Annotated item_count must be a positive integer')
            if not isinstance(item.get('name'), str) or not item['name'].strip():
                raise ValueError('Annotated components need a descriptive name')
            for key in ('use_when', 'avoid_when'):
                if key in item and (not isinstance(item[key], str) or not item[key].strip()):
                    raise ValueError(f'Component {key} must be nonempty text')
            annotations[ident] = item
    report = None
    if previews:
        previews = Path(previews).resolve()
        report = w.read_json(previews / 'render-report.json')
        if report.get('source_sha256') != source_hash or report.get('canvas_emu') != canvas or report.get('slides') != len(refs):
            raise ValueError('Preview is not bound to this exact source and canvas; render again')
        for index in range(1, len(refs) + 1):
            name = f'slide-{index:03d}.png'
            if report.get('slide_images', {}).get(name) != w.sha(previews / name):
                raise ValueError('Preview image hash mismatch')
    components, slides, found = [], [], set()
    for index, ref in enumerate(refs, 1):
        root = w.xml(package[ref.part_name]); tree = root.find(f'{{{w.P}}}cSld/{{{w.P}}}spTree')
        slide_items = []
        for node in tree:
            nv = node.xpath('./*/p:cNvPr', namespaces=w.NS)
            if not nv:
                continue
            ident = nv[0].get('id'); cid = f's{index:02d}_sh{ident}'
            box = bounding_box(node); reasons = w.borrow_reasons(root, node, package, ref.part_name)
            table = table_element(node)
            grid = None
            if table is not None:
                reasons = [reason for reason in reasons if reason != 'unsupported_object_type']
                grid = [len(table.findall('a:tr', w.NS)), len(table.findall('a:tblGrid/a:gridCol', w.NS))]
                if not all(grid) or any(key.startswith(f'{{{w.R}}}') for n in table.iter() for key in n.attrib):
                    reasons.append('unsupported_table_structure')
            if box is None or box['width'] <= 0 or box['height'] <= 0:
                reasons.append('missing_or_invalid_geometry')
            if node.xpath('./p:spPr/a:xfrm/@rot|./p:grpSpPr/a:xfrm/@rot|./p:xfrm/@rot', namespaces=w.NS):
                reasons.append('rotated_preview_or_placement_needs_manual_handling')
            if box and (box['x'] < 0 or box['y'] < 0 or box['x'] + box['width'] > canvas['width'] or box['y'] + box['height'] > canvas['height']):
                reasons.append('component_extends_outside_page')
            area = box['width'] * box['height'] / (canvas['width'] * canvas['height']) if box else None
            # Whole-page backgrounds remain inventory items, never suggested as widgets.
            if area is not None and area >= .75:
                reasons.append('page_scale_object_reuse_full_page')
            slots = []
            for shape in node.xpath('descendant-or-self::p:sp', namespaces=w.NS):
                texts = [t.text or '' for t in shape.xpath('./p:txBody//a:t', namespaces=w.NS)]
                if texts:
                    paragraphs = [[t.text or '' for t in p.xpath('.//a:t', namespaces=w.NS)] for p in shape.xpath('./p:txBody/a:p', namespaces=w.NS)]
                    slots.append({'slot_id': 'text_' + shape.xpath('./p:nvSpPr/p:cNvPr/@id', namespaces=w.NS)[0],
                                  'shape_id': shape.xpath('./p:nvSpPr/p:cNvPr/@id', namespaces=w.NS)[0],
                                  'node_texts': texts, 'source_visual_units': _visual_width(''.join(texts)),
                                  'paragraphs': paragraphs,
                                  'accepts_plain_text': all(len(p) == 1 for p in paragraphs if p),
                                  'formatting_sha256': hashlib.sha256(w.X.tostring(shape)).hexdigest(),
                                  'font_channels': sorted(set(shape.xpath('./p:txBody//a:latin/@typeface|./p:txBody//a:ea/@typeface|./p:txBody//a:cs/@typeface', namespaces=w.NS)))})
            image_slots = []
            for picture in node.xpath('descendant-or-self::p:pic', namespaces=w.NS):
                ident_image = picture.xpath('./p:nvPicPr/p:cNvPr/@id', namespaces=w.NS)[0]
                supported = False; image_format = None
                blips = picture.xpath('./p:blipFill/a:blip', namespaces=w.NS)
                if (blips and not blips[0].get(f'{{{w.R}}}link') and not w.has_unsupported_blip_ext(blips[0])
                        and not picture.xpath('.//*[local-name()="svgBlip"]', namespaces=w.NS)):
                    rid = blips[0].get(f'{{{w.R}}}embed')
                    rels = w.xml(package[w.rels_name(ref.part_name)])
                    rel = next((r for r in rels if r.get('Id') == rid and r.get('TargetMode') != 'External'), None)
                    if rel is not None:
                        try:
                            with Image.open(io.BytesIO(package[w.resolve(ref.part_name, rel.get('Target'))])) as image:
                                image_format = image.format
                                supported = image.format in {'PNG', 'JPEG', 'BMP', 'TIFF', 'GIF'} and not getattr(image, 'is_animated', False)
                        except (OSError, KeyError, ValueError):
                            pass
                image_slots.append({'slot_id': 'image_' + ident_image, 'shape_id': ident_image,
                                    'edit_supported': supported, 'source_format': image_format,
                                    'geometry_xml': w.geometry(picture)})
            item = {'component_id': cid, 'source_slide': index, 'shape_id': ident,
                    'source_name': nv[0].get('name'), 'native_type': w.X.QName(node).localname,
                    'box_emu': box, 'page_area_ratio': round(area, 5) if area is not None else None,
                    'text_slots': slots, 'image_slots': image_slots, 'picture_count': len(image_slots),
                    'borrow_candidate': not reasons, 'limits': reasons,
                    'semantic_review': 'not_labeled', 'preview': None}
            if grid:
                item['table_grid'] = grid
            if cid in annotations:
                item['semantics'] = annotations[cid]; item['semantic_review'] = 'model_or_human_annotated'
                found.add(cid)
            components.append(item); slide_items.append(cid)
        slides.append({'source_slide': index, 'components': slide_items})
    if found != set(annotations):
        raise ValueError('Annotation references an unknown component')
    # Complete validation before creating any output assets.
    if previews:
        asset_dir = output.parent / (output.stem + '-previews')
        if asset_dir.exists():
            raise ValueError('Component preview directory already exists')
        asset_dir.mkdir(parents=True)
        thumbnails = []
        for item in components:
            if not item['borrow_candidate'] or item['page_area_ratio'] < .002:
                continue
            box = item['box_emu']
            with Image.open(previews / f"slide-{item['source_slide']:03d}.png") as page:
                sx, sy = page.width / canvas['width'], page.height / canvas['height']
                crop = page.crop((int(box['x'] * sx), int(box['y'] * sy),
                                  max(int(box['x'] * sx) + 1, round((box['x'] + box['width']) * sx)),
                                  max(int(box['y'] * sy) + 1, round((box['y'] + box['height']) * sy)))).convert('RGB')
            # Shape IDs come from input XML, not from trusted filesystem names.
            safe_name = item['component_id'] if re.fullmatch(r's[0-9]+_sh[0-9]+', item['component_id']) else hashlib.sha256(item['component_id'].encode('utf-8')).hexdigest()
            path = asset_dir / f"{safe_name}.png"; crop.save(path)
            item['preview'] = path.relative_to(output.parent).as_posix()
            item['preview_kind'] = 'context_crop_not_isolated_render'
            crop.thumbnail((300, 170)); thumbnails.append((item['component_id'], crop))
        for batch in range(0, len(thumbnails), 24):
            group = thumbnails[batch:batch + 24]
            sheet = Image.new('RGB', (4 * 320, ((len(group) + 3) // 4) * 200), '#eeeeee')
            draw = ImageDraw.Draw(sheet)
            for i, (ident, thumb) in enumerate(group):
                x, y = i % 4 * 320 + 10, i // 4 * 200 + 24
                sheet.paste(thumb, (x, y)); draw.text((x, y - 18), ident, fill='black')
            sheet.save(asset_dir / f'atlas-{batch // 24 + 1:03d}.png')
    result = {'schema': 'ppt-slidefit-components.v1', 'source_pptx': str(source), 'source_sha256': source_hash,
              'canvas_emu': canvas, 'slides': slides, 'components': components,
              'policy': 'Original page first; same-deck candidates only; semantic labels require preview inspection; crops include surrounding page artwork.'}
    w.write_json(output, result)
    return result


def query(catalog_path, request_path, output):
    output = Path(output).resolve()
    if output.exists() or output in {Path(catalog_path).resolve(), Path(request_path).resolve()}:
        raise ValueError('Use a new shortlist output path')
    catalog = w.read_json(catalog_path); request = w.read_json(request_path)
    source = (Path(catalog_path).resolve().parent / catalog['source_pptx']).resolve()
    snapshot = source.read_bytes()
    if hashlib.sha256(snapshot).hexdigest() != catalog['source_sha256']:
        raise ValueError('Stale component catalog')
    if request.get('source_sha256') != catalog['source_sha256']:
        raise ValueError('Request must bind the current template hash')
    if not isinstance(request.get('material_source'), str) or not request['material_source'].strip():
        raise ValueError('A request must name the material source')
    if request.get('content_shape') not in CONTENT_SHAPES or type(request.get('item_count')) is not int or request['item_count'] < 1:
        raise ValueError('Provide supported content_shape and positive item_count')
    texts = request.get('texts', [])
    if not isinstance(texts, list) or not all(isinstance(t, str) for t in texts):
        raise ValueError('texts must be a list of strings')
    destination = request.get('destination_slide')
    refs = w.refs(io.BytesIO(snapshot))
    if type(destination) is not int or not 1 <= destination <= len(refs):
        raise ValueError('destination_slide is outside the template')
    data = w.entries(io.BytesIO(snapshot)); dest_sig = inheritance_signature(data, refs[destination - 1].part_name)
    demand = sum(_visual_width(t) for t in texts)
    candidates = []
    for item in catalog['components']:
        if not item['borrow_candidate'] or 'table_grid' in item or item['source_slide'] == destination:
            continue
        if inheritance_signature(data, refs[item['source_slide'] - 1].part_name) != dest_sig:
            continue
        semantic = item.get('semantics', {})
        if request['content_shape'] not in semantic.get('content_shapes', []) or semantic.get('item_count') != request['item_count']:
            continue
        old_units = sum(s['source_visual_units'] for s in item['text_slots'])
        density_warning = demand > old_units if demand else False
        candidate = copy.deepcopy(item)
        candidate.update(source_visual_units=old_units, requested_visual_units=demand,
                         estimated_density_warning=density_warning,
                         borrow_plan_hint={'source_slide': item['source_slide'], 'shape_id': item['shape_id']},
                         required_review=['Whole source page remains primary', 'Per-slot text fit and emphasis',
                                          'Destination empty space, overlap, hierarchy and reading order'])
        candidates.append(candidate)
    candidates.sort(key=lambda c: (c['estimated_density_warning'], c['source_slide'], c['component_id']))
    result = {'schema': 'ppt-slidefit-component-shortlist.v1', 'source_sha256': catalog['source_sha256'],
              'request': request, 'candidates': candidates[:8], 'automatic_selection': False,
              'next_action': 'inspect_context_crops_and_destination' if candidates else 'reuse_original_page_or_label_appropriate_components',
              'capacity_note': 'Existing text density is only a conservative clue, not a measured capacity or visual pass.'}
    w.write_json(output, result)
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__); sub = parser.add_subparsers(dest='command', required=True)
    build_parser = sub.add_parser('catalog'); build_parser.add_argument('source'); build_parser.add_argument('-o', '--output', required=True)
    build_parser.add_argument('--previews'); build_parser.add_argument('--annotations')
    query_parser = sub.add_parser('query'); query_parser.add_argument('catalog'); query_parser.add_argument('request'); query_parser.add_argument('-o', '--output', required=True)
    args = parser.parse_args()
    if args.command == 'catalog':
        result = build(args.source, args.output, args.previews, args.annotations)
        print(f"Indexed {len(result['components'])} native objects from {len(result['slides'])} pages; semantic and visual review required")
    else:
        result = query(args.catalog, args.request, args.output)
        print(f"Shortlisted {len(result['candidates'])} same-deck components; automatic_selection=False")
