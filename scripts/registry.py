#!/usr/bin/env python3
"""Hash-bound local template storage and native component parameter contracts."""
from __future__ import annotations

import argparse
import contextlib
import copy
import hashlib
import io
import json
import math
import os
import re
import shutil
import tempfile
import time
from pathlib import Path, PurePosixPath

from jsonschema import Draft202012Validator
import components as atlas
import workbench as w
from import_objects import inheritance_signature

REGISTRY_SCHEMA = 'ppt-slidefit-registry.v1'
HASH = re.compile(r'^[0-9a-f]{64}$')
ROLES = {'title', 'body', 'caption', 'number', 'citation', 'image', 'decoration', 'content'}


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode('utf-8')


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


library_root = w.component_library_root


def template_dir(library, template_id):
    if not isinstance(template_id, str) or not HASH.fullmatch(template_id):
        raise ValueError('template_id must be the full source SHA256')
    path = library_root(library) / 'templates' / template_id
    if path.is_symlink():
        raise ValueError('Template cache cannot be a symlink')
    return path


def cache_file(root, relative):
    if not isinstance(relative, str) or '\\' in relative:
        raise ValueError('Invalid cache-relative path')
    parts = PurePosixPath(relative)
    if parts.is_absolute() or '..' in parts.parts or not parts.parts:
        raise ValueError('Cache path escapes the template entry')
    path = root / relative
    if path.is_symlink() or not path.resolve().is_relative_to(root.resolve()):
        raise ValueError('Cache path escapes the template entry')
    return path


@contextlib.contextmanager
def cache_lock(entry):
    """OS-owned lock, not a stale lock-file timestamp or process-id heuristic."""
    entry.mkdir(parents=True, exist_ok=True)
    with (entry / '.lock').open('a+b') as handle:
        handle.seek(0, 2)
        if handle.tell() == 0:
            handle.write(b'0'); handle.flush()
        deadline = time.monotonic() + 5
        acquired = False
        try:
            while not acquired:
                handle.seek(0)
                try:
                    if os.name == 'nt':
                        import msvcrt
                        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                    else:
                        import fcntl
                        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    acquired = True
                except OSError:
                    if time.monotonic() >= deadline:
                        raise ValueError('Template cache is busy; retry after the active ingestion')
                    time.sleep(.05)
            yield
        finally:
            if acquired:
                handle.seek(0)
                if os.name == 'nt':
                    import msvcrt
                    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(handle, fcntl.LOCK_UN)


def atomic_json(path, value):
    fd, temp = tempfile.mkstemp(prefix='.write-', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as handle:
            handle.write(canonical(value)); handle.flush(); os.fsync(handle.fileno())
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


def publish_new_json(path, value):
    """Publish a complete new plan atomically, never replacing a concurrent writer."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(prefix='.plan-', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as handle:
            handle.write(canonical(value)); handle.flush(); os.fsync(handle.fileno())
        try:
            os.link(temp, path)
        except FileExistsError as exc:
            raise ValueError('Plan output already exists; it was not overwritten') from exc
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


def load(library, template_id, revision=None):
    entry = template_dir(library, template_id)
    active = w.read_json(entry / 'active.json') if revision is None else None
    revision = active['revision'] if active else revision
    if not isinstance(revision, str) or not HASH.fullmatch(revision):
        raise ValueError('Invalid registration revision')
    root = entry / 'revisions' / revision
    if root.is_symlink():
        raise ValueError('Registration cache cannot be a symlink')
    manifest = w.read_json(root / 'manifest.json')
    if active and active.get('manifest_sha256') != digest(manifest):
        raise ValueError('Registration manifest was changed')
    if manifest.get('source_sha256') != template_id or manifest.get('revision') != revision:
        raise ValueError('Registration identity mismatch')
    source = cache_file(entry, 'source.pptx')
    if w.sha(source) != template_id:
        raise ValueError('Cached template is missing or corrupt')
    files = manifest.get('files', {})
    if not isinstance(files, dict) or not {'registry.json', 'catalog.json', 'annotations.json', 'analysis.json'} <= set(files):
        raise ValueError('Registration manifest lacks required files')
    for name, expected in files.items():
        if not HASH.fullmatch(str(expected)) or w.sha(cache_file(root, name)) != expected:
            raise ValueError('Registration file is missing or corrupt: ' + name)
    receipt = w.read_json(root / 'previews/render-report.json') if 'previews/render-report.json' in files else None
    expected_revision = digest({'source_sha256': template_id, 'annotations': w.read_json(root / 'annotations.json'),
                                'images': receipt.get('slide_images') if receipt else None, 'registry_schema': REGISTRY_SCHEMA,
                                **({'page_labels': w.read_json(root / 'page-labels.json')} if 'page-labels.json' in files else {})})
    if expected_revision != revision:
        raise ValueError('Registration revision no longer matches its inputs')
    registry = w.read_json(root / 'registry.json')
    if registry.get('schema') != REGISTRY_SCHEMA or registry.get('template_id') != template_id:
        raise ValueError('Unsupported registry schema or source identity')
    if active and active.get('registry_sha256') != w.sha(root / 'registry.json'):
        raise ValueError('Active registry hash mismatch')
    return {'entry': entry, 'root': root, 'revision': revision, 'source': source,
            'registry': registry, 'registry_sha256': w.sha(root / 'registry.json'), 'manifest': manifest}


def compile_registry(catalog):
    registered = []
    for item in catalog['components']:
        semantic = item.get('semantics', {})
        overrides = semantic.get('slots', {})
        if not isinstance(overrides, dict):
            raise ValueError('slots annotations must be keyed by stable slot ID')
        properties, required, slots = {}, [], []
        native_slots = [('text', slot) for slot in item['text_slots']] + [('image', slot) for slot in item.get('image_slots', [])]
        ids = {slot['slot_id'] for _, slot in native_slots}
        if set(overrides) - ids:
            raise ValueError('Annotation references an unknown slot on ' + item['component_id'])
        blocked = []
        for kind, slot in native_slots:
            sid = slot['slot_id']; override = overrides.get(sid, {})
            if not isinstance(override, dict) or set(override) - {'name', 'role', 'static', 'reason'}:
                raise ValueError('Unknown slot annotation field')
            role = override.get('role', 'image' if kind == 'image' else 'content')
            if not isinstance(role, str) or role not in ROLES or type(override.get('static', False)) is not bool:
                raise ValueError('Invalid slot role or static flag')
            if 'name' in override and (not isinstance(override['name'], str) or not override['name'].strip()):
                raise ValueError('Slot names must be nonempty strings')
            static = override.get('static', False)
            if static and (not isinstance(override.get('reason'), str) or not override['reason'].strip()):
                raise ValueError('Static slots require an explicit reason')
            record = dict(slot, kind=kind, role=role, name=override.get('name', sid), static=static,
                          static_reason=override.get('reason'))
            slots.append(record)
            if static:
                continue
            if kind == 'text':
                if slot['accepts_plain_text']:
                    prop = {'type': 'string', 'description': f"{record['name']}; preserve {sum(bool(p) for p in slot['paragraphs'])} populated paragraphs"}
                else:
                    count = len(slot['node_texts'])
                    prop = {'type': 'object', 'properties': {'node_texts': {'type': 'array', 'items': {'type': 'string'}, 'minItems': count, 'maxItems': count}},
                            'required': ['node_texts'], 'additionalProperties': False,
                            'description': record['name'] + '; retain empty runs and map emphasis by meaning'}
            else:
                prop = {'type': 'object', 'properties': {'path': {'type': 'string', 'minLength': 1},
                        'crop_center': {'type': 'array', 'prefixItems': [{'type': 'number', 'minimum': 0, 'maximum': 1}] * 2, 'minItems': 2, 'maxItems': 2}},
                        'required': ['path'], 'additionalProperties': False}
                if not slot['edit_supported']:
                    blocked.append('unsupported_image_slot:' + sid)
            properties[sid] = prop; required.append(sid)
        tags = semantic.get('tags', [])
        if not isinstance(tags, list) or not all(isinstance(t, str) for t in tags):
            raise ValueError('Component tags must be strings')
        if 'description' in semantic and not isinstance(semantic['description'], str):
            raise ValueError('Component description must be a string')
        registered.append({'component_id': item['component_id'], 'source_slide': item['source_slide'], 'shape_id': item['shape_id'],
                           'name': semantic.get('name', item['source_name']), 'description': semantic.get('description', semantic.get('name', 'Unreviewed native object')),
                           'content_shapes': semantic.get('content_shapes', []), 'item_count': semantic.get('item_count'), 'tags': tags,
                           **{k: semantic[k] for k in ('use_when', 'avoid_when') if k in semantic},
                           'reviewed': item['semantic_review'] == 'model_or_human_annotated',
                           'usable': item['borrow_candidate'] and not blocked, 'limits': item['limits'] + blocked,
                           'box_emu': item['box_emu'], 'preview': item['preview'], 'slots': slots,
                           'parameters': {'$schema': 'https://json-schema.org/draft/2020-12/schema', 'type': 'object', 'properties': properties,
                                          'required': required, 'additionalProperties': False},
                           'variants': semantic.get('variants', [])})
        if 'table_grid' in item:
            registered[-1]['table_grid'] = item['table_grid']
    by_id = {r['component_id']: r for r in registered}
    for record in registered:
        Draft202012Validator.check_schema(record['parameters'])
        names = set()
        if not isinstance(record['variants'], list):
            raise ValueError('variants must be a list of real component references')
        for variant in record['variants']:
            if not isinstance(variant, dict) or set(variant) - {'name', 'component_id', 'description'}:
                raise ValueError('Invalid variant definition')
            name = variant.get('name'); target = by_id.get(variant.get('component_id'))
            if not isinstance(name, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,64}', name) or name == 'default' or name in names:
                raise ValueError('Variant names must be unique identifiers')
            if not target or not target['reviewed'] or not target['usable'] or target['component_id'] == record['component_id']:
                raise ValueError('Variants must reference another reviewed, reusable component in the same template')
            if target['item_count'] != record['item_count'] or not set(target['content_shapes']) & set(record['content_shapes']):
                raise ValueError('Variants must represent the same content structure and item count')
            names.add(name)
    return {'schema': REGISTRY_SCHEMA, 'template_id': catalog['source_sha256'], 'canvas_emu': catalog['canvas_emu'],
            'page_count': len(catalog['slides']), 'components': registered,
            'policy': 'Original page first; same-template native components only; labels are reviewed, not inferred automatically.'}


def ingest(source, library=None, annotations=None, previews=None, catalog_path=None, page_labels=None):
    if annotations and catalog_path:
        raise ValueError('Use annotations or legacy catalog, not both')
    payload = Path(source).resolve().read_bytes(); template_id = hashlib.sha256(payload).hexdigest()
    entry = template_dir(library, template_id)
    with cache_lock(entry):
        existing = load(library, template_id) if (entry / 'active.json').exists() else None
        if existing and not any([annotations, previews, catalog_path, page_labels]):
            return public_ingest(existing, True)
        source_path = entry / 'source.pptx'
        if source_path.exists():
            if source_path.is_symlink() or w.sha(source_path) != template_id:
                raise ValueError('Cached template is corrupt; do not overwrite it')
        else:
            fd, temp = tempfile.mkstemp(prefix='.source-', dir=entry)
            try:
                with os.fdopen(fd, 'wb') as handle:
                    handle.write(payload); handle.flush(); os.fsync(handle.fileno())
                os.rename(temp, source_path)
            finally:
                if os.path.exists(temp):
                    os.unlink(temp)
        if catalog_path:
            old = w.read_json(catalog_path)
            if old.get('schema') != 'ppt-slidefit-components.v1' or old.get('source_sha256') != template_id:
                raise ValueError('Legacy catalog does not match this template')
            annotation_data = {'source_sha256': template_id, 'components': [c['semantics'] for c in old['components'] if c.get('semantic_review') == 'model_or_human_annotated']}
        elif annotations:
            annotation_data = w.read_json(annotations)
        elif existing:
            annotation_data = w.read_json(existing['root'] / 'annotations.json')
        else:
            annotation_data = {'source_sha256': template_id, 'components': []}
        if annotation_data.get('source_sha256') != template_id:
            raise ValueError('Annotations belong to another template version')
        preview_dir = Path(previews).resolve() if previews else existing['root'] / 'previews' if existing and (existing['root'] / 'previews').is_dir() else None
        if annotation_data.get('components') and preview_dir is None:
            raise ValueError('Reviewed registration requires hash-bound rendered page previews')
        receipt = w.read_json(preview_dir / 'render-report.json') if preview_dir else None
        labels_path = page_labels or (existing['root'] / 'page-labels.json'
                                      if existing and 'page-labels.json' in existing['manifest']['files'] else None)
        labels = w.read_json(labels_path) if labels_path else None
        if labels is not None and receipt is None:
            raise ValueError('Reviewed page labels require the corresponding PowerPoint previews')
        if labels is not None and labels.get('render_report_sha256') != w.sha(preview_dir / 'render-report.json'):
            raise ValueError('Page labels were not reviewed against this exact render report')
        # build() validates the complete receipt and each image before publication.
        revision = digest({'source_sha256': template_id, 'annotations': annotation_data,
                           'images': receipt.get('slide_images') if receipt else None, 'registry_schema': REGISTRY_SCHEMA,
                           **({'page_labels': labels} if labels is not None else {})})
        destination = entry / 'revisions' / revision
        if destination.exists():
            cached = load(library, template_id, revision)
            atomic_json(entry / 'active.json', {'revision': revision, 'manifest_sha256': digest(cached['manifest']), 'registry_sha256': cached['registry_sha256']})
            return public_ingest(cached, True)
        (entry / 'revisions').mkdir(exist_ok=True)
        stage = Path(tempfile.mkdtemp(prefix='.ingest-', dir=entry))
        try:
            w.write_json(stage / 'annotations.json', annotation_data)
            if preview_dir:
                cached_previews = stage / 'previews'; cached_previews.mkdir()
                for index in range(1, len(w.refs(source_path)) + 1):
                    name = f'slide-{index:03d}.png'; shutil.copy2(preview_dir / name, cached_previews / name)
                shutil.copy2(preview_dir / 'render-report.json', cached_previews / 'render-report.json')
            else:
                cached_previews = None
            catalog = atlas.build(source_path, stage / 'catalog.json', cached_previews, stage / 'annotations.json')
            catalog['source_pptx'] = '../../source.pptx'
            w.write_json(stage / 'catalog.json', catalog)
            registry = compile_registry(catalog)
            w.write_json(stage / 'registry.json', registry)
            analysis = w.read_json(existing['root'] / 'analysis.json') if existing else w.analyze(source_path)
            if labels is not None:
                import page_design
                w.write_json(stage / 'page-labels.json', labels)
                # The staging directory and the final revision have different depths.
                analysis['source_pptx'] = str(source_path)
                w.write_json(stage / 'analysis.json', analysis)
                page_catalog = page_design.catalog(stage / 'analysis.json', cached_previews, stage / 'page-labels.json',
                                                   stage / 'page-catalog.json')
                page_catalog.update(source_pptx='../../source.pptx', previews='previews')
                for page in page_catalog['pages']:
                    page['preview'] = f'previews/slide-{page["slide"]:03d}.png'
                w.write_json(stage / 'page-catalog.json', page_catalog)
            analysis['source_pptx'] = '../../source.pptx'
            w.write_json(stage / 'analysis.json', analysis)
            files = {p.relative_to(stage).as_posix(): w.sha(p) for p in stage.rglob('*') if p.is_file()}
            manifest = {'source_sha256': template_id, 'revision': revision, 'files': files}
            w.write_json(stage / 'manifest.json', manifest)
            os.rename(stage, destination)
            active = {'revision': revision, 'manifest_sha256': digest(manifest), 'registry_sha256': w.sha(destination / 'registry.json')}
            atomic_json(entry / 'active.json', active)
        finally:
            # Only this invocation's verified staging directory is removed.
            if stage.is_dir() and stage.parent.resolve() == entry.resolve() and stage.name.startswith('.ingest-'):
                shutil.rmtree(stage)
        return public_ingest(load(library, template_id), False)


def public_ingest(loaded, reused):
    return {'template_id': loaded['registry']['template_id'], 'revision': loaded['revision'],
            'registry_sha256': loaded['registry_sha256'], 'source_pptx': str(loaded['source']),
            'analysis': str(loaded['root'] / 'analysis.json'),
            'page_catalog': str(loaded['root'] / 'page-catalog.json') if 'page-catalog.json' in loaded['manifest']['files'] else None,
            'components': len(loaded['registry']['components']),
            'reviewed_usable': sum(c['reviewed'] and c['usable'] for c in loaded['registry']['components']), 'cache_reused': reused}


def resolve_component(loaded, component_id, variant=None):
    if not isinstance(component_id, str):
        raise ValueError('component_id must be a string')
    if variant is not None and (not isinstance(variant, str) or not variant):
        raise ValueError('variant must be a nonempty name or omitted')
    by_id = {c['component_id']: c for c in loaded['registry']['components']}
    record = by_id.get(component_id)
    if not record or not record['reviewed'] or not record['usable']:
        raise ValueError('Component is unknown, unreviewed or not reusable')
    if variant and variant != 'default':
        choice = next((v for v in record['variants'] if v['name'] == variant), None)
        if choice is None:
            raise ValueError('Unknown component variant')
        record = by_id[choice['component_id']]
    return record


def search(library, template_id, query='', content_shape=None, item_count=None, destination_slide=None):
    loaded = load(library, template_id)
    return {'template_id': template_id, 'registry_sha256': loaded['registry_sha256'], 'automatic_selection': False,
            'candidates': search_records(loaded, query, content_shape, item_count, destination_slide)}


def search_records(loaded, query, content_shape, item_count, destination_slide, package=None, refs=None):
    candidates = []
    if content_shape is not None and content_shape not in atlas.CONTENT_SHAPES:
        raise ValueError('Unsupported content shape')
    if item_count is not None and (type(item_count) is not int or item_count < 1):
        raise ValueError('item_count must be positive')
    if destination_slide is not None and (type(destination_slide) is not int or not 1 <= destination_slide <= loaded['registry']['page_count']):
        raise ValueError('destination_slide is outside the template')
    if destination_slide is not None and package is None:
        package = w.entries(loaded['source'])
        refs = w.refs(loaded['source'])
    signature = inheritance_signature(package, refs[destination_slide - 1].part_name) if destination_slide else None
    for record in loaded['registry']['components']:
        if not record['reviewed'] or not record['usable']:
            continue
        if content_shape and content_shape not in record['content_shapes'] or item_count and item_count != record['item_count']:
            continue
        if destination_slide and ('table_grid' in record or record['source_slide'] == destination_slide or inheritance_signature(package, refs[record['source_slide'] - 1].part_name) != signature):
            continue
        haystack = ' '.join([record['name'] or '', record['description']] + record['tags'] + record['content_shapes']).casefold()
        if query and not all(term in haystack for term in query.casefold().split()):
            continue
        candidates.append(record)
    return candidates


def suggest(library, template_id, request_path):
    from layout import place_component, placement_region

    request = w.read_json(request_path)
    if not isinstance(request, dict) or request.get('source_sha256') != template_id:
        raise ValueError('Component request must bind the target template SHA256')
    for field in ('purpose', 'material_source'):
        if not isinstance(request.get(field), str) or not request[field].strip():
            raise ValueError(f'Component request must state {field}')
    destination = request.get('destination_slide')
    content_shape = request.get('content_shape')
    count = request.get('item_count')
    if not isinstance(content_shape, str) or content_shape not in atlas.CONTENT_SHAPES or type(count) is not int or count < 1:
        raise ValueError('Provide a supported content shape and positive item count')
    roles = request.get('slot_roles', [])
    protected_ids = request.get('protect_shape_ids', [])
    for values, label in [(roles, 'slot_roles'), (protected_ids, 'protect_shape_ids')]:
        if not isinstance(values, list) or not all(isinstance(v, str) and v.strip() for v in values):
            raise ValueError(f'{label} must be a list of nonempty strings')
    if set(roles) - ROLES:
        raise ValueError('Invalid slot role')
    loaded = load(library, template_id)
    package = w.entries(loaded['source'])
    refs = w.refs(loaded['source'])
    if type(destination) is not int or not 1 <= destination <= len(refs):
        raise ValueError('destination_slide is outside the template')
    region, protected = placement_region(package, refs[destination - 1], request.get('region_pt'), protected_ids)
    x, y, _, _ = region
    records = search_records(loaded, '', content_shape, count, destination, package, refs)
    candidates, excluded = [], []
    for record in records:
        ident = record['component_id']
        slots = [o for o in record['slots'] if not o['static']]
        available = [slot['role'] for slot in slots]
        if any(roles.count(role) > available.count(role) for role in set(roles)):
            excluded.append({'component_id': ident, 'reason': 'missing_editable_slot_roles'})
            continue
        try:
            place_component(record, region, protected)
        except ValueError as exc:
            excluded.append({'component_id': ident, 'reason': str(exc)})
            continue
        preview = record['preview'].replace('\\', '/') if record['preview'] else None
        candidates.append({'component_id': ident, 'name': record['name'], 'description': record['description'],
                           'source_slide': record['source_slide'],
                           'preview': str(cache_file(loaded['root'], preview)) if preview in loaded['manifest']['files'] else None,
                           'editable_slots': [{'id': slot['slot_id'], 'role': slot['role'],
                                               'source_visual_units': slot.get('source_visual_units')} for slot in slots],
                           'registry_plan_hint': {'component_id': ident, 'position_emu': {'x': x, 'y': y}},
                           **{k: record[k] for k in ('use_when', 'avoid_when') if k in record}})
    return {'template_id': template_id, 'registry_sha256': loaded['registry_sha256'], 'request': request,
            'candidates': candidates, 'excluded': excluded, 'automatic_selection': False,
            'next_action': 'inspect_previews_and_fill_selected_component' if candidates else 'select_another_region_or_page'}


def parameter_schema(library, template_id, component_id, variant=None):
    loaded = load(library, template_id); record = resolve_component(loaded, component_id, variant)
    return {'template_id': template_id, 'registry_sha256': loaded['registry_sha256'], 'component_id': record['component_id'],
            **({'table_grid': record['table_grid'], 'edit_field': 'table.cells'} if 'table_grid' in record else {}),
            'slots': record['slots'], 'parameters': record['parameters']}


def component_edit(loaded, instance, bind_image, warnings):
    """Compile a registered component into one native borrow edit."""
    if not isinstance(instance, dict) or set(instance) - {'component_id', 'variant', 'position_emu', 'props'}:
        raise ValueError('Unknown component instance field')
    record = resolve_component(loaded, instance.get('component_id'), instance.get('variant'))
    props = instance.get('props')
    errors = sorted(Draft202012Validator(record['parameters']).iter_errors(props), key=lambda e: str(list(e.path)))
    if errors:
        raise ValueError('Invalid component parameters: ' + '; '.join(e.message for e in errors))
    edit = {'source_slide': record['source_slide'], 'shape_id': record['shape_id']}
    if 'position_emu' in instance:
        edit['position_emu'] = instance['position_emu']
    for slot in record['slots']:
        if slot['static']:
            continue
        value = props[slot['slot_id']]
        if slot['kind'] == 'text':
            replacement = {'shape_id': slot['shape_id']}
            replacement.update({'text': value} if slot['accepts_plain_text'] else {'node_texts': value['node_texts']})
            if slot['shape_id'] == record['shape_id']:
                edit.update({k: v for k, v in replacement.items() if k != 'shape_id'})
            else:
                edit.setdefault('replacements', []).append(replacement)
            text = value if isinstance(value, str) else ''.join(value['node_texts'])
            if atlas._visual_width(text) > slot['source_visual_units']:
                warnings.append({'component_id': record['component_id'], 'slot_id': slot['slot_id'], 'kind': 'higher_text_density_requires_render_review'})
        else:
            image = dict(value, shape_id=slot['shape_id'])
            bind_image(image)
            edit.setdefault('image_edits', []).append(image)
    return edit


def make_plan(library, template_id, bindings_path, output):
    output = Path(output).resolve(); bindings_path = Path(bindings_path).resolve()
    if output.exists() or output == bindings_path:
        raise ValueError('Use a new plan output path')
    loaded = load(library, template_id); bindings = w.read_json(bindings_path)
    if set(bindings) - {'registry_sha256', 'material_source', 'slides'}:
        raise ValueError('Unknown bindings field')
    if bindings.get('registry_sha256') != loaded['registry_sha256']:
        raise ValueError('Bindings use a stale registry; fetch the current schema')
    if not isinstance(bindings.get('material_source'), str) or not bindings['material_source'].strip():
        raise ValueError('Bindings must record their material source')
    if not isinstance(bindings.get('slides'), list) or not bindings['slides']:
        raise ValueError('Bindings require a nonempty slides array')
    package = w.entries(loaded['source']); refs = w.refs(loaded['source']); slides = []; warnings = []; image_inputs = {}

    def bind_image(image):
        image['path'] = str((bindings_path.parent / image['path']).resolve())
        current = w.sha(image['path'])
        if image['path'] in image_inputs and image_inputs[image['path']] != current:
            raise ValueError('Replacement image changed during planning')
        image_inputs[image['path']] = current
        image['image_sha256'] = current
    for page in bindings['slides']:
        if not isinstance(page, dict) or set(page) - {'source_slide', 'purpose', 'components', 'replacements', 'image_edits', 'table_edits', 'chart_edits'}:
            raise ValueError('Invalid destination page fields')
        index = page.get('source_slide')
        if type(index) is not int or not 1 <= index <= len(refs):
            raise ValueError('Destination source_slide is outside the template')
        for key in ['components', 'replacements', 'image_edits', 'table_edits', 'chart_edits']:
            if not isinstance(page.get(key, []), list):
                raise ValueError(key + ' must be an array')
        for edit in page.get('replacements', []):
            if not isinstance(edit, dict) or set(edit) - {'shape_id', 'slot_id', 'text', 'node_texts'}:
                raise ValueError('Unknown original-page text edit parameter')
            if sum(k in edit for k in ['shape_id', 'slot_id']) != 1 or sum(k in edit for k in ['text', 'node_texts']) != 1:
                raise ValueError('Text edit needs one target and one text representation')
        for image in page.get('image_edits', []):
            if not isinstance(image, dict) or set(image) - {'shape_id', 'path', 'crop_center'} or not {'shape_id', 'path'} <= set(image):
                raise ValueError('Unknown or missing original-page image edit parameter')
        for table in page.get('table_edits', []):
            if not isinstance(table, dict) or set(table) - {'table_id', 'shape_id', 'cells'} or not isinstance(table.get('cells'), list):
                raise ValueError('Invalid table edit parameters')
            for cell in table['cells']:
                if not isinstance(cell, dict) or set(cell) != {'row', 'col', 'text'} or any(type(cell[k]) is not int or cell[k] < 0 for k in ['row', 'col']) or not isinstance(cell['text'], str):
                    raise ValueError('Invalid table cell parameters')
        for chart in page.get('chart_edits', []):
            if not isinstance(chart, dict) or set(chart) != {'chart_id', 'categories', 'series'} or not isinstance(chart['series'], list):
                raise ValueError('Invalid chart edit parameters')
            if any(not isinstance(series, dict) or set(series) != {'name', 'values'} for series in chart['series']):
                raise ValueError('Invalid chart series parameters')
            categories = chart['categories']
            if not isinstance(categories, list) or not categories or not chart['series']:
                raise ValueError('Chart categories and series must be nonempty arrays')
            def finite_number(value):
                if type(value) not in (int, float):
                    return False
                try:
                    return math.isfinite(value)
                except OverflowError:
                    return False
            if any(not isinstance(category, str) and not finite_number(category) for category in categories):
                raise ValueError('Chart categories must be strings or finite numbers')
            for series in chart['series']:
                values = series['values']
                if not isinstance(series['name'], str) or not isinstance(values, list) or len(values) != len(categories) or not all(finite_number(value) for value in values):
                    raise ValueError('Chart values must be finite numbers matching categories; bool/null are not numbers')
        result = {k: copy.deepcopy(v) for k, v in page.items() if k != 'components'}
        root = w.xml(package[refs[index - 1].part_name]); probe = dict(package)
        for replacement in page.get('replacements', []):
            w.replace_text(w.target_object(root, replacement, index), replacement)
        for image in result.get('image_edits', []):
            bind_image(image)
            w.replace_image(probe, refs[index - 1].part_name, root, dict(image, _source_slide=index), bindings_path.parent)
        borrowed = []
        for instance in page.get('components', []):
            edit = component_edit(loaded, instance, bind_image, warnings)
            w.borrow_object(probe, package, refs, root, refs[index - 1].part_name, edit, bindings_path.parent)
            borrowed.append(edit)
        if borrowed:
            result['borrow_objects'] = borrowed
        slides.append(result)
    # The existing checker remains authoritative for supported tables/charts.
    check = w.check_plan(w.read_json(loaded['root'] / 'analysis.json'), {'slides': [dict(s, replacements=[]) for s in slides]})
    if check['summary']['error']:
        raise ValueError('Plan contains unsupported table/chart edits')
    if any(w.sha(path) != expected for path, expected in image_inputs.items()):
        raise ValueError('Replacement image changed during planning')
    plan = {'source_sha256': template_id, 'source_pptx': str(loaded['source']), 'material_source': bindings['material_source'], 'slides': slides,
            'image_inputs': [{'path': path, 'sha256': expected} for path, expected in sorted(image_inputs.items())]}
    plan['registry_binding'] = {'library': str(library_root(library)), 'template_id': template_id, 'revision': loaded['revision'],
                                'registry_sha256': loaded['registry_sha256'], 'manifest_sha256': digest(loaded['manifest']), 'plan_sha256': digest(plan)}
    publish_new_json(output, plan)
    return {'output': str(output), 'source_pptx': str(loaded['source']), 'warnings': warnings, 'visual_review': 'required'}


def verify_plan_binding(plan):
    binding = plan['registry_binding']
    loaded = load(binding['library'], binding['template_id'], binding['revision'])
    content = {k: v for k, v in plan.items() if k != 'registry_binding'}
    if loaded['registry_sha256'] != binding['registry_sha256'] or digest(loaded['manifest']) != binding['manifest_sha256'] or digest(content) != binding['plan_sha256'] or plan['source_sha256'] != binding['template_id']:
        raise ValueError('Registry-bound plan or its cached registration has changed')
    used = {image['path'] for page in plan['slides'] for image in page.get('image_edits', [])}
    used.update(image['path'] for page in plan['slides'] for component in page.get('borrow_objects', []) for image in component.get('image_edits', []))
    inputs = plan.get('image_inputs', [])
    if len(inputs) != len(used) or {i['path'] for i in inputs} != used:
        raise ValueError('Registry-bound plan lacks exact replacement image identities')
    if any(w.sha(image['path']) != image['sha256'] for image in inputs):
        raise ValueError('Replacement image changed after the plan was created')


def main():
    parser = argparse.ArgumentParser(description=__doc__); parser.add_argument('--library')
    sub = parser.add_subparsers(dest='command', required=True)
    add = sub.add_parser('ingest'); add.add_argument('source'); add.add_argument('--annotations'); add.add_argument('--previews'); add.add_argument('--catalog'); add.add_argument('--page-labels')
    discovery = sub.add_parser('discover'); discovery.add_argument('request')
    listing = sub.add_parser('list'); listing.add_argument('template_id', nargs='?')
    for name in ['search', 'schema', 'suggest', 'plan']:
        child = sub.add_parser(name); child.add_argument('template_id')
        if name == 'search':
            child.add_argument('--query', default=''); child.add_argument('--content-shape'); child.add_argument('--item-count', type=int); child.add_argument('--destination-slide', type=int)
        elif name == 'schema':
            child.add_argument('component_id'); child.add_argument('--variant')
        elif name == 'suggest':
            child.add_argument('request')
        else:
            child.add_argument('bindings'); child.add_argument('-o', '--output', required=True)
    args = parser.parse_args()
    if args.command == 'ingest':
        result = ingest(args.source, args.library, args.annotations, args.previews, args.catalog, args.page_labels)
    elif args.command == 'discover':
        from library_discovery import discover
        result = discover(w.read_json(args.request), library=args.library)
    elif args.command == 'list':
        if args.template_id:
            loaded = load(args.library, args.template_id)
            result = {'template_id': args.template_id, 'registry_sha256': loaded['registry_sha256'], 'components': loaded['registry']['components']}
        else:
            root = library_root(args.library) / 'templates'
            result = [public_ingest(load(args.library, p.name), True) for p in sorted(root.iterdir()) if p.is_dir() and HASH.fullmatch(p.name) and (p / 'active.json').exists()] if root.exists() else []
    elif args.command == 'search':
        result = search(args.library, args.template_id, args.query, args.content_shape, args.item_count, args.destination_slide)
    elif args.command == 'suggest':
        result = suggest(args.library, args.template_id, args.request)
    elif args.command == 'schema':
        result = parameter_schema(args.library, args.template_id, args.component_id, args.variant)
    else:
        result = make_plan(args.library, args.template_id, args.bindings, args.output)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    try:
        main()
    except (ValueError, OSError, KeyError, TypeError) as exc:
        raise SystemExit('Registry error: ' + str(exc)) from exc
