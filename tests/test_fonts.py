"""Synthetic font preflight and mocked Windows installation; no system font changes."""
import sys
import tempfile
import types
import struct
import unittest
from pathlib import Path
from unittest.mock import patch, Mock

from fontTools.fontBuilder import FontBuilder
from fontTools.pens.ttGlyphPen import TTGlyphPen
from pptx import Presentation

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import fonts


def make_font(path):
    builder = FontBuilder(1000, isTTF=True)
    mapping={c:f'g{c}' for c in list(range(33,127))+[ord('中'),ord('‹'),ord('›')] if c!=ord('B')}
    builder.setupGlyphOrder(['.notdef']+list(mapping.values()))
    builder.setupCharacterMap(mapping)
    glyphs = {}
    for name in ['.notdef']+list(mapping.values()):
        pen = TTGlyphPen(None); pen.moveTo((100, 0)); pen.lineTo((500, 0)); pen.lineTo((500, 700)); pen.lineTo((100, 700)); pen.closePath()
        glyphs[name] = pen.glyph()
    builder.setupGlyf(glyphs); builder.setupHorizontalMetrics({n: (600, 0) for n in glyphs})
    builder.setupHorizontalHeader(ascent=800, descent=-200)
    builder.setupNameTable({'familyName': 'SlideFit Synthetic', 'styleName': 'Regular', 'uniqueFontIdentifier': 'SlideFitTestOnly', 'fullName': 'SlideFit Synthetic Regular', 'psName': 'SlideFitSynthetic-Regular'})
    builder.setupOS2(); builder.setupPost(); builder.setupMaxp(); builder.save(path)


class FontsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.root = Path(self.temp.name)
        self.file = self.root / 'synthetic.ttf'; make_font(self.file)

    def tearDown(self):
        self.temp.cleanup()

    def make_deck(self, text, name):
        deck = Presentation(); page = deck.slides.add_slide(deck.slide_layouts[6])
        shape = page.shapes.add_textbox(0, 0, 2000000, 1000000)
        run = shape.text_frame.paragraphs[0].add_run(); run.text = text; run.font.name = 'SlideFit Synthetic'
        fonts.w.X.SubElement(run._r.get_or_add_rPr(), f'{{{fonts.w.A}}}ea', typeface='SlideFit Synthetic')
        path = self.root / name; deck.save(path); return path

    def test_resource_is_not_installed_and_coverage_is_checked(self):
        path = self.make_deck('AB中', 'source.pptx')
        with patch.object(fonts, 'installed_paths', return_value=[]):
            result = fonts.scan(path, [self.root], self.root / 'report.json')
        self.assertFalse(result['ready_for_render_review'])
        self.assertEqual(result['fonts'][0]['matches'][0]['missing_characters'], 'B')
        self.assertEqual(result['fonts'][0]['matches'][0]['status'], 'resource')

    def test_local_font_configuration_distinguishes_missing_resource_and_installed(self):
        config = self.root / 'local-font-resources.json'
        missing = self.root / 'unavailable'
        fonts.w.write_json(config, {'resource_roots': ['.', '.', str(missing)]})
        configured = fonts.configured_roots(self.root)
        self.assertEqual(configured, [self.root.resolve(), missing.resolve()])
        with patch.object(fonts, 'configured_roots', return_value=configured), patch.object(fonts, 'installed_paths', return_value=[]):
            result = fonts.scan(self.make_deck('A中', 'local.pptx'), [], self.root / 'local.json')
        self.assertEqual(result['unavailable_roots'], [str(missing.resolve())])
        self.assertEqual(result['fonts'][0]['matches'][0]['status'], 'resource')
        self.assertFalse(result['fonts'][0]['installed_with_coverage'])
        fonts.w.write_json(config, {'resource_roots': 'invalid'})
        with self.assertRaisesRegex(ValueError, 'resource_roots'):
            fonts.configured_roots(self.root)

    def test_windows_menu_alias_must_match_the_installed_font_name_table(self):
        path = self.make_deck('A中', 'menu.pptx')
        record = fonts.font_records(self.file)[0]
        record['names'] = ['SlideFit Different Menu Name']
        with patch.object(fonts, 'installed_paths', return_value=[self.file]), \
                patch.object(fonts, 'font_records', return_value=[record]), \
                patch.object(fonts, 'configured_roots', return_value=[]), \
                patch.object(fonts, 'windows_face_hash', return_value=record['name_table_sha256']) as lookup:
            result = fonts.scan(path, [], self.root / 'alias.json')
            self.assertTrue(result['ready_for_render_review'])
            self.assertEqual(result['fonts'][0]['matches'][0]['windows_alias'], 'SlideFit Synthetic')
            lookup.return_value = 'a' * 64
            self.assertFalse(fonts.scan(path, [], self.root / 'other.json')['ready_for_render_review'])
            lookup.return_value = None
            self.assertFalse(fonts.scan(path, [], self.root / 'fallback.json')['ready_for_render_review'])

    def test_supported_coverage_and_complex_script(self):
        with patch.object(fonts, 'installed_paths', return_value=[self.file]):
            result = fonts.scan(self.make_deck('A中', 'valid.pptx'), [], self.root / 'valid.json')
            self.assertTrue(result['ready_for_render_review'])
            result = fonts.scan(self.make_deck('Aمرحبا', 'complex.pptx'), [], self.root / 'complex.json')
            self.assertFalse(result['ready_for_render_review'])
            self.assertTrue(any(r['channel'] == 'cs' for r in result['unresolved_inheritance']))

    def embed_font(self, path, flags=5, invalid=False):
        w = fonts.w
        package = w.entries(path)
        root = w.xml(package['ppt/presentation.xml'])
        group = w.X.SubElement(root, f'{{{w.P}}}embeddedFontLst')
        entry = w.X.SubElement(group, f'{{{w.P}}}embeddedFont')
        w.X.SubElement(entry, f'{{{w.P}}}font', typeface='SlideFit Synthetic')
        w.X.SubElement(entry, f'{{{w.P}}}regular', {f'{{{w.R}}}id': 'font-test'})
        package['ppt/presentation.xml'] = w.dump_xml(root)
        rels = w.xml(package['ppt/_rels/presentation.xml.rels'])
        w.X.SubElement(rels, f'{{{w.REL}}}Relationship', Id='font-test', Target='fonts/test.fntdata', Type=w.R+'/font')
        package['ppt/_rels/presentation.xml.rels'] = w.dump_xml(rels)
        data = bytearray(100)
        struct.pack_into('<4I', data, 0, 100, 10, 0x20002, flags)
        struct.pack_into('<H', data, 34, 0 if invalid else 0x504c)
        package['ppt/fonts/test.fntdata'] = bytes(data)
        w.save_package(path, package)

    def test_embedded_subset_is_not_full_coverage(self):
        path = self.make_deck('A中', 'subset.pptx'); self.embed_font(path)
        with patch.object(fonts, 'installed_paths', return_value=[]):
            result = fonts.scan(path, [], self.root/'subset.json')
        self.assertTrue(result['fonts'][0]['missing_full_font_with_embedded_subset'])
        self.assertFalse(result['ready_for_render_review'])
        self.assertEqual(result['embedded_fonts'][0]['flags'], 5)

    def test_compression_is_not_subset_and_invalid_header_is_unknown(self):
        path = self.make_deck('A', 'compressed.pptx'); self.embed_font(path, flags=4)
        self.assertFalse(fonts.embedded_fonts(fonts.w.entries(path))[0]['subset'])
        path = self.make_deck('A', 'invalid.pptx'); self.embed_font(path, invalid=True)
        self.assertIn('error', fonts.embedded_fonts(fonts.w.entries(path))[0])

    def test_remap_keeps_style_text_and_resources(self):
        w=fonts.w
        path=self.make_deck('A中', 'remap.pptx'); self.embed_font(path)
        before=w.entries(path); part=w.refs(path)[0].part_name
        root=w.xml(before[part]); rp=root.xpath('//a:rPr',namespaces=w.NS)[0]
        rp.set('b','1'); rp.set('i','1'); rp.set('sz','3100')
        before[part]=w.dump_xml(root); w.save_package(path,before)
        plan=self.root/'mapping.json'
        w.write_json(plan, {'source_sha256':w.sha(path),'mappings':[{'from':'SlideFit Synthetic','to':'SlideFit Synthetic Regular','font_file':str(self.file)}]})
        output=self.root/'out.pptx'
        with patch.object(fonts,'installed_paths',return_value=[self.file]):
            result=fonts.remap(path,plan,output)
        after=w.entries(output)
        self.assertEqual(before['ppt/fonts/test.fntdata'],after['ppt/fonts/test.fntdata'])
        changed=w.xml(after[part]); actual=changed.xpath('//a:rPr',namespaces=w.NS)[0]
        self.assertEqual(dict(rp.attrib),dict(actual.attrib))
        self.assertEqual(root.xpath('//a:t/text()',namespaces=w.NS),changed.xpath('//a:t/text()',namespaces=w.NS))
        self.assertEqual(result['removed_embedded_font_entries'],['SlideFit Synthetic'])
        for node in changed.iter():
            if node.get('typeface')=='SlideFit Synthetic Regular': node.set('typeface','SlideFit Synthetic')
        self.assertEqual(w.X.tostring(root),w.X.tostring(changed))
        for name in before.keys()-{part,'ppt/presentation.xml'}:
            self.assertEqual(before[name],after[name])

    def test_remap_rejects_stale_uninstalled_and_missing_glyphs(self):
        w=fonts.w; path=self.make_deck('AB中','missing.pptx'); plan=self.root/'plan.json'
        mapping={'from':'SlideFit Synthetic','to':'SlideFit Synthetic Regular','font_file':str(self.file)}
        w.write_json(plan,{'source_sha256':'old','mappings':[mapping]})
        with self.assertRaisesRegex(ValueError,'Stale'): fonts.remap(path,plan,self.root/'bad.pptx')
        w.write_json(plan,{'source_sha256':w.sha(path),'mappings':[mapping]})
        with patch.object(fonts,'installed_paths',return_value=[]),self.assertRaisesRegex(ValueError,'installed'):
            fonts.remap(path,plan,self.root/'bad.pptx')
        with patch.object(fonts,'installed_paths',return_value=[self.file]),self.assertRaisesRegex(ValueError,'lacks characters: B'):
            fonts.remap(path,plan,self.root/'bad.pptx')
        self.assertFalse((self.root/'bad.pptx').exists())

    def test_remap_removes_target_subset_and_checks_chart_strings(self):
        w=fonts.w; path=self.make_deck('A中','target-subset.pptx'); self.embed_font(path)
        package=w.entries(path); root=w.xml(package['ppt/presentation.xml'])
        entry=root.find(f'{{{w.P}}}embeddedFontLst/{{{w.P}}}embeddedFont')
        entry.find(f'{{{w.P}}}font').set('typeface','SlideFit Synthetic Regular')
        package['ppt/presentation.xml']=w.dump_xml(root); w.save_package(path,package)
        plan=self.root/'plan.json'; mapping={'from':'SlideFit Synthetic','to':'SlideFit Synthetic Regular','font_file':str(self.file)}
        w.write_json(plan,{'source_sha256':w.sha(path),'mappings':[mapping]})
        with patch.object(fonts,'installed_paths',return_value=[self.file]):
            result=fonts.remap(path,plan,self.root/'out.pptx')
        self.assertEqual(result['removed_embedded_font_entries'],['SlideFit Synthetic Regular'])
        package['ppt/charts/chart1.xml']=b'<c:chartSpace xmlns:c="http://schemas.openxmlformats.org/drawingml/2006/chart"><c:strCache><c:pt idx="0"><c:v>B</c:v></c:pt></c:strCache></c:chartSpace>'
        w.save_package(path,package)
        w.write_json(plan,{'source_sha256':w.sha(path),'mappings':[mapping]})
        with patch.object(fonts,'installed_paths',return_value=[self.file]),self.assertRaisesRegex(ValueError,'lacks characters: B'):
            fonts.remap(path,plan,self.root/'chart-bad.pptx')

    def test_remap_checks_existing_target_face_before_removing_its_embedding(self):
        w=fonts.w; path=self.make_deck('A中','target-existing.pptx')
        package=w.entries(path); part=w.refs(path)[0].part_name
        root=w.xml(package[part]); paragraph=root.xpath('//a:p',namespaces=w.NS)[0]
        run=w.X.SubElement(paragraph,f'{{{w.A}}}r'); rp=w.X.SubElement(run,f'{{{w.A}}}rPr')
        w.X.SubElement(rp,f'{{{w.A}}}latin',typeface='SlideFit Synthetic Regular')
        w.X.SubElement(run,f'{{{w.A}}}t').text='B'
        package[part]=w.dump_xml(root); w.save_package(path,package)
        plan=self.root/'plan.json'
        w.write_json(plan,{'source_sha256':w.sha(path),'mappings':[{'from':'SlideFit Synthetic','to':'SlideFit Synthetic Regular','font_file':str(self.file)}]})
        with patch.object(fonts,'installed_paths',return_value=[self.file]),self.assertRaisesRegex(ValueError,'lacks characters: B'):
            fonts.remap(path,plan,self.root/'bad.pptx')

    def installer_mocks(self, load=1, set_error=False, delete_error=False, flush_error=False):
        values = {}; key = Mock(); key.__enter__ = Mock(return_value=key); key.__exit__ = Mock(return_value=False)
        def query(_, name):
            if name not in values:
                raise FileNotFoundError(name)
            return values[name], 1
        def set_value(_, name, _reserved, _kind, value):
            if set_error:
                raise OSError('set failed')
            values[name] = value
        def delete(_, name):
            if delete_error:
                raise OSError('delete failed')
            del values[name]
        registry = types.SimpleNamespace(HKEY_CURRENT_USER=1, REG_SZ=1, CreateKey=lambda *_: key,
                                         QueryValueEx=query, SetValueEx=set_value, DeleteValue=delete,
                                         FlushKey=Mock(side_effect=OSError('flush failed') if flush_error else None))
        gdi = types.SimpleNamespace(AddFontResourceExW=Mock(return_value=load), RemoveFontResourceExW=Mock(return_value=1))
        native = types.SimpleNamespace(gdi32=gdi, user32=types.SimpleNamespace(SendMessageTimeoutW=Mock(return_value=1)),
                                       kernel32=types.SimpleNamespace(CreateMutexW=Mock(return_value=123), WaitForSingleObject=Mock(return_value=0),
                                                                      ReleaseMutex=Mock(return_value=1), CloseHandle=Mock(return_value=1)))
        return registry, native, values

    def install_context(self, registry, native):
        from contextlib import ExitStack
        stack = ExitStack()
        stack.enter_context(patch.dict(sys.modules, {'winreg': registry}))
        stack.enter_context(patch.object(fonts.sys, 'platform', 'win32'))
        stack.enter_context(patch.dict(fonts.os.environ, {'LOCALAPPDATA': str(self.root / 'local')}))
        stack.enter_context(patch('ctypes.windll', native, create=True))
        return stack

    def test_success_and_idempotent_registration(self):
        registry, native, values = self.installer_mocks()
        with self.install_context(registry, native):
            result = fonts.install(self.file)
            self.assertTrue(Path(result['path']).is_file()); self.assertTrue(values)
            self.assertTrue(fonts.install(self.file)['already_registered'])
        native.gdi32.AddFontResourceExW.assert_called_once()
        self.assertEqual(native.kernel32.ReleaseMutex.call_count, 2)
        self.assertEqual(native.kernel32.CloseHandle.call_count, 2)

    def test_system_registration_uses_windows_fonts_and_is_idempotent(self):
        registry, native, values = self.installer_mocks()
        registry.HKEY_LOCAL_MACHINE = 2
        registry.CreateKey = Mock(side_effect=registry.CreateKey)
        native.shell32 = types.SimpleNamespace(IsUserAnAdmin=Mock(return_value=True))
        windows = self.root / 'Windows'
        folder = windows / 'Fonts'
        folder.mkdir(parents=True)
        with self.install_context(registry, native), patch.dict(fonts.os.environ, {'WINDIR': str(windows)}):
            result = fonts.install(self.file, scope='system', notify=False)
            self.assertEqual(result['scope'], 'system')
            self.assertEqual(Path(result['path']).parent, folder)
            self.assertEqual(set(values.values()), {Path(result['path']).name})
            self.assertEqual(result['registration_names'], list(values))
            registry.CreateKey.assert_called_with(registry.HKEY_LOCAL_MACHINE, fonts.FONT_KEY)
            self.assertTrue(fonts.install(self.file, scope='system')['already_registered'])
            previous_key = result['registration_names'][0]
            alternate = previous_key.replace(' (TrueType)', ' (OpenType)')
            values[alternate] = values.pop(previous_key)
            reused = fonts.install(self.file, scope='system')
            self.assertTrue(reused['already_registered'])
            self.assertEqual(reused['registration_names'], [alternate])
            native.gdi32.AddFontResourceExW.assert_called_once()
            native.user32.SendMessageTimeoutW.assert_not_called()
            Path(result['path']).write_bytes(b'different file')
            with self.assertRaisesRegex(ValueError, 'different font version'):
                fonts.install(self.file, scope='system')
            self.assertEqual(Path(result['path']).read_bytes(), b'different file')

    def test_system_rollback_removes_only_the_new_registration(self):
        registry, native, values = self.installer_mocks(flush_error=True)
        registry.HKEY_LOCAL_MACHINE = 2
        native.shell32 = types.SimpleNamespace(IsUserAnAdmin=Mock(return_value=True))
        windows = self.root / 'Windows'
        folder = windows / 'Fonts'
        folder.mkdir(parents=True)
        keep = folder / 'existing.ttf'
        keep.write_bytes(b'preexisting')
        values['Existing (TrueType)'] = keep.name
        with self.install_context(registry, native), patch.dict(fonts.os.environ, {'WINDIR': str(windows)}):
            with self.assertRaisesRegex(OSError, 'flush failed'):
                fonts.install(self.file, scope='system')
        self.assertEqual(values, {'Existing (TrueType)': keep.name})
        self.assertEqual(list(folder.iterdir()), [keep])
        native.gdi32.RemoveFontResourceExW.assert_called_once()

    def test_system_scope_does_not_fall_back_or_write_without_permission(self):
        registry, native, values = self.installer_mocks()
        native.shell32 = types.SimpleNamespace(IsUserAnAdmin=Mock(return_value=False))
        with self.install_context(registry, native):
            with self.assertRaises(PermissionError):
                fonts.install(self.file, scope='system')
            with self.assertRaisesRegex(ValueError, 'scope'):
                fonts.install(self.file, scope='other')
        self.assertFalse(values)
        native.gdi32.AddFontResourceExW.assert_not_called()

    def test_busy_installer_makes_no_font_change(self):
        registry, native, values = self.installer_mocks()
        native.kernel32.WaitForSingleObject.return_value = 0x102
        with self.install_context(registry, native), self.assertRaisesRegex(RuntimeError, 'active'):
            fonts.install(self.file)
        self.assertFalse(values)
        native.gdi32.AddFontResourceExW.assert_not_called()
        native.kernel32.ReleaseMutex.assert_not_called()
        native.kernel32.CloseHandle.assert_called_once()

    def test_registry_failure_unloads_and_removes_only_new_file(self):
        registry, native, values = self.installer_mocks(set_error=True)
        with self.install_context(registry, native), self.assertRaises(OSError):
            fonts.install(self.file)
        self.assertFalse(values)
        self.assertFalse(list((self.root / 'local').rglob('*.ttf')))
        native.gdi32.RemoveFontResourceExW.assert_called_once()

    def test_rollback_continues_after_registry_cleanup_failure(self):
        registry, native, _ = self.installer_mocks(delete_error=True, flush_error=True)
        with self.install_context(registry, native), self.assertRaisesRegex(RuntimeError, 'rollback errors'):
            fonts.install(self.file)
        native.gdi32.RemoveFontResourceExW.assert_called_once()
        self.assertFalse(list((self.root / 'local').rglob('*.ttf')))

    def test_concurrently_created_file_is_not_removed(self):
        registry, native, _ = self.installer_mocks()
        original = Path.open; raced = []
        def open_file(path, mode='r', *args, **kwargs):
            if mode == 'xb' and path.parent.name == 'Fonts':
                with original(path, 'wb') as handle:
                    handle.write(b'owned by another process')
                raced.append(path)
                raise FileExistsError(str(path))
            return original(path, mode, *args, **kwargs)
        with self.install_context(registry, native), patch.object(Path, 'open', open_file), self.assertRaises(FileExistsError):
            fonts.install(self.file)
        self.assertEqual(raced[0].read_bytes(), b'owned by another process')
        native.gdi32.RemoveFontResourceExW.assert_not_called()


if __name__ == '__main__':
    unittest.main()
