#!/usr/bin/env python3
"""Find reviewed local pages and native components by their intended use."""
from pathlib import Path
import re

import components as atlas
import registry as reg
import workbench as w
from component_style import compatibility, explicit_style
from import_objects import check_inheritance, explicit_native_component, materialize_styles, physical_number
from layout import place_component, placement_region
from native_table import freeze_style_id, table_element
from recommend import KINDS, composition_pattern, load_primary, page_priority, page_role_issue, score_slide


def local_entries(library, only=None):
    root = reg.library_root(library)
    aliases = w.read_json(root / 'template-labels.json') if (root / 'template-labels.json').is_file() else {}
    templates = root / 'templates'
    ids = only if only is not None else [p.parent.name for p in sorted(templates.glob('*/active.json')) if reg.HASH.fullmatch(p.parent.name)]
    result, warnings = {}, []
    for ident in dict.fromkeys(ids):
        try:
            loaded = reg.load(library, ident)
            primary = load_primary(loaded['root'] / 'analysis.json')
            catalog = loaded['root'] / 'page-catalog.json'
            pages = w.read_json(catalog)['pages'] if 'page-catalog.json' in loaded['manifest']['files'] else []
            label = aliases.get(ident, {})
            receipt = loaded['root'] / 'previews/render-report.json'
            original = w.read_json(receipt).get('source') if 'previews/render-report.json' in loaded['manifest']['files'] else None
            original_name = Path(original).stem if original else ident[:12]
            result[ident] = dict(loaded=loaded, primary=primary, pages=pages,
                                 name=label.get('name', original_name), family=label.get('family', ident),
                                 design_source=label.get('design_source', ident), purpose=label.get('purpose', ''),
                                 profiles=label.get('profiles'), tone=label.get('tone'),
                                 brand_note=label.get('brand_note'),
                                 density=label.get('density'), clean_branding=label.get('clean_branding'),
                                 archived=bool(label.get('archived')), donor_only=bool(label.get('donor_only', False)), labeled=bool(label))
        except (ValueError, OSError, KeyError, TypeError) as exc:
            warnings.append({'template_id': ident, 'reason': str(exc)})
    return result, warnings


def source_preview(loaded, slide):
    asset = f'previews/slide-{slide:03d}.png'
    return str(reg.cache_file(loaded['root'], asset)) if asset in loaded['manifest']['files'] else None


def template_profile_affinity(entry, profile):
    if not profile or profile == 'general':
        return 0
    profiles = entry.get('profiles')
    if isinstance(profiles, list):
        return 1 if profile in profiles else -1
    text = f"{entry.get('name', '')} {entry.get('family', '')} {entry.get('purpose', '')}".casefold()
    if profile in {'research', 'defense', 'paper-review'}:
        if any(k in text for k in ('科研', '学术', '文献', '组会', '答辩', '论文', '技术路线', '实验')):
            return 1
        if any(k in text for k in ('职规', '职业', '求职', '岗位', '成长记录', '成长叙事')):
            return -1
    elif profile == 'roadshow':
        if any(k in text for k in ('路演', '创赛', '融资', '项目答辩', '商业', '大创')):
            return 1
        if any(k in text for k in ('职规', '职业', '求职', '岗位', '成长记录', '成长叙事')):
            return -1
    elif profile == 'career':
        if any(k in text for k in ('职规', '职业', '求职', '岗位', '成长记录', '成长叙事', '实践')):
            return 1
        if any(k in text for k in ('文献', '组会', '科研', '论文')):
            return -1
    elif profile == 'work-report':
        if any(k in text for k in ('工作汇报', '看板', '复盘', '计划')):
            return 1
    return 0


def page_matches(message, entries, target=None, *, include_role_exclusions=False, profile=None):
    pattern = composition_pattern(message)
    candidates = []
    for ident, entry in entries.items():
        if entry.get('archived') and ident != target:
            continue
        for page in entry['pages']:
            if not page['reviewed'] or page.get('excluded_reason'):
                continue
            sem = page['semantics']
            purpose = message.get('page_use')
            fits_purpose = bool(purpose and purpose in sem.get('uses', []))
            fits_pattern = bool(pattern and sem['pattern'] == pattern)
            candidate = score_slide(message, entry['primary']['slides'][page['slide'] - 1])
            if not candidate['estimated_fit']:
                continue
            if purpose and not (fits_purpose or fits_pattern):
                continue
            preview = source_preview(entry['loaded'], page['slide'])
            if not preview:
                continue
            candidate.update(template_id=ident, source_sha256=ident, template_name=entry['name'], family=entry['family'],
                             source_pptx=str(entry['loaded']['source']), preview=preview,
                             template_purpose=entry['purpose'],
                             registry_revision=entry['loaded']['revision'], template_semantics=sem,
                             page_use_match=fits_purpose, composition_match=fits_pattern,
                             reason=sem['purpose'], scope='same_template' if ident == target else 'library')
            if not include_role_exclusions and page_role_issue(message, candidate):
                continue
            # A grouped donor copy keeps the same page design as its original.
            affinity = template_profile_affinity(entry, profile)
            candidates.append((candidate, entry['design_source'], ident != entry['design_source'], affinity))
    candidates.sort(key=lambda x: (
        bool(page_role_issue(message, x[0])),
        x[0].get('page_use_match') is not True,
        x[0].get('composition_match') is not True,
        -x[3],
        *page_priority(message, x[0], target)[2:],
        x[2], x[0]['template_id'], x[0]['source_slide'],
    ))
    seen, result = set(), []
    for row, source, _, _ in candidates:
        key = source, row['source_slide']
        if key not in seen:
            seen.add(key)
            result.append(row)
    return result


def component_fit(record, request_terms, box, preferred_size):
    """Expose the reviewed cues behind the rank. Size is measured at native scale."""
    labels = {tag.strip().casefold() for tag in record['tags']}
    name = record['name'].strip().casefold()
    usage = record.get('use_when', '').casefold()
    matched = [term for term in request_terms if term in labels or term in name or term in usage]
    size = [box['cx'] / 12700, box['cy'] / 12700]
    error = sum(abs(actual / wanted - 1) for actual, wanted in zip(size, preferred_size)) if preferred_size else None
    return {'matched_purpose_terms': matched, 'native_size_pt': [round(value, 2) for value in size],
            'preferred_size_error': round(error, 6) if error is not None else None}


def component_priority(candidate):
    fit = candidate['selection_fit']
    conflict = candidate.get('style_compatibility', {}).get('status') == 'accent_conflict'
    return (conflict, -len(fit['matched_purpose_terms']), fit['preferred_size_error'] or 0,
            candidate['scope'] != 'same_template', candidate['plan_hint'].get('style_policy') == 'explicit_native')


def component_matches(request, entries, target):
    from import_objects import inheritance_signature

    if target not in entries:
        raise ValueError('Component placement requires a registered target template')
    loaded = entries[target]['loaded']
    package, refs = w.entries(loaded['source']), w.refs(loaded['source'])
    dest = request.get('destination_slide')
    if type(dest) is not int or not 1 <= dest <= len(refs):
        raise ValueError('destination_slide must identify a target page')
    shape, count = request.get('content_shape'), request.get('item_count')
    if not isinstance(shape, str) or shape not in atlas.CONTENT_SHAPES or type(count) is not int or count < 1:
        raise ValueError('Specify a supported content_shape and positive item_count')
    roles = request.get('slot_roles', [])
    if not isinstance(roles, list) or any(not isinstance(r, str) or r not in reg.ROLES for r in roles):
        raise ValueError('Unknown editable slot role')
    dest_ref = refs[dest - 1]
    dest_root = w.xml(package[dest_ref.part_name])
    ids = request.get('protect_shape_ids', [])
    region, protected = placement_region(package, dest_ref, request.get('region_pt'), ids)
    terms = request.get('purpose_tags', [request['purpose']])
    if not isinstance(terms, list) or any(not isinstance(term, str) or not term.strip() for term in terms):
        raise ValueError('purpose_tags must contain nonempty text')
    terms = list(dict.fromkeys(term.strip().casefold() for term in terms))
    preferred = request.get('preferred_size_pt')
    if 'preferred_size_pt' in request and (not isinstance(preferred, list) or len(preferred) != 2 or any(
            not w.finite_number(value) or not 0 < value <= available / 12700
            for value, available in zip(preferred, region[2:]))):
        raise ValueError('preferred_size_pt must fit inside region_pt')
    candidates, excluded = [], []
    if type(request.get('allow_explicit_native', False)) is not bool:
        raise ValueError('allow_explicit_native must be a boolean')
    materialize = request.get('materialize_options')
    if materialize is not None and (not request.get('allow_explicit_native') or not isinstance(materialize, dict)
                                    or set(materialize) - {'latin_font', 'ea_font', 'cs_font', 'default_text_rgb'}):
        raise ValueError('materialize_options requires allow_explicit_native and supported theme options')
    grid = request.get('table_grid')
    if grid is not None and (not isinstance(grid, list) or len(grid) != 2
                             or any(type(n) is not int or n < 1 for n in grid)):
        raise ValueError('table_grid must be [rows, columns]')
    table_layout = request.get('table_layout', {})
    if not isinstance(table_layout, dict) or set(table_layout) - {'column_widths_emu', 'row_heights_emu'}:
        raise ValueError('Invalid table_layout')
    for field, axis in (('column_widths_emu', 1), ('row_heights_emu', 0)):
        if field in table_layout:
            values = table_layout[field]
            if (grid is None or not isinstance(values, list) or len(values) != grid[axis]
                    or any(type(v) is not int or v < 1 for v in values)):
                raise ValueError(f'{field} needs one positive EMU size per grid entry')
    allow_scale = bool(request.get('allow_scale', False))
    tolerance = int(request.get('item_tolerance', 0))
    for ident, entry in sorted(entries.items(), key=lambda kv: (kv[0] != target, kv[0])):
        if entry.get('archived') and ident != target:
            continue
        donor = entry['loaded']
        records = []
        for delta in range(-tolerance, tolerance + 1):
            if count + delta >= 1:
                records.extend(reg.search_records(donor, '', shape, count + delta, None))
        if not records:
            continue
        donor_data, donor_refs = (package, refs) if ident == target else (w.entries(donor['source']), w.refs(donor['source']))
        excluded_slides = {page['slide'] for page in entry['pages'] if page.get('excluded_reason')}
        for record in records:
            page = record['source_slide']
            if page in excluded_slides:
                continue
            if record.get('table_grid') != grid or ident == target and page == dest:
                continue
            srcpart = donor_refs[page - 1].part_name
            slots = [s for s in record['slots'] if not s['static']]
            available = [s['role'] for s in slots]
            policy = 'inheritance'
            style = None
            resolved_options = {}
            via_import = ident != target or grid is not None
            try:
                if any(roles.count(role) > available.count(role) for role in set(roles)):
                    raise ValueError('missing_editable_slot_roles')
                geometry = dict(record['box_emu'])
                for field, key in (('column_widths_emu', 'width'), ('row_heights_emu', 'height')):
                    if field in table_layout:
                        geometry[key] = sum(table_layout[field])
                box = place_component(dict(record, box_emu=geometry), region, protected, allow_scale=allow_scale)
                if not via_import:
                    if inheritance_signature(package, dest_ref.part_name) != inheritance_signature(donor_data, srcpart):
                        raise ValueError('incompatible_theme_inheritance')
                else:
                    root = w.xml(donor_data[srcpart])
                    node = w.target_object(root, record, page)
                    dependencies = any(key.startswith(f'{{{w.R}}}') for n in node.iter() for key in n.attrib)
                    if grid:
                        table = table_element(node)
                        if table is None or dependencies:
                            raise ValueError('unsupported_table_structure')
                    if request.get('allow_explicit_native'):
                        try:
                            check_inheritance(package, dest_ref.part_name, donor_data, srcpart)
                        except ValueError:
                            if materialize is not None:
                                materialize_styles(donor_data, srcpart, node, materialize)
                                resolved_options = dict(materialize_styles=True, **materialize)
                            explicit_native_component(package, donor_data, node)
                            policy = 'explicit_native'
                    else:
                        check_inheritance(package, dest_ref.part_name, donor_data, srcpart)
                    if grid:
                        freeze_style_id(table, package, donor_data, explicit_native=policy == 'explicit_native')
                    names = node.xpath('./*/p:cNvPr/@name', namespaces=w.NS)
                    if dependencies:
                        physical_number(srcpart)
                        physical_number(dest_ref.part_name)
                        if len(names) != 1 or len(root.xpath('//p:cNvPr[@name=$name]', namespaces=w.NS, name=names[0])) != 1:
                            raise ValueError('donor_shape_name_not_unique')
                    if any(s['kind'] != 'text' or policy != 'explicit_native' and s['shape_id'] != record['shape_id'] for s in slots):
                        raise ValueError('registered_cross_template_import_supports_top_level_text_slots_only')
                    donor_style = explicit_style(node)
                    style = compatibility(donor_style, donor_style, package, dest_root, refs)
            except (ValueError, KeyError) as exc:
                excluded.append({'template_id': ident, 'component_id': record['component_id'],
                                 'source_slide': page, 'name': record['name'], 'reason': str(exc),
                                 'source_page_preview': source_preview(donor, page),
                                 'alternative': 'review_source_page_or_use_same_template'})
                continue
            position = {k: box[k] for k in ('x', 'y')}
            crop = record['preview'].replace('\\', '/') if record['preview'] else None
            hint = (dict(component_id=record['component_id'], position_emu=position) if not via_import else
                    dict(from_pptx=str(donor['source']), source_sha256=ident, source_slide=page,
                         shape_id=record['shape_id'], destination_slide=dest, position_emu=position,
                         protect_shape_ids=ids, purpose=request['purpose'], style_policy=policy,
                         **({'scale': box['scale']} if 'scale' in box else {}),
                         **resolved_options, **({'table': table_layout} if grid else {}),
                         registered_component=dict(library=str(donor['entry'].parent.parent),
                                                   component_id=record['component_id'],
                                                   revision=donor['revision'],
                                                   registry_sha256=donor['registry_sha256'])))
            candidates.append(dict(template_id=ident, source_sha256=ident, template_name=entry['name'],
                                   component_id=record['component_id'], name=record['name'], source_slide=page,
                                   scope='same_template' if ident == target else 'compatible_import',
                                   selection_fit=component_fit(record, terms, box, preferred),
                                   **({'table_grid': grid} if grid else {}),
                                   cross_template_allowed=ident != target,
                                   compatibility_review=['Check rendered type, paint, stroke and relationship to the target evidence'],
                                   **({'style_compatibility': style} if style else {}),
                                   preview=str(reg.cache_file(donor['root'], crop)) if crop in donor['manifest']['files'] else None,
                                   source_page_preview=source_preview(donor, page),
                                   editable_slots=[{k: s[k] for k in ('slot_id', 'role', 'name', 'source_visual_units') if k in s}
                                                   for s in slots],
                                   parameter_schema=record['parameters'], plan_hint=hint,
                                   registry_revision=donor['revision'], registry_sha256=donor['registry_sha256'],
                                   **{k: record[k] for k in ('use_when', 'avoid_when') if k in record}))
    candidates.sort(key=component_priority)
    return candidates[:3], excluded


def _picture_box_ratios(primary):
    ratios = []
    min_area = 12192000 * 6858000 * 0.03
    for slide in primary.get('slides', ()):
        for obj in slide.get('objects', ()):
            if not (obj.get('image') or obj.get('type') == 'pic'):
                continue
            match = re.search(r'cx="(\d+)"[^>]*cy="(\d+)"', obj.get('geometry_xml', ''))
            if not match:
                continue
            cx, cy = int(match.group(1)), int(match.group(2))
            if cx > 0 and cy > 0 and cx * cy >= min_area:
                ratios.append(cx / cy)
    return ratios


def library_health(library=None):
    root = reg.library_root(library)
    labels_path = root / 'template-labels.json'
    labels = w.read_json(labels_path) if labels_path.exists() else {}
    ids = sorted(p.name for p in (root / 'templates').glob('*') if p.is_dir() and reg.HASH.fullmatch(p.name))
    active = [labels[i] for i in ids if labels.get(i) and not labels[i].get('archived')]
    return dict(total=len(ids), main_templates=sum(not v.get('donor_only') for v in active),
                donor_libraries=sum(bool(v.get('donor_only')) for v in active),
                archived=sum(bool(labels.get(i, {}).get('archived')) for i in ids),
                unlabeled=[i for i in ids if not labels.get(i)])


def select_template(library=None, *, profile='general', query='', tone=None, density=None,
                    image_ratios=(), allow_third_party_crest=False, top_k=3, include_unlabeled=False):
    entries, warnings = local_entries(library)
    preferences = reg.library_root(library) / 'ppt-preferences.json'
    choices = w.read_json(preferences).get('choices', {}) if preferences.is_file() else {}
    academic_profiles = {'research', 'defense', 'paper-review'}
    tokens = [tok.strip().casefold() for tok in re.split(r'[\s,，、/]+', query or '') if tok.strip()]
    ratios = [float(r) for r in image_ratios if r and float(r) > 0]
    candidates, donors = [], []
    for ident, entry in entries.items():
        if entry.get('archived'):
            continue
        if not entry.get('labeled'):
            warnings.append(dict(template_id=ident, reason='存在未标注模板条目'))
            if not include_unlabeled:
                continue
        if entry.get('donor_only'):
            donors.append({
                'template_id': ident,
                'name': entry['name'],
                'family': entry['family'],
                'purpose': entry['purpose'],
                'profiles': entry.get('profiles') or [],
                'tone': entry.get('tone'),
                'source_pptx': str(entry['loaded']['source']),
            })
            continue
        if choices.get(ident) == 'hide':
            continue
        score = 0.0
        reasons, item_warnings = [], []
        if choices.get(ident) == 'keep':
            score += 18
            reasons.append('已收藏的整套 PPT')
        profiles = entry.get('profiles')
        if isinstance(profiles, list):
            if profile in profiles:
                score += 40 + (3 if profiles and profiles[0] == profile else 0)
                reasons.append(f'精确匹配场景 {profile}')
            elif profile in academic_profiles and any(p in academic_profiles for p in profiles):
                score += 20
                reasons.append(f'适配相近学术场景 ({", ".join(profiles)})')
            elif profile != 'general':
                score -= 50
                item_warnings.append(f'模板场景为 {", ".join(profiles)}，与当前 {profile} 不符')
        else:
            aff = template_profile_affinity(entry, profile)
            if aff > 0:
                score += 20
                reasons.append(f'关键词匹配场景 {profile}')
            elif aff < 0:
                score -= 40
                item_warnings.append(f'模板用途与当前 {profile} 存在冲突')
        if entry.get('labeled'):
            score += 8
        searchable = f"{entry.get('name', '')} {entry.get('family', '')} {entry.get('purpose', '')}".casefold()
        matched_tokens = [tok for tok in tokens if tok in searchable]
        if matched_tokens:
            score += min(30, 15 * len(matched_tokens))
            reasons.append(f'命中关键词: {", ".join(matched_tokens)}')
        clean = entry.get('clean_branding')
        if clean is True:
            score += 15
            reasons.append('无第三方高校校徽')
        elif clean is False and not allow_third_party_crest:
            score -= 18
            item_warnings.append(entry.get('brand_note') or '包含第三方高校校徽，正式使用需清理或替换')
        if tone:
            if entry.get('tone') == tone:
                score += 25
                reasons.append(f'匹配指定色系 {tone}')
            elif entry.get('tone'):
                score -= 10
        if density and entry.get('density') == density:
            score += 12
            reasons.append(f'匹配密度偏好 {density}')
        if ratios:
            box_ratios = _picture_box_ratios(entry['primary'])
            if box_ratios:
                avg_fit = sum(max(min(r / b, b / r) for b in box_ratios) for r in ratios) / len(ratios)
                fit_bonus = round(avg_fit * 15, 2)
                score += fit_bonus
                reasons.append(f'图框宽高比契合度 +{fit_bonus}')
        slide_count = len(entry['primary'].get('slides', ()))
        score += round(min(slide_count / 10, 5), 2)
        candidates.append({
            'template_id': ident,
            'name': entry['name'],
            'family': entry['family'],
            'purpose': entry['purpose'],
            'profiles': profiles or [],
            'tone': entry.get('tone'),
            'density': entry.get('density'),
            'clean_branding': clean,
            'slides': slide_count,
            'score': round(score, 2),
            'reasons': reasons,
            'warnings': item_warnings,
            'source_pptx': str(entry['loaded']['source']),
        })
    candidates.sort(key=lambda row: (-row['score'], row['clean_branding'] is not True, row['template_id']))
    donors.sort(key=lambda row: (profile not in row['profiles'], row['template_id']))
    return {
        'library': str(reg.library_root(library)),
        'criteria': {
            'profile': profile,
            'query': query,
            'tone': tone,
            'density': density,
            'image_ratios': [round(r, 4) for r in ratios],
            'allow_third_party_crest': allow_third_party_crest,
        },
        'selected': candidates[0] if candidates else None,
        'candidates': candidates[:top_k],
        'donor_libraries': donors,
        'warnings': warnings,
    }


def discover(request, library=None):
    if not isinstance(request, dict) or any(not isinstance(request.get(k), str) or not request[k].strip()
                                            for k in ('purpose', 'material_source')):
        raise ValueError('Discovery needs purpose and material_source')
    target = request.get('target_template_id')
    if target is not None and (not isinstance(target, str) or not reg.HASH.fullmatch(target)):
        raise ValueError('Invalid target_template_id')
    if 'pages' in request and 'page' in request:
        raise ValueError('Use page for a single need or pages for an outline')
    messages = request.get('pages', [request.get('page', {'kind': 'points', 'page_use': request['purpose']})])
    if not isinstance(messages, list) or not messages or any(not isinstance(m, dict) or m.get('kind') not in KINDS for m in messages):
        raise ValueError('Each discovery page must use a supported kind')
    entries, warnings = local_entries(library)
    profile = request.get('profile')
    components, excluded = component_matches(request, entries, target) if 'destination_slide' in request else ([], [])
    shortlists, coverage, family_affinity = [], {}, {}
    for number, message in enumerate(messages, 1):
        matches = page_matches(message, entries, target, profile=profile)
        shortlists.append({'message_id': message.get('id', number), 'pages': matches[:3]})
        for row in matches:
            family = row['family']
            aff = template_profile_affinity(entries.get(row['template_id'], {}), profile)
            family_affinity[family] = max(family_affinity.get(family, -1), aff)
            if row['page_use_match'] or row['composition_match']:
                coverage.setdefault(family, set()).add(number)
    families = [dict(family=k, matched_messages=sorted(v)) for k, v in
                sorted(coverage.items(), key=lambda kv: (-len(kv[1]), -family_affinity.get(kv[0], 0), kv[0]))]
    return {'pages': shortlists[0]['pages'] if len(messages) == 1 else [],
            'page_shortlists': shortlists, 'template_families': families[:3],
            'components': components, 'excluded': excluded, 'warnings': warnings,
            'material_source': request['material_source'], 'automatic_selection': False}
