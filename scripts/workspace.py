"""Keep one base deck and record successive native revisions."""
import os
import re
import shutil
import tempfile
from pathlib import Path

import workbench as w
from registry import atomic_json, load, library_root

SCHEMA = 'ppt-slidefit-workspace.v1'


def init(source, directory):
    source, root = Path(source).resolve(), Path(directory).resolve()
    if root.exists() and any(root.iterdir()):
        raise ValueError('Workspace directory must be empty')
    root.mkdir(parents=True, exist_ok=True)
    for name in ('sources', 'analysis', 'revisions'):
        (root / name).mkdir()
    base = root / 'sources' / 'base.pptx'
    shutil.copy2(source, base)
    source_hash = w.sha(base)
    if source_hash != w.sha(source):
        raise ValueError('Source changed during workspace initialization')
    try:
        cached = load(library_root(), source_hash)
    except (OSError, ValueError, KeyError):
        cached = None
    analysis = w.read_json(cached['root'] / 'analysis.json') if cached else w.analyze(base)
    w.write_new_json(root / 'analysis' / 'library.json', analysis)
    state = {'schema': SCHEMA, 'base_sha256': source_hash, 'source': str(source),
             'active_revision': None, 'revisions': []}
    w.write_new_json(root / 'workspace.json', state)
    return state


def state_for(directory):
    root = Path(directory).resolve()
    state = w.read_json(root / 'workspace.json')
    if state.get('schema') != SCHEMA:
        raise ValueError('Unsupported workspace format')
    return root, state


def input_version(root, state, name):
    if name == 'base':
        source, expected = root / 'sources' / 'base.pptx', state['base_sha256']
    else:
        if not re.fullmatch(r'r[0-9]{2,}', name):
            raise ValueError('Invalid revision name')
        item = next((revision for revision in state['revisions'] if revision['id'] == name), None)
        if item is None:
            raise ValueError(f'Unknown revision {name}')
        source, expected = root / 'revisions' / name / 'output.pptx', item['output_sha256']
    if w.sha(source) != expected:
        raise ValueError(f'Workspace version {name} has been modified')
    return source, expected


def revise(directory, plan, *, parent=None, render_preview=False):
    from render_powerpoint import render

    root, state = state_for(directory)
    parent = parent or state['active_revision'] or 'base'
    source, parent_hash = input_version(root, state, parent)
    plan = Path(plan).resolve()
    payload = plan.read_bytes()
    if w.read_json(plan).get('source_sha256') != parent_hash:
        raise ValueError('Fill plan does not match the selected parent version')
    revisions = root / 'revisions'
    ident = f"r{len(state['revisions']) + 1:02d}"
    target = revisions / ident
    lock = root / '.revise-lock'
    lock.mkdir()
    try:
        if w.read_json(root / 'workspace.json') != state or target.exists():
            raise ValueError('Workspace state changed since the revision was planned')
        with tempfile.TemporaryDirectory(dir=revisions, prefix='.pending-') as folder:
            staging = Path(folder) / ident
            staging.mkdir()
            snapshot = staging / 'fill-plan.json'
            snapshot.write_bytes(payload)
            result = w.apply(source, plan, staging / 'output.pptx')
            if result['plan_sha256'] != w.sha(snapshot):
                raise ValueError('Fill plan changed while the revision was applied')
            if render_preview:
                baseline = root / 'revisions' / parent / 'validation'
                render(staging / 'output.pptx', staging / 'validation', from_plan=snapshot,
                       compare_dir=baseline if baseline.is_dir() else None)
                report_file = staging / 'validation' / 'render-report.json'
                report = w.read_json(report_file)
                report['source'] = str(target / 'output.pptx')
                atomic_json(report_file, report)
            receipt = staging / 'output.audit.json'
            result['output'] = str(target / 'output.pptx')
            result['validation']['pptx'] = result['output']
            result['readback']['pptx'] = result['output']
            atomic_json(receipt, result)
            revision = {'id': ident, 'parent': parent, 'parent_sha256': parent_hash,
                        'output_sha256': result['output_sha256'], 'plan_source': str(plan),
                        'plan_sha256': result['plan_sha256'], 'rendered': render_preview}
            staging.rename(target)
            state['revisions'].append(revision)
            state['active_revision'] = ident
            try:
                atomic_json(root / 'workspace.json', state)
            except OSError:
                target.rename(staging)
                raise
            return revision
    finally:
        lock.rmdir()


def publish(directory, destination, *, revision=None, gc=False, max_mb=None):
    from media_gc import export_delivery, gc_package

    root, state = state_for(directory)
    revision = revision or state['active_revision'] or 'base'
    source, expected = input_version(root, state, revision)
    output = Path(destination).resolve()
    audit = output.with_suffix('.audit.json')
    if output.exists() or audit.exists():
        raise ValueError('Use a new delivery path')
    output.parent.mkdir(parents=True, exist_ok=True)
    # Stage the package and its provenance before making either visible.
    with tempfile.TemporaryDirectory(dir=output.parent, prefix='.workspace-publish-') as folder:
        candidate = Path(folder) / 'delivery.pptx'
        if max_mb is not None:
            result = export_delivery(source, candidate, max_mb=max_mb)
        elif gc:
            result = gc_package(source, candidate)
        else:
            shutil.copy2(source, candidate)
            if w.sha(candidate) != expected:
                raise ValueError('Revision changed during publish')
            result = {'editable': True, 'output_sha256': expected, 'bytes_after': candidate.stat().st_size}
        result.update(output=str(output), revision=revision, workspace=str(root), revision_sha256=expected)
        receipt = Path(folder) / 'release.json'
        w.write_new_json(receipt, result)
        os.link(receipt, audit)
        try:
            os.link(candidate, output)
        except OSError:
            audit.unlink()
            raise
    return result


def archive(directory, *, keep, archive_dir='_过程归档'):
    root = Path(directory).resolve()
    if Path(archive_dir).name != archive_dir or archive_dir in {'', '.', '..'}:
        raise ValueError('Archive location must be a child directory name')
    if any(Path(name).name != name for name in keep):
        raise ValueError('Keep entries must be names in the selected directory')
    keep = {name.casefold() for name in keep}
    destination = root / archive_dir
    if destination.resolve() != destination:
        raise ValueError('Archive directory must not redirect to another location')
    suffix_groups = {
        '.pptx': '历史PPT版本', '.pdf': '历史PPT版本', '.tmp': '历史PPT版本',
        '.docx': '历史答辩稿版本', '.png': '过程截图与审计', '.jpg': '过程截图与审计',
    }
    result = {'moved': [], 'skipped': []}
    for item in sorted(root.iterdir()):
        if (item.name.casefold() in keep or item == destination or item.name.startswith('~$')
                or item.resolve() != item):
            continue
        if item.is_dir():
            group = 'SlideFit工程目录' if item.name.startswith('_slidefit_') else None
        else:
            group = '过程截图与审计' if item.name.lower().endswith('.audit.json') else suffix_groups.get(item.suffix.lower())
        if not group:
            continue
        folder = destination / group
        target = folder / item.name
        if folder.resolve() != folder or target.exists():
            result['skipped'].append({'name': item.name, 'reason': 'archive path conflict'})
            continue
        try:
            folder.mkdir(parents=True, exist_ok=True)
            item.rename(target)
        except OSError as exc:
            result['skipped'].append({'name': item.name, 'reason': str(exc)})
        else:
            result['moved'].append({'name': item.name, 'path': str(target)})
    return result
