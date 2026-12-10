"""Shortlist native resources and plan page choices across an outline."""
from pathlib import Path

import workbench as w
from recommend import page_priority, page_role_issue, recommend, score_slide


NARRATIVE_ARCS = {
    'research': (('improvement', '改善幅度', '先用同口径数据回答改善了多少'),
                 ('mechanism', '机理来源', '再用消融或过程证据解释改善来自哪里'),
                 ('boundary', '适用边界', '最后交代复验、限制和使用条件')),
    'general': (('scene', '人物或场景', '先用具体人物或场景提出问题'),
                ('evidence', '事实证据', '再用可查证的事实解释场景背后的现象'),
                ('implication', '观点升华', '最后回到人物或场景并把事实收束成观点')),
}


def narrative_arcs(brief, page_ids=None):
    page_ids = list(page_ids) if page_ids is not None else [page['id'] for page in brief['messages']]
    positions = {ident: index for index, ident in enumerate(page_ids)}
    claimed = set(); rows = []
    specifications = brief.get('narrative_arcs', [])
    if not isinstance(specifications, list):
        raise ValueError('narrative_arcs must be a list')
    for arc in specifications:
        if (not isinstance(arc, dict) or set(arc) != {'type', 'messages'} or not isinstance(arc['type'], str)
                or arc['type'] not in NARRATIVE_ARCS):
            raise ValueError('Choose a research or general narrative arc')
        ids = arc['messages']
        if (not isinstance(ids, list) or len(ids) != 3 or any(not isinstance(ident, str) or ident not in positions or ident in claimed for ident in ids)
                or len(set(ids)) != 3 or [positions[ident] for ident in ids] != list(range(positions[ids[0]], positions[ids[0]] + 3))):
            raise ValueError('Each narrative arc needs three distinct consecutive messages in presentation order')
        claimed.update(ids)
        rows.append({'type': arc['type'], 'steps': [dict(message_id=ident, stage=stage, label=label,
                    job=job, next_message=ids[index+1] if index < 2 else None)
                    for index, (ident, (stage, label, job)) in enumerate(zip(ids, NARRATIVE_ARCS[arc['type']]))]})
    return rows


def tier(candidate):
    return (candidate.get('page_use_match') is True,
            candidate.get('composition_match') is True)


def group(candidate):
    semantics = candidate.get('template_semantics') or {}
    label = semantics.get('visual_family') or semantics.get('layout_group') or semantics.get('pattern')
    if label:
        return ' '.join(label.split()).casefold()
    return f"unreviewed:{candidate['source_sha256']}:{candidate['source_slide']}"


def eligible_pages(message, candidates):
    return [c for c in candidates if c['estimated_fit'] and not page_role_issue(message, c)]


def body_group(message, candidate):
    if (candidate and message['kind'] not in ('cover', 'section')
            and message.get('role') not in ('cover', 'closing', 'appendix')):
        return group(candidate)
    return None


def sequence(messages, shortlists):
    """Choose from equally suitable semantic tiers and limit repeated body layouts."""
    states = {(None, 0): (0., [])}
    ranked_options = []
    for message, candidates in zip(messages, shortlists):
        eligible = sorted(eligible_pages(message, candidates), key=lambda c: page_priority(message, c))
        if eligible:
            # Changing a confirmed purpose or composition to gain variety can
            # defeat the argument on the page. Keep the best available tier.
            best = tier(eligible[0])
            eligible = [c for c in eligible if tier(c) == best]
        options = eligible or [None]
        ranked_options.append(options)
        following = {}
        for (previous, run), (cost, path) in states.items():
            for rank, candidate in enumerate(options):
                marker = body_group(message, candidate)
                length = min(run + 1, 3) if marker and marker == previous else int(marker is not None)
                new = (cost + rank * .4 + (3 if length == 3 else 0), [*path, candidate])
                key = marker, length
                if key not in following or new[0] < following[key][0]:
                    following[key] = new
        states = following
    choices = min(states.values(), key=lambda result: result[0])[1]
    counts = {}
    for message, candidate in zip(messages, choices):
        marker = body_group(message, candidate)
        counts[marker] = counts.get(marker, 0) + 1
    for i, (message, candidate, options) in enumerate(zip(messages, choices, ranked_options)):
        marker = body_group(message, candidate)
        if marker is None or counts[marker] <= 2:
            continue
        for alternate in options:
            other = body_group(message, alternate)
            if other is not None and counts.get(other, 0) < 2:
                choices[i] = alternate
                counts[marker] -= 1
                counts[other] = counts.get(other, 0) + 1
                break
    return choices


def outline_findings(messages, choices):
    groups, findings = {}, []
    for i, (message, candidate) in enumerate(zip(messages, choices), 1):
        if candidate is None:
            findings.append({'kind': 'no_fitting_page', 'slides': [i]})
        if (i > 1 and message['kind'] not in ('cover', 'section')
                and messages[i - 2]['kind'] not in ('cover', 'section')
                and message.get('role') not in ('closing', 'appendix')
                and messages[i - 2].get('role') not in ('closing', 'appendix')):
            old = messages[i - 2]
            argument = message.get('argument_id')
            same_takeaway = message.get('so_what') and message['so_what'].strip() == (old.get('so_what') or '').strip()
            if same_takeaway or (argument and argument == old.get('argument_id')):
                findings.append({'kind': 'check_consolidation', 'slides': [i - 1, i],
                                 'reason': 'Review whether both pages advance the argument independently and whether evidence fits at projection size.'})
            narrative = old.get('narrative')
            if isinstance(narrative, dict) and not str(narrative.get('transition') or '').strip():
                findings.append({'kind': 'missing_transition', 'slides': [i - 1, i]})
        marker = body_group(message, candidate)
        if marker is not None:
            groups.setdefault(marker, []).append(i)
    for marker, pages in groups.items():
        if len(pages) < 3:
            continue
        series_ids = [messages[i - 1].get('compare_series') for i in pages]
        findings.append({'kind': 'review_repeated_layout', 'slides': pages, 'layout_group': marker,
                         'declared_comparison_series': series_ids[0] if series_ids[0] and len(set(series_ids)) == 1 else None})
    return findings


def donor_hints_for_outline(messages, findings, profile=None):
    """Suggest cross-template find-assets queries for gap or repeated-layout slides."""
    hints = []
    seen = set()
    prof = profile or 'general'
    for f in findings:
        if f.get('kind') not in {'no_fitting_page', 'review_repeated_layout'}:
            continue
        for slide_idx in f.get('slides', []):
            if slide_idx in seen or not 1 <= slide_idx <= len(messages):
                continue
            seen.add(slide_idx)
            msg = messages[slide_idx - 1]
            query_terms = [t for t in (msg.get('page_use'), msg.get('kind'), msg.get('title')) if isinstance(t, str) and t.strip()]
            query = ' '.join(query_terms[:2])
            hints.append({
                'slide': slide_idx,
                'message_id': msg.get('id'),
                'reason': f['kind'],
                'suggested_command': f'python scripts/workbench.py find-assets --query "{query}" --profile {prof} --donor-only --contact-sheet validation/donor-sheet-s{slide_idx:02d}.png',
            })
    return hints


def plan_outline(messages, shortlists, profile=None):
    baseline = [next((c for c in candidates if c['estimated_fit']), None) for candidates in shortlists]
    planned = sequence(messages, shortlists)
    rows = []
    for message, old, new in zip(messages, baseline, planned):
        rows.append({'message_id': message['id'], 'title': message.get('title'),
                     'takeaway': message.get('so_what'), 'evidence_ids': message.get('evidence_ids', []),
                     'narrative': message.get('narrative'), 'independent': old, 'proposed': new,
                     'reason': ('no_structurally_fitting_candidate' if new is None else
                                'best_fitting_page' if old == new else
                                'independent_page_has_wrong_role' if old and page_role_issue(message, old) else
                                'stronger_semantic_fit' if old and tier(new) > tier(old) else
                                'higher_fit_or_less_repetition')})
    findings = outline_findings(messages, planned)
    return {'pages': rows, 'baseline_findings': outline_findings(messages, baseline),
            'findings': findings, 'donor_hints': donor_hints_for_outline(messages, findings, profile),
            'automatic_selection': False}


def base_outline(analysis, brief, page_catalog=None):
    content = w.read_json(brief)
    messages = content['messages']
    shortlist = recommend(analysis, brief, page_catalog=page_catalog, candidate_limit=None)
    result = plan_outline(messages, [m['primary_candidates'] for m in shortlist['matches']])
    if 'narrative_arcs' in content:
        result['narrative_arcs'] = narrative_arcs(content)
    return {**result, 'brief_sha256': w.sha(brief), 'analysis_sha256': w.sha(analysis),
            'page_catalog_sha256': w.sha(page_catalog) if page_catalog else None}


def pool(analysis, brief, *, page_catalog=None, library=None, template_ids=(), templates=(), component_requests=()):
    """Reuse the registry as the pool and keep each native base deck independently executable."""
    from library_discovery import component_matches, local_entries, page_matches, template_profile_affinity
    from recommend import load_primary

    root = w.component_library_root(library)
    primary = load_primary(analysis)
    brief_data = w.read_json(brief)
    messages = brief_data['messages']
    profile = brief_data.get('profile')
    provided = {w.sha(path): Path(path).resolve() for path in templates}
    ids = list(dict.fromkeys([primary['sha256'], *template_ids, *provided])) if template_ids or provided else None
    entries, warnings = local_entries(root, ids)
    raw = {ident: w.analyze(path) for ident, path in provided.items()
           if ident != primary['sha256'] and not entries.get(ident, {}).get('pages')}
    warnings = [row for row in warnings if row.get('template_id') not in raw]
    if not page_catalog and primary['sha256'] in entries and entries[primary['sha256']]['pages']:
        page_catalog = entries[primary['sha256']]['loaded']['root'] / 'page-catalog.json'
    base = recommend(analysis, brief, page_catalog=page_catalog, candidate_limit=None)
    groups = {}
    all_rows = []
    for message, match in zip(messages, base['matches']):
        own = match['primary_candidates']
        reviewed = page_matches(message, entries, primary['sha256'], include_role_exclusions=True, profile=profile)
        others = [candidate for candidate in reviewed if candidate['template_id'] != primary['sha256']]
        for ident, template in raw.items():
            candidates = [score_slide(message, slide) for slide in template['slides']]
            for candidate in sorted(candidates, key=lambda row: (-row['score'], row['source_slide'])):
                if candidate['estimated_fit']:
                    others.append(dict(candidate, template_id=ident, source_sha256=ident,
                                       source_pptx=str(provided[ident]), preview=None, semantic_review_required=True,
                                       reason='Provided deck has no reviewed page catalog; open and inspect this source page.'))
        own_reviewed = {candidate['source_slide']: candidate for candidate in reviewed
                        if candidate['template_id'] == primary['sha256']}
        own = [dict(candidate, **{k: v for k, v in own_reviewed.get(candidate['source_slide'], {}).items()
                                  if k not in candidate}) for candidate in own]
        options = [{**c, 'strategy': 'whole_page'} for c in [*own, *others]]
        eligible = sorted(eligible_pages(message, options), key=lambda c: page_priority(message, c, primary['sha256']))
        excluded = [(c, page_role_issue(message, c)) for c in options]
        wrong_role = [{'source_slide': c['source_slide'], 'source_sha256': c['source_sha256'], 'issues': [issue]}
                      for c, issue in excluded if issue]
        all_rows.append({'message_id': message['id'], 'candidates': eligible[:3],
                         'primary_pages': [c for c in eligible if c['source_sha256'] == primary['sha256']][:3],
                         'library_pages': [c for c in eligible if c['source_sha256'] != primary['sha256']][:3],
                         'excluded_role_pages': wrong_role,
                         'excluded_base_pages': [{'source_slide': c['source_slide'],
                                                  'issues': [*c['issues'], *([issue] if issue else [])]}
                                                 for c, issue in excluded if
                                                 c['source_sha256'] == primary['sha256'] and
                                                 (issue or not c['estimated_fit'])][:3]})
        by_template = {primary['sha256']: own}
        for candidate in others:
            by_template.setdefault(candidate['template_id'], []).append(candidate)
        for ident, bucket in by_template.items():
            groups.setdefault(ident, [[] for _ in messages])[len(all_rows) - 1] = bucket
    components = {}
    if not isinstance(component_requests, (list, tuple)) or any(not isinstance(r, dict) for r in component_requests):
        raise ValueError('Component requests must be a list of placement objects')
    for request in component_requests:
        ident = request.get('message_id')
        if ident not in {m['id'] for m in messages} or ident in components:
            raise ValueError('Component request requires a distinct content-brief message_id')
        if not all(isinstance(request.get(k), str) and request[k].strip() for k in ('purpose', 'material_source')):
            raise ValueError('Component request requires purpose and material_source')
        target = request.get('target_template_id', primary['sha256'])
        components[ident] = (request, component_matches(request, entries, target))

    for row in all_rows:
        for candidate in (*row['candidates'], *row['library_pages']):
            candidate['reason'] = candidate.get('reason') or ('Fits native objects and estimated capacity; review visual purpose.'
                                                               if candidate['estimated_fit'] else 'Review listed capacity and object exclusions.')
        if row['message_id'] not in components:
            row['decision'] = 'Start with a fitting reviewed whole page. Search components when the selected page has a measured gap.'
            continue
        request, (matched, excluded) = components[row['message_id']]
        row['placement_request'] = request
        row['candidates'].extend({**c, 'strategy': 'supplement_page', 'reason': request['purpose']} for c in matched)
        row['excluded_components'] = excluded
        row['decision'] = 'Keep a suitable complete page. For a measured gap, compare the ranked components by purpose, native size and style, favoring the same deck when equivalent.'

    alternatives = []
    for ident, shortlists in groups.items():
        outline = plan_outline(messages, shortlists, profile=profile)
        covered = [p for p in outline['pages'] if p['proposed'] is not None]
        reviewed = sum(bool(p['proposed'].get('template_semantics')) for p in covered)
        matches = sum(any(tier(p['proposed'])) for p in covered)
        purpose_matches = sum(tier(p['proposed'])[0] for p in covered)
        composition_matches = sum(tier(p['proposed'])[1] for p in covered)
        source = entries[ident]['primary']['path'] if ident in entries else str(provided.get(ident, primary['path']))
        aff = template_profile_affinity(entries.get(ident, {}), profile) if ident in entries else 0
        alternatives.append({'template_id': ident, 'template_name': entries.get(ident, {}).get('name', Path(source).stem),
                             'source_pptx': source, 'profile_affinity': aff,
                             'fitting_pages': len(covered), 'semantic_matches': matches, 'purpose_matches': purpose_matches,
                             'visual_fit_score': sum(p['proposed'].get('visual_fit', {}).get('score_adjustment', 0) for p in covered),
                             'composition_matches': composition_matches, 'reviewed_pages': reviewed, **outline})
    alternatives.sort(key=lambda a: (-a['fitting_pages'], -a['profile_affinity'], -a['purpose_matches'],
                                     -a['composition_matches'], -a['visual_fit_score'], -a['reviewed_pages'],
                                     a['template_id'] != primary['sha256'], a['template_id']))
    return {'schema': 'ppt-slidefit-template-pool.v1', 'primary_sha256': primary['sha256'],
            'brief_sha256': w.sha(brief), 'matches': all_rows, 'base_options': alternatives,
            'warnings': warnings, 'automatic_selection': False,
            'policy': 'Each outline uses one native base. Components can supplement its measured gaps; inspect previews before binding.'}
