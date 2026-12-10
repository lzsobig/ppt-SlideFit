"""One delivery gate, with separate machine and visual evidence."""
import copy
import hashlib
from collections import Counter
from pathlib import Path

import native_review as native
import page_design as design
import workbench as w
from render_powerpoint import parse_slide_selection, planned_slide_selection, render


def editability(source):
    package, report = w.entries(source), []
    for ref in w.refs(source):
        root = w.xml(package[ref.part_name])
        objects = []
        for ident, node in w.objects(root).items():
            kind = w.X.QName(node).localname
            capabilities = ['move']
            if node.xpath('./p:txBody//a:r/a:t | ./a:txBody//a:r/a:t', namespaces=w.NS):
                capabilities.append('edit_text')
            if node.xpath('.//a:tbl/a:tr/a:tc', namespaces=w.NS) and kind == 'graphicFrame':
                capabilities.append('edit_cells')
            if kind == 'graphicFrame' and node.xpath('.//c:chart', namespaces=w.NS):
                capabilities.append('native_chart')
                links = native.rels(package, ref.part_name)
                chart_id = node.xpath('.//c:chart/@r:id', namespaces=w.NS)
                rel = next((item for item in links if chart_id and item.get('Id') == chart_id[0]
                            and item.get('TargetMode') != 'External'), None)
                part = w.resolve(ref.part_name, rel.get('Target')) if rel is not None else None
                if part in package and native.has_workbook(package, part):
                    capabilities.append('embedded_chart_workbook')
            if w.blip_fill_node(node) is not None:
                capabilities.append('replace_picture')
            if kind == 'grpSp':
                capabilities.append('edit_group_members')
            objects.append({'shape_id': ident, 'native_type': kind, 'capabilities': capabilities})
        report.append({'slide': ref.index, 'objects': objects})
    return report


def review_visual(observations, expected, tasks, geometry, *, editorial=False):
    doc = w.read_json(observations)
    if any(doc.get(key) != value for key, value in expected.items()):
        raise ValueError('Visual observations are stale for this plan, deck or render')
    pages = doc.get('pages')
    if (not isinstance(pages, list) or any(not isinstance(page, dict) or type(page.get('slide')) is not int for page in pages)
            or [page['slide'] for page in pages] != [task['slide'] for task in tasks]):
        raise ValueError('Record a visual observation for every page in the review scope, in order')
    problems = []
    for page, task in zip(pages, tasks):
        checks = page.get('checks')
        if (not design.nonempty(page.get('note')) or page.get('planned_takeaway') != task['planned_takeaway']
                or not isinstance(checks, dict) or set(checks) != set(design.REVIEW_CHECKS)
                or any(type(value) is not bool for value in checks.values())):
            raise ValueError('Each observation needs the planned takeaway, all review checks and a visual note')
        if task['geometry_findings'] and page.get('geometry_reviewed') is not True:
            raise ValueError(f"Review render geometry warnings for slide {page['slide']}")
        if editorial and page.get('page_kind') == 'content':
            units = page.get('content_units')
            if (not isinstance(units, list) or any(not design.nonempty(unit) for unit in units)
                    or len({unit.strip() for unit in units}) < 2
                    or not design.nonempty(page.get('contribution'))
                    or not design.nonempty(page.get('visual_family'))
                    or page.get('visual_family') not in design.VISUAL_FAMILIES):
                raise ValueError(f"Slide {page['slide']} needs a contribution, two specific content units and a visual family")
        if any(item.get('kind') in {'small_projected_text', 'below_projection_text_target'}
               for item in task['geometry_findings']):
            if not design.nonempty(page.get('small_text_review')):
                raise ValueError(f"Resolve or explain measured small text on slide {page['slide']}")
        problems.extend({'kind': key, 'slide': page['slide']} for key, value in checks.items() if not value)
    problems.extend(design.rhythm_issues(pages))
    scope = {task['slide'] for task in tasks}
    problems.extend(issue for issue in geometry['guide_clearance_issues'] if issue['slide'] in scope)
    return {'passed': not problems, 'issues': problems,
            'revision_actions': design.revision_actions(problems, geometry),
            'observations_sha256': w.sha(observations)}


def read_reflow(source, template, plan, hashes, stale_terms):
    from reflow import compile_edits

    expected, changed, _ = compile_edits(template, plan, hashes['template_sha256'])
    actual = w.entries(source)
    mismatches = sorted(name for name in (set(expected) | set(actual)) if expected.get(name) != actual.get(name))
    errors = [{'kind': 'reflow_part_differs_from_replay', 'part': name} for name in mismatches]
    for ref in w.refs(source):
        if ref.index in changed:
            errors.extend(dict(issue, page=ref.index) for issue in
                          native.stale_hits(w.xml(actual[ref.part_name]), stale_terms, True))
    return {'passed': not errors, 'errors': errors, 'expected_changes': sorted(changed)}, not mismatches


def read_import(source, plan, plan_path, hashes, stale_terms):
    from component_style import FILL_RGB, explicit_style
    from import_objects import apply_fill_colors, apply_shape_styles, import_text, materialize_styles, scale_imported_node, visual_signature

    receipt_path = source.with_suffix('.imports.json')
    receipt = w.read_json(receipt_path) if receipt_path.is_file() else {}
    records = receipt.get('imports', [])
    bound = (receipt.get('output_sha256') == hashes['source_sha256']
             and receipt.get('source_sha256') == hashes['template_sha256']
             and receipt.get('plan_sha256') == hashes['plan_sha256']
             and bool(records) and len(records) == len(plan['imports']))
    if not bound:
        return {'passed': False, 'errors': [{'kind': 'missing_or_stale_import_receipt'}]}, False, receipt_path
    refs, package = w.refs(source), w.entries(source)
    issues = []
    for item, record in zip(plan['imports'], records):
        slide = int(item['destination_slide'])
        origin = int(item['source_slide'])
        donor = (plan_path.parent / item['from_pptx']).resolve()
        if (slide != record['destination_slide'] or origin != record['source_slide']
                or str(item['shape_id']) != record['source_shape_id']
                or not donor.is_file() or w.sha(donor) != item['source_sha256']
                or record['source_sha256'] != item['source_sha256']):
            issues.append({'kind': 'import_source_mismatch', 'slide': slide})
            continue
        root = w.xml(package[refs[slide - 1].part_name])
        matches = [n for n in w.objects(root).values()
                   if n.xpath('./*/p:cNvPr/@name', namespaces=w.NS) == [record['imported_name']]]
        if len(matches) != 1:
            issues.append({'kind': 'imported_object_missing', 'slide': slide})
            continue
        donor_entries = w.entries(donor)
        donor_srcpart = w.refs(donor)[origin - 1].part_name
        donor_root = w.xml(donor_entries[donor_srcpart])
        native_object = copy.deepcopy(w.target_object(donor_root, item, origin))
        replay_item = dict(item)
        if replay_item.get('auto_theme_adapt'):
            from asset_finder import compute_accent_color_map, extract_target_theme

            target_theme = extract_target_theme(source)
            replay_item.setdefault('materialize_styles', True)
            replay_item.setdefault('latin_font', target_theme['latin_font'])
            replay_item.setdefault('ea_font', target_theme['ea_font'])
            replay_item.setdefault('cs_font', target_theme['latin_font'])
        if replay_item.get('materialize_styles'):
            materialize_styles(donor_entries, donor_srcpart, native_object, replay_item)
        if replay_item.get('shape_styles'):
            apply_shape_styles(native_object, replay_item)
        if replay_item.get('auto_theme_adapt') and 'fill_colors' not in replay_item:
            donor_fills = explicit_style(native_object).get('fill_rgb', [])
            auto_map = compute_accent_color_map(donor_fills, target_theme['accent_colors'])
            if auto_map:
                replay_item['fill_colors'] = auto_map
        if 'scale' in replay_item:
            scale_imported_node(native_object, replay_item['scale'])
        import_text(native_object, replay_item, origin, donor)
        if native_object.xpath('.//a:t/text()', namespaces=w.NS) != matches[0].xpath('.//a:t/text()', namespaces=w.NS):
            issues.append({'kind': 'imported_text_mismatch', 'slide': slide})
        apply_fill_colors(native_object, replay_item)
        if replay_item.get('style_policy') == 'explicit_native':
            w.translate_object(native_object, package, replay_item['position_emu'])
            if visual_signature(native_object) != visual_signature(matches[0]):
                issues.append({'kind': 'imported_explicit_geometry_or_style_mismatch', 'slide': slide})
        elif replay_item.get('fill_colors'):
            expected = [color.get('val') for color in native_object.xpath(FILL_RGB, namespaces=w.NS)]
            actual = [color.get('val') for color in matches[0].xpath(FILL_RGB, namespaces=w.NS)]
            if expected != actual:
                issues.append({'kind': 'imported_fill_mapping_mismatch', 'slide': slide})
    for ref in refs:
        root = w.xml(package[ref.part_name])
        issues.extend(dict(issue, page=ref.index) for issue in native.stale_hits(root, stale_terms, True))
    return {'passed': not issues, 'errors': issues}, True, receipt_path


def verify_figure_inputs(source, observations, manifest, plan, plan_dir):
    """Tie each observed picture to a manifested original or exact planned image."""
    from binding_audit import shape_id

    assets = {item['id']: item.get('asset_sha256') for item in w.read_json(manifest)['items']}
    data = w.entries(source)
    issues = []
    for page, ref, edit in zip(w.read_json(observations)['pages'], w.refs(source), plan['slides']):
        nodes = w.objects(w.xml(data[ref.part_name]))
        hashes = {}
        for image in edit.get('image_edits', []):
            ident = shape_id(image, int(edit['source_slide']), 'slot_id', '_sh')
            hashes[ident] = w.sha((plan_dir / image['path']).resolve())
        for figure in page.get('figures', []):
            expected = assets[figure['evidence_id']]
            for ident in map(str, figure['picture_ids']):
                digest = hashes.get(ident)
                if digest is None:
                    payload = native.picture_bytes(data, ref.part_name, nodes[ident])
                    digest = hashlib.sha256(payload).hexdigest() if payload is not None else None
                if digest != expected:
                    issues.append({'kind': 'figure_asset_mismatch', 'slide': ref.index,
                                   'shape_id': ident, 'evidence_id': figure['evidence_id']})
    return issues


def assess(source, template, plan_path, output_dir, *, previews=None, observations=None, slides=None,
           stale_terms=(), check_only=False, brief=None, evidence=None, design_brief=None, research_observations=None,
           strict_whitespace=False, aesthetic_gate=False):
    if aesthetic_gate:
        strict_whitespace = True
    source, template, plan_path, output = (Path(path).resolve() for path in (source, template, plan_path, output_dir))
    protected = {Path(path).resolve() for path in (
        source, template, plan_path, observations, brief, evidence, design_brief, research_observations) if path}
    if protected.intersection({output / 'delivery.json', output / 'visual-review-tasks.json'}):
        raise ValueError('Delivery reports cannot overwrite input evidence')
    hashes = {'source_sha256': w.sha(source), 'template_sha256': w.sha(template), 'plan_sha256': w.sha(plan_path)}
    plan = w.read_json(plan_path)
    if plan.get('source_sha256') != hashes['template_sha256']:
        raise ValueError('Template does not match the fill plan')
    binding = plan.get('storyboard_binding')
    board, board_path = {}, None
    if binding is not None:
        from storyboard import verify_binding

        verify_binding(plan)
        board_path = Path(binding['path'])
        board = w.read_json(board_path)
    for key, override in [('brief', brief), ('evidence', evidence), ('design', design_brief)]:
        if board.get(key) and override and w.sha(override) != board[key + '_sha256']:
            raise ValueError(f'{key} does not match the approved storyboard')
    brief, evidence, design_brief = (board.get('brief') or brief, board.get('evidence') or evidence,
                                     board.get('design') or design_brief)
    profile = w.read_json(brief).get('profile', 'general') if brief else 'general'

    package = w.validate(source)
    reflow = plan.get('schema') == 'ppt-slidefit-reflow.v1'
    imported = 'imports' in plan and 'slides' not in plan
    readback, fidelity, receipt_path = None, False, None
    if package['passed'] and reflow:
        readback, fidelity = read_reflow(source, template, plan, hashes, stale_terms)
    elif package['passed'] and imported:
        readback, fidelity, receipt_path = read_import(source, plan, plan_path, hashes, stale_terms)
    elif package['passed']:
        readback = native.readback(source, plan, template, stale_terms, plan_dir=plan_path.parent, brief=w.read_json(brief) if brief else None)
        receipt_path = source.with_suffix('.audit.json')
        receipt = w.read_json(receipt_path) if receipt_path.is_file() else {}
        expected_mapping = [(i, int(page['source_slide'])) for i, page in enumerate(plan['slides'], 1)]
        mapping = receipt.get('mapping', [])
        fidelity = (receipt.get('source_sha256') == hashes['template_sha256']
                    and receipt.get('output_sha256') == hashes['source_sha256']
                    and receipt.get('plan_sha256') == hashes['plan_sha256']
                    and bool(mapping) and [(row['output_slide'], row['source_slide']) for row in mapping] == expected_mapping
                    and all(row.get('styles_preserved') is True for row in mapping))

    count = package['slides']
    selection = parse_slide_selection(slides, count) if slides else list(range(1, count + 1))
    full = selection == list(range(1, count + 1))
    editorial = full and count >= 5
    if not full:
        if reflow:
            required, reason = [page['slide'] for page in plan['pages']], None
        elif imported:
            required, reason = [int(item['destination_slide']) for item in plan['imports']], None
        else:
            required, reason = planned_slide_selection(plan, count, len(w.refs(template)))
        if required is None or not set(required).issubset(selection) or profile != 'general':
            raise ValueError(f'Partial delivery must cover all planned edits in an unchanged general slide sequence: {reason or required}')
    path = Path(previews).resolve() if previews else output / 'previews'
    report_path = path / 'render-report.json'
    states = {'structure': 'pass' if package['passed'] else 'fail',
              'content': ('pass' if readback['passed'] else 'fail') if readback is not None else 'blocked',
              'object_fidelity': 'pass' if fidelity else 'missing_or_stale',
              'render': 'pending', 'visual_review': 'pending'}
    if profile in ('research', 'roadshow'):
        from profile import validate

        profile_check = validate(brief, evidence, design_brief)
        states['content_profile'] = 'pass' if profile_check['passed'] else 'fail'
    else:
        profile_check = None

    errors = [e for e in (readback or {}).get('errors', []) if e.get('status') == 'unaccounted_template_object']
    tasks, geometry, visual, research = [], None, None, None
    deck_audit_report, scoped_audit = None, []
    if package['passed']:
        from deck_audit import audit as run_deck_audit

        deck_audit_report = run_deck_audit(source, academic=(profile in {'research', 'defense'}))
        scoped_audit = [row for row in deck_audit_report['findings']
                        if row.get('slide') is None or row.get('slide') in selection]
        if aesthetic_gate:
            blocking_kinds = {
                'potential_text_overflow', 'potential_text_width_overflow',
                'potential_sibling_overlap', 'sparse_two_image_layout', 'low_density_single_point',
            }
            aesthetic_errors = [row for row in scoped_audit if row.get('kind') in blocking_kinds]
            if aesthetic_errors:
                errors.extend(aesthetic_errors)
                states['aesthetic_audit'] = 'fail'
            else:
                states['aesthetic_audit'] = 'pass'
    surface_kinds = {
        'potential_text_overflow', 'potential_text_width_overflow', 'potential_sibling_overlap',
        'repeated_card_layout', 'sparse_two_image_layout', 'low_resolution_image',
        'aspect_ratio_distortion', 'anchor_drift', 'low_density_single_point',
        'two_large_figures_without_quantitative_reading',
    }
    if all(states[key] == 'pass' for key in ('structure', 'content', 'object_fidelity')):
        if not report_path.is_file() and not previews and not check_only:
            try:
                render(source, path, slides=slides if not full else None, skip_pdf=True)
            except (RuntimeError, OSError, ImportError) as exc:
                errors.append({'stage': 'render', 'detail': str(exc)})
                states['render'] = 'fail'
            except Exception as exc:
                if type(exc).__module__ != 'pywintypes':
                    raise
                errors.append({'stage': 'render', 'detail': str(exc)})
                states['render'] = 'fail'
        if report_path.is_file():
            try:
                rendered = design.render_for(source, path, required_pages=None if full else selection)
                if rendered.get('renderer') != 'Microsoft PowerPoint':
                    raise ValueError('Delivery requires actual Microsoft PowerPoint rendering')
            except (OSError, ValueError, KeyError) as exc:
                states['render'] = 'fail'
                errors.append({'stage': 'render', 'detail': str(exc)})
            else:
                states['render'] = 'pass'
                geometry = design.geometry_report(rendered, source, previews=path,
                                                 slide_roles=design.declared_roles(board.get('pages') or plan.get('slides', ())))
                if strict_whitespace:
                    blocked = [item for item in geometry['occupancy_findings']
                               if item['slide'] in selection and item['kind'] == 'picture_box_underfilled']
                    blocked += [item for item in geometry['whitespace_candidates'] if item['slide'] in selection]
                    states['visual_occupancy'] = 'fail' if blocked else 'pass'
                    errors.extend(blocked)
                expected = {**hashes, 'render_report_sha256': w.sha(report_path)}
                if board_path:
                    expected['storyboard_sha256'] = w.sha(board_path)
                for i in selection:
                    task = {'slide': i, 'preview': str(path / f'slide-{i:03d}.png'),
                            'planned_takeaway': (board['pages'][i - 1]['takeaway'] if board_path else
                                                 f'Check placement and content on slide {i}' if reflow or imported else
                                                 plan['slides'][i - 1].get('purpose') or f'Check native edits on slide {i}'),
                            'geometry_findings': [issue for field in ('overlap_candidates', 'guide_clearance_issues',
                                                                       'powerpoint_flags', 'unverified_text_coordinates',
                                                                       'small_text_candidates')
                                                  for issue in geometry[field] if issue['slide'] == i],
                            'occupancy_warnings': [issue for field in ('occupancy_findings', 'whitespace_candidates')
                                                   for issue in geometry[field] if issue['slide'] == i],
                            'audit_warnings': [row for row in scoped_audit
                                               if row.get('slide') == i and row.get('kind') in surface_kinds]}
                    tasks.append(task)
                w.write_json(output / 'visual-review-tasks.json', {**expected, 'pages': tasks,
                             'required_checks': list(design.REVIEW_CHECKS),
                             'editorial_review_required': editorial,
                             'visual_families': sorted(design.VISUAL_FAMILIES) if editorial else []})
                if observations:
                    try:
                        visual = review_visual(observations, expected, tasks, geometry, editorial=editorial)
                    except (ValueError, OSError, KeyError) as exc:
                        errors.append({'stage': 'visual_review', 'detail': str(exc)})
                        states['visual_review'] = 'fail'
                    else:
                        states['visual_review'] = 'pass' if visual['passed'] else 'fail'
    if profile == 'research':
        states['research_evidence'] = 'pending'
        if research_observations and states['render'] == 'pass' and states['content_profile'] == 'pass':
            try:
                research = design.verify_delivery(source, path, brief, evidence, design_brief, research_observations)
            except (ValueError, OSError, KeyError) as exc:
                errors.append({'stage': 'research_evidence', 'detail': str(exc)})
                states['research_evidence'] = 'fail'
            else:
                if research['passed'] and not reflow and not imported:
                    mismatches = verify_figure_inputs(source, research_observations, evidence, plan, plan_path.parent)
                    research['issues'].extend(mismatches)
                    research['passed'] = not mismatches
                states['research_evidence'] = 'pass' if research['passed'] else 'fail'

    academic_rows = []
    if package['passed']:
        from deck_audit import academic_findings

        academic_rows = [row for row in academic_findings(source, profile=plan.get('profile') or profile,
                                                         slides=plan.get('slides', ())) if row['slide'] in selection]
        violations = [row for row in academic_rows if row['severity'] == 'error']
        if violations:
            errors.extend(violations)
            states['academic_hygiene'] = 'fail'
        elif (plan.get('profile') or profile) in {'research', 'defense', 'roadshow', 'pitch'}:
            states['academic_hygiene'] = 'pass'
    for name, file in [('source', source), ('template', template), ('plan', plan_path)]:
        if w.sha(file) != hashes[name + '_sha256']:
            raise ValueError('Delivery input changed during assessment')
    if strict_whitespace and geometry is None:
        states['visual_occupancy'] = 'pending'
    result = {**hashes, 'source': str(source), 'schema': 'ppt-slidefit-delivery.v1',
              'passed': all(value == 'pass' for value in states.values()), 'stages': states,
              'scope': 'full' if full else 'planned_edits', 'reviewed_scope_slides': selection,
              'package': package, 'readback': readback, 'object_audit': (readback or {}).get('object_audit', []),
              'warnings': (readback or {}).get('warnings', []),
              'occupancy_findings': (geometry or {}).get('occupancy_findings', []),
              'whitespace_candidates': (geometry or {}).get('whitespace_candidates', []),
              'academic_findings': academic_rows,
              'fidelity_basis': ('exact_native_replay' if reflow else 'native_import_audit' if imported else 'native_fill_audit'),
              'fidelity_receipt': str(receipt_path) if fidelity and receipt_path is not None else None,
              'render_report': str(report_path) if states['render'] == 'pass' else None,
              'geometry': geometry, 'visual_review': visual, 'editability': editability(source) if package['passed'] else None,
              'profile_audit': profile_check, 'research_review': research,
              'deck_audit': ({'summary': {'total': len(scoped_audit),
                                          'by_kind': dict(Counter(row['kind'] for row in scoped_audit))},
                              'findings': scoped_audit} if deck_audit_report is not None else None),
              'errors': errors,
              'limits': 'Visual conclusions depend on recorded human or model inspection. Static PowerPoint export does not test playback.'}
    w.write_json(output / 'delivery.json', result)
    return result
