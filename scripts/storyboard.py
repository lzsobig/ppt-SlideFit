#!/usr/bin/env python3
"""Page-by-page visual decisions compiled to the existing native template editor."""
import argparse
import copy
import hashlib
import importlib.util
import json
import math
from pathlib import Path

import workbench as w
import media_assets
from recommend import recommend, load_primary

MODES = {'evidence-image', 'photo-explanation', 'comparison', 'process', 'text-only', 'native-data'}


def digest(data):
    return hashlib.sha256(json.dumps(data, ensure_ascii=False, sort_keys=True).encode('utf-8')).hexdigest()


def nonempty(value):
    return isinstance(value, str) and bool(value.strip())


def draft(analysis, brief, assets, output, evidence=None, design=None, page_catalog=None,
          *, library=None, discover_library=False, plan_global=False):
    if Path(output).exists():
        raise ValueError('Storyboard output must be new')
    source = load_primary(analysis)
    content = w.read_json(brief)
    catalog = media_assets.verify(assets)
    root = w.component_library_root(library)
    primary_active = root / 'templates' / source['sha256'] / 'active.json'
    entries, library_warnings = {}, []
    if discover_library or (page_catalog is None and primary_active.is_file()):
        try:
            from library_discovery import local_entries
        except ModuleNotFoundError as exc:
            if discover_library or exc.name != 'jsonschema':
                raise
            library_warnings = [{'reason': 'Optional registry dependency jsonschema is not installed'}]
        else:
            entries, library_warnings = local_entries(root, None if discover_library else [source['sha256']])
        main = entries.get(source['sha256'])
        if not page_catalog and main and main['pages']:
            page_catalog = main['loaded']['root'] / 'page-catalog.json'
    shortlist = recommend(analysis, brief, page_catalog=page_catalog,
                          reviewed_only=bool(entries.get(source['sha256'], {}).get('pages')))
    pages = []
    for message, match in zip(content['messages'], shortlist['matches']):
        pages.append({'message_id': message['id'], 'title': message.get('title', ''),
                      'takeaway': message.get('so_what', ''), 'composition': '',
                      **({'narrative': message['narrative']} if 'narrative' in message else {}),
                      'source_slide': None, 'selection_reason': '', 'reviewed': False,
                      'candidates': match['primary_candidates'], 'title_shape_id': None,
                      'text_bindings': [], 'retained_images': {},
                      'visual': {'mode': None, 'reason': '', 'images': [],
                                 'asset_candidates': [a['id'] for a in catalog['assets']],
                                 'acquisition_requests': []}})
    result = {'schema': 'ppt-slidefit-storyboard.v1', 'source_pptx': source['path'],
              'source_sha256': source['sha256'], 'brief': str(Path(brief).resolve()),
              'brief_sha256': w.sha(brief), 'assets': str(Path(assets).resolve()),
              'assets_sha256': w.sha(assets), 'pages': pages,
              'limits': 'Draft candidates are not page choices; agent inspects source pages and images before binding.'}
    if plan_global:
        from page_selection import base_outline
        result['outline_proposal'] = base_outline(analysis, brief, page_catalog)
    if 'narrative_arcs' in content:
        from page_selection import narrative_arcs

        result['narrative_arcs'] = narrative_arcs(content)
    if discover_library:
        from library_discovery import page_matches
        for page, message in zip(pages, content['messages']):
            all_matches = page_matches(message, entries, source['sha256'])
            page['library_candidates'] = [c for c in all_matches if c['template_id'] != source['sha256']][:3]
    if library_warnings:
        result['library_warnings'] = library_warnings
    if library is not None:
        result['component_library'] = str(root)
    for name, file in [('evidence', evidence), ('design', design), ('page_catalog', page_catalog)]:
        if file is not None:
            result[name] = str(Path(file).resolve())
            result[name + '_sha256'] = w.sha(file)
    w.write_json(output, result)
    return result


def checked(path):
    plan = w.read_json(path)
    if not isinstance(plan, dict) or plan.get('schema') != 'ppt-slidefit-storyboard.v1':
        raise ValueError('Unsupported storyboard schema')
    for target, expected in [('source_pptx', 'source_sha256'), ('brief', 'brief_sha256'), ('assets', 'assets_sha256')]:
        if w.sha(plan[target]) != plan[expected]:
            raise ValueError(f'Stale storyboard input: {target}')
    content = w.read_json(plan['brief'])
    if not isinstance(content, dict):
        raise ValueError('Content brief must be an object')
    for name in ('evidence', 'design', 'page_catalog'):
        if name in plan and w.sha(plan[name]) != plan.get(name + '_sha256'):
            raise ValueError(f'Stale storyboard input: {name}')
    if plan.get('page_catalog'):
        from page_design import verify_catalog
        if verify_catalog(plan['page_catalog'])['source_sha256'] != plan['source_sha256']:
            raise ValueError('Page catalog belongs to a different template')
    if content.get('profile', 'general') in {'research', 'roadshow'}:
        spec = importlib.util.spec_from_file_location('slidefit_content_profile', Path(__file__).with_name('profile.py'))
        content_profile = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(content_profile)
        audit = content_profile.validate(plan['brief'], plan.get('evidence'), plan.get('design'))
        if not audit['passed']:
            raise ValueError('Profile audit failed: ' + ', '.join(e['code'] for e in audit['errors']))
    evidence_items = {i['id']: i for i in w.read_json(plan['evidence'])['items']} if plan.get('evidence') else {}
    catalog = media_assets.verify(plan['assets'])
    assets = {a['id']: a for a in catalog['assets']}
    rows = content.get('messages') if isinstance(content, dict) else None
    if (not isinstance(rows, list) or not rows
            or any(not isinstance(m, dict) or not nonempty(m.get('id')) for m in rows)
            or len({m['id'] for m in rows}) != len(rows)):
        raise ValueError('Content messages require distinct nonempty IDs')
    messages = {m['id']: m for m in content['messages']}
    pages = plan.get('pages')
    if not isinstance(pages, list) or not pages:
        raise ValueError('Storyboard needs pages')
    if any(not isinstance(p, dict) or not isinstance(p.get('message_id'), str) for p in pages):
        raise ValueError('Each page needs a message_id')
    if sorted(p['message_id'] for p in pages) != sorted(messages):
        raise ValueError('Every content message must be planned exactly once; split content messages before drafting')
    if 'narrative_arcs' in content or 'narrative_arcs' in plan:
        from page_selection import narrative_arcs

        if plan.get('narrative_arcs') != narrative_arcs(content, (page['message_id'] for page in pages)):
            raise ValueError('Storyboard narrative arcs must match the approved brief and page order')
    package, refs = w.entries(plan['source_pptx']), w.refs(plan['source_pptx'])
    slides, warnings = [], []
    registration = None
    for page in pages:
        ident = page['message_id']
        allowed = {'message_id', 'title', 'takeaway', 'composition', 'source_slide', 'selection_reason',
                   'reviewed', 'candidates', 'title_shape_id', 'text_bindings', 'retained_images',
                   'visual', 'table_edits', 'chart_edits', 'retained_data_objects', 'notes', 'slide_links', 'narrative', 'library_candidates', 'component_bindings',
                   'binding_review', 'remove_shapes'}
        if set(page) - allowed:
            raise ValueError('Unknown page instructions: ' + ', '.join(sorted(set(page) - allowed)))
        if page.get('reviewed') is not True:
            raise ValueError(f'{ident}: source page visual review required')
        for key in ('title', 'selection_reason', 'takeaway', 'composition'):
            if not nonempty(page.get(key)):
                raise ValueError(f'{ident}: missing page decision {key}')
        if 'narrative' in page and page['narrative'] != messages[ident].get('narrative'):
            raise ValueError('Page narrative must match the content brief; revise the brief then redraft')
        if page['title'] != messages[ident].get('title'):
            raise ValueError('Page title must match the content brief; revise the brief then redraft')
        if 'notes' in page and not isinstance(page['notes'], str):
            raise ValueError('Page notes must be a string')
        number = page.get('source_slide')
        if type(number) is not int or not 1 <= number <= len(refs):
            raise ValueError('Invalid source_slide')
        root = w.xml(package[refs[number - 1].part_name])
        replacements = page.get('text_bindings')
        if not isinstance(replacements, list) or not replacements:
            raise ValueError(f'{ident}: exact text bindings required')
        seen = set()
        title_text = None
        for edit in replacements:
            if not isinstance(edit, dict) or not nonempty(edit.get('shape_id')) or edit['shape_id'] in seen:
                raise ValueError('Text bindings need distinct shape IDs')
            if set(edit) - {'shape_id', 'text', 'node_texts'} or ('text' in edit) == ('node_texts' in edit):
                raise ValueError('Text bindings accept exactly one of text/node_texts; no geometry or style overrides')
            seen.add(edit['shape_id'])
            patched = copy.deepcopy(w.target_object(root, edit, number))
            w.replace_text(patched, edit)
            if edit['shape_id'] == page.get('title_shape_id'):
                title_text = '\n'.join(''.join(p.xpath('.//a:t/text()', namespaces=w.NS)) for p in patched.xpath('./p:txBody/a:p', namespaces=w.NS))
        if title_text != page['title']:
            raise ValueError('Title slot must contain the planned title exactly; preserve run boundaries')
        visual = page.get('visual')
        if not isinstance(visual, dict) or not isinstance(visual.get('mode'), str) or visual['mode'] not in MODES or not nonempty(visual.get('reason')):
            raise ValueError(f'{ident}: explicit visual mode and purpose required')
        images = visual.get('images')
        if not isinstance(images, list):
            raise ValueError('visual.images must be a list')
        if (visual['mode'] in {'evidence-image', 'photo-explanation'} and not images
                or visual['mode'] in {'text-only', 'native-data'} and images):
            raise ValueError('Image mode needs pictures; text-only must not bind pictures')
        if visual.get('acquisition_requests'):
            raise ValueError('Unresolved image acquisition requests; obtain assets or revise the page explicitly')
        edits = []
        for image in images:
            if not isinstance(image, dict) or not nonempty(image.get('asset_id')):
                raise ValueError('Invalid image binding')
            asset = assets.get(image['asset_id'])
            if asset is None or asset.get('reviewed') is not True or image.get('reviewed') is not True:
                raise ValueError('Selected image and its crop require visual review')
            if not nonempty(asset.get('description')) or not nonempty(image.get('purpose')):
                raise ValueError('Selected image needs a description and communication purpose')
            if asset.get('usage') not in {'evidence', 'illustration', 'identity', 'decoration'}:
                raise ValueError('Selected image needs an explicit usage')
            if visual['mode'] == 'evidence-image' and asset['usage'] != 'evidence':
                raise ValueError('An evidence-image page must bind evidence assets')
            if asset.get('source_kind') not in {'provided', 'extracted', 'web', 'generated'}:
                raise ValueError('Unknown image source kind')
            if asset['source_kind'] == 'generated' and (asset['usage'] in {'evidence', 'identity'} or visual['mode'] == 'evidence-image'):
                raise ValueError('Generated images cannot represent factual evidence or real identities')
            if asset['source_kind'] == 'web' and (not nonempty(asset.get('source_url')) or not nonempty(asset.get('license'))):
                raise ValueError('Web images need source URL and usage terms')
            if content.get('profile') in {'research', 'roadshow'} and asset['usage'] == 'evidence':
                evidence_id = image.get('evidence_id')
                item = evidence_items.get(evidence_id) if isinstance(evidence_id, str) else None
                if evidence_id not in messages[ident].get('evidence_ids', []) or item is None or item.get('asset_sha256') != asset['sha256']:
                    raise ValueError('Evidence picture must match this page evidence ID and asset SHA256')
            shape_id = image.get('shape_id')
            if not nonempty(shape_id) or shape_id in seen:
                raise ValueError('Image slots must be distinct and cannot overlap text bindings')
            seen.add(shape_id)
            node = w.target_object(root, {'shape_id': shape_id}, number)
            blips = node.xpath('./p:blipFill/a:blip | ./p:spPr/a:blipFill/a:blip', namespaces=w.NS)
            if len(blips) != 1 or not blips[0].get(f'{{{w.R}}}embed') or blips[0].get(f'{{{w.R}}}link') or any(ext.get('uri') not in w.SAFE_BLIP_EXT_URIS for ext in blips[0].xpath('./a:extLst/a:ext', namespaces=w.NS)):
                raise ValueError('Choose a compatible original embedded picture frame')
            crop = image.get('crop_center', [.5, .5])
            if not isinstance(crop, list) or len(crop) != 2 or any(type(v) not in {int, float} or not math.isfinite(v) or not 0 <= v <= 1 for v in crop):
                raise ValueError('Invalid crop center')
            default_fit = 'contain' if asset['usage'] == 'evidence' else 'cover'
            fit = image.get('fit', default_fit)
            if fit not in ('cover', 'contain'):
                raise ValueError('Image fit must be cover or contain')
            if asset['usage'] == 'evidence' and fit != 'contain':
                raise ValueError('Evidence images must use contain to preserve visible content')
            edits.append({'shape_id': shape_id, 'path': asset['path'], 'image_sha256': asset['sha256'],
                          'crop_center': crop, 'fit': fit})
            if image.get('evidence_id'):
                edits[-1].update(evidence_id=image['evidence_id'], asset_sha256=asset['sha256'])
        removed = w.removal_ids(root, page)
        nodes = w.objects(root)
        pictures = {i for i, n in nodes.items() if w.blip_fill_node(n) is not None} - removed
        groups = {i for i, n in nodes.items() if n.tag == f'{{{w.P}}}grpSp'}
        retained = page.get('retained_images', {})
        if not isinstance(retained, dict) or any(i not in pictures | groups or i in seen or not nonempty(reason) for i, reason in retained.items()):
            raise ValueError('retained_images must identify untouched original pictures with explicit reasons')
        covered = set(retained)
        for group in groups & covered:
            covered.update(nodes[group].xpath('.//p:cNvPr/@id', namespaces=w.NS))
        if pictures != {e['shape_id'] for e in edits} | (pictures & covered):
            raise ValueError('Every original picture must be replaced or explicitly retained after review')
        data_objects = {i for i, n in w.objects(root).items()
                        if n.tag == f'{{{w.P}}}graphicFrame'
                        and n.xpath('.//a:tbl | .//*[local-name()="chart"]', namespaces=w.NS)}
        retained_data = page.get('retained_data_objects', {})
        if not isinstance(retained_data, dict) or any(i not in data_objects or not nonempty(reason) for i, reason in retained_data.items()):
            raise ValueError('Retained data objects require real IDs and reasons')
        data_edits = {}
        edited_data = set()
        for field, key, marker in [('table_edits', 'table_id', '_tbl'), ('chart_edits', 'chart_id', '_ch')]:
            values = page.get(field, [])
            if not isinstance(values, list) or not all(isinstance(v, dict) for v in values):
                raise ValueError(f'{field} must be an array of native fill edits')
            for value in values:
                selector = value.get(key)
                prefix = f's{number:02d}{marker}'
                if not isinstance(selector, str) or not selector.startswith(prefix):
                    raise ValueError(f'{key} must identify the selected source slide')
                target = selector[len(prefix):]
                if 'shape_id' in value and str(value['shape_id']) != target:
                    raise ValueError('Conflicting data object selectors')
                if target not in data_objects or target in edited_data or target in retained_data:
                    raise ValueError('Data edit needs a distinct existing data object')
                node = w.objects(root)[target]
                if not node.xpath('.//a:tbl' if field == 'table_edits' else './/*[local-name()="chart"]', namespaces=w.NS):
                    raise ValueError('Data edit targets the wrong native object type')
                edited_data.add(target)
            data_edits[field] = values
        if data_objects - removed != edited_data | set(retained_data):
            raise ValueError('Every original chart/table must be updated or explicitly retained')
        used = {e['shape_id'] for e in replacements}
        remaining = [o for o, n in w.objects(root).items() if n.xpath('./p:txBody//a:t', namespaces=w.NS) and o not in used]
        if remaining:
            warnings.append({'message_id': ident, 'kind': 'remaining_template_text_review', 'shape_ids': remaining})
        slide = {'source_slide': number, 'purpose': page['selection_reason'],
                 'replacements': replacements, 'image_edits': edits, **data_edits, 'title_shape_id': page['title_shape_id'],
                 'retained_images': retained, 'retained_data_objects': retained_data,
                 'remove_shapes': page.get('remove_shapes', []), 'profile': content.get('profile'),
                 'role': messages[ident].get('role'), 'page_use': messages[ident].get('page_use', '')}
        if 'notes' in page:
            slide['notes'] = page['notes']
        if 'slide_links' in page:
            slide['slide_links'] = page['slide_links']
        if 'binding_review' in page:
            slide['binding_review'] = page['binding_review']
        bindings = page.get('component_bindings', [])
        if not isinstance(bindings, list):
            raise ValueError('component_bindings must be an array')
        if bindings:
            from registry import load
            if registration is None:
                registration = load(plan.get('component_library'), plan['source_sha256'])
            slide['borrow_objects'] = bind_components(
                bindings, registration, package, refs, number, path, assets, warnings)
        slides.append(slide)
    from native_review import navigation_plan
    navigation_plan(package, refs, slides)
    from binding_audit import audit as audit_bindings
    audit_bindings(plan['source_pptx'], native_plan(plan, slides, path), Path(path).resolve().parent,
                   package=package, references=refs)
    return plan, slides, warnings


def bind_components(bindings, registration, package, refs, number, path, assets, warnings):
    from layout import place_component, placement_region
    from registry import component_edit, resolve_component

    ref = refs[number - 1]
    root = w.xml(package[ref.part_name])
    probe = dict(package)
    used_boxes, borrowed = [], []
    reviewed_images = {Path(a['path']).resolve(): a for a in assets.values()
                       if a.get('reviewed') is True and a.get('usage') in {'illustration', 'identity', 'decoration'}
                       and a.get('source_kind') in {'provided', 'extracted', 'web', 'generated'}
                       and not (a.get('source_kind') == 'generated' and a.get('usage') == 'identity')
                       and (a.get('source_kind') != 'web' or (nonempty(a.get('source_url')) and nonempty(a.get('license'))))}

    def bind_image(image):
        target = (Path(path).resolve().parent / image['path']).resolve()
        asset = reviewed_images.get(target)
        if not asset or w.sha(target) != asset['sha256']:
            raise ValueError('Component image must be a reviewed storyboard asset; bind factual evidence on the original page')
        image.update(path=str(target), image_sha256=asset['sha256'])

    for binding in bindings:
        fields = {'component_id', 'variant', 'props', 'registry_revision', 'registry_sha256',
                  'region_pt', 'protect_shape_ids', 'purpose', 'material_source'}
        if not isinstance(binding, dict) or set(binding) - fields:
            raise ValueError('Invalid storyboard component binding')
        if any(not nonempty(binding.get(k)) for k in ('purpose', 'material_source')):
            raise ValueError('Component binding needs purpose and material_source')
        if (binding.get('registry_revision') != registration['revision']
                or binding.get('registry_sha256') != registration['registry_sha256']):
            raise ValueError('Storyboard component registration changed; refresh candidate and review again')
        record = resolve_component(registration, binding.get('component_id'), binding.get('variant'))
        if record['source_slide'] == number:
            raise ValueError('Fill the original component in place when it already belongs to the selected page')
        region, protected = placement_region(package, ref, binding.get('region_pt'), binding.get('protect_shape_ids', []))
        placement = place_component(record, region, protected + used_boxes)
        instance = {k: binding[k] for k in ('component_id', 'variant', 'props') if k in binding}
        instance['position_emu'] = {k: placement[k] for k in ('x', 'y')}
        edit = component_edit(registration, instance, bind_image, warnings)
        w.borrow_object(probe, package, refs, root, ref.part_name, edit, Path(path).resolve().parent)
        used_boxes.append(placement)
        borrowed.append(edit)
    return borrowed


def check(path):
    try:
        _, slides, warnings = checked(path)
        return {'passed': True, 'pages': len(slides), 'warnings': warnings, 'visual_review': 'still_required_after_render'}
    except (ValueError, OSError, KeyError, TypeError) as exc:
        return {'passed': False, 'errors': [str(exc)], 'visual_review': 'not_passed'}


def compile_plan(path, output):
    if Path(output).exists():
        raise ValueError('Fill plan must be new')
    board, slides, warnings = checked(path)
    result = native_plan(board, slides, path)
    result['storyboard_binding'] = {'schema': 'ppt-slidefit-storyboard-binding.v3',
                                    'path': str(Path(path).resolve()), 'sha256': w.sha(path),
                                    'plan_sha256': digest(result)}
    w.write_json(output, result)
    return {'output': str(Path(output).resolve()), 'warnings': warnings, 'visual_review': 'pending'}


def native_plan(board, slides, path):
    result = {'source_sha256': board['source_sha256'], 'slides': slides}
    if 'binding_annotations' in board:
        spec = board['binding_annotations']
        result['binding_annotations'] = {**spec, 'path': str((Path(path).resolve().parent / spec['path']).resolve())}
    if 'consistency' in board:
        result['consistency'] = copy.deepcopy(board['consistency'])
        for rule in result['consistency'].get('brand', []):
            rule['image'] = str((Path(path).resolve().parent / rule['image']).resolve())
    return result


def verify_binding(plan):
    binding = plan['storyboard_binding']
    content = {k: v for k, v in plan.items() if k != 'storyboard_binding'}
    if digest(content) != binding['plan_sha256'] or w.sha(binding['path']) != binding['sha256']:
        raise ValueError('Storyboard or compiled fill plan changed; compile again')
    board, slides, _ = checked(binding['path'])
    if binding.get('schema') in (None, 'ppt-slidefit-storyboard-binding.v2'):
        for slide, previous in zip(slides, plan['slides']):
            for key in ('retained_images', 'retained_data_objects', 'title_shape_id', 'remove_shapes',
                        'profile', 'role', 'page_use'):
                if key not in previous:
                    slide.pop(key, None)
            for edit, previous_edit in zip(slide['image_edits'], previous['image_edits']):
                for key in ('evidence_id', 'asset_sha256'):
                    if key not in previous_edit:
                        edit.pop(key, None)
    if 'schema' not in binding and slides != plan['slides']:
        # Earlier compiler output omitted fit; the executor used its cover default.
        for page, slide in zip(board['pages'], slides):
            for image, edit in zip(page['visual']['images'], slide['image_edits']):
                if 'fit' not in image:
                    edit.pop('fit')
    expected = native_plan(board, slides, binding['path'])
    if any(expected.get(k) != content.get(k) for k in ('source_sha256', 'slides', 'binding_annotations', 'consistency')):
        raise ValueError('Fill plan does not match the reviewed storyboard')


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest='command', required=True)
    d = sub.add_parser('draft'); d.add_argument('analysis'); d.add_argument('brief'); d.add_argument('assets'); d.add_argument('-o', '--output', required=True)
    d.add_argument('--evidence'); d.add_argument('--design')
    d.add_argument('--page-catalog'); d.add_argument('--library'); d.add_argument('--discover-library', action='store_true')
    d.add_argument('--plan-global', action='store_true')
    c = sub.add_parser('check'); c.add_argument('storyboard'); c.add_argument('-o', '--output', required=True)
    c = sub.add_parser('compile'); c.add_argument('storyboard'); c.add_argument('-o', '--output', required=True)
    args = p.parse_args()
    if args.command == 'draft':
        draft(args.analysis, args.brief, args.assets, args.output, args.evidence, args.design, args.page_catalog,
              library=args.library, discover_library=args.discover_library, plan_global=args.plan_global)
        print('Draft created; inspect source pages and material images before making bindings')
    elif args.command == 'compile':
        print(json.dumps(compile_plan(args.storyboard, args.output), ensure_ascii=False))
    else:
        result = check(args.storyboard); w.write_json(args.output, result)
        print(json.dumps(result, ensure_ascii=False)); raise SystemExit(0 if result['passed'] else 1)
