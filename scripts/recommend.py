#!/usr/bin/env python3
"""Content-to-layout shortlist; source facts and final visual judgment remain with the agent."""
from __future__ import annotations

import argparse
from pathlib import Path
from workbench import read_json, sha, write_json
from template_fill_pptx.checker import _geometry_capacity_width, _visual_width

KINDS = {'cover', 'section', 'points', 'comparison', 'steps', 'image-text', 'table', 'chart'}


def capacity(slot):
    return _geometry_capacity_width(role=slot.get('role', 'body_candidate'),
        old_paragraphs=max(1, slot.get('paragraph_count', 1)),
        new_paragraphs=max(1, slot.get('paragraph_count', 1)),
        geometry=slot.get('geometry', {}), text_metrics=slot.get('text_metrics', {}))


def score_slide(message, slide):
    slots = slide.get('slots', [])
    title = next((s for s in slots if s.get('role') == 'title_candidate'), None)
    if title is None and slots:
        title = max(slots, key=lambda s: s.get('text_metrics', {}).get('font_size_px') or 0)
    bodies = [s for s in slots if s is not title]
    pictures = [o for o in slide.get('objects', []) if o.get('image') and not o.get('grouped')]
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
    candidate = {
        'source_slide': slide['slide_index'], 'score': round(score, 1),
        'page_type': slide.get('page_type'), 'source_summary': slide.get('text_summary'),
        'issues': issues, 'estimated_fit': not issues,
        'capacity': {'text_paragraph_slots': paragraph_slots, 'body_visual_units_estimate': round(body_capacity, 1),
                     'pictures': len(pictures), 'tables': len(slide.get('tables', [])), 'charts': len(slide.get('charts', []))},
        'title_slot': title.get('slot_id') if title else None,
        'text_slots': [{'slot_id': s['slot_id'], 'shape_id': s.get('shape_id') or s['slot_id'].split('_sh')[-1],
                        'paragraphs': s.get('paragraph_count'), 'geometry': s.get('geometry')} for s in bodies],
        'required_review': ['semantic fit against source material', 'rendered layout and image role', 'exact run mapping and leftover template text'],
    }
    return candidate


def load_primary(path):
    result = read_json(path)
    if not isinstance(result.get('slides'), list) or not result.get('source_pptx'):
        raise ValueError('Primary input must be a workbench analyze result')
    source = (Path(path).resolve().parent / result['source_pptx']).resolve()
    if result.get('source_sha256') != sha(source):
        raise ValueError('Primary inventory is stale; analyze the template again')
    return {'path': str(source), 'sha256': result['source_sha256'], 'slides': result['slides']}


def recommend(primary_path, brief_path, library_index=None):
    primary = load_primary(primary_path); brief = read_json(brief_path)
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

    def candidates_for(message, templates):
        result = []
        for template in templates:
            for slide in template['slides']:
                candidate = score_slide(message, slide)
                candidate.update(source_pptx=template['path'], source_sha256=template['sha256'])
                result.append(candidate)
        return sorted(result, key=lambda c: (-c['score'], c['source_pptx'], c['source_slide']))

    results = []
    for message in messages:
        current = candidates_for(message, [primary])
        fitting = [c for c in current if c['estimated_fit']]
        # A geometrically plausible primary is always preferred. The agent must
        # inspect previews before deciding its semantics require a library page.
        library_candidates = candidates_for(message, fallback) if not fitting else []
        results.append({'message_id': message['id'], 'material_source': message['source'],
            'primary_candidates': current[:3], 'library_candidates': library_candidates[:3],
            'next_action': 'inspect_primary_previews' if fitting else 'inspect_primary_then_library_or_split',
            'automatic_selection': False})
    return {'schema': 'ppt-workbench-layout-shortlist.v1', 'matches': results, 'warnings': warnings,
            'policy': 'current template first; heuristic shortlist only; preserve facts and styles; no automatic network or model API calls'}


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('primary_library'); p.add_argument('content_brief'); p.add_argument('--library-index')
    p.add_argument('-o', '--output', required=True)
    args = p.parse_args()
    result = recommend(args.primary_library, args.content_brief, args.library_index)
    write_json(args.output, result)
    print(f"Shortlisted {len(result['matches'])} content units; {len(result['warnings'])} inventory warnings; visual review required")
