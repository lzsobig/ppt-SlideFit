#!/usr/bin/env python3
"""Validate research and roadshow content contracts without editing a deck."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
from pathlib import Path

from workbench import read_json, write_json, finite_number

PROFILES = {'general', 'research', 'roadshow'}
KINDS = {'cover', 'section', 'points', 'comparison', 'steps', 'image-text', 'table', 'chart'}
RESEARCH_ROLES = {
    'cover', 'section', 'question', 'context', 'method', 'result', 'mechanism',
    'comparison', 'limitation', 'conclusion', 'references',
}
ROADSHOW_ROLES = {
    'cover', 'section', 'hook', 'problem', 'solution', 'product', 'evidence',
    'advantage', 'traction', 'business-model', 'roadmap', 'team', 'ask', 'closing',
}
ROADSHOW_REQUIRED_ROLES = ('problem', 'solution', 'evidence', 'ask')
EVIDENCE_KINDS = {'figure', 'table', 'dataset', 'source', 'image', 'screenshot', 'formula', 'other'}
ASSET_KINDS = {'figure', 'table', 'image', 'screenshot'}
TYPE_ROLES = {'display', 'heading', 'body', 'emphasis', 'data', 'caption'}
SHA256 = re.compile(r'^[0-9a-f]{64}$')


def issue(code, message, message_id=None):
    result = {'code': code, 'message': message}
    if message_id is not None:
        result['message_id'] = message_id
    return result


def nonempty_string(value):
    return isinstance(value, str) and bool(value.strip())


def validate_content(brief, errors, warnings):
    if not isinstance(brief, dict):
        errors.append(issue('content_brief_invalid', 'Content brief must be a JSON object'))
        return 'general', [], set(), set(), set()
    profile = brief.get('profile', 'general')
    if not isinstance(profile, str) or profile not in PROFILES:
        errors.append(issue('unsupported_profile', f'Unsupported profile: {profile}'))
        profile = 'general'
    messages = brief.get('messages')
    if not isinstance(messages, list) or not messages:
        errors.append(issue('messages_required', 'Content brief needs a nonempty messages list'))
        messages = []
    ids = set()
    roles = set()
    layout_variants = set()
    layout_sequence = []
    referenced_evidence = set()
    for index, message in enumerate(messages, 1):
        if not isinstance(message, dict):
            errors.append(issue('message_invalid', f'Message {index} must be an object'))
            continue
        message_id = message.get('id')
        if not nonempty_string(message_id):
            errors.append(issue('message_id_required', f'Message {index} needs a nonempty id'))
            continue
        if message_id in ids:
            errors.append(issue('duplicate_message_id', f'Duplicate message id: {message_id}', message_id))
        ids.add(message_id)
        kind = message.get('kind')
        if not isinstance(kind, str) or kind not in KINDS:
            errors.append(issue('unsupported_message_kind', f'Unsupported kind: {kind}', message_id))
            kind = None
        if not nonempty_string(message.get('source')):
            errors.append(issue('material_source_required', 'Every message must record its material source', message_id))
        for key in ('title', 'body', 'so_what'):
            if key in message and not isinstance(message[key], str):
                errors.append(issue('message_field_invalid', f'{key} must be a string', message_id))
        if profile in {'research', 'roadshow'} and not nonempty_string(message.get('title')):
            errors.append(issue('action_title_required', 'Research and roadshow pages need a conclusion-style title', message_id))
        points = message.get('points', [])
        if not isinstance(points, list) or not all(isinstance(value, str) for value in points):
            errors.append(issue('points_invalid', 'points must be a list of strings', message_id))
        images = message.get('images', 0)
        if type(images) is not int or images < 0:
            errors.append(issue('images_invalid', 'images must be a nonnegative integer', message_id))
        evidence_ids = message.get('evidence_ids', [])
        if not isinstance(evidence_ids, list) or not all(nonempty_string(value) for value in evidence_ids):
            errors.append(issue('evidence_ids_invalid', 'evidence_ids must be a list of nonempty strings', message_id))
            evidence_ids = []
        if len(evidence_ids) != len(set(evidence_ids)):
            errors.append(issue('duplicate_evidence_id', 'evidence_ids must be unique within a message', message_id))
        referenced_evidence.update(evidence_ids)
        role = message.get('role')
        if profile in {'research', 'roadshow'} and not nonempty_string(role):
            errors.append(issue('message_role_required', 'Research and roadshow messages need a role', message_id))
            role = None
        allowed_roles = RESEARCH_ROLES if profile == 'research' else ROADSHOW_ROLES if profile == 'roadshow' else None
        if allowed_roles is not None and nonempty_string(role):
            if role not in allowed_roles:
                errors.append(issue('unsupported_message_role', f'Unsupported role for {profile}: {role}', message_id))
            else:
                roles.add(role)
        if profile == 'research' and role == 'result' and kind in {'chart', 'table'} and not evidence_ids:
            errors.append(issue(
                'evidence_required_for_research_result',
                'Research result charts and tables require evidence_ids',
                message_id,
            ))
        if profile == 'roadshow' and role in {'evidence', 'traction'} and not evidence_ids:
            errors.append(issue(
                'evidence_required_for_roadshow_claim',
                'Roadshow evidence and traction pages require evidence_ids',
                message_id,
            ))
        if profile == 'research' and role == 'result' and not nonempty_string(message.get('so_what')):
            errors.append(issue('so_what_required', 'Research result page must state the supported conclusion', message_id))
        if profile == 'roadshow' and role in {'evidence', 'traction'} and not nonempty_string(message.get('so_what')):
            errors.append(issue('so_what_required', 'Roadshow evidence page must state the takeaway', message_id))
        if profile in {'research', 'roadshow'}:
            layout_family = message.get('layout_family')
            layout_variant = message.get('layout_variant')
            if not nonempty_string(layout_family):
                errors.append(issue('layout_family_required', 'Profile pages need a layout family', message_id))
            if not nonempty_string(layout_variant):
                errors.append(issue('layout_variant_required', 'Profile pages need a layout variant', message_id))
            else:
                layout_variants.add(layout_variant)
            layout_sequence.append(layout_family if nonempty_string(layout_family) else None)
            if not nonempty_string(message.get('narrative_job')):
                errors.append(issue('narrative_job_required', 'Profile pages need a narrative job', message_id))
            expected = message.get('expected_objects')
            if not isinstance(expected, list) or not expected or not all(nonempty_string(value) for value in expected):
                errors.append(issue('expected_objects_required', 'Profile pages need expected_objects', message_id))
                expected = []
            elif len(expected) != len(set(expected)):
                errors.append(issue('expected_objects_invalid', 'expected_objects must be unique', message_id))
            commitments = message.get('design_commitments')
            if not isinstance(commitments, list) or not commitments:
                errors.append(issue('design_commitments_required', 'Profile pages need design_commitments', message_id))
            else:
                commitment_ids = set()
                for commitment in commitments:
                    if not isinstance(commitment, dict):
                        errors.append(issue('design_commitment_invalid', 'Each design commitment must be an object', message_id))
                        continue
                    ident = commitment.get('id')
                    if not nonempty_string(ident) or ident in commitment_ids:
                        errors.append(issue('design_commitment_invalid', 'Design commitments need unique ids', message_id))
                    else:
                        commitment_ids.add(ident)
                    for key in ('statement', 'acceptance_check'):
                        if not nonempty_string(commitment.get(key)):
                            errors.append(issue('design_commitment_invalid', f'Design commitment {key} must be nonempty', message_id))
                    object_ids = commitment.get('object_ids')
                    if not isinstance(object_ids, list) or not object_ids or not all(nonempty_string(value) for value in object_ids):
                        errors.append(issue('design_commitment_invalid', 'Design commitments need object_ids', message_id))
                    elif expected and any(value not in expected for value in object_ids):
                        errors.append(issue('design_commitment_invalid', 'Commitment object_ids must exist in expected_objects', message_id))
    if profile in {'research', 'roadshow'}:
        actual_families = {family for family in layout_sequence if family is not None}
        if len(messages) >= 10 and not 5 <= len(actual_families) <= 7:
            warnings.append(issue('layout_family_count_invalid', 'Check the page rhythm; 10+ pages often benefit from five to seven layout families'))
        if len(messages) >= 15 and len(layout_variants) < 8:
            warnings.append(issue('layout_variants_required', 'Check the page rhythm; 15+ pages often benefit from eight distinct variants'))
        run_family = None
        run_length = 0
        for family in layout_sequence:
            if family is not None and family == run_family:
                run_length += 1
            else:
                run_family = family
                run_length = 1
            if run_length == 4:
                warnings.append(issue('layout_family_repetition', f'Layout family repeats for four consecutive pages: {family}'))

    if profile == 'roadshow':
        narrative = brief.get('narrative')
        if not isinstance(narrative, dict):
            errors.append(issue('missing_roadshow_narrative', 'Roadshow brief needs narrative.situation, complication and resolution'))
        else:
            for key in ('situation', 'complication', 'resolution'):
                if not nonempty_string(narrative.get(key)):
                    errors.append(issue('missing_roadshow_narrative', f'narrative.{key} must be nonempty'))
        required_roles = brief.get('required_roles', list(ROADSHOW_REQUIRED_ROLES))
        if not isinstance(required_roles, list) or not all(nonempty_string(value) for value in required_roles):
            errors.append(issue('required_roles_invalid', 'required_roles must be a list of nonempty strings'))
            required_roles = []
        if len(required_roles) != len(set(required_roles)):
            errors.append(issue('required_roles_invalid', 'required_roles must not contain duplicates'))
        for role in required_roles:
            if role not in ROADSHOW_ROLES:
                errors.append(issue('required_roles_invalid', f'Unknown roadshow role: {role}'))
            elif role not in roles:
                errors.append(issue('missing_required_role', f'Roadshow brief is missing required role: {role}'))
    return profile, messages, referenced_evidence, roles, layout_variants


def validate_design(design, profile, content_roles, errors):
    if design is None:
        if profile in {'research', 'roadshow'}:
            errors.append(issue('design_brief_required', f'{profile} profile requires a design brief'))
        return None
    if not isinstance(design, dict):
        errors.append(issue('design_brief_invalid', 'Design brief must be a JSON object'))
        return None
    for key in ('audience', 'selected_direction', 'image_policy', 'motion_policy'):
        if key in design and not isinstance(design[key], str):
            errors.append(issue('design_field_invalid', f'{key} must be a string'))
    if not nonempty_string(design.get('audience')):
        errors.append(issue('design_audience_required', 'Design brief needs an audience'))
    duration = design.get('duration_minutes')
    if not finite_number(duration) or duration <= 0:
        errors.append(issue('design_duration_invalid', 'duration_minutes must be positive'))
    template_mode = design.get('template_mode')
    if not isinstance(template_mode, str) or template_mode not in {'provided', 'library', 'new'}:
        errors.append(issue('design_template_mode_invalid', 'template_mode must be provided, library or new'))
    density = design.get('density')
    if not isinstance(density, str) or density not in {'talk', 'reading'}:
        errors.append(issue('design_density_invalid', 'density must be talk or reading'))
    palette = design.get('palette')
    if not isinstance(palette, dict):
        errors.append(issue('design_palette_required', 'palette must be an object'))
    else:
        for key in ('background', 'text', 'accent', 'strategy'):
            if not nonempty_string(palette.get(key)):
                errors.append(issue('design_palette_invalid', f'palette.{key} must be nonempty'))
    grid = design.get('grid')
    if not isinstance(grid, dict):
        errors.append(issue('design_grid_required', 'grid must be an object'))
    else:
        if type(grid.get('columns')) is not int or grid['columns'] < 1:
            errors.append(issue('design_grid_invalid', 'grid.columns must be a positive integer'))
        for key in ('gutter', 'safe_margin'):
            if not nonempty_string(grid.get(key)):
                errors.append(issue('design_grid_invalid', f'grid.{key} must be nonempty'))
    page_roles = design.get('page_roles')
    if not isinstance(page_roles, list) or not page_roles or not all(nonempty_string(value) for value in page_roles):
        errors.append(issue('design_page_roles_required', 'page_roles must be a nonempty list of strings'))
        page_roles = []
    elif len(page_roles) != len(set(page_roles)):
        errors.append(issue('design_page_roles_invalid', 'page_roles must be unique'))
    for role in sorted(content_roles - set(page_roles)):
        errors.append(issue('design_page_role_missing', f'design.page_roles is missing content role: {role}'))
    type_roles = design.get('type_roles')
    if not isinstance(type_roles, dict):
        errors.append(issue('design_type_roles_required', 'type_roles must be an object'))
    else:
        for role in sorted(TYPE_ROLES):
            if not nonempty_string(type_roles.get(role)):
                errors.append(issue('design_type_role_required', f'type_roles.{role} must be nonempty'))
    families = design.get('layout_families')
    if not isinstance(families, list) or len(families) < 3 or not all(nonempty_string(value) for value in families):
        errors.append(issue('design_layout_families_required', 'layout_families needs at least three nonempty entries'))
    elif len(families) != len(set(families)):
        errors.append(issue('design_layout_families_invalid', 'layout_families must be unique'))
    for key in ('image_policy', 'motion_policy'):
        if not nonempty_string(design.get(key)):
            errors.append(issue('design_policy_required', f'{key} must be nonempty'))
    if not nonempty_string(design.get('native_policy')):
        errors.append(issue('design_native_policy_required', 'native_policy must describe the required native editable objects'))
    motion_profile = design.get('motion_profile')
    if not isinstance(motion_profile, str) or motion_profile not in {'M0-static', 'M1-calm-reveal', 'M2-narrative-continuity', 'M3-video-synced'}:
        errors.append(issue('design_motion_profile_invalid', 'motion_profile must be M0-static, M1-calm-reveal, M2-narrative-continuity or M3-video-synced'))
    directions = design.get('directions', [])
    if not isinstance(directions, list):
        errors.append(issue('visual_directions_invalid', 'directions must be a list'))
        directions = []
    if template_mode == 'new':
        if len(directions) != 3:
            errors.append(issue('three_visual_directions_required', 'New visual systems require exactly three directions'))
        names = []
        for index, direction in enumerate(directions, 1):
            if not isinstance(direction, dict):
                errors.append(issue('visual_direction_invalid', f'Direction {index} must be an object'))
                continue
            for key in ('name', 'rationale', 'layout_family'):
                if not nonempty_string(direction.get(key)):
                    errors.append(issue('visual_direction_invalid', f'Direction {index}.{key} must be nonempty'))
            if nonempty_string(direction.get('name')):
                names.append(direction['name'])
        selected = design.get('selected_direction')
        if not nonempty_string(selected):
            errors.append(issue('selected_visual_direction_required', 'New visual systems need a selected_direction'))
        elif selected not in names:
            errors.append(issue('selected_visual_direction_unknown', 'selected_direction must match one direction name'))
    return design


def validate_evidence(manifest, manifest_path, errors):
    if manifest is None:
        return set()
    if not isinstance(manifest, dict) or not isinstance(manifest.get('items'), list):
        errors.append(issue('evidence_manifest_invalid', 'Evidence manifest needs an items list'))
        return set()
    base = Path(manifest_path).resolve().parent
    ids = set()
    for index, item in enumerate(manifest['items'], 1):
        if not isinstance(item, dict):
            errors.append(issue('evidence_item_invalid', f'Evidence item {index} must be an object'))
            continue
        ident = item.get('id')
        if not nonempty_string(ident):
            errors.append(issue('evidence_id_required', f'Evidence item {index} needs an id'))
            continue
        if ident in ids:
            errors.append(issue('duplicate_evidence_item', f'Duplicate evidence id: {ident}'))
        ids.add(ident)
        kind = item.get('kind')
        if not isinstance(kind, str) or kind not in EVIDENCE_KINDS:
            errors.append(issue('evidence_kind_invalid', f'Unsupported evidence kind: {kind}'))
        is_asset_kind = isinstance(kind, str) and kind in ASSET_KINDS
        if not nonempty_string(item.get('source')):
            errors.append(issue('evidence_source_required', f'Evidence {ident} needs a source'))
        if 'source_page' in item and item['source_page'] is not None:
            page = item['source_page']
            if type(page) is not int or page < 1:
                errors.append(issue('evidence_page_invalid', f'Evidence {ident} source_page must be a positive integer'))
        if is_asset_kind and (type(item.get('source_page')) is not int or item['source_page'] < 1):
            errors.append(issue('evidence_page_required', f'Evidence {ident} needs a positive source_page'))
        for key in ('figure', 'asset', 'asset_sha256'):
            if key in item and not isinstance(item[key], str):
                errors.append(issue('evidence_field_invalid', f'Evidence {ident} {key} must be a string'))
        if kind == 'figure' and not nonempty_string(item.get('figure')):
            errors.append(issue('evidence_figure_required', f'Evidence {ident} needs a figure identifier'))
        asset = item.get('asset')
        if is_asset_kind and not nonempty_string(asset):
            errors.append(issue('evidence_asset_required', f'Evidence {ident} needs an asset'))
        if nonempty_string(asset):
            asset_path = (base / asset).resolve()
            if not asset_path.is_file():
                errors.append(issue('evidence_asset_missing', f'Evidence asset is missing: {asset}'))
            else:
                expected = item.get('asset_sha256')
                if not isinstance(expected, str) or not SHA256.fullmatch(expected):
                    errors.append(issue('asset_sha256_required', f'Evidence {ident} needs a lowercase SHA256'))
                else:
                    actual = hashlib.sha256(asset_path.read_bytes()).hexdigest()
                    if actual != expected:
                        errors.append(issue('asset_sha256_mismatch', f'Evidence asset changed: {asset}'))
        crop = item.get('crop')
        if is_asset_kind and crop is None:
            errors.append(issue('evidence_crop_required', f'Evidence {ident} needs an explicit crop'))
        if crop is not None:
            valid = (
                isinstance(crop, list)
                and len(crop) == 4
                and all(type(value) in {int, float} for value in crop)
            )
            if valid:
                x, y, width, height = crop
                valid = (
                    0 <= x < 1
                    and 0 <= y < 1
                    and 0 < width <= 1
                    and 0 < height <= 1
                    and x + width <= 1
                    and y + height <= 1
                )
            if not valid:
                errors.append(issue('invalid_evidence_crop', f'Evidence {ident} crop must be [x,y,w,h] within the asset'))
        for key in ('panels', 'supports', 'limitations'):
            if key in item and (
                not isinstance(item[key], list)
                or not all(isinstance(value, str) for value in item[key])
            ):
                errors.append(issue('evidence_list_invalid', f'Evidence {ident} {key} must be a list of strings'))
        supports = item.get('supports')
        if not isinstance(supports, list) or not supports or not all(nonempty_string(value) for value in supports):
            errors.append(issue('evidence_supports_required', f'Evidence {ident} needs at least one supported claim'))
        if is_asset_kind and 'redrawn' not in item:
            errors.append(issue('evidence_redrawn_required', f'Evidence {ident} needs an explicit redrawn boolean'))
        elif 'redrawn' in item and not isinstance(item['redrawn'], bool):
            errors.append(issue('evidence_redrawn_invalid', f'Evidence {ident} redrawn must be a boolean'))
        elif item.get('redrawn') is True:
            errors.append(issue('evidence_redraw_forbidden', f'Evidence {ident} must preserve the original asset, not redraw it'))
    return ids


def validate(content_path, evidence_path=None, design_path=None, strict=False):
    content_path = Path(content_path).resolve()
    brief = read_json(content_path)
    errors, warnings = [], []
    profile, messages, referenced_evidence, content_roles, layout_variants = validate_content(brief, errors, warnings)
    evidence = read_json(evidence_path) if evidence_path else None
    evidence_ids = validate_evidence(evidence, evidence_path, errors)
    if referenced_evidence and evidence is None:
        errors.append(issue('evidence_manifest_required', 'Referenced evidence needs an evidence manifest'))
    for ident in sorted(referenced_evidence - evidence_ids):
        errors.append(issue('unknown_evidence_id', f'Unknown evidence id: {ident}'))
    design = read_json(design_path) if design_path else None
    validated_design = validate_design(design, profile, content_roles, errors)
    if profile in {'research', 'roadshow'} and isinstance(validated_design, dict):
        families = validated_design.get('layout_families')
        if isinstance(families, list) and all(nonempty_string(value) for value in families):
            for message in messages:
                if not isinstance(message, dict):
                    continue
                family = message.get('layout_family')
                if nonempty_string(family) and family not in families:
                    errors.append(issue('design_layout_family_missing',
                                        f'layout_family is not declared in design.layout_families: {family}', message.get('id')))
    result = {
        'schema': 'ppt-workbench-profile-audit.v1',
        'profile': profile,
        'content_brief': str(content_path),
        'passed': not errors,
        'strict': bool(strict),
        'strict_passed': not errors and (not strict or not warnings),
        'errors': errors,
        'warnings': warnings,
        'summary': {
            'messages': len(messages),
            'roles': sorted({m.get('role') for m in messages if isinstance(m, dict) and nonempty_string(m.get('role'))}),
            'layout_variants': sorted(layout_variants),
            'evidence_items': len(evidence_ids),
            'design_template_mode': validated_design.get('template_mode') if isinstance(validated_design, dict) else None,
        },
        'limits': 'Schema, evidence and design-contract checks only; visual semantics and rendered quality still require inspection.',
    }
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('content_brief')
    parser.add_argument('--evidence')
    parser.add_argument('--design')
    parser.add_argument('--strict', action='store_true')
    parser.add_argument('-o', '--output', required=True)
    args = parser.parse_args()
    try:
        result = validate(args.content_brief, args.evidence, args.design, args.strict)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f'ERROR: {exc}')
        return 1
    write_json(args.output, result)
    print(json.dumps({
        'output': str(Path(args.output).resolve()),
        'profile': result['profile'],
        'passed': result['passed'],
        'errors': len(result['errors']),
        'warnings': len(result['warnings']),
    }, ensure_ascii=False))
    return 0 if result['strict_passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
