"""Behavioral checks for research and roadshow content profiles."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def design_brief(template_mode='provided', directions=None, selected='Template-led', page_roles=None):
    return {
        'audience': 'Research review panel',
        'duration_minutes': 15,
        'template_mode': template_mode,
        'density': 'talk',
        'palette': {
            'background': 'Template background',
            'text': 'Template text',
            'accent': 'Template accent',
            'strategy': 'Single semantic accent',
        },
        'grid': {
            'columns': 12,
            'gutter': 'Template gutter',
            'safe_margin': 'Template safe margin',
        },
        'directions': directions or [],
        'selected_direction': selected,
        'page_roles': page_roles or ['cover', 'result', 'conclusion', 'problem', 'solution', 'evidence', 'ask', 'traction'],
        'type_roles': {
            'display': 'Template display face',
            'heading': 'Template heading face',
            'body': 'Template body face',
            'emphasis': 'Template emphasis face',
            'data': 'Template data face',
            'caption': 'Template caption face',
        },
        'layout_families': ['cover-evidence', 'result-evidence', 'conclusion-evidence',
                            'problem-evidence', 'solution-evidence', 'evidence-evidence',
                            'ask-evidence', 'traction-evidence'],
        'image_policy': 'Use original evidence images; generated art only for non-factual visuals.',
        'motion_policy': 'Use restrained reveal or morph; verify playback separately.',
        'motion_profile': 'M1-calm-reveal',
        'native_policy': 'Keep titles, body, numbers, charts, tables and labels native and editable.',
    }


def object_blueprint(prefix):
    return {
        'layout_family': f'{prefix}-evidence',
        'layout_variant': f'{prefix}-evidence-v1',
        'narrative_job': f'Explain the {prefix} evidence and its meaning.',
        'expected_objects': ['title', 'evidence', 'caption', 'so-what'],
        'design_commitments': [{
            'id': f'{prefix}-commitment',
            'statement': 'The evidence remains the visual anchor.',
            'object_ids': ['evidence', 'caption'],
            'acceptance_check': 'Evidence is readable and the caption identifies its source.',
        }],
    }


def research_brief(evidence_ids=None, include_so_what=True, include_blueprint=True):
    message = {
        'id': 'result',
        'kind': 'chart',
        'role': 'result',
        'title': 'Treatment increased yield by 23%',
        'so_what': 'The effect is large enough to justify the next field trial.',
        'source': 'sources/paper.pdf page 8',
    }
    if not include_so_what:
        message.pop('so_what')
    if include_blueprint:
        message.update(object_blueprint('result'))
    if evidence_ids is not None:
        message['evidence_ids'] = evidence_ids
    cover = {'id': 'cover', 'kind': 'cover', 'role': 'cover', 'title': 'Field trial results', 'source': 'sources/paper.pdf page 1'}
    conclusion = {'id': 'conclusion', 'kind': 'points', 'role': 'conclusion', 'title': 'The result supports scaling', 'source': 'sources/paper.pdf page 9'}
    if include_blueprint:
        cover.update(object_blueprint('cover'))
        conclusion.update(object_blueprint('conclusion'))
    return {
        'profile': 'research',
        'messages': [
            cover,
            message,
            conclusion,
        ],
    }


def roadshow_brief(include_ask=True, include_narrative=True, evidence_ids=None, include_so_what=True, include_blueprint=True):
    messages = [
        {'id': 'problem', 'kind': 'points', 'role': 'problem', 'title': 'Farmers lose margin', 'source': 'sources/interviews.md section 2'},
        {'id': 'solution', 'kind': 'image-text', 'role': 'solution', 'title': 'A local production system', 'source': 'sources/project.md section 3'},
    ]
    evidence = {
        'id': 'evidence',
        'kind': 'chart',
        'role': 'evidence',
        'title': 'Pilot revenue rose 18%',
        'so_what': 'The model improves income without adding land.',
        'source': 'sources/pilot.xlsx sheet 1',
    }
    if not include_so_what:
        evidence.pop('so_what')
    if include_blueprint:
        for index, message in enumerate(messages):
            message.update(object_blueprint(message['role']))
        evidence.update(object_blueprint('evidence'))
    if evidence_ids is not None:
        evidence['evidence_ids'] = evidence_ids
    messages.append(evidence)
    if include_ask:
        ask = {'id': 'ask', 'kind': 'points', 'role': 'ask', 'title': 'Partner on three new villages', 'source': 'sources/plan.md section 5'}
        if include_blueprint:
            ask.update(object_blueprint('ask'))
        messages.append(ask)
    result = {'profile': 'roadshow', 'messages': messages}
    if include_narrative:
        result['narrative'] = {
            'situation': 'Small farms need higher income.',
            'complication': 'Conventional inputs raise cost without stable demand.',
            'resolution': 'A village-scale circular production model improves both.',
        }
    return result


def run_profile(folder, brief, evidence=None, design=None, strict=False):
    brief_path = folder / 'content-brief.json'
    audit_path = folder / 'profile-audit.json'
    write_json(brief_path, brief)
    command = [sys.executable, str(ROOT / 'scripts/profile.py'), str(brief_path), '-o', str(audit_path)]
    if evidence is not None:
        evidence_path = folder / 'evidence.json'
        write_json(evidence_path, evidence)
        command.extend(['--evidence', str(evidence_path)])
    if design is not None:
        design_path = folder / 'design.json'
        write_json(design_path, design)
        command.extend(['--design', str(design_path)])
    if strict:
        command.append('--strict')
    env = dict(os.environ, PYTHONUTF8='1')
    completed = subprocess.run(command, cwd=ROOT, text=True, encoding='utf-8', capture_output=True, env=env)
    audit = json.loads(audit_path.read_text(encoding='utf-8')) if audit_path.is_file() else None
    return completed, audit


def error_codes(audit):
    return {item['code'] for item in audit.get('errors', [])}


def make_evidence(folder, asset_hash=None, crop=None, redrawn=False):
    asset = folder / 'fig1.png'
    asset.write_bytes(b'not-a-real-image-but-a-hash-bound-evidence-asset')
    return {
        'items': [{
            'id': 'fig1',
            'kind': 'figure',
            'source': 'sources/paper.pdf',
            'source_page': 8,
            'figure': 'Figure 3',
            'asset': asset.name,
            'asset_sha256': asset_hash or digest(asset),
            'crop': crop or [0.0, 0.0, 1.0, 1.0],
            'panels': ['a', 'b'],
            'supports': ['Yield result'],
            'limitations': ['Single-site trial'],
            'redrawn': redrawn,
        }]
    }


def run(folder):
    folder.mkdir(parents=True, exist_ok=True)
    if any(folder.iterdir()):
        raise ValueError('Test output must be an empty directory')

    general_dir = folder / 'general'
    general_dir.mkdir()
    completed, audit = run_profile(general_dir, {
        'messages': [{'id': 'cover', 'kind': 'cover', 'title': 'General deck', 'source': 'sources/brief.md'}],
    })
    assert completed.returncode == 0, completed.stderr
    assert audit['profile'] == 'general' and audit['passed'] is True

    research_dir = folder / 'research-valid'
    research_dir.mkdir()
    evidence = make_evidence(research_dir)
    completed, audit = run_profile(
        research_dir,
        research_brief(['fig1']),
        evidence=evidence,
        design=design_brief(),
    )
    assert completed.returncode == 0, completed.stderr
    assert audit['passed'] is True

    missing_evidence_dir = folder / 'research-missing-evidence'
    missing_evidence_dir.mkdir()
    completed, audit = run_profile(
        missing_evidence_dir,
        research_brief(),
        evidence=make_evidence(missing_evidence_dir),
        design=design_brief(),
    )
    assert completed.returncode == 1
    assert 'evidence_required_for_research_result' in error_codes(audit)

    stale_hash_dir = folder / 'research-stale-hash'
    stale_hash_dir.mkdir()
    completed, audit = run_profile(
        stale_hash_dir,
        research_brief(['fig1']),
        evidence=make_evidence(stale_hash_dir, asset_hash='0' * 64),
        design=design_brief(),
    )
    assert completed.returncode == 1
    assert 'asset_sha256_mismatch' in error_codes(audit)

    invalid_crop_dir = folder / 'research-invalid-crop'
    invalid_crop_dir.mkdir()
    completed, audit = run_profile(
        invalid_crop_dir,
        research_brief(['fig1']),
        evidence=make_evidence(invalid_crop_dir, crop=[0.8, 0.0, 0.5, 1.0]),
        design=design_brief(),
    )
    assert completed.returncode == 1
    assert 'invalid_evidence_crop' in error_codes(audit)

    redrawn_evidence_dir = folder / 'research-redrawn-evidence'
    redrawn_evidence_dir.mkdir()
    completed, audit = run_profile(
        redrawn_evidence_dir,
        research_brief(['fig1']),
        evidence=make_evidence(redrawn_evidence_dir, redrawn=True),
        design=design_brief(),
    )
    assert completed.returncode == 1
    assert 'evidence_redraw_forbidden' in error_codes(audit)

    missing_so_what_dir = folder / 'research-missing-so-what'
    missing_so_what_dir.mkdir()
    completed, audit = run_profile(
        missing_so_what_dir,
        research_brief(['fig1'], include_so_what=False),
        evidence=make_evidence(missing_so_what_dir),
        design=design_brief(),
    )
    assert completed.returncode == 1
    assert 'so_what_required' in error_codes(audit)

    missing_blueprint_dir = folder / 'research-missing-blueprint'
    missing_blueprint_dir.mkdir()
    completed, audit = run_profile(
        missing_blueprint_dir,
        research_brief(['fig1'], include_blueprint=False),
        evidence=make_evidence(missing_blueprint_dir),
        design=design_brief(),
    )
    assert completed.returncode == 1
    assert {'expected_objects_required', 'design_commitments_required'} <= error_codes(audit)

    roadshow_dir = folder / 'roadshow-valid'
    roadshow_dir.mkdir()
    completed, audit = run_profile(
        roadshow_dir,
        roadshow_brief(evidence_ids=['fig1']),
        evidence=make_evidence(roadshow_dir),
        design=design_brief(),
    )
    assert completed.returncode == 0, completed.stderr
    assert audit['passed'] is True

    missing_scr_dir = folder / 'roadshow-missing-scr'
    missing_scr_dir.mkdir()
    completed, audit = run_profile(
        missing_scr_dir,
        roadshow_brief(include_narrative=False, evidence_ids=['fig1']),
        evidence=make_evidence(missing_scr_dir),
        design=design_brief(),
    )
    assert completed.returncode == 1
    assert 'missing_roadshow_narrative' in error_codes(audit)

    missing_ask_dir = folder / 'roadshow-missing-ask'
    missing_ask_dir.mkdir()
    completed, audit = run_profile(
        missing_ask_dir,
        roadshow_brief(include_ask=False, evidence_ids=['fig1']),
        evidence=make_evidence(missing_ask_dir),
        design=design_brief(),
    )
    assert completed.returncode == 1
    assert 'missing_required_role' in error_codes(audit)

    missing_design_dir = folder / 'roadshow-missing-design'
    missing_design_dir.mkdir()
    completed, audit = run_profile(
        missing_design_dir,
        roadshow_brief(evidence_ids=['fig1']),
        evidence=make_evidence(missing_design_dir),
    )
    assert completed.returncode == 1
    assert 'design_brief_required' in error_codes(audit)

    new_without_directions_dir = folder / 'roadshow-new-without-directions'
    new_without_directions_dir.mkdir()
    completed, audit = run_profile(
        new_without_directions_dir,
        roadshow_brief(evidence_ids=['fig1']),
        evidence=make_evidence(new_without_directions_dir),
        design=design_brief(template_mode='new', directions=[], selected='Template-led'),
    )
    assert completed.returncode == 1
    assert 'three_visual_directions_required' in error_codes(audit)

    missing_design_role_dir = folder / 'research-missing-design-role'
    missing_design_role_dir.mkdir()
    completed, audit = run_profile(
        missing_design_role_dir,
        research_brief(['fig1']),
        evidence=make_evidence(missing_design_role_dir),
        design=design_brief(page_roles=['cover', 'conclusion']),
    )
    assert completed.returncode == 1
    assert 'design_page_role_missing' in error_codes(audit)

    malformed_profile_dir = folder / 'malformed-profile-type'
    malformed_profile_dir.mkdir()
    malformed_brief = research_brief(['fig1'])
    malformed_brief['profile'] = []
    malformed_brief['messages'][1]['kind'] = []
    completed, audit = run_profile(
        malformed_profile_dir,
        malformed_brief,
        evidence=make_evidence(malformed_profile_dir),
        design=design_brief(),
    )
    assert completed.returncode == 1
    assert 'unsupported_profile' in error_codes(audit)
    assert 'unsupported_message_kind' in error_codes(audit)

    malformed_evidence_dir = folder / 'malformed-evidence-types'
    malformed_evidence_dir.mkdir()
    malformed_evidence = make_evidence(malformed_evidence_dir)
    malformed_evidence['items'][0]['kind'] = []
    malformed_evidence['items'][0]['redrawn'] = 'true'
    malformed_design = design_brief()
    malformed_design['template_mode'] = []
    malformed_design['density'] = []
    malformed_design['motion_profile'] = []
    completed, audit = run_profile(
        malformed_evidence_dir,
        research_brief(['fig1']),
        evidence=malformed_evidence,
        design=malformed_design,
    )
    assert completed.returncode == 1
    assert 'evidence_kind_invalid' in error_codes(audit)
    assert 'evidence_redrawn_invalid' in error_codes(audit)
    assert 'design_template_mode_invalid' in error_codes(audit)
    assert 'design_density_invalid' in error_codes(audit)
    assert 'design_motion_profile_invalid' in error_codes(audit)

    roadshow_missing_evidence_dir = folder / 'roadshow-missing-evidence'
    roadshow_missing_evidence_dir.mkdir()
    completed, audit = run_profile(
        roadshow_missing_evidence_dir,
        roadshow_brief(),
        evidence=make_evidence(roadshow_missing_evidence_dir),
        design=design_brief(),
    )
    assert completed.returncode == 1
    assert 'evidence_required_for_roadshow_claim' in error_codes(audit)

    summary = {
        'passed': True,
        'checks': [
            'general profile remains backward compatible',
            'research evidence references and assets validate',
            'research result requires evidence',
            'stale evidence hashes are rejected',
            'invalid evidence crops are rejected',
            'redrawn research evidence is rejected',
            'result pages require SO WHAT',
            'research pages require object blueprints and design commitments',
            'roadshow SCR and required roles validate',
            'roadshow claims require evidence',
            'roadshow design commitments are required',
            'new visual systems require three directions',
            'design page roles cover content roles',
            'malformed enum types produce deterministic audit errors',
            'non-boolean redrawn evidence is rejected',
        ],
    }
    write_json(folder / 'test-results.json', summary)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', required=True)
    run(Path(parser.parse_args().output).resolve())
