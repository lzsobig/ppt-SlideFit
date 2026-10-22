#!/usr/bin/env python3
"""Read declared run fonts, inspect local libraries, and install one verified user font."""
from __future__ import annotations

import argparse
import hashlib
import io
import os
import shutil
import sys
import unicodedata
from pathlib import Path

import workbench as w

FONT_EXTENSIONS = {'.ttf', '.otf', '.ttc', '.otc'}
FONT_KEY = r'SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts'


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
        fonts.append({'family': name, 'characters': ''.join(sorted(chars)), 'installed_with_coverage': usable, 'matches': matches})
    result = {'schema': 'ppt-slidefit-font-preflight.v1', 'source_pptx': str(source), 'source_sha256': hashlib.sha256(snapshot).hexdigest(),
              'fonts': fonts, 'unresolved_inheritance': unresolved, 'font_read_errors': errors,
              'ready_for_render_review': bool(fonts) and all(f['installed_with_coverage'] for f in fonts) and not unresolved,
              'limits': 'Declared native runs only; themes/master/defaults, CS scripts and embedded subset fonts require separate review. Registration/coverage does not prove Office uses the expected face.'}
    w.write_json(output, result)
    return result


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
    args = parser.parse_args()
    if args.command == 'scan':
        result = scan(args.source, args.resource_root, args.output)
        print({'families': len(result['fonts']), 'unresolved_runs': len(result['unresolved_inheritance']), 'ready_for_render_review': result['ready_for_render_review']})
    else:
        print(install(args.font_file))
