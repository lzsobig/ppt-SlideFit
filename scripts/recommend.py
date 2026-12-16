#!/usr/bin/env python3
"""Content-to-layout shortlist; source facts and final visual judgment remain with the agent."""
from __future__ import annotations

import argparse
import re
from pathlib import Path
from workbench import NS, finite_number, read_json, sha, write_json, xml
from template_fill_pptx.checker import _geometry_capacity_width, _visual_width

KINDS = {'cover', 'section', 'points', 'comparison', 'steps', 'image-text', 'table', 'chart'}
PROFILES = {'general', 'research', 'roadshow'}
DEFAULT_COMPOSITIONS = {
    'cover': 'title-led', 'section': 'title-led', 'comparison': 'equal-comparison',
    'image-text': 'hero-explanation', 'table': 'native-data', 'chart': 'native-data',
}
ACKNOWLEDGEMENT_LINE = re.compile(
    r'^\s*(?:谢谢(?:大家|各位(?:老师)?)?|感谢(?:聆听|观看|各位老师)|thank(?:s| you)(?: for listening)?|q\s*&\s*a)'
    r'[\s!！.。]*$', re.IGNORECASE | re.MULTILINE,
)
CLOSING_USES = {'结尾', '致谢', '致谢结尾', '结束', '结束页', 'closing', 'ending'}


def is_closing_message(message):
    role = message.get('role')
    if role == 'closing':
        return True
    if role in ('cover', 'section', 'appendix'):
        return False
    page_use = (message.get('page_use') or '').strip().casefold()
    if page_use in CLOSING_USES:
        return True
    return not has_body(message) and bool(ACKNOWLEDGEMENT_LINE.search(message.get('title') or ''))


def native_page_type(candidate):
    semantics = candidate.get('template_semantics') or {}
    reviewed_role = semantics.get('page_role')
    return f'{reviewed_role}_candidate' if reviewed_role else candidate.get('page_type')


def has_body(message):
    return bool(message.get('points') or message.get('body') or message.get('images')
                or message['kind'] in ('table', 'chart', 'image-text'))


def page_role_issue(message, candidate):
    """Return a shared rejection reason for native pages used in a pool."""
    role, kind = message.get('role'), message['kind']
    native = native_page_type(candidate)
    if native == 'blank_candidate':
        return 'page_role_mismatch:blank_candidate'
    pattern = (candidate.get('template_semantics') or {}).get('pattern')
    if kind == 'cover' or role == 'cover':
        forbidden = ('ending_candidate', 'toc_candidate')
    elif is_closing_message(message):
        forbidden = ('cover_candidate', 'toc_candidate')
        if (native == 'ending_candidate' and has_body(message)
                and not (candidate.get('page_use_match') or candidate.get('composition_match'))
                and ACKNOWLEDGEMENT_LINE.search(candidate.get('source_summary') or '')):
            return 'acknowledgement_page_for_substantive_closing'
    elif kind == 'section' or role == 'section':
        forbidden = ('cover_candidate', 'ending_candidate', 'toc_candidate')
    else:
        forbidden = ('cover_candidate', 'ending_candidate', 'toc_candidate')
        if pattern == 'title-led' and role != 'appendix':
            return 'title_led_page_for_body'
    if native in forbidden:
        return f'page_role_mismatch:{native}'
    return None


def page_priority(message, candidate, target=None):
    """Sort feasible pages by reviewed purpose, composition and estimated fit."""
    role, kind = message.get('role'), message['kind']
    desired = None
    if kind == 'cover' or role == 'cover':
        desired = 'cover_candidate'
    elif is_closing_message(message) and (
            not has_body(message) or (message.get('page_use') or '').strip().casefold() in CLOSING_USES):
        desired = 'ending_candidate'
    elif kind == 'section' or role == 'section':
        desired = 'chapter_candidate'
    return (candidate.get('page_use_match') is not True, candidate.get('composition_match') is not True,
            bool(desired and native_page_type(candidate) != desired),
            -candidate.get('score', 0), candidate.get('source_sha256') != target)


def composition_pattern(message):
    if 'composition_pattern' in message:
        from page_design import PATTERNS
        pattern = message['composition_pattern']
        if not isinstance(pattern, str) or pattern not in PATTERNS:
            raise ValueError('Unknown composition_pattern in content brief')
        return pattern
    if message['kind'] == 'steps':
        return 'image-sequence' if message.get('images') else 'native-process'
    if (message['kind'] == 'image-text' and message.get('evidence_ids')
            and message.get('role') in ('result', 'evidence', 'traction')):
        return 'evidence-takeaway'
    return DEFAULT_COMPOSITIONS.get(message['kind'])


def capacity(slot):
    return _geometry_capacity_width(role=slot.get('role', 'body_candidate'),
        old_paragraphs=max(1, slot.get('paragraph_count', 1)),
        new_paragraphs=max(1, slot.get('paragraph_count', 1)),
        geometry=slot.get('geometry', {}), text_metrics=slot.get('text_metrics', {}))


def picture_frame_fits(obj, minimum):
    if obj.get('box_emu'):
        return all(obj['box_emu'][key] >= float(points) * 12700 for key, points in zip(('cx', 'cy'), minimum))
    geometry = obj.get('geometry_xml')
    if not geometry:
        return False
    extent = xml(geometry.encode('utf-8')).find('a:ext', namespaces=NS)
    return extent is not None and all(int(extent.get(key, 0)) >= float(points) * 12700
                                      for key, points in zip(('cx', 'cy'), minimum))


def visual_fit(message, pictures, bodies):
    """Estimate retained image area under contain and room for independent interpretations."""
    ratio = message.get('main_image_aspect_ratio')
    fractions = []
    if ratio is not None:
        if not finite_number(ratio) or ratio <= 0:
            raise ValueError('main_image_aspect_ratio must be a positive width / height')
        for picture in pictures:
            if picture.get('aspect_ratio'):
                frame = picture['aspect_ratio']
                fractions.append(min(frame / ratio, ratio / frame))
                continue
            transform = picture.get('geometry_xml')
            extent = xml(transform.encode()).find('a:ext', namespaces=NS) if transform else None
            if extent is not None and int(extent.get('cy')) > 0 and int(extent.get('cx')) > 0:
                frame = int(extent.get('cx')) / int(extent.get('cy'))
                fractions.append(min(frame / ratio, ratio / frame))
    image_use = max(fractions, default=None)
    points = message.get('points', [])
    composite = bool(message.get('images', int(message['kind'] == 'image-text')) and len(points) >= 2)
    usable = sum((capacity(slot) or 0) >= max(_visual_width(point) for point in points)
                 for slot in bodies) if composite else 0
    bonus = 8 * min(2, usable) if composite else 0
    if image_use is not None:
        bonus -= 40 * (1 - image_use)
    return {'main_image_area_fraction': image_use, 'interpretation_slots': usable,
            'composite_requested': composite, 'score_adjustment': round(bonus, 2)}


def score_slide(message, slide):
    portrait = slide.get('portrait')
    content_slots = {item['slot_id'] for item in portrait['text_capacity']} if portrait else None
    slots = [slot for slot in slide.get('slots', []) if content_slots is None or slot['slot_id'] in content_slots]
    title = next((s for s in slots if s['slot_id'] == portrait.get('title_slot')), None) if portrait else None
    if title is None:
        candidates = [slot for slot in slots if slot.get('role') == 'title_candidate']
        # A chapter number and a decorative divider can precede the actual heading.
        title = next((slot for slot in candidates
                      if re.search(r'[^\W\d_]', slot.get('text', ''))), None)
        if title is None and candidates:
            title = candidates[0]
    if title is None and slots:
        title = max(slots, key=lambda s: s.get('text_metrics', {}).get('font_size_px') or 0)
    bodies = [s for s in slots if s is not title]
    pictures = ([item for item in portrait['pictures'] if len(item['path']) == 1] if portrait else
                [o for o in slide.get('objects', []) if o.get('image') and not o.get('grouped')])
    kind = message['kind']; issues = []; score = 100.0
    if message.get('title') and title is None:
        issues.append('no_title_slot'); score -= 50
    if kind == 'table' and not slide.get('tables'):
        issues.append('no_native_table'); score -= 100
    if kind == 'chart' and not slide.get('charts'):
        issues.append('no_native_chart'); score -= 100
    if kind == 'chart' and slide.get('charts') and not any(c.get('edit_capability', {}).get('supported') is True for c in slide['charts']):
        issues.append('no_supported_native_chart'); score -= 100
    wanted_images = int(message.get('images', 1 if kind == 'image-text' else 0))
    if len(pictures) < wanted_images:
        issues.append('insufficient_picture_frames'); score -= 60
    minimum = message.get('min_picture_frame_pt')
    if minimum is not None:
        if (not isinstance(minimum, list) or len(minimum) != 2
                or any(not finite_number(value) or float(value) <= 0 for value in minimum)):
            raise ValueError('min_picture_frame_pt must contain positive width and height')
        if sum(picture_frame_fits(obj, minimum) for obj in pictures) < wanted_images:
            issues.append('insufficient_picture_frames_at_minimum_size'); score -= 60
    points = message.get('points', [])
    paragraph_slots = sum(max(1, s.get('paragraph_count', 1)) for s in bodies)
    if kind in {'points', 'comparison', 'steps', 'image-text'} and points and paragraph_slots < len(points):
        issues.append('split_or_choose_another_page'); score -= 40
    if kind in {'comparison', 'steps'} and len(bodies) < len(points):
        # A linear list may fit, but it does not prove a comparison/stepwise visual structure.
        issues.append('parallel_or_step_structure_needs_visual_confirmation'); score -= 25
    body_capacity = sum(capacity(s) or 0 for s in bodies)
    demand = _visual_width('\n'.join(points) + message.get('body', ''))
    if demand and (not body_capacity or demand > body_capacity * 0.9):
        issues.append('estimated_text_capacity_exceeded'); score -= 40
    if title is not None and message.get('title'):
        title_capacity = capacity(title)
        if title_capacity is not None and _visual_width(message['title']) > title_capacity * .9:
            issues.append('estimated_title_capacity_exceeded'); score -= 35
    if kind in {'cover', 'section'}:
        if slide.get('page_type') == kind: score += 15
        elif len(slots) > 4: score -= 20
    if kind not in {'chart', 'table'} and (slide.get('charts') or slide.get('tables')):
        issues.append('existing_data_objects_need_explicit_keep_or_update'); score -= 15
    layout_fit = visual_fit(message, pictures, bodies)
    score += layout_fit['score_adjustment']
    candidate = {
        'visual_fit': layout_fit, 'source_slide': slide['slide_index'], 'score': round(score, 1),
        'page_type': slide.get('page_type'), 'source_summary': slide.get('text_summary'),
        'issues': issues, 'estimated_fit': not issues,
        'capacity': {'text_paragraph_slots': paragraph_slots, 'body_visual_units_estimate': round(body_capacity, 1),
                     'pictures': len(pictures), 'tables': len(slide.get('tables', [])), 'charts': len(slide.get('charts', []))},
        'title_slot': title.get('slot_id') if title else None,
        'text_slots': [{'slot_id': s['slot_id'], 'shape_id': s.get('shape_id') or s['slot_id'].split('_sh')[-1],
                        'paragraphs': s.get('paragraph_count'), 'geometry': s.get('geometry')} for s in bodies],
        'required_review': ['semantic fit against source material', 'rendered layout and image role', 'exact run mapping and leftover template text'],
    }
    if portrait:
        role = portrait['role']
        candidate['page_type'] = f'{role}_candidate' if role != 'content' else 'content_candidate'
        candidate['inferred_page_role'] = role
        candidate['portrait_findings'] = portrait['findings']
        issue = page_role_issue(message, candidate)
        if issue:
            candidate['issues'].append(issue)
            candidate['estimated_fit'] = False
        elif ((kind == 'cover' and role == 'cover') or (is_closing_message(message) and role == 'ending')
              or (kind == 'section' and role == 'chapter')):
            candidate['score'] += 30
    return candidate


def load_primary(path):
    result = read_json(path)
    if not isinstance(result.get('slides'), list) or not result.get('source_pptx'):
        raise ValueError('Primary input must be a workbench analyze result')
    source = (Path(path).resolve().parent / result['source_pptx']).resolve()
    if result.get('source_sha256') != sha(source):
        raise ValueError('Primary inventory is stale; analyze the template again')
    slides = result['slides']
    if result.get('schema') == 'ppt-slidefit-template-portrait.v1':
        portraits = {page['slide']: page for page in result['pages']}
        if list(portraits) != [slide['slide_index'] for slide in slides]:
            raise ValueError('Template portrait does not match the inventory slides')
        slides = [dict(slide, portrait=portraits[slide['slide_index']]) for slide in slides]
    return {'path': str(source), 'sha256': result['source_sha256'], 'slides': slides}


def recommend(primary_path, brief_path, library_index=None, *, page_catalog=None, reviewed_only=False,
              candidate_limit=3):
    primary = load_primary(primary_path); brief = read_json(brief_path)
    profile = brief.get('profile', 'general')
    if not isinstance(profile, str) or profile not in PROFILES:
        raise ValueError('Content brief profile must be general, research or roadshow')
    messages = brief.get('messages')
    if not isinstance(messages, list) or not messages:
        raise ValueError('Content brief needs a nonempty messages list')
    ids = set()
    for message in messages:
        if not message.get('id') or message['id'] in ids or message.get('kind') not in KINDS:
            raise ValueError('Each message needs a unique id and supported kind')
        ids.add(message['id'])
        if not all(isinstance(message.get(k, ''), str) for k in ['title', 'body']):
            raise ValueError('title/body must be strings')
        if not isinstance(message.get('points', []), list) or not all(isinstance(p, str) for p in message.get('points', [])):
            raise ValueError('points must be a list of strings')
        if not isinstance(message.get('images', 0), int) or message.get('images', 0) < 0:
            raise ValueError('images must be a nonnegative integer')
        if not isinstance(message.get('source'), str) or not message['source'].strip():
            raise ValueError('Every message must record its material source; do not infer facts from template text')
        if 'page_use' in message and (not isinstance(message['page_use'], str) or not message['page_use'].strip()):
            raise ValueError('page_use must name a nonempty reviewed template purpose')
    semantics = {}
    excluded = set()
    if page_catalog is not None:
        from page_design import verify_catalog
        catalog = verify_catalog(page_catalog)
        if catalog['source_sha256'] != primary['sha256']:
            raise ValueError('Page catalog belongs to a different template')
        semantics = {entry['slide']: entry['semantics'] for entry in catalog['pages'] if entry['reviewed'] is True}
        excluded = {entry['slide'] for entry in catalog['pages'] if entry.get('excluded_reason')}
    fallback = []; warnings = []
    if library_index:
        index = read_json(library_index)
        for template in index.get('templates', []):
            path = (Path(library_index).resolve().parent / template['path']).resolve()
            if path == Path(primary['path']): continue
            if not path.is_file() or template.get('sha256') != sha(path):
                warnings.append({'path': str(path), 'issue': 'stale_library_entry_skipped'}); continue
            fallback.append(dict(template, path=str(path)))
        warnings.extend(index.get('errors', []))

    def candidates_for(message, templates, target_pattern=None, add_semantics=False):
        result = []
        for template in templates:
            for slide in template['slides']:
                if add_semantics and slide['slide_index'] in excluded:
                    continue
                if reviewed_only and add_semantics and slide['slide_index'] not in semantics:
                    continue
                candidate = score_slide(message, slide)
                candidate.update(source_pptx=template['path'], source_sha256=template['sha256'])
                if add_semantics:
                    reviewed = semantics.get(candidate['source_slide'])
                    candidate['template_semantics'] = reviewed
                    candidate['composition_match'] = (reviewed['pattern'] == target_pattern
                                                      if reviewed and target_pattern else None)
                    page_use = message.get('page_use')
                    candidate['page_use_match'] = (page_use in reviewed.get('uses', [])
                                                   if reviewed and page_use else None)
                result.append(candidate)
        return sorted(result, key=lambda c: (
            bool(c.get('inferred_page_role') and page_role_issue(message, c)),
            not (c['estimated_fit'] and c.get('page_use_match') is True),
            not (c['estimated_fit'] and c.get('composition_match') is True),
            -c['score'], c['source_pptx'], c['source_slide'],
        ))

    results = []
    for message in messages:
        pattern = composition_pattern(message)
        current = candidates_for(message, [primary], pattern, add_semantics=page_catalog is not None)
        fitting = [c for c in current if c['estimated_fit']]
        # A geometrically plausible primary is always preferred. The agent must
        # inspect previews before deciding its semantics require a library page.
        library_candidates = candidates_for(message, fallback) if not fitting else []
        results.append({'message_id': message['id'], 'material_source': message['source'],
            'role': message.get('role'), 'so_what': message.get('so_what'),
            'evidence_ids': list(message.get('evidence_ids', [])),
            'layout_family': message.get('layout_family'),
            'layout_variant': message.get('layout_variant'),
            'narrative_job': message.get('narrative_job'),
            'expected_objects': list(message.get('expected_objects', [])),
            'design_commitments': list(message.get('design_commitments', [])),
            'primary_candidates': current[:candidate_limit], 'library_candidates': library_candidates[:candidate_limit],
            'next_action': 'inspect_primary_previews' if fitting else 'inspect_primary_then_library_or_split',
            'automatic_selection': False})
        if page_catalog is not None:
            results[-1]['composition_pattern'] = pattern
    return {'schema': 'ppt-workbench-layout-shortlist.v1', 'profile': profile, 'matches': results, 'warnings': warnings,
            'policy': 'current template first; heuristic shortlist only; preserve facts and styles; no automatic network or model API calls'}


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('primary_library'); p.add_argument('content_brief'); p.add_argument('--library-index')
    p.add_argument('--page-catalog')
    p.add_argument('-o', '--output', required=True)
    args = p.parse_args()
    result = recommend(args.primary_library, args.content_brief, args.library_index, page_catalog=args.page_catalog)
    write_json(args.output, result)
    print(f"Shortlisted {len(result['matches'])} content units; {len(result['warnings'])} inventory warnings; visual review required")
