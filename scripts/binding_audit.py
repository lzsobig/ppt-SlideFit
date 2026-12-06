"""Reject ambiguous native targets before slide cloning."""
from pathlib import Path

import workbench as w

EDIT_TARGETS = {
    'replacements': ('slot_id', '_sh', 'text'),
    'image_edits': ('slot_id', '_sh', 'image'),
    'table_edits': ('table_id', '_tbl', 'table'),
    'chart_edits': ('chart_id', '_ch', 'chart'),
}


def shape_id(edit, number, field, marker):
    ident = edit.get('shape_id')
    if field in edit:
        selector = edit[field]
        prefix = f's{number:02d}{marker}'
        if not isinstance(selector, str) or not selector.startswith(prefix):
            raise ValueError(f'{field} does not identify source slide {number}')
        suffix = selector[len(prefix):]
        if ident is not None and str(ident) != suffix:
            raise ValueError(f'Conflicting shape_id and {field} on source slide {number}')
        ident = suffix
    if not isinstance(ident, (str, int)) or type(ident) is bool or not str(ident).isdigit():
        raise ValueError(f'Missing or invalid shape ID on source slide {number}')
    return str(ident)


def reviewed_regions(item, annotation, records, targets):
    from layout import contained

    regions = {}
    for region in annotation['regions']:
        anchor = records[str(region['anchor_shape_id'])]
        if anchor['limits'] or not anchor['box_emu']:
            raise ValueError('Cannot verify reviewed region coordinates')
        for slot in region['slots']:
            ident = slot['id']
            if ident in regions:
                raise ValueError('Duplicate reviewed slot')
            regions[ident] = (region, anchor, slot)
    review = item.get('binding_review')
    if not isinstance(review, dict):
        raise ValueError('Annotated source page needs a binding_review assignment map')
    seen_slots, seen_edits, confirmed = set(), set(), []
    for key, slot_id in review.items():
        if key not in targets or slot_id not in regions or slot_id in seen_slots:
            raise ValueError('Unknown or duplicate reviewed slot assignment')
        seen_slots.add(slot_id)
        seen_edits.add(key)
        ident, kind = targets[key]
        region, anchor, slot = regions[slot_id]
        node = records[ident]
        role = slot['role']
        expected_kind = 'text' if role in ('title', 'body') else role
        if ident != str(slot['content_shape_id']) or expected_kind != kind:
            raise ValueError(f'{key} targets shape {ident} outside its reviewed slot {slot_id}')
        if node['limits'] or not node['box_emu'] or not contained(node['box_emu'], anchor['box_emu']):
            raise ValueError(f'Cannot verify slide-space geometry for {key} in {region["id"]}')
        if 'shape_path' in slot and list(map(str, slot['shape_path'])) != node['path']:
            raise ValueError(f'Parent group path differs for {key} in {region["id"]}')
        confirmed.append({'region': region['id'], 'slot_id': slot_id, 'shape_id': ident,
                          'path': node['path'], 'coordinate_space': 'slide_emu'})
    if seen_edits != set(targets):
        raise ValueError('Every native edit on an annotated page requires a reviewed slot')
    absent = [name for name, (_, _, slot) in regions.items()
              if slot.get('required', True) and name not in seen_slots]
    if absent:
        raise ValueError('Missing reviewed assignments: ' + ', '.join(absent))
    return confirmed


def protected_targets(root, edited, protected):
    nodes = w.objects(root)
    protected = [str(ident) for ident in protected]
    if len(set(protected)) != len(protected) or any(ident not in nodes for ident in protected):
        raise ValueError('Protected IDs must name distinct objects on the selected source page')
    for ident in edited:
        if any(nodes[ident] is nodes[p] or nodes[ident] in nodes[p].iterancestors()
               or nodes[p] in nodes[ident].iterancestors() for p in protected):
            raise ValueError(f'Edit targets protected object or group: {ident}')
    return protected


def audit(source, plan, plan_dir, *, package=None, references=None):
    source_hash = w.sha(source)
    if plan.get('source_sha256') != source_hash:
        raise ValueError('Missing or stale source_sha256; analyze the current template first')
    if not isinstance(plan.get('slides'), list) or not plan['slides']:
        raise ValueError('Plan must contain slides')
    data = w.entries(source) if package is None else package
    refs = w.refs(source) if references is None else references
    annotations, scene, annotation_hash = {}, None, None
    if 'binding_annotations' in plan:
        from layout import package_scene

        spec = plan['binding_annotations']
        path = (Path(plan_dir) / spec['path']).resolve()
        annotation_hash = w.sha(path)
        regions = w.read_json(path)
        if (spec.get('sha256') != annotation_hash or regions.get('source_sha256') != source_hash
                or not isinstance(regions.get('review_note'), str) or not regions['review_note'].strip()):
            raise ValueError('Stale or unreviewed binding annotations')
        for page in regions['slides']:
            number = page['slide']
            if type(number) is not int or not 1 <= number <= len(refs) or number in annotations:
                raise ValueError('Binding annotations need distinct source pages')
            annotations[number] = page
        scene = package_scene(data, refs)
    pages = []
    for output_page, item in enumerate(plan['slides'], 1):
        number = item['source_slide']
        if type(number) is bool or not isinstance(number, (int, str)) or not str(number).isdigit() or not 1 <= int(number) <= len(refs):
            raise ValueError('source_slide is outside the template')
        number = int(number)
        root = w.xml(data[refs[number - 1].part_name])
        if w.duplicate_shape_ids(root):
            raise ValueError(f'Ambiguous shape IDs on source slide {number}')
        targets, used = {}, set()
        for name, (field, marker, kind) in EDIT_TARGETS.items():
            edits = item.get(name, [])
            if not isinstance(edits, list) or not all(isinstance(edit, dict) for edit in edits):
                raise ValueError(f'{name} must be an array of edits')
            for index, edit in enumerate(edits, 1):
                ident = shape_id(edit, number, field, marker)
                if ident in used:
                    raise ValueError(f'Duplicate native binding on output slide {output_page}: shape {ident}')
                used.add(ident)
                node = w.target_object(root, {'shape_id': ident}, number)
                if kind == 'text':
                    # Validate exact run mapping on a disposable XML tree.
                    w.replace_text(node, edit)
                elif kind == 'image' and w.blip_fill_node(node) is None:
                    raise ValueError(f'Image binding targets a non-picture object: {ident}')
                elif kind == 'table' and not node.xpath('.//a:tbl', namespaces=w.NS):
                    raise ValueError(f'Table binding targets a non-table object: {ident}')
                elif kind == 'chart' and not node.xpath('.//c:chart', namespaces=w.NS):
                    raise ValueError(f'Chart binding targets a non-chart object: {ident}')
                targets[f'{name}:{index}'] = (ident, kind)
        annotation = annotations.get(number)
        if 'binding_review' in item and not annotation:
            raise ValueError('Binding review has no hash-bound region annotations for this source page')
        if annotation:
            protected = protected_targets(root, used | set(item.get('remove_shapes', [])), annotation.get('protected_shape_ids', []))
            records = {o['shape_id']: o for o in scene['slides'][number - 1]['objects']}
            confirmed = reviewed_regions(item, annotation, records, targets)
        else:
            protected, confirmed = [], []
        pages.append({'slide': output_page, 'source_slide': number, 'protected_objects': protected,
                      'verified_region_bindings': confirmed, 'region_review': bool(annotation),
                      'targets': {key: {'shape_id': ident, 'kind': kind} for key, (ident, kind) in targets.items()}})
    if w.sha(source) != source_hash:
        raise ValueError('Template changed during binding audit')
    return {'schema': 'ppt-slidefit-binding-audit.v1', 'source_sha256': source_hash,
            'annotations_sha256': annotation_hash, 'passed': True, 'pages': pages}
