#!/usr/bin/env python3
"""Read declared run fonts, inspect local libraries, and install one verified user font."""
from __future__ import annotations

import argparse
import hashlib
import io
import os
import shutil
import struct
import posixpath
import sys
import unicodedata
from pathlib import Path

import workbench as w

FONT_EXTENSIONS = {'.ttf', '.otf', '.ttc', '.otc'}
FONT_KEY = r'SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts'


def embedded_fonts(package):
    """Inspect EOT headers only; never extract or install embedded subsets."""
    presentation = w.xml(package['ppt/presentation.xml'])
    relationships = w.xml(package['ppt/_rels/presentation.xml.rels'])
    rels = {r.get('Id'): r for r in relationships}
    result = []
    for entry in presentation.findall(f'{{{w.P}}}embeddedFontLst/{{{w.P}}}embeddedFont'):
        face = entry.find(f'{{{w.P}}}font')
        for style in entry:
            ident = style.get(f'{{{w.R}}}id')
            if not ident:
                continue
            rel = rels.get(ident)
            record = {'family': face.get('typeface') if face is not None else None,
                      'style': w.X.QName(style).localname, 'relationship': ident}
            try:
                if rel is None or rel.get('TargetMode') == 'External':
                    raise ValueError('Missing or external embedded font relationship')
                part = posixpath.normpath(posixpath.join('ppt', rel.get('Target', ''))).lstrip('/')
                data = package[part]
                # EOT: size, font size, version, flags; magic WORD at offset 34.
                if len(data) < 82 or struct.unpack_from('<H', data, 34)[0] != 0x504c:
                    raise ValueError('Unsupported embedded font format; coverage unknown')
                size, font_size, version, flags = struct.unpack_from('<4I', data)
                if size != len(data) or not 0 < font_size <= size or version not in (0x10000, 0x20001, 0x20002):
                    raise ValueError('Invalid EOT header; coverage unknown')
                record.update(part=part, flags=flags, subset=bool(flags & 1), compressed=bool(flags & 4))
            except (KeyError, ValueError, struct.error) as exc:
                record['error'] = str(exc)
            result.append(record)
    return result


def font_records(path):
    from fontTools.ttLib import TTFont, TTCollection
    path = Path(path).resolve()
    if path.suffix.lower() not in FONT_EXTENSIONS:
        raise ValueError('Expected a complete TTF/OTF/TTC/OTC font file')
    collection = TTCollection(path, lazy=True) if path.suffix.lower() in {'.ttc', '.otc'} else None
    fonts = collection.fonts if collection else [TTFont(path, lazy=True)]
    try:
        result = []
        for index, font in enumerate(fonts):
            names = sorted({n.toUnicode() for n in font['name'].names if n.nameID in {1, 4, 6, 16}})
            if not names:
                raise ValueError('Font file has no usable family names')
            full = next((n.toUnicode() for n in font['name'].names if n.nameID == 4 and n.platformID == 3), names[0])
            result.append({'path': str(path), 'face_index': index, 'names': names, 'full_name': full})
        return result
    finally:
        if collection:
            collection.close()
        else:
            fonts[0].close()


def installed_paths():
    if sys.platform != 'win32':
        return []
    import winreg
    result = set()
    for hive, base in [(winreg.HKEY_CURRENT_USER, Path(os.environ['LOCALAPPDATA']) / 'Microsoft/Windows/Fonts'),
                       (winreg.HKEY_LOCAL_MACHINE, Path(os.environ['WINDIR']) / 'Fonts')]:
        try:
            with winreg.OpenKey(hive, FONT_KEY) as key:
                for index in range(winreg.QueryInfoKey(key)[1]):
                    _, value, _ = winreg.EnumValue(key, index)
                    if not isinstance(value, str):
                        continue
                    path = Path(os.path.expandvars(value))
                    if not path.is_absolute():
                        path = base / path
                    if path.is_file() and path.suffix.lower() in FONT_EXTENSIONS:
                        result.add(path.resolve())
        except FileNotFoundError:
            continue
    return sorted(result)


def scan(source, roots, output):
    output = Path(output).resolve()
    if output.exists() or output == Path(source).resolve():
        raise ValueError('Use a new font report path')
    source = Path(source).resolve(); snapshot = source.read_bytes()
    package = w.entries(io.BytesIO(snapshot))
    embedded = embedded_fonts(package)
    needed, unresolved = {}, []
    for index, ref in enumerate(w.refs(io.BytesIO(snapshot)), 1):
        root = w.xml(package[ref.part_name])
        for run in root.xpath('//a:r[a:t]', namespaces=w.NS):
            text = ''.join(run.xpath('./a:t/text()', namespaces=w.NS))
            if not text.strip():
                continue
            rp = run.find(f'{{{w.A}}}rPr')
            complex_chars = ''.join(c for c in text if unicodedata.bidirectional(c) in {'R', 'AL', 'AN'} or 0x0900 <= ord(c) <= 0x109f or 0x1780 <= ord(c) <= 0x18af)
            if complex_chars:
                unresolved.append({'slide': index, 'channel': 'cs', 'text': complex_chars,
                                   'action': 'Resolve complex-script font and shaping in the actual renderer'})
            for channel, chars in [('ea', ''.join(c for c in text if ord(c) >= 0x2e80)),
                                   ('latin', ''.join(c for c in text if ord(c) < 0x2e80 and not c.isspace() and c not in complex_chars))]:
                if not chars:
                    continue
                node = rp.find(f'{{{w.A}}}{channel}') if rp is not None else None
                name = node.get('typeface') if node is not None else None
                if not name or name.startswith('+'):
                    unresolved.append({'slide': index, 'channel': channel, 'theme_reference': name,
                                       'text': text, 'action': 'resolve theme/master/paragraph inheritance and inspect rendering'})
                    continue
                needed.setdefault(name, set()).update(chars)
    paths = {p: 'installed' for p in installed_paths()}
    for raw in roots:
        root = Path(raw).resolve()
        if not root.is_dir():
            raise ValueError('Font resource root does not exist')
        for path in root.rglob('*'):
            if path.is_file() and path.suffix.lower() in FONT_EXTENSIONS:
                paths.setdefault(path.resolve(), 'resource')
    inventory, errors = [], []
    for path, status in paths.items():
        try:
            inventory.extend(dict(record, status=status) for record in font_records(path))
        except Exception as exc:
            errors.append({'path': str(path), 'error': str(exc)})
    fonts = []
    from fontTools.ttLib import TTFont
    for name, chars in sorted(needed.items()):
        matches = [dict(r) for r in inventory if name.casefold().lstrip('@') in {n.casefold().lstrip('@') for n in r['names']}]
        matches.sort(key=lambda r: (r['status'] != 'installed', r['path'], r['face_index']))
        for match in matches:
            font = TTFont(match['path'], fontNumber=match['face_index'], lazy=True)
            try:
                cmap = font.getBestCmap() or {}
                match['missing_characters'] = ''.join(sorted(c for c in chars if ord(c) not in cmap))
            finally:
                font.close()
        usable = any(m['status'] == 'installed' and not m['missing_characters'] for m in matches)
        embedded_matches = [e for e in embedded if e['family'] == name]
        subset_risk = any(e.get('subset') for e in embedded_matches)
        fonts.append({'family': name, 'characters': ''.join(sorted(chars)), 'installed_with_coverage': usable,
                      'embedded': embedded_matches, 'embedded_subset_requires_render_review': subset_risk,
                      'missing_full_font_with_embedded_subset': subset_risk and not usable, 'matches': matches})
    result = {'schema': 'ppt-slidefit-font-preflight.v1', 'source_pptx': str(source), 'source_sha256': hashlib.sha256(snapshot).hexdigest(),
              'fonts': fonts, 'embedded_fonts': embedded, 'unresolved_inheritance': unresolved, 'font_read_errors': errors,
              'ready_for_render_review': bool(fonts) and all(f['installed_with_coverage'] for f in fonts) and not unresolved,
              'limits': 'Declared native runs only; themes/master/defaults and CS scripts require separate review. Embedded EOT subset headers are inspected, not decoded. A subset cannot prove new-character coverage. Even with full installed fonts, inspect actual rendering for embedded font precedence.'}
    w.write_json(output, result)
    return result


def remap(source, plan_path, output):
    """Explicit family substitution, preserving run boundaries and all other styling."""
    from fontTools.ttLib import TTFont
    source, output = Path(source).resolve(), Path(output).resolve()
    audit_path = Path(str(output) + '.fonts.json')
    if output.exists() or audit_path.exists() or output == source:
        raise ValueError('Use a new PPTX output path')
    snapshot = source.read_bytes()
    plan = w.read_json(plan_path)
    if plan.get('source_sha256') != hashlib.sha256(snapshot).hexdigest():
        raise ValueError('Stale font replacement plan')
    mappings = plan.get('mappings')
    if not isinstance(mappings, list) or not mappings:
        raise ValueError('Explicit nonempty font mappings required')
    package = w.entries(io.BytesIO(snapshot))
    parsed = {name: w.xml(data) for name, data in package.items() if name.endswith('.xml')}
    known = {node.get('typeface') for root in parsed.values() for node in root.iter() if node.get('typeface')}
    installed = {w.sha(p) for p in installed_paths()}
    substitutions, validated = {}, []
    for mapping in mappings:
        old, new = mapping.get('from'), mapping.get('to')
        if not isinstance(old, str) or old not in known or not isinstance(new, str) or not new or new.startswith('+') or old == new or old in substitutions:
            raise ValueError('Unknown, duplicate or invalid font family mapping')
        path = Path(mapping['font_file']).resolve()
        if w.sha(path) not in installed:
            raise ValueError('Replacement font file must already be installed')
        index = mapping.get('face_index', 0)
        records = font_records(path)
        if type(index) is not int or index < 0 or index >= len(records) or new not in records[index]['names']:
            raise ValueError('Replacement family does not match font metadata')
        # Verify inherited/theme text and chart caches conservatively in all dependencies.
        # Exclude a character only when its run explicitly selects another literal face.
        chars = set()
        for root in parsed.values():
            for text_node in root.xpath('//a:t | //c:strCache//c:v | //c:strLit//c:v',
                                        namespaces=dict(w.NS, c='http://schemas.openxmlformats.org/drawingml/2006/chart')):
                run = text_node.getparent()
                rp = run.find(f'{{{w.A}}}rPr') if run.tag in (f'{{{w.A}}}r', f'{{{w.A}}}fld') else None
                symbol = rp.find(f'{{{w.A}}}sym') if rp is not None else None
                for char in text_node.text or '':
                    if char.isspace():
                        continue
                    complex_char = unicodedata.bidirectional(char) in {'R', 'AL', 'AN'} or 0x0900 <= ord(char) <= 0x109f or 0x1780 <= ord(char) <= 0x18af
                    channel = 'cs' if complex_char else ('ea' if ord(char) >= 0x2e80 else 'latin')
                    node = rp.find(f'{{{w.A}}}{channel}') if rp is not None else None
                    face = node.get('typeface') if node is not None else None
                    if not face or face.startswith('+') or face in {old, new} or (symbol is not None and symbol.get('typeface') in {old, new}):
                        chars.add(char)
        font = TTFont(path, fontNumber=index, lazy=True)
        try:
            cmap = font.getBestCmap() or {}
            missing = ''.join(sorted(c for c in chars if ord(c) not in cmap))
        finally:
            font.close()
        if missing:
            raise ValueError(f'Replacement font lacks characters: {missing}')
        substitutions[old] = new
        validated.append(dict(mapping, font_sha256=w.sha(path), verified_characters=''.join(sorted(chars))))
    if set(substitutions) & set(substitutions.values()):
        raise ValueError('Chained font mappings are ambiguous')
    changes, removed = [], []
    for name, root in parsed.items():
        count = 0
        if name == 'ppt/presentation.xml':
            for entry in root.findall(f'{{{w.P}}}embeddedFontLst/{{{w.P}}}embeddedFont'):
                face = entry.find(f'{{{w.P}}}font')
                if face is not None and face.get('typeface') in set(substitutions) | set(substitutions.values()):
                    removed.append(face.get('typeface'))
                    entry.getparent().remove(entry)
                    count += 1
        for node in root.iter():
            if w.X.QName(node).namespace == w.A and node.get('typeface') in substitutions:
                node.set('typeface', substitutions[node.get('typeface')]); count += 1
        if count:
            package[name] = w.dump_xml(root)
            changes.append({'part': name, 'font_reference_changes': count})
    # Orphan font data/relationships stay byte-identical; no licensing or binary editing.
    w.publish_package(output, package)
    report = {'source_sha256': hashlib.sha256(snapshot).hexdigest(), 'output_sha256': w.sha(output),
              'mappings': validated, 'changed_parts': changes, 'removed_embedded_font_entries': removed,
              'visual_review': 'pending', 'scope': 'Font family references only; geometry, text and run styles retained'}
    w.write_new_json(audit_path, report)
    return report


def install(path):
    """Serialize this installer's processes before checking or changing font state."""
    if sys.platform != 'win32':
        raise ValueError('Current-user installer requires Windows')
    import ctypes
    from ctypes import wintypes
    kernel = ctypes.windll.kernel32
    kernel.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    kernel.CreateMutexW.restype = wintypes.HANDLE
    kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel.WaitForSingleObject.restype = wintypes.DWORD
    kernel.ReleaseMutex.argtypes = [wintypes.HANDLE]; kernel.ReleaseMutex.restype = wintypes.BOOL
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]; kernel.CloseHandle.restype = wintypes.BOOL
    handle = kernel.CreateMutexW(None, False, 'Local\\PptSlideFitFontInstaller-v1')
    if not handle:
        raise RuntimeError('Cannot acquire font installer mutex')
    acquired = False
    try:
        status = kernel.WaitForSingleObject(handle, 5000)
        if status not in (0, 0x80):
            raise RuntimeError('Another font installation is active; retry later')
        acquired = True
        return _install_one(path)
    finally:
        try:
            if acquired:
                kernel.ReleaseMutex(handle)
        finally:
            kernel.CloseHandle(handle)


def _install_one(path):
    """Install one user font while the interprocess mutex is held."""
    import winreg
    import ctypes
    path = Path(path).resolve(); payload = path.read_bytes(); records = font_records(path)
    digest = hashlib.sha256(payload).hexdigest()
    if w.sha(path) != digest:
        raise ValueError('Font changed during inspection')
    directory = Path(os.environ['LOCALAPPDATA']) / 'Microsoft/Windows/Fonts'
    directory.mkdir(parents=True, exist_ok=True)
    destination = directory / (path.stem + '-' + digest[:12] + path.suffix.lower())
    keys = list(dict.fromkeys(record['full_name'] + ' (TrueType)' for record in records))
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, FONT_KEY) as key:
        registered = []
        for name in keys:
            try:
                old, _ = winreg.QueryValueEx(key, name)
                if not Path(old).is_file() or hashlib.sha256(Path(old).read_bytes()).hexdigest() != digest:
                    raise ValueError('A different font version is already registered; do not overwrite it')
                registered.append(old)
            except FileNotFoundError:
                pass
        if registered:
            if len(registered) != len(keys):
                raise ValueError('Only some collection faces are registered; inspect before retrying')
            return {'installed': True, 'already_registered': True, 'path': registered[0], 'sha256': digest, 'faces': records}
        if destination.exists():
            raise ValueError('Destination file already exists without the expected registration; inspect before retrying')
        added = []
        loaded = False
        created = False
        try:
            with destination.open('xb') as handle:
                created = True
                handle.write(payload)
            if not ctypes.windll.gdi32.AddFontResourceExW(str(destination), 0, None):
                raise RuntimeError('Windows refused to load the font')
            loaded = True
            for name in keys:
                try:
                    winreg.QueryValueEx(key, name)
                except FileNotFoundError:
                    pass
                else:
                    raise ValueError('Font registration changed concurrently; leaving it intact')
                winreg.SetValueEx(key, name, 0, winreg.REG_SZ, str(destination)); added.append(name)
            winreg.FlushKey(key)
            ctypes.windll.user32.SendMessageTimeoutW(0xffff, 0x001D, 0, 0, 0x0002, 2000, None)
        except Exception as original:
            rollback_errors = []
            for name in added:
                try:
                    value, _ = winreg.QueryValueEx(key, name)
                    if value == str(destination):
                        winreg.DeleteValue(key, name)
                except Exception as exc:
                    rollback_errors.append(str(exc))
            if loaded:
                try:
                    ctypes.windll.gdi32.RemoveFontResourceExW(str(destination), 0, None)
                except Exception as exc:
                    rollback_errors.append(str(exc))
            if created:
                try:
                    destination.unlink()
                except Exception as exc:
                    rollback_errors.append(str(exc))
            if rollback_errors:
                raise RuntimeError(f'Font installation failed: {original}; rollback errors: {rollback_errors}') from original
            raise
    return {'installed': True, 'already_registered': False, 'path': str(destination), 'sha256': digest, 'faces': records,
            'next_action': 'Use a fresh renderer instance and visually verify the requested characters'}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__); sub = parser.add_subparsers(dest='command', required=True)
    scanner = sub.add_parser('scan'); scanner.add_argument('source'); scanner.add_argument('--resource-root', action='append', default=[]); scanner.add_argument('-o', '--output', required=True)
    installer = sub.add_parser('install'); installer.add_argument('font_file')
    mapper = sub.add_parser('remap'); mapper.add_argument('source'); mapper.add_argument('plan'); mapper.add_argument('-o', '--output', required=True)
    args = parser.parse_args()
    if args.command == 'scan':
        result = scan(args.source, args.resource_root, args.output)
        print({'families': len(result['fonts']), 'unresolved_runs': len(result['unresolved_inheritance']), 'ready_for_render_review': result['ready_for_render_review']})
    elif args.command == 'remap':
        result = remap(args.source, args.plan, args.output)
        print({'changed_parts': len(result['changed_parts']), 'visual_review': result['visual_review']})
    else:
        print(install(args.font_file))
